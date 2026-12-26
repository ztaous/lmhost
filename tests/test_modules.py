import io
import unittest
from unittest import mock

from lmhost import bench, config
from lmhost.evals import __main__ as evals


class BenchTest(unittest.TestCase):
    def test_without_a_label_it_runs_against_the_service_from_the_settings(self):
        cfg = config.parse('[service]\nlisten = "127.0.0.1:9000"\n[models.a]\nfile = "a"\nengine = "llama"\n')
        argv = bench.service_args(cfg, "llama-b1", full=False)
        self.assertEqual(argv[:3], ["llama-b1", "--url", "http://127.0.0.1:9000"])
        self.assertIn("gen,pp4096,tools,turns", argv)
        self.assertEqual(argv[argv.index("--depth") + 1], "32768")
        self.assertEqual(argv[argv.index("--runs") + 1], "2")
        full = bench.service_args(cfg, "llama-b1", full=True)
        self.assertEqual(full[full.index("--runs") + 1], "3")

    def test_main_without_a_label_runs_the_service_test(self):
        with mock.patch.object(bench, "service_run", return_value=0) as run:
            self.assertEqual(bench.main(["--full"]), 0)
        run.assert_called_once_with(True)

    def test_a_label_needs_the_model_name(self):
        with (
            mock.patch("sys.stderr", new_callable=io.StringIO) as err,
            mock.patch.object(bench, "gpu_sysfs") as gpu,
            self.assertRaises(SystemExit),
        ):
            bench.main(["x", "--model-file", "m.gguf"])
        self.assertIn("--model and --model-file are required", err.getvalue())
        gpu.assert_not_called()


class EvalsTest(unittest.TestCase):
    def test_summary_reads_saved_files(self):
        with mock.patch.object(evals.runner, "summary", return_value=0) as summary:
            self.assertEqual(evals.main(["--summary", "a.jsonl"]), 0)
        summary.assert_called_once_with(["a.jsonl"])

    def test_verify_runs_without_a_model(self):
        with mock.patch.object(evals.runner, "verify", return_value=0) as verify:
            self.assertEqual(evals.main(["--verify", "--tasks", "01,04"]), 0)
        verify.assert_called_once_with(["01", "04"])

    def suite(self, settings, argv):
        cfg = config.parse(settings)
        with (
            mock.patch.object(evals.config, "load", return_value=cfg),
            mock.patch.object(evals.builds, "require_current", return_value=mock.Mock(name="b")),
            mock.patch.object(evals.runner, "run_suite", return_value="out.jsonl") as run,
            mock.patch.object(evals.runner, "summary"),
            mock.patch("sys.stdout"),
        ):
            code = evals.main(argv)
        return code, run.call_args.args[1:3] if run.called else None

    def test_the_suite_uses_the_model_and_thinking_mode_from_the_settings(self):
        qwen = '[models.q]\nfile = "q"\nengine = "llama"\nname = "qwen4-35b-a3b"\nthinking = true\n'
        self.assertEqual(
            self.suite(qwen, []), (0, ("llama-qwen4-35b-a3b-nothink", "lmhost/qwen4-35b-a3b-nothink"))
        )
        self.assertEqual(
            self.suite(qwen, ["--think"]), (0, ("llama-qwen4-35b-a3b-think", "lmhost/qwen4-35b-a3b"))
        )
        plain = '[models.small]\nfile = "s"\nengine = "llama"\n'
        self.assertEqual(self.suite(plain, []), (0, ("llama-small-default", "lmhost/small")))
        with self.assertRaises(evals.LlmError):
            self.suite(plain, ["--think"])


if __name__ == "__main__":
    unittest.main()
