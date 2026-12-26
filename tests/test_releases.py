import unittest

from lmhost import releases

LLAMA = """\
a1\trefs/tags/b13597
a2\trefs/tags/b13610
a3\trefs/tags/b9999
a4\trefs/tags/b10964-b10964-b29c606
a5\trefs/tags/backup/20260930-1347/models-manager
a6\trefs/tags/v1.2.0
"""
STRATA = """\
c1\trefs/tags/v0.2.40
c2\trefs/tags/v0.2.41
c3\trefs/tags/v0.2.36.1
c4\trefs/tags/v0.2.0-beta
c5\trefs/tags/v0.10.0-rc1
c6\trefs/tags/v0.1.44.1
"""


class NewestTest(unittest.TestCase):
    def test_llama_takes_the_highest_build_number(self):
        self.assertEqual(releases.newest("llama", releases.tags(LLAMA)), "b13610")

    def test_strata_compares_versions_by_number_and_skips_pre_releases(self):
        self.assertEqual(releases.newest("strata", releases.tags(STRATA)), "v0.2.41")
        self.assertTrue(releases.is_newer("strata", "v0.2.36.1", "v0.2.36"))
        self.assertTrue(releases.is_newer("strata", "v0.10.0", "v0.9.9"))

    def test_no_release_tags(self):
        self.assertIsNone(releases.newest("llama", ["v1.0.0", "backup/x"]))


if __name__ == "__main__":
    unittest.main()
