# -*- coding: utf-8 -*-
"""Веб-страница запуска тест-кейсов (только localhost)."""
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .cases import remote_cases
from .config import load_settings
from .runner import Run
from .auth import TOKEN_HELP, verify_and_save
from .storage import AuthError, StorageError, make_storage
from .leaderboard import SubmissionError, prepare, submit

STATIC = os.path.join(os.path.dirname(__file__), "static")
RUNS = {}
CURRENT = {"run": None}
LOCK = threading.Lock()


def _cases_payload():
    settings = load_settings()
    try:
        storage = make_storage(settings)
        items = [{**c, "on_disk": True} for c in remote_cases(storage, settings)]
        status = {"ok": True, "storage": storage.label, "can_change_token": not settings.local_disk}
    except AuthError as e:
        items = []
        status = {"ok": False, "auth_required": True, "storage": settings.disk_root, "error": str(e),
                  "help": TOKEN_HELP}
    except StorageError as e:
        items = []
        status = {"ok": False, "storage": settings.disk_root, "error": str(e),
                  "can_change_token": not settings.local_disk}
    return {"status": status, "cases": items,
            "running": CURRENT["run"].id if CURRENT["run"] and not CURRENT["run"].finished else None}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, data, code=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            with open(os.path.join(STATIC, "index.html"), "rb") as fh:
                body = fh.read()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/cases":
            self._json(_cases_payload())
        elif self.path.startswith("/api/runs/"):
            run = RUNS.get(self.path.rsplit("/", 1)[-1])
            self._json(run.snapshot() if run else {"error": "нет такого запуска"}, 200 if run else 404)
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        if self.path not in ("/api/runs", "/api/token", "/api/leaderboard"):
            return self._json({"error": "not found"}, 404)
        if self.path == "/api/leaderboard":
            host = self.headers.get("Host", "")
            port = self.server.server_port
            if (host not in (f"127.0.0.1:{port}", f"localhost:{port}")
                    or self.headers.get("Origin") != f"http://{host}"
                    or self.headers.get_content_type() != "application/json"):
                return self._json({"error": "forbidden"}, 403)
        # защита от запросов с чужих страниц: только с самой страницы раннера
        origin = self.headers.get("Origin", "")
        if origin and not origin.startswith(("http://127.0.0.1:", "http://localhost:")):
            return self._json({"error": "forbidden"}, 403)
        length = int(self.headers.get("Content-Length") or 0)
        try:
            req = json.loads(self.rfile.read(length) or b"{}")
        except ValueError:
            return self._json({"error": "некорректный запрос"}, 400)
        if not isinstance(req, dict):
            return self._json({"error": "ожидается объект JSON"}, 400)
        if self.path == "/api/leaderboard":
            run_id = req.get("run_id")
            run = RUNS.get(run_id) if isinstance(run_id, str) else None
            case = req.get("case")
            if not run or not isinstance(case, str) or case not in run.state or run.state[case]["stage"] != "done":
                return self._json({"error": "нет завершённого результата этого кейса"}, 400)
            try:
                payload = prepare(run.settings.runs_dir, run.id, case, req.get("tested_on"),
                                  req.get("tested_on_by_platform"))
                upload_id = submit(req.get("url", ""), req.get("username"), req.get("password"), payload)
            except (SubmissionError, TypeError) as e:
                return self._json({"error": str(e)}, 400)
            warning = (payload["report_md"].split("## Примечания адаптера лидерборда", 1)[-1].strip()
                       if case == "GAZ-001" else None)
            return self._json({"upload_id": upload_id, "warning": warning})
        if self.path == "/api/token":
            try:
                user = verify_and_save(req.get("token"))
            except AuthError as e:
                return self._json({"error": str(e)}, 400)
            except StorageError as e:
                return self._json({"error": f"Не удалось проверить токен: {e}"}, 502)
            return self._json({"ok": True, "user": user})
        case_ids = req.get("cases") or []
        if not case_ids:
            return self._json({"error": "не выбраны кейсы"}, 400)
        with LOCK:
            if CURRENT["run"] and not CURRENT["run"].finished:
                return self._json({"error": "запуск уже идёт"}, 409)
            try:
                settings = load_settings()
                run = Run(case_ids, settings, make_storage(settings))
            except (StorageError, ValueError) as e:
                return self._json({"error": str(e)}, 400)
            RUNS[run.id] = CURRENT["run"] = run
        threading.Thread(target=run.execute, daemon=True).start()
        self._json({"id": run.id})


def serve(port=8770, open_browser=False):
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{port}/"
    print(f"Тест-кейсы: {url}  (Ctrl+C — остановить)")
    if open_browser:
        import webbrowser
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
