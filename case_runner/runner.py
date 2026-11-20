# -*- coding: utf-8 -*-
"""Запуск тест-кейсов: синхронизация кейса с Диска → evaluation/main.py → загрузка отчётов .md.

Каждый кейс оценивается в своём подпроцессе, параллельно с остальными; ошибка
одного кейса не останавливает другие. Код оценки приходит с Диска вместе с корпусом,
поэтому main.py запускается из локальной копии кейса и находит данные по своим путям.
"""
import json
import os
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import summary
from .cases import load_manifest
from .storage import StorageError

STAGES = {"queued": "в очереди", "sync": "синхронизация", "eval": "оценка",
          "upload": "загрузка отчёта", "done": "готово", "error": "ошибка"}


class Run:
    """Состояние одного запуска; читается веб-страницей, пока запуск идёт."""

    def __init__(self, case_ids, settings, storage):
        self.id = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        self.settings = settings
        self.storage = storage
        if not case_ids:
            raise ValueError("Не выбраны кейсы")
        self.case_ids = list(case_ids)
        self.local_dir = os.path.join(settings.runs_dir, self.id)
        self.lock = threading.Lock()
        self.state = {c: {"stage": "queued", "log": [], "metrics": None, "error": None,
                          "duration": None, "report": None} for c in self.case_ids}
        self.finished = False
        self.summary_link = None
        self.started = time.time()

    # ---------------------------------------------------------------- state
    def _set(self, case, **kw):
        with self.lock:
            self.state[case].update(kw)

    def _log(self, case, msg):
        with self.lock:
            self.state[case]["log"].append(f"{datetime.now():%H:%M:%S} {msg}")

    def snapshot(self):
        with self.lock:
            cases = {}
            for c, s in self.state.items():
                cases[c] = {"stage": s["stage"], "stage_label": STAGES[s["stage"]],
                            "log": s["log"][-200:], "error": s["error"], "duration": s["duration"],
                            "report": s["report"],
                            "summary": summary.statuses(s["metrics"]) if s["metrics"] else None,
                            "accuracy": (s["metrics"] or {}).get("accuracy")}
            return {"id": self.id, "finished": self.finished, "storage": self.storage.label,
                    "summary_link": self.summary_link, "cases": cases,
                    "elapsed": round(time.time() - self.started)}

    # ---------------------------------------------------------------- work
    def report_dir(self, case):
        """Папка запуска на Диске: <кейс>/Отчёты/Запуски скрипта/<запуск>/ (report.md, metrics.json)."""
        return f"{case}/{self.settings.reports_dir}/{self.id}"

    def report_path(self, case):
        return f"{self.report_dir(case)}/report.md"

    def execute(self):
        os.makedirs(self.local_dir, exist_ok=True)
        with ThreadPoolExecutor(max_workers=max(1, self.settings.workers)) as pool:
            list(pool.map(self._run_case, self.case_ids))
        self._write_summary()
        self.finished = True
        return self

    def _run_case(self, case):
        start = time.time()
        try:
            self._set(case, stage="sync")
            work = os.path.join(self.settings.cache_dir, case)
            stats = self.storage.sync_case(case, work, log=lambda m: self._log(case, m))
            self._log(case, f"корпус: файлов {stats['files']}, скачано {stats['downloaded']}, "
                            f"удалено {stats['removed']}")

            self._set(case, stage="eval")
            meta = load_manifest(work)
            if not meta:
                raise RuntimeError("на Диске нет кода оценки (evaluation/main.py)")
            out = os.path.join(self.local_dir, case)
            cmd = [sys.executable, meta["main"], "--out", out] + meta["args"]
            timeout = meta["timeout"] or self.settings.timeout
            proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=timeout,
                                  env={**os.environ, "PYTHONIOENCODING": "utf-8"})
            with open(os.path.join(self.local_dir, f"{case}.log"), "w", encoding="utf-8") as fh:
                fh.write(proc.stdout + "\n--- stderr ---\n" + proc.stderr)
            metrics_path = os.path.join(out, "metrics.json")
            if not os.path.exists(metrics_path):
                tail = (proc.stderr or proc.stdout).strip().splitlines()[-3:]
                raise RuntimeError("оценка не выполнена: " + (" / ".join(tail) or f"код {proc.returncode}"))
            with open(metrics_path, encoding="utf-8") as fh:
                metrics = json.load(fh)
            self._set(case, metrics=metrics)
            self._log(case, "оценка завершена" + (", есть непройденные направления"
                                                  if proc.returncode else ", все направления пройдены"))

            self._set(case, stage="upload")
            remote = self.report_path(case)
            self.storage.mkdir(self.report_dir(case))
            self.storage.upload(os.path.join(out, "report.md"), remote)
            self.storage.upload(metrics_path, f"{self.report_dir(case)}/metrics.json")
            self._set(case, report=self.storage.link(remote))
            self._log(case, f"отчёт загружен: {remote}")
            self._set(case, stage="done")
        except subprocess.TimeoutExpired:
            self._set(case, stage="error", error="превышен таймаут оценки")
        except Exception as e:  # noqa: BLE001 — ошибка кейса не должна ронять запуск
            self._set(case, stage="error", error=str(e))
        finally:
            self._set(case, duration=round(time.time() - start, 1))
            if self.state[case]["error"]:
                self._log(case, "ошибка: " + self.state[case]["error"])
                # чтобы причину было видно и после закрытия страницы
                with open(os.path.join(self.local_dir, f"{case}.log"), "a", encoding="utf-8") as fh:
                    fh.write("\n--- ошибка запуска ---\n" + self.state[case]["error"] + "\n")

    def _write_summary(self):
        # сводка лежит в <root>/_Сводки/, отчёты — в папках кейсов
        links = {c: "../" + self.report_path(c) for c, s in self.state.items() if s["report"]}
        text = summary.build(self.id, self.state, links)
        path = os.path.join(self.local_dir, "СВОДКА.md")
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)
        try:
            remote = f"{self.settings.summaries_dir}/{self.id}.md"
            self.storage.mkdir(self.settings.summaries_dir)
            self.storage.upload(path, remote)
            self.summary_link = self.storage.link(remote)
        except StorageError as e:
            self.summary_link = None
            for c in self.case_ids:
                self._log(c, f"сводка не загружена: {e}")
