import json
import os
import tempfile
import unittest

from case_runner.leaderboard import prepare
from case_runner.score import leaderboard_v1


def track(value):
    return {"composite": value, "missing": [], "directions": []}


class LeaderboardV1Test(unittest.TestCase):
    def test_mean_of_tracks_and_skips_incomplete_platforms(self):
        results = {
            "giga": {"A": track(80.0), "B": track(60.0)},
            "claude": {"A": track(90.0), "B": track(None)},   # пустой композит трека
            "extra": {"A": track(50.0)},                        # нет трека B
        }
        payload, notes = leaderboard_v1(results)
        self.assertEqual([(r["platform"], r["raw"], r["norm"], r["status"]) for r in payload["results"]],
                         [("giga", 70.0, 0.7, "na")])
        self.assertEqual(len(notes), 2)
        self.assertEqual(leaderboard_v1({"claude": {"A": track(None)}})[0], None)

    def test_payload_passes_runner_contract(self):
        payload, _ = leaderboard_v1({"giga": {"A": track(80.0), "B": track(60.0)}})
        with tempfile.TemporaryDirectory() as runs:
            out = os.path.join(runs, "run-1", "CASE-1")
            os.makedirs(out)
            for name, body in (("leaderboard.json", json.dumps(payload)), ("report.md", "# отчёт"),
                               ("_runner_result.json", json.dumps({"case": "CASE-1", "run_id": "run-1", "exit_code": 1}))):
                with open(os.path.join(out, name), "w", encoding="utf-8") as fh:
                    fh.write(body)
            sent = prepare(runs, "run-1", "CASE-1", "2026-11-24")
        self.assertEqual(sent["directions"][0]["weight"], 1)


if __name__ == "__main__":
    unittest.main()
