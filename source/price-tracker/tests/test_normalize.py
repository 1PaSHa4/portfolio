import unittest

from pc_price_tracker.config import ProductGroupConfig
from pc_price_tracker.normalize import extract_vendor, matches_group


def group(group_id: str, regex: str) -> ProductGroupConfig:
    return ProductGroupConfig(
        id=group_id,
        display_name=group_id,
        category="",
        aliases=[],
        include_regex=regex,
    )


class NormalizeTests(unittest.TestCase):
    def test_rtx_5070_ti_matches_but_plain_5070_does_not(self):
        cfg = group("GPU_5070TI", r"\b5070\s*ti\b|\b5070ti\b")
        self.assertTrue(matches_group("MSI GeForce RTX 5070 Ti Gaming Trio 16GB", cfg))
        self.assertTrue(matches_group("Palit RTX5070Ti GamingPro", cfg))
        self.assertFalse(matches_group("Gigabyte GeForce RTX 5070 Windforce 12GB", cfg))

    def test_gpu_5080_matches(self):
        cfg = group("GPU_5080", r"\b5080\b")
        self.assertTrue(matches_group("ASUS TUF Gaming GeForce RTX 5080 OC", cfg))

    def test_cpu_models_match_precisely(self):
        self.assertTrue(matches_group("Intel Core i5-14600KF OEM", group("CPU_14600KF", r"\b(?:i5\s*)?14600\s*kf\b|\bi5\s*-?\s*14600kf\b")))
        self.assertTrue(matches_group("AMD Ryzen 7 7800X3D BOX", group("CPU_7800X3D", r"\b7800\s*x3d\b|\b7800x3d\b")))
        self.assertTrue(matches_group("AMD Ryzen 7 9800X3D", group("CPU_9800X3D", r"\b9800\s*x3d\b|\b9800x3d\b")))
        self.assertFalse(matches_group("AMD Ryzen 7 7800X", group("CPU_7800X3D", r"\b7800\s*x3d\b|\b7800x3d\b")))

    def test_trash_products_are_excluded(self):
        cfg = group("GPU_5070TI", r"\b5070\s*ti\b|\b5070ti\b")
        self.assertFalse(matches_group("Ноутбук ASUS ROG с RTX 5070 Ti", cfg))
        self.assertFalse(matches_group("Водоблок для GeForce RTX 5070 Ti", cfg))
        self.assertFalse(matches_group("Пустая коробка от RTX 5070 Ti", cfg))
        self.assertFalse(matches_group("Ремонт видеокарты RTX 5070 Ti", cfg))

    def test_vendor_extraction(self):
        self.assertEqual(extract_vendor("ASUS TUF Gaming GeForce RTX 5080 OC"), "ASUS")
        self.assertEqual(extract_vendor("KFA2 GeForce RTX 5070 Ti"), "KFA2")
        self.assertEqual(extract_vendor("AMD Ryzen 7 7800X3D"), "AMD")


if __name__ == "__main__":
    unittest.main()
