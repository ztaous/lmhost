import tempfile
import unittest
from pathlib import Path
from unittest import mock

from lmhost import config, gpu


class DetectTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.rocblas = self.dir / "rocblas"
        self.rocblas.mkdir()
        for target in ("gfx1030", "gfx1100", "gfx90a"):
            (self.rocblas / f"TensileLibrary_Type_HH_Contraction_{target}.co").write_text("")
        for target in ("gfx1030", "gfx1031", "gfx1100", "gfx1200"):
            (self.rocblas / f"TensileLibrary_Type_HH_Contraction_fallback_{target}.hsaco").write_text("")
        for patcher in (
            mock.patch.object(gpu, "TOPOLOGY", self.dir / "nodes"),
            mock.patch.object(gpu, "ROCBLAS", self.rocblas),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def gpu(self, version):
        """A topology with a CPU node, the GPU at node 2, and another GPU at node 10."""
        for node, value in (("0", 0), ("2", version), ("10", 110000)):
            (self.dir / "nodes" / node).mkdir(parents=True, exist_ok=True)
            (self.dir / "nodes" / node / "properties").write_text(
                f"simd_count 64\ngfx_target_version {value}\n"
            )

    def test_names_follow_the_version_number(self):
        self.assertEqual(
            [gpu.gfx_name(v) for v in (100302, 110000, 90010, 110501)],
            ["gfx1032", "gfx1100", "gfx90a", "gfx1151"],
        )

    def test_a_target_with_tuned_kernels_needs_no_override(self):
        self.gpu(110000)
        self.assertEqual((gpu.detect(), gpu.override_for("gfx1100")), ("gfx1100", ""))

    def test_tuned_kernels_of_the_family_come_before_fallback_kernels(self):
        for version in (100302, 100301):
            self.gpu(version)
            self.assertEqual((gpu.detect(), gpu.override_for("gfx1030")), ("gfx1030", "10.3.0"))

    def test_fallback_kernels_serve_a_family_without_tuned_kernels(self):
        self.gpu(120000)
        self.assertEqual(gpu.detect(), "gfx1200")

    def test_an_unknown_gpu_has_no_target(self):
        self.assertIsNone(gpu.detect())
        self.gpu(120001)
        self.assertEqual(gpu.gfx_version(), 120001)
        self.assertIsNone(gpu.detect())

    def test_the_override_follows_the_build_and_the_settings(self):
        self.gpu(100302)
        cfg = config.parse("")
        self.assertEqual((gpu.target(cfg), gpu.override(cfg, "gfx1030")), ("gfx1030", "10.3.0"))
        self.assertEqual(gpu.override(cfg, "gfx1032"), "")
        cfg = config.parse('[gpu]\nbuild_target = "gfx1031"\nhsa_override = ""\n')
        self.assertEqual((gpu.target(cfg), gpu.override(cfg, "gfx1031")), ("gfx1031", ""))


if __name__ == "__main__":
    unittest.main()
