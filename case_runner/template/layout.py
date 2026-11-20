"""Раскладка папки кейса по стандарту «Структура кейса» v1.2 (Яндекс Диск, с 13.11.2026).

    <КЕЙС>/
      Входные данные/                        корпус
      Эталон/                                эталоны (xlsx, md, ics, pdf)
      Результаты тестирования/
        track A|B/
          GigaCowork|Claude Cowork/
            <N> прогон/                      файлы ответа платформы; бывают вложенные папки (подзадачи 1–5)
      Скиллы и промпты/, Отчёты/, Архив/
      evaluation/                            скрипт оценки, groundtruth.json, case.json

Файл одинаковый во всех кейсах: эталонная копия — case_runner/template/layout.py, рабочая копия лежит в
evaluation/ каждого кейса (её кладёт «case_runner new»; «case_runner check» предупреждает, если копия устарела).
"""
import glob
import os
import re

RESULTS = "Результаты тестирования"
REFERENCE = "Эталон"
ARCHIVE = "Архив"

# Ключ платформы в скриптах → имена папок по стандарту (и старые варианты написания)
PLATFORM_DIRS = {
    "GIGA": ("GigaCowork", "Giga Cowork", "GIGA Cowork", "Giga"),
    "Claude": ("Claude Cowork", "ClaudeCowork", "Claude", "Cloud"),
}
RE_TRACK = re.compile(r"^track\s*([AB])$", re.I)
RE_RUN = re.compile(r"^(\d+)\s*прогон$", re.I)


def platform_of(dirname):
    low = dirname.strip().lower()
    for key, names in PLATFORM_DIRS.items():
        if low in (n.lower() for n in names):
            return key
    return None


def run_files(case_root, exts, platform=None):
    """[(платформа, трек, прогон, путь)] — файлы ответа из «Результаты тестирования/track X/<платформа>/<N> прогон/».

    exts — расширения без точки ("xlsx", "docx"); вложенные папки внутри прогона просматриваются.
    Временные файлы Office («~$…») и скрытые файлы пропускаются."""
    root = os.path.join(case_root, RESULTS)
    exts = tuple("." + e.lower().lstrip(".") for e in exts)
    out = []
    for path in sorted(glob.glob(os.path.join(root, "**", "*"), recursive=True)):
        name = os.path.basename(path)
        if not os.path.isfile(path) or name.startswith(("~$", ".")) or not name.lower().endswith(exts):
            continue
        parts = os.path.relpath(path, root).split(os.sep)
        if len(parts) < 4:
            continue
        t, p, r = RE_TRACK.match(parts[0]), platform_of(parts[1]), RE_RUN.match(parts[2])
        if not (t and p and r) or (platform and p != platform):
            continue
        out.append((p, t.group(1).upper(), int(r.group(1)), path))
    return out


def run_dir(case_root, platform, track, run):
    """Папка прогона (если есть) — для скриптов, которым нужна вся папка."""
    for name in PLATFORM_DIRS[platform]:
        d = os.path.join(case_root, RESULTS, f"track {track}", name, f"{run} прогон")
        if os.path.isdir(d):
            return d
    return None


def reference(case_root, *names):
    """Путь к файлу эталона: сначала «Эталон/», потом корень кейса и «Архив/» (старые раскладки).

    names — точные имена или glob-шаблоны; возвращается первый найденный файл, иначе None."""
    for base in (REFERENCE, "", ARCHIVE, os.path.join(ARCHIVE, "Прочие артефакты"), "Прочие артефакты"):
        for n in names:
            hits = sorted(glob.glob(os.path.join(case_root, base, n)))
            if hits:
                return hits[0]
    return None
