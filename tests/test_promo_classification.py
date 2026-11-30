"""Public Kufar promotion flags do not identify the exact VIP package."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "collector"))
import radar


class PromoClassificationTest(unittest.TestCase):
    def test_polepos_without_highlight_is_generic_vip(self):
        self.assertEqual(radar.promo_code({"polepos": True, "highlight": False}), 2)

    def test_polepos_with_highlight_is_still_generic_vip(self):
        self.assertEqual(radar.promo_code({"polepos": True, "highlight": True}), 2)

    def test_highlight_without_vip(self):
        self.assertEqual(radar.promo_code({"polepos": False, "highlight": True}), 1)

    def test_no_paid_service(self):
        self.assertEqual(radar.promo_code({}), 0)
        self.assertEqual(radar.promo_code(None), 0)

    def test_two_known_examples_have_same_public_promotion_flags(self):
        # Confirmed VIP 30 listing and user-identified X13 listing both expose:
        # badges=["vip_service"], polepos=true, highlight=false, ribbons=null.
        vip30_public = {"polepos": True, "highlight": False}
        x13_public = {"polepos": True, "highlight": False}
        self.assertEqual(radar.promo_code(vip30_public), 2)
        self.assertEqual(radar.promo_code(x13_public), 2)
        self.assertEqual(radar.promo_code(vip30_public), radar.promo_code(x13_public))

    def test_migrate_old_false_vip30_code_back_to_generic_vip(self):
        days = {
            "2026-11-30": {
                "pr": {"12345": 3},
                "pe": {"12345": {"2": [2, 0], "3": [13, 1]}},
                "ev": [],
            },
            "2026-11-29": {
                "pr": {"67890": 3},
                "pe": {"67890": {"3": [7, 2]}},
                "ev": [],
            },
        }
        moved = radar.normalize_vip_package_codes(days)
        self.assertEqual(moved, 4)
        self.assertEqual(days["2026-11-30"]["pr"]["12345"], 2)
        self.assertEqual(days["2026-11-30"]["pe"]["12345"], {"2": [15, 1]})
        self.assertEqual(days["2026-11-29"]["pr"]["67890"], 2)
        self.assertEqual(days["2026-11-29"]["pe"]["67890"], {"2": [7, 2]})

    def test_migration_leaves_other_promo_codes_unchanged(self):
        days = {
            "2026-11-30": {
                "pr": {"12345": 1, "67890": 2},
                "pe": {"12345": {"1": [3, 0]}, "67890": {"2": [5, 1]}},
                "ev": [],
            }
        }
        moved = radar.normalize_vip_package_codes(days)
        self.assertEqual(moved, 0)
        self.assertEqual(days["2026-11-30"]["pr"], {"12345": 1, "67890": 2})
        self.assertEqual(days["2026-11-30"]["pe"]["67890"], {"2": [5, 1]})


if __name__ == "__main__":
    unittest.main()
