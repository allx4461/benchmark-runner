# -*- coding: utf-8 -*-
"""Проверка кода оценки кейса перед публикацией на Диск.

Скрипт запускается на копии кейса во временной папке — так ловится зависимость
от абсолютных путей и от файлов, которых нет в папке кейса.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

from .cases import MANIFEST_KEYS, load_manifest
from .storage import local_files

KNOWN_STATUSES = {"Пройден", "Частично пройден", "Провален", "Не тестировался",
                  "Не применимо (замер)", "Сравнительная (без порога)"}
TEMPLATE_LAYOUT = os.path.join(os.path.dirname(__file__), "template", "layout.py")
ABS_PATH = re.compile(r"""["'](/Users/|/home/|[A-Za-z]:\\\\)""")


def validate(case_dir, timeout=900):
    """-> (errors, warnings, info)"""
    errors, warnings, info = [], [], []
    ev = os.path.join(case_dir, "evaluation")
    if not os.path.isfile(os.path.join(ev, "main.py")):
        return [f"нет {os.path.join('evaluation', 'main.py')}"], warnings, info

    manifest_path = os.path.join(ev, "case.json")
    if os.path.exists(manifest_path):
        try:
            with open(manifest_path, encoding="utf-8") as fh:
                manifest = json.load(fh)
            extra = set(manifest) - MANIFEST_KEYS
            if extra:
                warnings.append(f"case.json: неизвестные ключи {sorted(extra)}")
            if not isinstance(manifest.get("args", []), list):
                errors.append("case.json: args должен быть списком")
        except ValueError as e:
            errors.append(f"case.json: некорректный JSON ({e})")
            return errors, warnings, info

    for name in os.listdir(ev):
        if name.endswith(".py"):
            with open(os.path.join(ev, name), encoding="utf-8") as fh:
                for n, line in enumerate(fh, 1):
                    if ABS_PATH.search(line) and not line.lstrip().startswith("#"):
                        errors.append(f"{name}:{n}: абсолютный путь — данные нужно искать от корня кейса")

    uses_layout = any(re.search(r"^\s*import layout\b", open(os.path.join(ev, n), encoding="utf-8").read(), re.M)
                      for n in os.listdir(ev) if n.endswith(".py") and n != "layout.py")
    own = os.path.join(ev, "layout.py")
    if uses_layout and not os.path.isfile(own):
        errors.append("скрипт импортирует layout, а evaluation/layout.py нет — скопируйте из case_runner/template/")
    elif os.path.isfile(own):
        with open(own, encoding="utf-8") as a, open(TEMPLATE_LAYOUT, encoding="utf-8") as b:
            if a.read() != b.read():
                warnings.append("evaluation/layout.py отличается от case_runner/template/layout.py — обновите копию")
    elif os.path.isdir(os.path.join(case_dir, "Результаты прогонов")):
        warnings.append("раскладка до v1.2: «Результаты прогонов» вместо «Результаты тестирования/track X/…»")

    meta = load_manifest(case_dir)
    with tempfile.TemporaryDirectory() as tmp:
        work = os.path.join(tmp, os.path.basename(os.path.abspath(case_dir)))
        for rel, src in local_files(case_dir).items():
            dst = os.path.join(work, *rel.split("/"))
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copyfile(src, dst)
        out = os.path.join(tmp, "out")
        cmd = [sys.executable, os.path.join(work, "evaluation", "main.py"), "--out", out] + meta["args"]
        try:
            proc = subprocess.run(cmd, cwd=work, capture_output=True, text=True,
                                  timeout=meta["timeout"] or timeout,
                                  env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        except subprocess.TimeoutExpired:
            return errors + ["скрипт не уложился в таймаут"], warnings, info
        tail = " / ".join((proc.stderr or proc.stdout).strip().splitlines()[-3:])
        if proc.returncode not in (0, 1):
            errors.append(f"код выхода {proc.returncode} (ожидается 0 или 1): {tail}")

        metrics_path = os.path.join(out, "metrics.json")
        if not os.path.exists(metrics_path):
            errors.append(f"скрипт не записал metrics.json в --out: {tail}")
            return errors, warnings, info
        try:
            with open(metrics_path, encoding="utf-8") as fh:
                metrics = json.load(fh)
        except ValueError as e:
            return errors + [f"metrics.json: некорректный JSON ({e})"], warnings, info

        summary = metrics.get("summary")
        if not isinstance(summary, dict):
            errors.append("metrics.json: нет summary {платформа: {направление: статус}}")
        elif not summary:
            warnings.append("metrics.json: summary пуст — не найдено ни одного прогона")
        else:
            for platform, dirs in summary.items():
                if not isinstance(dirs, dict):
                    errors.append(f"summary[{platform}] должен быть словарём направлений")
                    continue
                for k, v in dirs.items():
                    status = v.get("status") if isinstance(v, dict) else v
                    if status not in KNOWN_STATUSES:
                        warnings.append(f"summary[{platform}][{k}]: нестандартный статус «{status}»")
            info.append("платформы: " + ", ".join(f"{p} ({len(d)} напр.)" for p, d in summary.items()))
        acc = metrics.get("accuracy")
        if not isinstance(acc, (int, float)) or not 0 <= acc <= 100:
            errors.append("metrics.json: accuracy должен быть числом 0–100")
        else:
            info.append(f"accuracy {acc:.1f}%")

        report = os.path.join(out, "report.md")
        if not os.path.exists(report) or not os.path.getsize(report):
            errors.append("скрипт не записал report.md в --out")
        if proc.returncode == 0 and isinstance(summary, dict) and any(
                (v.get("status") if isinstance(v, dict) else v) != "Пройден"
                for d in summary.values() if isinstance(d, dict) for v in d.values()):
            warnings.append("код выхода 0, хотя не все направления «Пройден»")
    return errors, warnings, info
