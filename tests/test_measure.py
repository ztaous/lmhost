"""The measurement code against the fake engine: the reported values must be the known ones."""

import shutil
import contextlib
import io
import json
import socket
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_engine import serve

from lmhost import bench, config, results, selftest
from lmhost.evals import runner

FAKE = Path(__file__).resolve().parent / "fake_engine.py"


def fake_sysfs(root):
    gpu = root / "gpu"
    gpu.mkdir()
    for name, value in (("mem_info_vram_used", 3 << 30), ("mem_info_gtt_used", 1 << 20)):
        (gpu / name).write_text(f"{value}\n")
    (gpu / "mem_info_vram_total").write_text(f"{8 << 30}\n")
    stat = root / "stat"
    stat.write_text("1 2 2048 4\n")
    return gpu, stat


def free_ports(count):
    """A port p such that p, p+1, ... p+count-1 are free."""
    for _ in range(50):
        with socket.create_server(("127.0.0.1", 0)) as s:
            base = s.getsockname()[1]
        if base + count < 65535 and all(free(base + i) for i in range(count)):
            return base
    raise RuntimeError("no free port range")


def free(port):
    try:
        with socket.create_server(("127.0.0.1", port)):
            return True
    except OSError:
        return False


class BenchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.gpu, self.stat = fake_sysfs(self.tmp)
        model = self.tmp / "m.gguf"
        model.write_bytes(b"0" * 100)
        self.model = model

    def bench(self, url, tests, runs):
        argv = [
            "fake", "--url", url, "--model", "m", "--model-file", str(self.model), "--depth", "2000",
            "--tests", tests, "--runs", str(runs), "--out-dir", str(self.tmp / "out"),
        ]  # fmt: skip
        with (
            mock.patch.object(bench, "gpu_sysfs", return_value=self.gpu),
            mock.patch.object(bench, "disk_stat", return_value=self.stat),
            mock.patch.object(results, "lmhost_commit", return_value="abc"),
            contextlib.redirect_stdout(io.StringIO()),
        ):
            self.assertIsNone(bench.main(argv))
        (out,) = (self.tmp / "out").glob("*.jsonl")
        return results.read(out)

    def test_server_timings_and_checks(self):
        with serve(gen_tps=41.5, pp_tps=812.0) as (url, _):
            head, rows = self.bench(url, "gen,pp4096,needle,tools,turns", runs=2)
        self.assertEqual((head["schema"], head["label"], head["model_bytes"]), (2, "fake", 100))
        by = {}
        for r in rows:
            by.setdefault(r["test"], []).append(r)
        self.assertEqual([r["tg_ts"] for r in by["gen"]], [41.5, 41.5])
        self.assertEqual([r["pp_ts"] for r in by["pp4096"]], [812.0, 812.0])
        self.assertTrue(all(r["speed_source"] == "server" for r in rows))
        self.assertEqual([r["found"] for r in by["needle"]], [True, True, True])
        self.assertEqual([r["found"] for r in by["tools"]], [True] * 4)
        self.assertEqual(len(by["turns"]), 12)
        self.assertTrue(all(r["cached_tokens"] > 0 for r in by["turns"] if r["prompt"] != "turn 1"))
        self.assertEqual({r["peak_vram_mib"] for r in rows}, {3072})
        self.assertEqual({r["vram_total_mib"] for r in rows}, {8192})
        self.assertEqual({r["disk_read_mib"] for r in rows}, {0})

    def test_client_timings_when_the_server_reports_none(self):
        with serve(gen_tps=200, timings=False) as (url, _):
            _, rows = self.bench(url, "gen", runs=1)
        (row,) = rows
        self.assertEqual(row["speed_source"], "client")
        self.assertAlmostEqual(row["tg_ts"], 200, delta=50)

    def test_a_failed_request_ends_the_run_with_an_error_row(self):
        with serve() as (url, engine):
            engine.shutdown()
            engine.server_close()
            argv = ["fake", "--url", url, "--model", "m", "--model-file", str(self.model)]
            argv += ["--out-dir", str(self.tmp / "out"), "--timeout", "5"]
            with (
                mock.patch.object(bench, "gpu_sysfs", return_value=self.gpu),
                mock.patch.object(bench, "disk_stat", return_value=self.stat),
                contextlib.redirect_stdout(io.StringIO()),
            ):
                self.assertEqual(bench.main(argv), 1)
        (out,) = (self.tmp / "out").glob("*.jsonl")
        _, rows = results.read(out)
        self.assertEqual([r["test"] for r in rows], ["warmup"])
        self.assertIn("error", rows[0])

    def test_summary_shows_the_known_speeds(self):
        with serve(gen_tps=41.5, pp_tps=812.0) as (url, _):
            self.bench(url, "gen,pp4096", runs=2)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            bench.summary(list((self.tmp / "out").glob("*.jsonl")))
        self.assertIn("| fake | 0 | gen |", out.getvalue())
        self.assertIn("| 812-812 |", out.getvalue())


