import json
import contextlib
import io
import os
import socket
import sqlite3
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from case_runner.leaderboard import SubmissionError, prepare, submit
from case_runner import gaz001
from case_runner.runner import Run


class LeaderboardTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.out = self.root / "run-1" / "CASE-1"
        self.out.mkdir(parents=True)
        self.result = {
            "format": "v1",
            "directions": [
                {"code": "a", "name": "Качество", "metric": "F1", "weight": 0.6},
                {"code": "b", "name": "Ручной", "metric": "Оценка", "weight": 0.4, "manual": True},
            ],
            "results": [{"platform": "giga", "direction": "a", "raw": 0.8, "norm": 0.8, "status": "pass"}],
        }
        (self.out / "_runner_result.json").write_text(json.dumps({
            "case": "CASE-1", "run_id": "run-1", "exit_code": 1,
            "computed_at": "2026-11-20T12:00:00+03:00",
        }), encoding="utf-8")
        (self.out / "report.md").write_text("# Отчёт", encoding="utf-8")
        self.write_result()

    def write_result(self):
        (self.out / "leaderboard.json").write_text(json.dumps(self.result), encoding="utf-8")

    def prepare(self):
        return prepare(self.root, "run-1", "CASE-1", "2026-11-19", {"giga": "2026-11-18"})

    def gaz_result(self):
        labels = [f"{track}{number}" for track in "AB" for number in (1, 2, 3)]
        directions = {}
        for code in "abcdefg":
            values = {label: 0.5 for label in (("A", "B") if code == "f" else labels)}
            if code == "e":
                values["B1"] = None
            directions[code] = {"values": values, "status": "Частично пройден"}
        runs = [{"run": {"platform": "GIGA", "track": label[0], "run": int(label[1])},
                 "integrity": []} for label in labels]
        return {"summary": {"GIGA": directions}, "runs": runs}

    def gaz_prepare(self):
        out = self.root / "gaz-run" / "GAZ-001"
        out.mkdir(parents=True, exist_ok=True)
        (out / "_runner_result.json").write_text(json.dumps({
            "case": "GAZ-001", "run_id": "gaz-run", "exit_code": 1,
            "computed_at": "2026-11-20T12:00:00+03:00",
            "evaluator_hashes": gaz001.FILES, "evaluator_unchanged": True,
        }), encoding="utf-8")
        (out / "metrics.json").write_text(json.dumps(self.gaz_result()), encoding="utf-8")
        (out / "report.md").write_text("# Тестовый отчёт", encoding="utf-8")
        return prepare(self.root, "gaz-run", "GAZ-001", "2026-11-19")

    def test_gaz_adapter_preserves_missing_data_and_provisional_note(self):
        payload = self.gaz_prepare()
        self.assertAlmostEqual(sum(d["weight"] for d in payload["directions"]), 1)
        values = {item["direction"]: item for item in payload["results"]}
        self.assertEqual(values["e"]["n"], 5)
        self.assertEqual(values["d"]["norm"], 0.995)
        self.assertEqual(values["g"]["norm"], 0.995)
        self.assertNotIn("h", values)
        self.assertIn("среднее по 5 из 6", payload["report_md"])
        self.assertIn("предварительное", payload["report_md"])
        with self.assertRaises(SubmissionError):
            submit("https://example.com", "admin", "password", payload)

    def test_gaz_adapter_rejects_changed_code_and_other_missing_values(self):
        data = self.gaz_result()
        with self.assertRaisesRegex(ValueError, "версия оценщика"):
            gaz001.adapt(data, {}, True)
        data["summary"]["GIGA"]["a"]["values"]["A1"] = None
        with self.assertRaisesRegex(ValueError, "нет значений"):
            gaz001.adapt(data, gaz001.FILES, True)
        data = self.gaz_result()
        data["runs"][0]["integrity"] = ["ошибка"]
        with self.assertRaisesRegex(ValueError, "целостности"):
            gaz001.adapt(data, gaz001.FILES, True)

    def test_prepares_case_without_inventing_manual_value(self):
        payload = self.prepare()
        self.assertEqual(payload["case"], "CASE-1")
        self.assertEqual(payload["tested_on_by_platform"]["giga"], "2026-11-18")
        self.assertEqual(payload["report_md"], "# Отчёт")
        self.assertEqual(len(payload["results"]), 1)

    def test_rejects_bad_dates_invalid_values_and_duplicate_results(self):
        with self.assertRaises(SubmissionError):
            prepare(self.root, "run-1", "CASE-1", "неизвестно")
        self.result["results"].append(dict(self.result["results"][0]))
        self.write_result()
        with self.assertRaises(SubmissionError):
            self.prepare()
        self.result["results"].pop()
        self.result["results"][0]["norm"] = float("nan")
        self.write_result()
        with self.assertRaises(SubmissionError):
            self.prepare()

    def test_rejects_unconfirmed_run_and_unknown_format(self):
        (self.out / "_runner_result.json").unlink()
        with self.assertRaises(SubmissionError):
            self.prepare()
        (self.out / "_runner_result.json").write_text(
            json.dumps({"case": "CASE-1", "run_id": "run-1", "exit_code": 1}), encoding="utf-8"
        )
        self.result["format"] = "v2"
        self.write_result()
        with self.assertRaises(SubmissionError):
            self.prepare()

    def test_submit_authenticates_uploads_and_logs_out(self):
        received = []

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                received.append((self.path, body, self.headers.get("Cookie")))
                self.send_response(201 if self.path == "/api/uploads" else 204)
                if self.path == "/api/auth/login":
                    self.send_header("Set-Cookie", "lb_admin_session=test; Path=/")
                self.end_headers()
                if self.path == "/api/uploads":
                    self.wfile.write(b'{"upload_ids":[42]}')

        server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever)
        thread.start()
        try:
            url = f"http://127.0.0.1:{server.server_port}"
            self.assertEqual(submit(url, "admin", "password", self.prepare()), 42)
        finally:
            server.shutdown()
            thread.join()
            server.server_close()
        self.assertEqual([item[0] for item in received], ["/api/auth/login", "/api/uploads", "/api/auth/logout"])
        self.assertEqual(received[1][2], "lb_admin_session=test")
        with self.assertRaises(SubmissionError):
            submit("http://example.com", "admin", "password", self.prepare())

    def test_run_marks_only_successfully_executed_evaluators(self):
        class Storage:
            label = "test"

            def sync_case(self, case, work, log):
                evaluation = Path(work) / "evaluation"
                evaluation.mkdir(parents=True)
                results = Path(work) / "Результаты тестирования" / "track A" / "GigaCowork"
                results.mkdir(parents=True)
                (results / "1.docx").write_text("x", encoding="utf-8")
                (evaluation / "main.py").write_text(
                    "import json, os, sys\n"
                    "out = sys.argv[sys.argv.index('--out') + 1]\n"
                    "os.makedirs(out, exist_ok=True)\n"
                    "json.dump({'summary': {}, 'accuracy': 0}, open(out + '/metrics.json', 'w'))\n"
                    "json.dump(" + repr(self.result) + ", open(out + '/leaderboard.json', 'w'))\n"
                    "open(out + '/report.md', 'w').write('report')\n"
                    "sys.exit(1)\n", encoding="utf-8"
                )
                return {"files": 1, "downloaded": 1, "removed": 0}

            def mkdir(self, path):
                pass

            def upload(self, local, remote):
                pass

            def link(self, path):
                return path

        storage = Storage()
        storage.result = self.result
        settings = SimpleNamespace(runs_dir=str(self.root / "runs"), cache_dir=str(self.root / "cache"),
                                   workers=1, timeout=30, reports_dir="reports", summaries_dir="summary")
        run = Run(["CASE-1"], settings, storage).execute()
        self.assertEqual(run.state["CASE-1"]["stage"], "done")
        payload = prepare(settings.runs_dir, run.id, "CASE-1", "2026-11-20")
        self.assertEqual(payload["case"], "CASE-1")
        self.assertIn("computed_at", payload)

    def test_actual_backend_creates_draft_without_publishing(self):
        try:
            import uvicorn
            from fastapi.testclient import TestClient
            from leaderboard_backend.main import create_app
        except ImportError:
            self.skipTest("backend test dependencies are not installed")
        with patch.dict(os.environ, {"ADMIN_USERNAME": "admin", "ADMIN_PASSWORD": "test-password",
                                     "LEADERBOARD_COOKIE_SECURE": "0"}, clear=False):
            app = create_app(str(self.root / "backend.db"))
            client = TestClient(app)
            self.assertEqual(client.post("/api/auth/login", json={
                "username": "admin", "password": "test-password"
            }).status_code, 204)
            self.assertEqual(client.put("/api/cases/CASE-1", json={
                "public_code": "CASE-1", "title": "Тест", "industry": "Тест", "domain": "Тест"
            }).status_code, 204)
            self.assertEqual(client.put("/api/cases/GAZ-001", json={
                "public_code": "K09", "title": "Тест", "industry": "Тест", "domain": "Тест"
            }).status_code, 204)
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            sock.listen(10)
            port = sock.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(app, log_level="error"))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]})
            thread.start()
            try:
                deadline = time.monotonic() + 10
                while not server.started and time.monotonic() < deadline:
                    time.sleep(0.01)
                self.assertTrue(server.started)
                upload_id = submit(f"http://127.0.0.1:{port}", "admin", "test-password", self.prepare())
                preview = client.get(f"/api/uploads/{upload_id}/preview")
                self.assertEqual(preview.status_code, 200)
                self.assertEqual(preview.json()["status"], "draft")
                self.assertEqual(client.post(f"/api/uploads/{upload_id}/publish").status_code, 422)

                from case_runner import __main__ as cli
                argv = ["case_runner", "send-leaderboard", "run-1", "CASE-1", "--url",
                        f"http://127.0.0.1:{port}", "--tested-on", "2026-11-19", "--username", "admin",
                        "--platform-date", "giga=2026-11-18"]
                output = io.StringIO()
                with patch.object(cli, "load_settings", return_value=SimpleNamespace(runs_dir=str(self.root))), \
                     patch.object(cli.getpass, "getpass", return_value="test-password"), \
                     patch("sys.argv", argv), contextlib.redirect_stdout(output):
                    self.assertEqual(cli.main(), 0)
                self.assertIn(f"#{upload_id}", output.getvalue())

                from case_runner import server as runner_server
                fake_run = SimpleNamespace(id="run-1", settings=SimpleNamespace(runs_dir=str(self.root)),
                                           state={"CASE-1": {"stage": "done"}})
                httpd = ThreadingHTTPServer(("127.0.0.1", 0), runner_server.Handler)
                web_thread = threading.Thread(target=httpd.serve_forever)
                web_thread.start()
                try:
                    host = f"127.0.0.1:{httpd.server_port}"
                    request_body = json.dumps({
                        "run_id": "run-1", "case": "CASE-1", "tested_on": "2026-11-19",
                        "tested_on_by_platform": {"giga": "2026-11-18"},
                        "url": f"http://127.0.0.1:{port}", "username": "admin", "password": "test-password",
                    }).encode()
                    with patch.dict(runner_server.RUNS, {"run-1": fake_run}):
                        req = urllib.request.Request(f"http://{host}/api/leaderboard", data=request_body,
                                                     headers={"Content-Type": "application/json",
                                                              "Origin": f"http://{host}"})
                        with urllib.request.urlopen(req) as response:
                            self.assertEqual(json.load(response)["upload_id"], upload_id)
                        req = urllib.request.Request(f"http://{host}/api/leaderboard", data=request_body,
                                                     headers={"Content-Type": "application/json",
                                                              "Origin": "http://evil.example"})
                        with self.assertRaises(urllib.error.HTTPError) as error:
                            urllib.request.urlopen(req)
                        self.assertEqual(error.exception.code, 403)
                finally:
                    httpd.shutdown()
                    web_thread.join()
                    httpd.server_close()
                self.assertEqual(client.put(f"/api/uploads/{upload_id}/values/giga/b", json={
                    "raw": 0.5, "norm": 0.5, "status": "pass"
                }).status_code, 204)
                self.assertEqual(client.post(f"/api/uploads/{upload_id}/publish").status_code, 204)
                self.assertEqual(client.get(f"/api/uploads/{upload_id}/preview").json()["status"], "published")
                gaz_id = submit(f"http://127.0.0.1:{port}", "admin", "test-password", self.gaz_prepare())
                gaz_preview = client.get(f"/api/uploads/{gaz_id}/preview").json()
                self.assertEqual(gaz_preview["status"], "draft")
                self.assertEqual(gaz_preview["platforms"]["giga"]["missing_directions"], ["h"])
                with sqlite3.connect(str(self.root / "backend.db")) as db:
                    saved_report = db.execute("SELECT report_md FROM uploads WHERE id = ?", (gaz_id,)).fetchone()[0]
                self.assertIn("среднее по 5 из 6", saved_report)
            finally:
                server.should_exit = True
                thread.join(timeout=10)
                sock.close()
            self.assertFalse(thread.is_alive())


if __name__ == "__main__":
    unittest.main()
