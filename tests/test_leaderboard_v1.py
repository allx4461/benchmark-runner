import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import openpyxl

from case_runner.leaderboard import prepare, SubmissionError
from case_runner.runner import Run
from case_runner.score import leaderboard_v2


def track(value):
    return {"composite": value, "missing": [], "directions": []}


class LeaderboardV2Test(unittest.TestCase):
    def test_metadata_from_case_json_reaches_submission(self):
        meta = {"title": "Название", "industry": "Отрасль", "domain": "Домен",
                "public_code": "K01", "company": "Компания"}
        metrics = {"runs": [
            {"platform": "giga", "track": track_name, "metrics": {"f1": 0.8}}
            for track_name in ("A", "B")
        ]}
        for case_meta in (meta, None):
            with self.subTest(meta=case_meta), tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                work = root / "case"
                (work / "evaluation").mkdir(parents=True)
                leaderboard = {"directions": [{"id": "a", "weight": 1, "value": "mean:f1"}]}
                if case_meta is not None:
                    leaderboard["meta"] = case_meta
                (work / "evaluation" / "case.json").write_text(
                    json.dumps({"leaderboard": leaderboard}, ensure_ascii=False), encoding="utf-8"
                )
                book = openpyxl.Workbook()
                sheet = book.active
                sheet.title = "Направления тестирования"
                sheet.append(["ID", "Приоритет", "Вес"])
                sheet.append(["CASE-1-a", "высокий", 1])
                book.save(work / "паспорт.xlsx")
                book.close()

                run = Run(["CASE-1"], SimpleNamespace(runs_dir=str(root / "runs")), None)
                out = Path(run.local_dir) / "CASE-1"
                out.mkdir(parents=True)
                run._score("CASE-1", str(work), str(out), metrics)
                (out / "_runner_result.json").write_text(
                    json.dumps({"case": "CASE-1", "run_id": run.id, "exit_code": 0}), encoding="utf-8"
                )
                if case_meta is None:
                    with self.assertRaises(SubmissionError):
                        prepare(root / "runs", run.id, "CASE-1", "2026-11-24")
                    self.assertTrue(any("нет leaderboard.meta" in line for line in run.state["CASE-1"]["log"]))
                else:
                    sent = prepare(root / "runs", run.id, "CASE-1", "2026-11-24")
                    self.assertEqual({key: sent[key] for key in meta}, meta)
                    self.assertEqual(sent["platforms"], {"giga": 80.0})

    def test_mean_of_tracks_and_skips_incomplete_platforms(self):
        results = {
            "giga": {"A": track(80.0), "B": track(60.0)},
            "claude": {"A": track(90.0), "B": track(None)},   # пустой композит трека
            "extra": {"A": track(50.0)},                        # нет трека B
        }
        payload, notes = leaderboard_v2(results)
        self.assertEqual(payload["platforms"], {"giga": 70.0})
        self.assertEqual(len(notes), 2)
        self.assertEqual(leaderboard_v2({"claude": {"A": track(None)}})[0], None)

    def test_payload_passes_runner_contract(self):
        payload, _ = leaderboard_v2({"giga": {"A": track(80.0), "B": track(60.0)}})
        payload = {"title": "Тест", "industry": "Тест", "domain": "Тест", **payload}
        with tempfile.TemporaryDirectory() as runs:
            out = os.path.join(runs, "run-1", "CASE-1")
            os.makedirs(out)
            for name, body in (("leaderboard.json", json.dumps(payload)), ("report.md", "# отчёт"),
                               ("_runner_result.json", json.dumps({"case": "CASE-1", "run_id": "run-1", "exit_code": 1}))):
                with open(os.path.join(out, name), "w", encoding="utf-8") as fh:
                    fh.write(body)
            sent = prepare(runs, "run-1", "CASE-1", "2026-11-24")
        self.assertEqual(sent["platforms"], {"giga": 70.0})


if __name__ == "__main__":
    unittest.main()
