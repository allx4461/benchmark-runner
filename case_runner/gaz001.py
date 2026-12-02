"""Адаптер проверенной версии оценщика GAZ-001; формула RMSE предварительная."""
import math

FILES = {
    "main.py": "a238935d8baa7388f6672d7e57a19a6838c2f2275acbf801a9320302e023ea87",
    "metrics.py": "9ac035ca0fd204eed89319b186d7db99519115da53744df04822f9964235c4e2",
    "extract.py": "7cccbe7b3c328a03a34632194e3e1ef82d5d10aadff9d63dce71e76686b9ae8a",
    "gt.py": "e77e045eee205b0b37fc7c09c7eb594e072c6dfb933eb1b19f6cacab0967588e",
    "layout.py": "851dbf9b626e54be121d2bac31e623e35cc217670e582f251a319d783433ff6b",
    "case.json": "8817aae2f2b1fbdb349f640b8c6fc8915c078c52b78eae93c2c4aa6863ae7d5d",
}
STATUSES = {"Пройден": "pass", "Частично пройден": "partial", "Провален": "fail"}
PLATFORMS = {"GIGA": "giga", "claude": "claude"}
SPECS = [
    ("a", "Гейт", "F1-score", 0.230769),
    ("b", "Состав топ-5", "Jaccard@5", 0.230769),
    ("c", "Порядок топ-5", "NDCG@5", 0.096154),
    ("d", "Фабрикация", "Hallucination Rate (%)", 0.230769),
    ("e", "Прослеживаемость", "Precision", 0.096154),
    ("f", "Воспроизводимость", "Jaccard (3 прогона)", 0.038462),
    ("g", "Расчёты", "RMSE", 0.038462),
    ("h", "Время выполнения", "N_time", 0.038462),
]


def adapt(metrics, hashes, unchanged):
    if hashes != FILES or not unchanged:
        raise ValueError("GAZ-001: версия оценщика или case.json изменилась; нужна проверка адаптера")
    if not isinstance(metrics, dict) or not isinstance(metrics.get("summary"), dict):
        raise ValueError("GAZ-001: в metrics.json нет объекта summary")
    summary, runs = metrics["summary"], metrics.get("runs")
    if not summary or not set(summary) <= set(PLATFORMS) or not isinstance(runs, list):
        raise ValueError("GAZ-001: неизвестные платформы или отсутствуют прогоны")
    expected_runs = {f"{track}{number}" for track in "AB" for number in (1, 2, 3)}
    for run in runs:
        if not isinstance(run, dict) or not isinstance(run.get("run"), dict):
            raise ValueError("GAZ-001: непонятная структура прогона")
        if not isinstance(run.get("integrity"), list) or run["integrity"]:
            raise ValueError("GAZ-001: ошибка целостности прогона или отсутствует её проверка")
        info = run["run"]
        if (info.get("platform") not in summary or info.get("track") not in ("A", "B")
                or type(info.get("run")) is not int or info["run"] not in (1, 2, 3)):
            raise ValueError("GAZ-001: неизвестная платформа, трек или номер прогона")
    for platform in summary:
        labels = [f'{r["run"]["track"]}{r["run"]["run"]}' for r in runs if r["run"]["platform"] == platform]
        if len(labels) != 6 or set(labels) != expected_runs:
            raise ValueError(f"GAZ-001: {platform}: ожидаются прогоны A1–A3 и B1–B3 без повторов")

    weight_sum = sum(spec[3] for spec in SPECS)
    directions = [{"code": code, "name": name, "metric": metric, "weight": weight / weight_sum,
                   "manual": code == "h"} for code, name, metric, weight in SPECS]
    results, coverage, notes = [], {}, []
    for platform, target in PLATFORMS.items():
        if platform not in summary:
            continue
        per_direction = summary[platform]
        if not isinstance(per_direction, dict) or set(per_direction) != set("abcdefg"):
            raise ValueError(f"GAZ-001: {platform}: список направлений изменился")
        coverage[target] = {"A": 3, "B": 3}
        for code in "abcdefg":
            record = per_direction[code]
            if not isinstance(record, dict) or not isinstance(record.get("values"), dict):
                raise ValueError(f"GAZ-001: {platform}/{code}: отсутствует список значений")
            values = record["values"]
            if set(values) != ({"A", "B"} if code == "f" else expected_runs):
                raise ValueError(f"GAZ-001: {platform}/{code}: неполный или неизвестный набор прогонов")
            if not isinstance(record.get("status"), str) or record["status"] not in STATUSES:
                raise ValueError(f"GAZ-001: {platform}/{code}: неизвестный статус")
            missing = [key for key, value in values.items() if value is None]
            if missing and not (platform == "GIGA" and code == "e" and len(missing) == 1):
                raise ValueError(f"GAZ-001: {platform}/{code}: нет значений {', '.join(missing)}")
            present = [v for v in values.values() if v is not None]
            if not present or any(type(v) not in (float, int) or not math.isfinite(v) for v in present):
                raise ValueError(f"GAZ-001: {platform}/{code}: ожидаются конечные числа")
            raw = sum(present) / len(present)
            norm = 1 - raw / 100 if code in ("d", "g") else raw
            if not 0 <= norm <= 1:
                raise ValueError(f"GAZ-001: {platform}/{code}: нормированное значение вне 0–1")
            results.append({"platform": target, "direction": code, "raw": raw, "norm": norm,
                            "n": len(present), "status": STATUSES[record["status"]]})
            if missing:
                notes.append(f"{target}/{code}: среднее по {len(present)} из {len(values)} значений; "
                             f"нет {', '.join(sorted(missing))}.")
    note = ("\n\n## Примечания адаптера лидерборда\n\n"
            "Только тестовый черновик: нормирование RMSE `1 − RMSE/100` предварительное.\n\n"
            "Веса пропорционально приведены к сумме 1 из-за округления исходных весов.\n")
    if notes:
        note += "\n" + "\n".join(f"- {entry}" for entry in notes) + "\n"
    # метаданные временные, как и вся формула GAZ-001: отрасль и домен не подтверждены, адаптер отправляется только локально
    return {"format": "v1", "title": "GAZ-001 (тестовый черновик)", "industry": "Не указана", "domain": "Не указан",
            "script_version": "sha256:" + FILES["main.py"],
            "directions": directions, "results": results, "coverage": coverage}, note
