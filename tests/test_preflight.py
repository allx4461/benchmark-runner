import os
import tempfile
import unittest

from case_runner.cases import DUPLICATE, has_results


class PreflightTest(unittest.TestCase):
    def test_duplicate_folder_names(self):
        self.assertTrue(DUPLICATE.search("GAZ-002 (1)"))
        self.assertFalse(DUPLICATE.search("GAZ-002"))

    def test_has_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(has_results(tmp))
            folder = os.path.join(tmp, "Результаты тестирования", "track A", "GigaCowork")
            os.makedirs(folder)
            open(os.path.join(folder, ".DS_Store"), "w").close()
            self.assertFalse(has_results(tmp))  # пустые заготовки и скрытые файлы не считаются
            open(os.path.join(folder, "прогон.docx"), "w").close()
            self.assertTrue(has_results(tmp))


if __name__ == "__main__":
    unittest.main()
