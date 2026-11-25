import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from case_runner.download_examples import _download, download_examples
from case_runner.storage import LocalStorage


class DownloadExamplesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.disk = self.root / "disk"
        self.disk.mkdir()
        self.output = self.root / "examples"
        self.case = self.disk / "GAZ-001"
        (self.case / "evaluation").mkdir(parents=True)
        (self.case / "evaluation" / "main.py").write_text("raise Exception('must not run')", encoding="utf-8")
        (self.case / "evaluation" / "case.json").write_text("{}", encoding="utf-8")
        (self.case / "evaluation" / ".env").write_text("secret", encoding="utf-8")
        self.storage = LocalStorage(str(self.disk))

    def report(self, name, complete=True):
        folder = self.case / "Отчёты" / "Запуски скрипта" / name
        folder.mkdir(parents=True)
        (folder / "metrics.json").write_text('{"run": "' + name + '"}', encoding="utf-8")
        if complete:
            (folder / "report.md").write_text("# " + name, encoding="utf-8")
        return folder

    def test_downloads_latest_pair_and_evaluator_without_overwriting(self):
        self.report("2026-11-20_10-00-00")
        self.report("2026-11-21_10-00-00")
        with contextlib.redirect_stdout(io.StringIO()):
            result = download_examples(self.storage, "Отчёты/Запуски скрипта", self.output)
        self.assertEqual(result, 0)
        self.assertEqual((self.output / "GAZ-001/evaluation/main.py").read_text(),
                         "raise Exception('must not run')")
        self.assertFalse((self.output / "GAZ-001/evaluation/.env").exists())
        self.assertTrue((self.output / "GAZ-001/reports/2026-11-21_10-00-00/metrics.json").exists())
        self.assertFalse((self.output / "GAZ-001/reports/2026-11-20_10-00-00").exists())
        with self.assertRaises(FileExistsError):
            download_examples(self.storage, "Отчёты/Запуски скрипта", self.output)

    def test_reports_only_includes_case_without_evaluation(self):
        self.report("2026-11-21_10-00-00")
        other = self.disk / "OTHER-001" / "Отчёты" / "Запуски скрипта" / "2026-11-21_10-00-00"
        other.mkdir(parents=True)
        (other / "metrics.json").write_text("{}", encoding="utf-8")
        (other / "report.md").write_text("# Report", encoding="utf-8")
        with contextlib.redirect_stdout(io.StringIO()):
            result = download_examples(self.storage, "Отчёты/Запуски скрипта", self.output, reports_only=True)
        self.assertEqual(result, 0)
        self.assertFalse((self.output / "GAZ-001/evaluation").exists())
        self.assertTrue((self.output / "GAZ-001/reports/2026-11-21_10-00-00/metrics.json").exists())
        self.assertTrue((self.output / "OTHER-001/reports/2026-11-21_10-00-00/report.md").exists())

    def test_does_not_replace_incomplete_or_ambiguous_latest_with_older_report(self):
        self.report("2026-11-20_10-00-00")
        self.report("2026-11-21_10-00-00", complete=False)
        logs = io.StringIO()
        with contextlib.redirect_stdout(logs):
            result = download_examples(self.storage, "Отчёты/Запуски скрипта", self.output)
        self.assertEqual(result, 1)
        self.assertIn("неполный", logs.getvalue())
        self.assertFalse((self.output / "GAZ-001/reports").exists())

    def test_detects_same_second(self):
        self.report("2026-11-21_10-00-00")
        self.report("2026-11-21_10-00-00_" + "a" * 32)
        logs = io.StringIO()
        with contextlib.redirect_stdout(logs):
            result = download_examples(self.storage, "Отчёты/Запуски скрипта", self.output)
        self.assertEqual(result, 1)
        self.assertIn("одну секунду", logs.getvalue())

    def test_unknown_run_name_prevents_guessing_latest(self):
        self.report("2026-11-20_10-00-00")
        self.report("ручной-отчёт")
        logs = io.StringIO()
        with contextlib.redirect_stdout(logs):
            result = download_examples(self.storage, "Отчёты/Запуски скрипта", self.output)
        self.assertEqual(result, 1)
        self.assertIn("неизвестное имя запуска", logs.getvalue())
        self.assertFalse((self.output / "GAZ-001/reports").exists())

    def test_local_symlink_is_not_followed(self):
        (self.case / "evaluation" / "link").symlink_to(self.root, target_is_directory=True)
        logs = io.StringIO()
        with contextlib.redirect_stdout(logs):
            result = download_examples(self.storage, "Отчёты/Запуски скрипта", self.output)
        self.assertEqual(result, 1)
        self.assertIn("символьная ссылка", logs.getvalue())

    def test_rejects_wrong_checksum_without_leaving_file(self):
        target = self.root / "result"
        with self.assertRaisesRegex(ValueError, "контрольная сумма"):
            _download(self.storage, "GAZ-001/evaluation/main.py", target,
                      {"size": (self.case / "evaluation/main.py").stat().st_size, "md5": "bad"})
        self.assertFalse(target.exists())
        self.assertFalse(list(self.root.glob(".download-*")))


if __name__ == "__main__":
    unittest.main()
