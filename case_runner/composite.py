"""Композит по паспорту и стандартному блоку `leaderboard` из metrics.json.

Блок отдаёт main.py:
    "leaderboard": {"values": {"<платформа>": {"<трек>": {"<направление>": {"raw": 0.83, "n": 0.83}}}}}
n — значение в 0–1, где больше = лучше (направление метрики, например меньший Hallucination Rate,
main.py уже учёл). Направление — полный ID из паспорта («RZD-001-a») или короткая буква («a»).
Веса берутся только из паспорта. Нет хотя бы одного направления — композит пустой (None),
недостающее перечисляется в `missing`: ни нуля, ни расчёта по остальным.
"""

import math


class BlockError(ValueError):
    pass


def _number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def compute(directions, block, case):
    """directions — из passport.read_passport. Возвращает {платформа: {трек: результат}}."""
    values = (block or {}).get("values") if isinstance(block, dict) else None
    if not isinstance(values, dict) or not values:
        raise BlockError("в metrics.json нет блока leaderboard.values")

    short = {d["id"].removeprefix(case + "-"): d for d in directions}
    out = {}
    for platform, tracks in values.items():
        if not isinstance(tracks, dict) or not tracks:
            raise BlockError(f"{platform}: ожидается объект «трек → направления»")
        for track, items in tracks.items():
            if not isinstance(items, dict):
                raise BlockError(f"{platform} {track}: ожидается объект «направление → значение»")
            found = {}
            for key, item in items.items():
                direction = short.get(key.removeprefix(case + "-"))
                if direction is None:
                    raise BlockError(f"{platform} {track}: направления «{key}» нет в паспорте")
                if not isinstance(item, dict) or not _number(item.get("n")) or not 0 <= item["n"] <= 1:
                    raise BlockError(f"{platform} {track} {key}: n должно быть числом от 0 до 1")
                found[direction["id"]] = item
            missing = [d["id"] for d in directions if d["id"] not in found]
            rows = [{"id": d["id"], "w": d["weight"], "n": found[d["id"]]["n"],
                     "raw": found[d["id"]].get("raw")} for d in directions if d["id"] in found]
            composite = None if missing else 100 * sum(r["w"] * r["n"] for r in rows)
            out.setdefault(platform, {})[track] = {"composite": composite, "missing": missing, "directions": rows}
    return out
