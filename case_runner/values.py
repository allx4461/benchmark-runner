"""Значения направлений из metrics.json по правилам case.json (leaderboard.directions[]).

value:
    mean:<путь>   — среднее по прогонам платформы и трека; путь внутри run.metrics, например «a.value»
    track:<путь>  — значение прямо в metrics.json; в пути {p} — платформа, {t} — трек
    руками        — не считается раннером (направление остаётся недостающим)
norm — перевод в 0–1 по «x»: x, 1-x, x/100, 1-x/100, 1-x/10. Без norm значение уже в 0–1.
Направление метрики (меньше — лучше) уже заложено в norm. Выход за 0–1 — ошибка, а не обрезка.
Результат — блок для composite.compute: {"values": {платформа: {трек: {направление: {raw, n, runs}}}}}.
"""

import math
import re

NORM = re.compile(r"^(1-)?x(?:/(\d+(?:\.\d+)?))?$")


class ValuesError(ValueError):
    pass


def _get(obj, path):
    """Значение по пути «a.b.c»; ключи сравниваются без учёта регистра. Нет значения — None."""
    for key in path.split("."):
        if not isinstance(obj, dict):
            return None
        if key in obj:
            obj = obj[key]
        else:
            lowered = {k.lower(): v for k, v in obj.items()}
            if key.lower() not in lowered:
                return None
            obj = lowered[key.lower()]
    return obj


def _number(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def iter_runs(metrics):
    """(платформа, трек, metrics прогона). Известны четыре раскладки metrics.json кейсов."""
    for run in metrics.get("runs") or []:
        if not isinstance(run, dict):
            continue
        head = run["run"] if isinstance(run.get("run"), dict) else run  # GAZ-001: платформа внутри run
        yield head.get("platform"), head.get("track"), run.get("metrics") or run  # GAZ-002: метрики прямо в прогоне
    for platform, body in (metrics.get("platforms") or {}).items():
        for run in (body or {}).get("runs") or []:
            if isinstance(run, dict):
                yield platform, run.get("track"), run.get("metrics") or {}


def normalize(x, rule):
    if rule is None:
        n = x
    else:
        m = NORM.match(rule.replace(" ", ""))
        if not m:
            raise ValuesError(f"неизвестное правило norm «{rule}»")
        n = x / float(m.group(2)) if m.group(2) else x
        n = 1 - n if m.group(1) else n
    if not 0 <= n <= 1:
        raise ValuesError(f"значение {x} по правилу «{rule or 'x'}» даёт {n:.4g} — вне 0–1")
    return n


def resolve(rules, metrics):
    """rules — case.json['leaderboard']['directions']. Возвращает блок значений."""
    runs = {}
    for platform, track, run_metrics in iter_runs(metrics):
        if isinstance(platform, str) and isinstance(track, str):
            runs.setdefault((platform.lower(), track), []).append(run_metrics)

    values = {}
    for (platform, track), items in runs.items():
        found = {}
        for rule in rules:
            kind, _, path = rule["value"].partition(":")
            if kind == "mean":
                got = [_get(r, path) for r in items]
                if not all(_number(v) for v in got):
                    continue  # хотя бы в одном прогоне нет числа — направление недостающее
                raw, count = sum(got) / len(got), len(got)
            elif kind == "track":
                raw, count = _get(metrics, path.replace("{p}", platform).replace("{t}", track)), None
                if not _number(raw):
                    continue
            else:
                continue  # «руками» и неизвестные источники
            try:
                found[rule["id"]] = {"raw": raw, "n": normalize(raw, rule.get("norm")), "runs": count}
            except ValuesError as error:
                raise ValuesError(f"{platform} {track} {rule['id']}: {error}") from None
        values.setdefault(platform, {})[track] = found
    if not values:
        raise ValuesError("в metrics.json не найдено прогонов платформ")
    return {"values": values}
