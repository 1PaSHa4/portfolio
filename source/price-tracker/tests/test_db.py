import tempfile
import unittest
from pathlib import Path

from pc_price_tracker.db import count_rows, init_db, save_candidates
from pc_price_tracker.models import ProductCandidate


class DatabaseTests(unittest.TestCase):
    def test_schema_and_candidate_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "history.sqlite"
            init_db(db_path)
            self.assertEqual(count_rows(db_path, "products"), 0)

            candidate = ProductCandidate(
                group_id="CPU_7800X3D",
                store="DNS",
                title="AMD Ryzen 7 7800X3D OEM",
                vendor="AMD",
                url="https://example.com/7800x3d",
                external_id="dns-7800x3d",
                price=34990,
                old_price=35990,
                seller="DNS",
                raw_payload={"source": "test"},
            )
            saved = save_candidates(db_path, [candidate])

            self.assertEqual(saved, 1)
            self.assertEqual(count_rows(db_path, "products"), 1)
            self.assertEqual(count_rows(db_path, "price_snapshots"), 1)
            self.assertEqual(count_rows(db_path, "daily_summary"), 1)


if __name__ == "__main__":
    unittest.main()
