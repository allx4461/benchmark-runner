"""Чтение паспорта кейса: направления и их веса.

Паспорт — главный источник весов. Столбцы ищем по заголовкам, не по позициям:
форматы паспортов у кейсов разные (RZD: «№, ID, …, Вес»; FESKO: «ID направления, …, Вес»;
MGN: без «Вес», только «Приоритет»).
"""

import io

import openpyxl

SHEET = "Направления тестирования"
PRIORITY_POINTS = {"высокий": 3, "средний": 2, "низкий": 1}  # правило единого шаблона паспорта
SUM_TOLERANCE = 1e-6


class PassportError(ValueError):
    pass


def _text(cell):
    return "" if cell is None else str(cell).strip()


def _find_header(rows):
    for index, row in enumerate(rows):
        names = [_text(cell).lower() for cell in row]
        id_col = next((i for i, n in enumerate(names) if n.startswith("id")), None)
        priority_col = next((i for i, n in enumerate(names) if n == "приоритет"), None)
        if id_col is not None and priority_col is not None:
            return index, names, id_col, priority_col
    raise PassportError(f"на листе «{SHEET}» не найдена строка заголовков с «ID» и «Приоритет»")


def read_passport(source):
    """source — путь к xlsx или bytes. Возвращает [{id, priority, weight, metric, threshold}]."""
    book = openpyxl.load_workbook(io.BytesIO(source) if isinstance(source, bytes) else source, data_only=True)
    if SHEET not in book.sheetnames:
        raise PassportError(f"в паспорте нет листа «{SHEET}»")
    rows = list(book[SHEET].iter_rows(values_only=True))
    start, names, id_col, priority_col = _find_header(rows)
    weight_col = next((i for i, n in enumerate(names) if n.startswith("вес")), None)
    metric_col = next((i for i, n in enumerate(names) if n.startswith("метрика")), None)
    threshold_col = next((i for i, n in enumerate(names) if n.startswith("порог")), None)

    def cell(row, col):
        return row[col] if col is not None and col < len(row) else None

    directions = []
    for row in rows[start + 1:]:
        direction_id = _text(cell(row, id_col))
        if not direction_id:
            break  # дальше примечания под таблицей
        priority = _text(cell(row, priority_col)).lower()
        if priority not in PRIORITY_POINTS:
            raise PassportError(f"{direction_id}: приоритет «{priority}» — ожидается высокий/средний/низкий")
        directions.append({
            "id": direction_id,
            "priority": priority,
            "weight": cell(row, weight_col),
            "metric": _text(cell(row, metric_col)),
            "threshold": _text(cell(row, threshold_col)),
        })

    if not directions:
        raise PassportError("в паспорте нет направлений")
    ids = [d["id"] for d in directions]
    if len(set(ids)) != len(ids):
        raise PassportError("ID направлений повторяются: " + ", ".join(sorted({i for i in ids if ids.count(i) > 1})))

    given = [d["weight"] for d in directions]
    if all(w is None or _text(w) == "" for w in given):
        # столбца нет или формулы без сохранённых значений — считаем по правилу шаблона
        total = sum(PRIORITY_POINTS[d["priority"]] for d in directions)
        for d in directions:
            d["weight"] = PRIORITY_POINTS[d["priority"]] / total
    else:
        for d in directions:
            try:
                d["weight"] = float(d["weight"])
            except (TypeError, ValueError):
                raise PassportError(f"{d['id']}: вес «{d['weight']}» не число или не заполнен") from None
            if d["weight"] <= 0:
                raise PassportError(f"{d['id']}: вес должен быть больше 0")

    total = sum(d["weight"] for d in directions)
    if abs(total - 1) > SUM_TOLERANCE:
        raise PassportError(f"сумма весов {total:.6f}, ожидается 1")
    return directions
