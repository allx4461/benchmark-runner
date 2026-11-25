# -*- coding: utf-8 -*-
"""Реестр тест-кейсов.

Кейс — папка в корне хранилища (Диска) с кодом оценки evaluation/main.py.
Необязательный манифест evaluation/case.json:
    {"title": "...", "args": ["--tmin", "83"], "timeout": 900}
"""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor

from .config import REPO
from .storage import NotFound

MANIFEST_KEYS = {"title", "args", "timeout", "grid", "leaderboard"}


def load_manifest(case_dir):
    """Манифест кейса из локальной папки (рабочей или кэша); {} если кода ещё нет."""
    ev = os.path.join(case_dir, "evaluation")
    main = os.path.join(ev, "main.py")
    if not os.path.isfile(main):
        return {}
    manifest = {}
    path = os.path.join(ev, "case.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            manifest = json.load(fh)
    return {
        "title": manifest.get("title") or _title_from_docstring(main),
        "args": [str(a) for a in manifest.get("args", [])],
        "timeout": manifest.get("timeout"),
        "main": main,
    }


RESULT_DIRS = ("Результаты тестирования", "Результаты прогонов")
DUPLICATE = re.compile(r"\s\(\d+\)$")  # копии папок на Диске: «GAZ-001 (1)»


def has_results(case_dir):
    """Есть ли в папке кейса хоть один файл результатов прогонов (скрытые не считаем)."""
    for name in RESULT_DIRS:
        for _, _, files in os.walk(os.path.join(case_dir, name)):
            if any(not f.startswith((".", "~$")) for f in files):
                return True
    return False


def remote_cases(storage, settings):
    """[{id, has_code, title}] — папки кейсов на хранилище; title из локального кэша, если есть."""
    names = [d for d in storage.dirs()
             if d not in (settings.reports_dir, settings.summaries_dir) and not d.startswith((".", "_"))
             and not DUPLICATE.search(d)]

    def has_code(name):
        try:
            return any(i["name"] == "main.py" for i in storage.list_dir(f"{name}/evaluation"))
        except NotFound:
            return False

    with ThreadPoolExecutor(8) as pool:
        flags = list(pool.map(has_code, names))
    out = []
    for name, flag in zip(names, flags):
        cached = load_manifest(os.path.join(settings.cache_dir, name)) or load_manifest(os.path.join(REPO, name))
        out.append({"id": name, "has_code": flag, "title": cached.get("title", "")})
    return out


def local_cases():
    """Рабочие папки кейсов рядом с раннером (для разработки и push)."""
    return sorted(n for n in os.listdir(REPO)
                  if os.path.isfile(os.path.join(REPO, n, "evaluation", "main.py")))


def _title_from_docstring(path):
    with open(path, encoding="utf-8") as fh:
        head = fh.read(600)
    m = re.search(r"\(([^)]+)\)", head)
    return m.group(1) if m else ""