class SelfTestTest(unittest.TestCase):
    def test_checks_report_the_known_values(self):
        with serve(gen_tps=33.3, pp_tps=777.7) as (url, _):
            model = {"name": "m"}
            result, speeds = selftest.correctness(url, model), selftest.speeds(url, model, 2)
        self.assertEqual(result, {"chat": True, "tool_call": True})
        self.assertEqual(speeds, ([33.3, 33.3], [777.7, 777.7]))

    def test_running_starts_and_stops_an_engine_process(self):
        base = free_ports(3)
        cfg = config.parse(
            f'[service]\nlisten = "127.0.0.1:{base}"\n[models.a]\nfile = "a"\nengine = "llama"\n'
        )
        port = selftest.port(cfg)
        argv = [sys.executable, str(FAKE), "--port", str(port), "--gen-tps", "12.5"]
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "engine.log"
            with mock.patch.object(selftest.engines, "launch", return_value=(argv, None)):
                with selftest.running(cfg, config.selected(cfg), Path(tmp), log) as url:
                    self.assertEqual(url, f"http://127.0.0.1:{port}")
                    self.assertEqual(selftest.speeds(url, {"name": "m"}, 1)[0], [12.5])
            self.assertTrue(free(port))

    def test_an_engine_that_exits_during_start_fails_with_its_log(self):
        base = free_ports(3)
        cfg = config.parse(
            f'[service]\nlisten = "127.0.0.1:{base}"\n[models.a]\nfile = "a"\nengine = "llama"\n'
        )
        argv = [sys.executable, "-c", "raise SystemExit(3)"]
        with tempfile.TemporaryDirectory() as tmp:
            with (
                mock.patch.object(selftest.engines, "launch", return_value=(argv, None)),
                self.assertRaisesRegex(selftest.LlmError, "exited with code 3"),
            ):
                with selftest.running(cfg, config.selected(cfg), Path(tmp), Path(tmp) / "log"):
                    pass


class SelfTestRunTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.build = self.dir / "b1-1"
        self.build.mkdir()
        (self.build / "build-info.json").write_text('{"ref": "b1"}')
        base = free_ports(3)
        preset = f'[models.a]\nfile = "{self.dir}/a.gguf"\nengine = "llama"\n'
        self.cfg = config.parse(f'[service]\nlisten = "127.0.0.1:{base}"\n' + preset)
        self.calls = []
        argv = [sys.executable, str(FAKE), "--port", str(selftest.port(self.cfg)), "--gen-tps", "21.0"]
        for patcher in (
            mock.patch.object(selftest.paths, "LOGS", self.dir / "logs"),
            mock.patch.object(selftest.engines, "launch", return_value=(argv, None)),
            mock.patch.object(selftest.service, "systemctl", lambda *a, **k: self.calls.append(a)),
            mock.patch.object(selftest.service, "active", return_value=True),
            mock.patch("sys.stdout", new_callable=io.StringIO),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_the_result_is_recorded_and_the_api_comes_back(self):
        result = selftest.run(self.cfg, "llama", self.build)
        self.assertTrue(result["passed"])
        self.assertEqual((result["gen_tps"], result["pp_tps"], result["model"]), (21.0, 800.0, "a.gguf"))
        self.assertEqual(json.loads((self.build / "build-info.json").read_text())["selftest"], result)
        self.assertEqual(self.calls[0][0], "stop")
        self.assertEqual(self.calls[-1], ("start", selftest.service.SOCKET))
        self.assertTrue(
            selftest.describe(result).startswith("passed: chat ok, tool call ok, generation 21.0")
        )

    def test_two_builds_alternate_and_share_one_manifest(self):
        new = self.dir / "b2-1"
        new.mkdir()
        (new / "build-info.json").write_text('{"ref": "b2"}')
        port = str(selftest.port(self.cfg))
        started = []

        def launch(cfg, model, build, port_, name=None):
            started.append(build.name)
            speed = "21.0" if build == self.build else "23.0"
            return [sys.executable, str(FAKE), "--port", port, "--gen-tps", speed], None

        with mock.patch.object(selftest.engines, "launch", launch):
            old, fresh = selftest.run_builds(self.cfg, "llama", [self.build, new])
        self.assertEqual(started, ["b1-1", "b2-1", "b2-1", "b1-1"])
        self.assertEqual((old["gen_runs"], fresh["gen_runs"]), ([21.0, 21.0], [23.0, 23.0]))
        self.assertEqual((old["gen_tps"], fresh["gen_tps"]), (21.0, 23.0))
        self.assertEqual(fresh["manifest"]["order"], started)
        self.assertEqual((old["manifest"]["build"], fresh["manifest"]["build"]), ("b1-1", "b2-1"))
        self.assertTrue(old["passed"] and fresh["passed"])

    def test_a_failed_start_is_recorded_as_a_failure(self):
        with mock.patch.object(
            selftest.engines, "launch", side_effect=selftest.LlmError("model file not found")
        ):
            result = selftest.run(self.cfg, "llama", self.build, pause=False)
        self.assertFalse(result["passed"])
        self.assertEqual(selftest.describe(result), "failed: model file not found")
        self.assertEqual(self.calls, [])

    def test_a_build_without_a_record_or_an_engine_without_a_preset(self):
        with self.assertRaisesRegex(selftest.LlmError, "not a finished build"):
            selftest.run(self.cfg, "llama", self.dir)
        with self.assertRaisesRegex(selftest.LlmError, "no preset uses strata"):
            selftest.run(self.cfg, "strata", self.build)
        self.assertEqual(selftest.describe(None), "not tested")


class EvalEventsTest(unittest.TestCase):
    def test_opencode_events_give_turns_tools_and_tokens(self):
        events = [
            {"type": "step_finish", "part": {"reason": "tool-calls", "tokens": {
                "input": 1000, "cache": {"read": 0}, "output": 50, "reasoning": 10}}},
            {"type": "tool_use", "part": {"state": {"status": "completed"}}},
            {"type": "tool_use", "part": {"state": {"status": "error"}}},
            {"type": "text", "part": {"text": "done"}},
            {"type": "step_finish", "part": {"reason": "stop", "tokens": {
                "input": 200, "cache": {"read": 1000}, "output": 20, "reasoning": 0}}},
        ]  # fmt: skip
        stdout = "\n".join(json.dumps(e) for e in events) + "\nnot json\n"
        row = runner.parse_events(stdout)
        self.assertEqual(
            row,
            {
                "turns": 2, "tool_calls": 2, "tool_errors": 1, "prompt_tokens": 2200,
                "new_prompt_tokens": 1200, "output_tokens": 70, "reasoning_tokens": 10,
                "peak_context": 1220, "finish": "stop", "answer": "done",
            },
        )  # fmt: skip


if __name__ == "__main__":
    unittest.main()
