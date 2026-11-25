import unittest

from case_runner.composite import BlockError, compute

DIRS = [
    {"id": "X-001-a", "weight": 0.6},
    {"id": "X-001-b", "weight": 0.4},
]


def block(items):
    return {"values": {"GIGA": {"A": items}}}


class CompositeTest(unittest.TestCase):
    def test_weighted_sum_with_short_and_full_ids(self):
        got = compute(DIRS, block({"a": {"raw": 0.5, "n": 0.5}, "X-001-b": {"raw": 0.0, "n": 1}}), "X-001")
        self.assertAlmostEqual(got["GIGA"]["A"]["composite"], 70.0)
        self.assertEqual(got["GIGA"]["A"]["missing"], [])

    def test_missing_direction_gives_empty_composite_not_zero(self):
        got = compute(DIRS, block({"a": {"n": 1}}), "X-001")["GIGA"]["A"]
        self.assertIsNone(got["composite"])
        self.assertEqual(got["missing"], ["X-001-b"])

    def test_bad_input(self):
        for bad in ({"z": {"n": 1}}, {"a": {"n": 1.2}}, {"a": {"n": None}}, {"a": {"n": True}}):
            with self.subTest(bad), self.assertRaises(BlockError):
                compute(DIRS, block(bad), "X-001")
        with self.assertRaises(BlockError):
            compute(DIRS, {}, "X-001")


if __name__ == "__main__":
    unittest.main()
