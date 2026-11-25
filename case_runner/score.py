"""Композит кейса: паспорт (веса) + case.json (правила значений) + metrics.json оценщика."""

import glob
import json
import os

from .composite import compute
from .passport import PassportError, read_passport
from .values import resolve

WEIGHT_TOLERANCE = 1e-4


class ScoreError(ValueError):
    pass


def find_passport(case_dir):
    found = [p for p in glob.glob(os.path.join(case_dir, "*.xlsx"))
             if "паспорт" in os.path.basename(p).lower() and not os.path.basename(p).startswith("~$")]
    if len(found) != 1:
        raise ScoreError(f"ожидается один паспорт «… паспорт.xlsx» в корне кейса, найдено {len(found)}")
    return found[0]


def score(case_dir, case, metrics):
    """Возвращает {passport, results, warnings}; ошибки паспорта и правил — ScoreError."""
    path = os.path.join(case_dir, "evaluation", "case.json")
    try:
        with open(path, encoding="utf-8") as fh:
            rules = json.load(fh)["leaderboard"]["directions"]
    except (OSError, ValueError, KeyError):
        raise ScoreError("в evaluation/case.json нет leaderboard.directions") from None
    try:
        directions = read_passport(find_passport(case_dir))
        block = resolve(rules, metrics)
        results = compute(directions, block, case)
    except (PassportError, ValueError) as error:
        raise ScoreError(str(error)) from None

    # паспорт главный; расхождения с case.json только показываем
    warnings = []
    passport = {d["id"].removeprefix(case + "-"): d["weight"] for d in directions}
    ruled = {r["id"]: r["weight"] for r in rules}
    for key in sorted(set(passport) | set(ruled)):
        if key not in passport or key not in ruled:
            warnings.append(f"направление {key} есть только в {'case.json' if key in ruled else 'паспорте'}")
        elif abs(passport[key] - ruled[key]) > WEIGHT_TOLERANCE:
            warnings.append(f"вес {key}: паспорт {passport[key]:.4f}, case.json {ruled[key]:.4f} — используется паспорт")
    return {"results": results, "warnings": warnings}


def leaderboard_v1(results):
    """Контракт бэка v1: одно направление «композит» (вес 1), значение платформы = среднее композитов треков A и B.
    Платформа без обоих треков или с пустым композитом в payload не попадает. Возвращает (payload|None, notes)."""
    values, notes = [], []
    for platform, tracks in sorted(results.items()):
        composites = {t: r["composite"] for t, r in tracks.items() if t in ("A", "B")}
        if set(composites) != {"A", "B"} or None in composites.values():
            notes.append(f"{platform}: композит не передан — нужны оба трека A и B с полным композитом")
            continue
        mean = sum(composites.values()) / 2
        values.append({"platform": platform, "direction": "composite", "raw": mean, "norm": mean / 100,
                       "status": "na"})  # порога композита в паспортах нет
    if not values:
        return None, notes
    return {"format": "v1", "results": values, "directions": [{
        "code": "composite", "name": "Композит кейса",
        "metric": "Среднее композитов треков A и B; композит трека — по весам паспорта, 0–100", "weight": 1}]}, notes
