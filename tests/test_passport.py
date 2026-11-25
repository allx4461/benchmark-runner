import io
import unittest

import openpyxl

from case_runner.passport import PassportError, read_passport


def book(rows):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Направления тестирования"
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


NOTE = ["Веса — нормированные приоритеты"]


class PassportTest(unittest.TestCase):
    def test_explicit_weights_and_header_after_title(self):
        data = book([
            ["Раздел"],
            ["№", "ID", "Приоритет", "Метрика", "Вес"],
            [1, "X-a", "высокий", "F1", 0.6],
            [2, "X-b", "средний", "HR", 0.4],
            NOTE,
        ])
        got = read_passport(data)
        self.assertEqual([(d["id"], d["weight"]) for d in got], [("X-a", 0.6), ("X-b", 0.4)])

    def test_weights_from_priority_when_no_weight_column(self):
        data = book([["№", "ID", "Приоритет"], [1, "X-a", "Высокий"], [2, "X-b", "средний"]])
        got = read_passport(data)
        self.assertEqual([d["weight"] for d in got], [0.6, 0.4])

    def test_errors(self):
        header = ["ID", "Приоритет", "Вес"]
        cases = {
            "сумма": [header, ["a", "высокий", 0.5], ["b", "высокий", 0.4]],
            "пропущен вес": [header, ["a", "высокий", 0.5], ["b", "высокий", None]],
            "повторяются": [header, ["a", "высокий", 0.5], ["a", "высокий", 0.5]],
            "приоритет": [header, ["a", "срочный", 1]],
        }
        for name, rows in cases.items():
            with self.subTest(name), self.assertRaises(PassportError):
                read_passport(book(rows))


if __name__ == "__main__":
    unittest.main()
