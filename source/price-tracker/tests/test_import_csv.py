import tempfile
import unittest
from pathlib import Path

from pc_price_tracker.config import load_config
from pc_price_tracker.import_csv import import_price_csv


class CsvImportTests(unittest.TestCase):
    def test_import_manual_price_csv(self):
        config = load_config(Path(__file__).resolve().parents[1] / "config.yml")
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "manual.csv"
            csv_path.write_text(
                "group_id,store,title,vendor,price,old_price,in_stock,seller,url,external_id,checked_at\n"
                "GPU_5070TI,DNS,MSI GeForce RTX 5070 Ti Gaming Trio,MSI,99990,,true,DNS,https://example.com/gpu,gpu1,2026-05-05\n"
                "GPU_5070TI,DNS,Водоблок для RTX 5070 Ti,,5000,,true,DNS,https://example.com/bad,bad1,2026-05-05\n",
                encoding="utf-8",
            )
            rows = import_price_csv(csv_path, config)

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].group_id, "GPU_5070TI")
        self.assertEqual(rows[0].price, 99990)


if __name__ == "__main__":
    unittest.main()
