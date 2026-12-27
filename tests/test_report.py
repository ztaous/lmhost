import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fake_engine import serve
from test_measure import fake_sysfs

from lmhost import bench, config, report, results


def rows(test, key, values, **extra):
    return [{"test": test, key: v, **extra} for v in values]


def study_file(folder, variant, block, data):
    path = Path(folder) / f"{variant}-b{block}.jsonl"
    results.start(path, {"type": "manifest", "schema": 2, "variant": variant, "block": block})
    for row in data:
        results.append(path, row | {"variant": variant, "block": block})
    return path


class TerminalTest(unittest.TestCase):
    def test_metrics_intervals_and_change(self):
        now = rows("gen", "tg_ts", [40.0, 41.0, 40.5]) + rows("pp4096", "pp_ts", [800, 805, 810])
        now += [{"test": "needle", "found": True}, {"test": "needle", "found": False}]
        before = rows("gen", "tg_ts", [30.0, 30.5, 30.2]) + rows("pp4096", "pp_ts", [801, 806, 809])
        lines = report.terminal(now, before)
        self.assertTrue(lines[0].rstrip().endswith("vs previous"))
        gen = next(line for line in lines if line.startswith("Generation tok/s "))
        self.assertIn("40.5", gen)
        self.assertIn("39.3 to 41.7", gen)
        self.assertTrue(gen.endswith("3  faster"))
        self.assertTrue(next(line for line in lines if line.startswith("Prompt")).endswith("within noise"))
        self.assertIn("1/2", lines[-1])
        self.assertTrue(all(len(line) <= 80 for line in lines))

    def test_lower_is_better_for_time_to_first_token(self):
        turn = {"prompt": "turn 2"}
        slow = rows("turns", "ttft_s", [2.0, 2.1, 2.05], **turn)
        fast = rows("turns", "ttft_s", [1.0, 1.05, 1.02], **turn) + rows(
            "turns", "ttft_s", [9.0], prompt="turn 1"
        )
        self.assertTrue(report.terminal(fast, slow)[1].endswith("faster"))
        self.assertTrue(report.terminal(slow, fast)[1].endswith("slower"))
        self.assertTrue(report.terminal(fast)[1].endswith("  3"))

    def test_errors_are_left_out(self):
        lines = report.terminal(rows("gen", "tg_ts", [10.0]) + [{"test": "gen", "error": "x", "tg_ts": 1}])
        self.assertEqual(len(lines), 2)
        self.assertIn(" - ", lines[1])


class StudyTablesTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        common = {"peak_vram_mib": 7000, "min_avail_mib": 9000, "disk_read_mib": 5}
        for block, (a, b) in enumerate([(30.0, 33.0), (30.4, 33.2), (30.2, 33.1)], 1):
            study_file(self.dir, "fp16", block, rows("gen", "tg_ts", [a, a], **common))
            data = rows("gen", "tg_ts", [b, b], **common | {"min_avail_mib": 8000})
            study_file(self.dir, "int8", block, data + [{"test": "needle", "found": True}])

    def test_speed_and_resource_tables(self):
        text = report.tables(self.dir)
        self.assertIn("| Metric | Variant | Median | 95 % interval | Blocks | Against fp16 |", text)
        self.assertIn("| Generation tok/s | fp16 | 30.2 | 29.7 to 30.7 | 3 | - |", text)
        self.assertIn("| Generation tok/s | int8 | 33.1 | 32.9 to 33.3 | 3 | faster |", text)
        self.assertIn("| fp16 | 7,000 | 9,000 | 10 | - | - |", text)
        self.assertIn("| int8 | 7,000 | 8,000 | 10 | 3/3 | - |", text)

    def test_eval_table(self):
        path = self.dir / "2026-12-30-strata-nothink.jsonl"
        results.start(path, {"type": "manifest", "schema": 2, "label": "strata-nothink"})
        for task, trials in {"01-a": [True, True], "02-b": [True, False]}.items():
            for ok in trials:
                results.append(path, {"task": task, "passed": ok})
        self.assertIn("| strata-nothink | 2 | 4 | 75 % | 50 % to 100 % | 1 |", report.tables(self.dir))

    def test_refresh_replaces_marked_tables_only(self):
        name = self.dir.name
        doc = f"Intro\n\n<!-- report {name} -->\nold table\n<!-- end report -->\n\nAfter\n"
        with mock.patch.object(report, "REPO", self.dir.parent):
            new = report.refresh(doc)
            self.assertEqual(report.refresh(new), new)
        self.assertTrue(new.startswith(f"Intro\n\n<!-- report {name} -->\n| Metric |"))
        self.assertTrue(new.endswith("|\n<!-- end report -->\n\nAfter\n"))
        self.assertNotIn("old table", new)

    def test_cli(self):
        doc = self.dir / "benchmarks.md"
        doc.write_text(f"<!-- report {self.dir.name} -->\n<!-- end report -->\n")
        with mock.patch.object(report, "REPO", self.dir.parent), mock.patch.object(report, "DOC", doc):
            self.assertEqual(report.main(["--docs"]), 0)
        self.assertIn("| int8 |", doc.read_text())
        with contextlib.redirect_stdout(io.StringIO()) as out:
            self.assertEqual(report.main([str(self.dir)]), 0)
        self.assertEqual(out.getvalue(), report.tables(self.dir))


class DocsTest(unittest.TestCase):
    def test_report_tables_in_the_docs_match_the_results(self):
        text = report.DOC.read_text()
        self.assertEqual(report.refresh(text), text, "run python3 -m lmhost.report --docs")


class ServiceRunTest(unittest.TestCase):
    def test_a_second_run_is_compared_with_the_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            gpu, stat = fake_sysfs(tmp)
            build = tmp / "b1-1"
            build.mkdir()
            out = io.StringIO()
            for gen in (20.0, 40.0):
                with serve(gen_tps=gen, pp_tps=800.0) as (url, _):
                    listen = url.removeprefix("http://")
                    preset = f'[models.a]\nfile = "{tmp}/a.gguf"\nengine = "llama"\n'
                    cfg = config.parse(f'[service]\nlisten = "{listen}"\n' + preset)
                    (tmp / "a.gguf").write_bytes(b"0")
                    with (
                        mock.patch.object(bench.config, "load", return_value=cfg),
                        mock.patch.object(bench.builds, "require_current", return_value=build),
                        mock.patch.object(bench, "RESULTS", tmp / "out"),
                        mock.patch.object(bench, "gpu_sysfs", return_value=gpu),
                        mock.patch.object(bench, "disk_stat", return_value=stat),
                        mock.patch.object(results, "lmhost_commit", return_value="abc"),
                        contextlib.redirect_stdout(out),
                    ):
                        self.assertEqual(bench.service_run(False), 0)
        text = out.getvalue()
        self.assertIn("this run:", text)
        self.assertIn("this run, against ", text)
        last = text[text.rindex("this run, against ") :]
        self.assertRegex(last, r"Generation tok/s +40\.0 .* 2  faster")
        self.assertRegex(last, r"Tools correct +4/4")
