# -*- coding: utf-8 -*-
"""Сводка по запуску: таблица кейс × платформа × направление из metrics.json кейсов."""

MARK = {"Пройден": "✅", "Частично пройден": "🟡", "Провален": "❌"}


def statuses(metrics):
    """{платформа: {направление: статус}} — в GAZ-001 статус вложен в {"status": ...}."""
    out = {}
    for platform, dirs in (metrics.get("summary") or {}).items():
        out[platform] = {k: (v.get("status") if isinstance(v, dict) else v) for k, v in dirs.items()}
    return out


def _cell(status):
    if not status:
        return "—"
    return f"{MARK[status]} {status}" if status in MARK else status


def build(run_id, results, links):
    """results: {кейс: {"state", "metrics", "error", "duration"}}; links: {кейс: ссылка на отчёт}."""
    lines = [f"# Сводка запуска тест-кейсов {run_id}", ""]
    done = {c: r for c, r in results.items() if r.get("metrics")}
    skipped = {c: r for c, r in results.items() if r.get("stage") == "skipped"}
    failed = {c: r for c, r in results.items() if not r.get("metrics") and c not in skipped}
    lines.append(f"Кейсов: {len(results)} · оценено: {len(done)} · пропущено (нет данных): {len(skipped)}"
                 f" · с ошибкой: {len(failed)}")
    lines.append("")
    lines += ["## Итог по кейсам", "",
              "| Кейс | Платформа | Accuracy, % | Пройдено направлений | Отчёт |",
              "|---|---|---|---|---|"]
    for case, r in sorted(done.items()):
        acc = r["metrics"].get("accuracy")
        acc_s = f"{acc:.1f}".replace(".", ",") if isinstance(acc, (int, float)) else "—"
        for platform, dirs in sorted(statuses(r["metrics"]).items()):
            passed = sum(1 for s in dirs.values() if s == "Пройден")
            link = f"[отчёт]({links[case].replace(' ', '%20')})" if case in links else ""
            lines.append(f"| {case} | {platform} | {acc_s} | {passed} из {len(dirs)} | {link} |")
    lines.append("")
    lines.append("Accuracy — доля направлений «Пройден» по кейсу в целом, как считает evaluation/main.py кейса.")
    lines.append("")

    for case, r in sorted(done.items()):
        st = statuses(r["metrics"])
        keys = sorted({k for d in st.values() for k in d})
        lines += [f"## {case}", "", "| Платформа | " + " | ".join(keys) + " |",
                  "|---|" + "---|" * len(keys)]
        for platform, dirs in sorted(st.items()):
            lines.append(f"| {platform} | " + " | ".join(_cell(dirs.get(k)) for k in keys) + " |")
        lines.append("")

    if skipped:
        lines += ["## Пропущены (нет данных)", ""]
        lines += [f"- **{case}**: {r.get('note')}" for case, r in sorted(skipped.items())]
        lines.append("")
    if failed:
        lines += ["## Ошибки", ""]
        for case, r in sorted(failed.items()):
            lines.append(f"- **{case}**: {r.get('error') or 'оценка не выполнена'}")
        lines.append("")
    return "\n".join(lines)
