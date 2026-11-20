# -*- coding: utf-8 -*-
"""Evaluation for {CASE} ({TITLE}).

Сверяет выдачи агента из «Результаты тестирования» с эталоном (groundtruth.json)
и считает метрики направлений паспорта. Заполните DIRECTIONS и score().

    python3 {CASE}/evaluation/main.py
    python3 {CASE}/evaluation/main.py --out /tmp/check

Раскладка прогонов («Структура кейса» v1.2, читает evaluation/layout.py):
    «Результаты тестирования/track <A|B>/<GigaCowork|Claude Cowork>/<N> прогон/<файлы>»
Внутри папки прогона могут быть подпапки (например, подзадачи 1–5) — файлы берутся все.
Код выхода: 0 — все направления «Пройден» у всех платформ, иначе 1.
"""
import argparse
import json
import os
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import layout  # noqa: E402  раскладка кейса v1.2, файл одинаковый во всех кейсах

HERE = os.path.dirname(os.path.abspath(__file__))
CASE_ROOT = os.path.abspath(os.path.join(HERE, ".."))   # все пути — только от корня кейса

PASS, PART, FAIL, NA = "Пройден", "Частично пройден", "Провален", "Не тестировался"
WORST = {PASS: 0, PART: 1, FAIL: 2, NA: 3}

# направление: (название, метрика, порог «Пройден», порог «Частично»); больше — лучше
DIRECTIONS = {
    "a": ("Название направления", "F1", 0.90, 0.70),
}


# Какие файлы прогона читать (расширения без точки)
RUN_EXTS = ("docx", "md", "txt", "xlsx")


# --------------------------------------------------------------------------- #
#  Чтение выдач
# --------------------------------------------------------------------------- #
def read_text(path):
    ext = os.path.splitext(path)[1].lower()
    if ext == ".docx":
        with zipfile.ZipFile(path) as z:
            root = ET.fromstring(z.read("word/document.xml"))
        w = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
        return "\n".join("".join(t.text or "" for t in p.iter(w + "t")) for p in root.iter(w + "p"))
    if ext in (".md", ".txt"):
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    if ext == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        return "\n".join("\t".join("" if c is None else str(c) for c in row)
                         for ws in wb.worksheets for row in ws.iter_rows(values_only=True))
    return ""


def collect_runs(case_root):
    """{(платформа, трек, номер): [файлы]} из «Результаты тестирования» (layout.py)."""
    runs = defaultdict(list)
    for platform, track, num, path in layout.run_files(case_root, RUN_EXTS):
        runs[(platform, track, num)].append(path)
    return runs


# --------------------------------------------------------------------------- #
#  Метрики — заполнить под кейс
# --------------------------------------------------------------------------- #
def score(direction, text, gt):
    """Значение метрики направления для одного прогона или None, если не считается.

    text — текст всех файлов прогона, gt — содержимое groundtruth.json.
    """
    return None  # TODO: реализовать метрику


def status_of(direction, value):
    if value is None:
        return NA
    _, _, pass_at, part_at = DIRECTIONS[direction]
    return PASS if value >= pass_at else PART if value >= part_at else FAIL


def worst(statuses):
    statuses = list(statuses)
    return max(statuses, key=WORST.get) if statuses else NA


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--agent_workspace", help="Корень кейса с папкой «Результаты тестирования» (по умолчанию — этот кейс)")
    ap.add_argument("--groundtruth_workspace", help="Папка с groundtruth.json (по умолчанию evaluation/)")
    ap.add_argument("--out", help="Куда записать metrics.json и report.md")
    ap.add_argument("--launch_time")
    ap.add_argument("--res_log_file")
    args = ap.parse_args()

    gt_path = os.path.join(args.groundtruth_workspace or HERE, "groundtruth.json")
    with open(gt_path, encoding="utf-8") as fh:
        gt = json.load(fh)
    case_root = args.agent_workspace or CASE_ROOT
    runs_dir = os.path.join(case_root, layout.RESULTS)
    out_dir = args.out or os.path.join(HERE, "out")
    os.makedirs(out_dir, exist_ok=True)

    runs = collect_runs(case_root)
    if not runs:
        print(f"Прогоны не найдены в {runs_dir}")
    results = []
    for (platform, track, num), files in sorted(runs.items()):
        text = "\n".join(read_text(f) for f in files)
        values = {k: score(k, text, gt) for k in DIRECTIONS}
        results.append({"platform": platform, "track": track, "run": num,
                        "files": [os.path.relpath(f, runs_dir) for f in files],
                        "values": values, "status": {k: status_of(k, v) for k, v in values.items()}})
        print(f"  [{platform} {track} · прогон {num}] файлов: {len(files)}")

    summary = defaultdict(dict)
    for platform in sorted({r["platform"] for r in results}):
        for k in DIRECTIONS:
            summary[platform][k] = worst(r["status"][k] for r in results if r["platform"] == platform)
    rated = [s for d in summary.values() for s in d.values() if s != NA]
    accuracy = 100.0 * sum(s == PASS for s in rated) / len(rated) if rated else 0.0

    metrics = {"runs": results, "summary": summary, "accuracy": accuracy}
    with open(os.path.join(out_dir, "metrics.json"), "w", encoding="utf-8") as fh:
        json.dump(metrics, fh, ensure_ascii=False, indent=2)
    write_report(os.path.join(out_dir, "report.md"), results, summary, accuracy)

    all_pass = bool(results) and all(s == PASS for d in summary.values() for s in d.values())
    sys.exit(0 if all_pass else 1)


def write_report(path, results, summary, accuracy):
    case = os.path.basename(CASE_ROOT)
    lines = [f"# {case} — результаты оценки", "",
             f"Прогонов: {len(results)} · Accuracy: {accuracy:.1f}%".replace(".", ","), "",
             "## Итог по платформам", "",
             "| Платформа | " + " | ".join(f"{k}. {DIRECTIONS[k][0]}" for k in DIRECTIONS) + " |",
             "|---|" + "---|" * len(DIRECTIONS)]
    for platform, dirs in summary.items():
        lines.append(f"| {platform} | " + " | ".join(dirs[k] for k in DIRECTIONS) + " |")
    lines += ["", "## Прогоны", "",
              "| Платформа | Трек | Прогон | " + " | ".join(f"{k} ({DIRECTIONS[k][1]})" for k in DIRECTIONS) + " |",
              "|---|---|---|" + "---|" * len(DIRECTIONS)]
    for r in results:
        cells = ["—" if r["values"][k] is None else f"{r['values'][k]:.3f}".replace(".", ",") for k in DIRECTIONS]
        lines.append(f"| {r['platform']} | {r['track']} | {r['run']} | " + " | ".join(cells) + " |")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    main()
