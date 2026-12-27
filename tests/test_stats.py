import unittest

from lmhost import stats


class DescribeTest(unittest.TestCase):
    def test_mean_spread_and_t_interval(self):
        d = stats.describe([10, 12, 14])
        self.assertEqual((d["n"], d["mean"], d["median"], d["sd"]), (3, 12, 12, 2))
        self.assertAlmostEqual(d["cv"], 2 / 12)
        half = 4.303 * 2 / 3**0.5
        self.assertAlmostEqual(d["low"], 12 - half)
        self.assertAlmostEqual(d["high"], 12 + half)

    def test_one_value_has_no_spread_and_missing_values_are_skipped(self):
        self.assertEqual(stats.describe([5, None])["sd"], None)
        self.assertEqual(stats.describe([None]), {"n": 0})

    def test_t_values_between_table_rows_use_the_lower_row(self):
        self.assertEqual(stats.t95(1), 12.706)
        self.assertEqual(stats.t95(35), 2.042)
        self.assertEqual(stats.t95(500), 1.960)
        with self.assertRaises(ValueError):
            stats.t95(0)


class CompareTest(unittest.TestCase):
    def test_a_change_counts_only_beyond_the_noise_and_the_intervals(self):
        base = stats.describe([100, 101, 99, 100])
        faster = stats.describe([120, 121, 119, 120])
        slightly = stats.describe([102, 103, 101, 102])
        self.assertEqual(stats.compare(base, faster, cv=0.01), "faster")
        self.assertEqual(stats.compare(faster, base, cv=0.01), "slower")
        self.assertEqual(stats.compare(base, slightly, cv=0.01), "within noise")
        self.assertEqual(stats.compare(base, faster, cv=0.1), "within noise")

    def test_overlapping_intervals_are_within_noise(self):
        wide = stats.describe([60, 140, 100])
        self.assertEqual(stats.compare(wide, stats.describe([119, 121, 120]), cv=0.01), "within noise")


class PassRateTest(unittest.TestCase):
    def test_trial_share_interval_and_every_trial_share(self):
        rate = stats.pass_rate({"a": [True, True], "b": [True, False], "c": [False, False], "d": []})
        self.assertEqual((rate["tasks"], rate["trials"]), (3, 6))
        self.assertAlmostEqual(rate["share"], 0.5)
        self.assertAlmostEqual(rate["every_trial"], 1 / 3)
        self.assertLessEqual(rate["low"], rate["share"])
        self.assertGreaterEqual(rate["high"], rate["share"])
        self.assertEqual(rate, stats.pass_rate({"a": [True, True], "b": [True, False], "c": [False, False]}))

    def test_no_tasks(self):
        self.assertEqual(stats.pass_rate({}), {"tasks": 0})


class PairedTest(unittest.TestCase):
    def test_difference_over_the_tasks_both_ran(self):
        a = {"x": [True, True], "y": [False, False], "z": [True, False]}
        b = {"x": [True, True], "y": [True, True]}
        result = stats.paired(a, b)
        self.assertEqual(result["tasks"], 2)
        self.assertAlmostEqual(result["difference"], 0.5)
        self.assertEqual((result["low"], result["high"]), (0.0, 1.0))

    def test_identical_results_have_no_difference(self):
        a = {"x": [True], "y": [False]}
        self.assertEqual(stats.paired(a, a), {"tasks": 2, "difference": 0, "low": 0, "high": 0})
        self.assertEqual(stats.paired(a, {}), {"tasks": 0})


if __name__ == "__main__":
    unittest.main()
