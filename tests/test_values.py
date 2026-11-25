import json
import os
import tempfile
import unittest

from case_runner.values import ValuesError, normalize, resolve

RULES = [
    {"id": "a", "value": "mean:a.value"},
    {"id": "c", "value": "mean:c.value", "norm": "1-x/100"},
    {"id": "d", "value": "track:reproducibility.{p} {t}.jaccard"},
    {"id": "e", "value": "руками"},
]


def metrics(**extra):
    return {
        "runs": [
            {"platform": "GIGA", "track": "A", "metrics": {"a": {"value": 0.5}, "c": {"value": 20}}},
            {"platform": "GIGA", "track": "A", "metrics": {"a": {"value": 1.0}, "c": {"value": 0}}},
        ],
        "reproducibility": {"GIGA A": {"jaccard": 0.7}},
        **extra,
    }


class ValuesTest(unittest.TestCase):
    def test_mean_norm_track_and_manual(self):
        found = resolve(RULES, metrics())["values"]["giga"]["A"]
        self.assertAlmostEqual(found["a"]["n"], 0.75)
        self.assertAlmostEqual(found["c"]["n"], 0.9)  # Hallucination Rate: меньше — лучше
        self.assertEqual(found["c"]["runs"], 2)
        self.assertEqual(found["d"]["n"], 0.7)
        self.assertNotIn("e", found)  # «руками» не подставляем

    def test_missing_number_in_any_run_leaves_direction_out(self):
        m = metrics()
        m["runs"][1]["metrics"]["a"]["value"] = None
        self.assertNotIn("a", resolve(RULES, m)["values"]["giga"]["A"])

    def test_out_of_range_is_error_not_clamped(self):
        for rule, x in (("1-x/100", 150), (None, 1.2), ("x/100", -1)):
            with self.subTest(rule), self.assertRaises(ValuesError):
                normalize(x, rule)
        with self.assertRaises(ValuesError):
            normalize(0.5, "x*2")

    def test_no_runs_is_error(self):
        with self.assertRaises(ValuesError):
            resolve(RULES, {})


if __name__ == "__main__":
    unittest.main()
