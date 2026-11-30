"""VIP 30 vs bundled VIP/highlight detection; no network or KV writes."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "collector"))
import radar


class PromoClassificationTest(unittest.TestCase):
    def test_vip30_is_polepos_without_highlight(self):
        self.assertEqual(radar.promo_code({"polepos": True, "highlight": False}), 3)

    def test_x13_bundle_is_vip_with_highlight(self):
        self.assertEqual(radar.promo_code({"polepos": True, "highlight": True}), 2)

    def test_highlight_without_vip(self):
        self.assertEqual(radar.promo_code({"polepos": False, "highlight": True}), 1)

    def test_no_paid_service(self):
        self.assertEqual(radar.promo_code({}), 0)
        self.assertEqual(radar.promo_code(None), 0)

    def test_public_listing_shape_matches_vip30(self):
        # Kufar public page: badges=["vip_service"], paid_services.polepos=true.
        # The X13 comparison has polepos=true AND highlight=true.
        parsed = radar.parse_ad({
            "paid_services": {"polepos": True, "highlight": False},
        })
        self.assertEqual((parsed["pp"], parsed["hl"]), (1, 0))
        self.assertEqual(
            radar.promo_code({"polepos": bool(parsed["pp"]), "highlight": bool(parsed["hl"])}),
            3,
        )

    def test_reclassify_old_same_day_vip_metrics_only_without_highlight_event(self):
        day = {
            "pr": {"12345": 2},
            "pe": {"12345": {"2": [13, 1]}},
            "ev": [],
        }
        moved = radar.normalize_vip30_promo_day(
            day, {"12345": {"pp": 1, "hl": 0}},
        )
        self.assertEqual(moved, 1)
        self.assertEqual(day["pr"]["12345"], 3)
        self.assertEqual(day["pe"]["12345"], {"3": [13, 1]})

    def test_do_not_reclassify_when_highlight_changed_today(self):
        day = {
            "pr": {"12345": 2},
            "pe": {"12345": {"2": [13, 1]}},
            "ev": [[100, "12345", "promo_hl", "0", "1"]],
        }
        moved = radar.normalize_vip30_promo_day(
            day, {"12345": {"pp": 1, "hl": 0}},
        )
        self.assertEqual(moved, 0)
        self.assertEqual(day["pr"]["12345"], 2)
        self.assertEqual(day["pe"]["12345"], {"2": [13, 1]})

    def test_do_not_reclassify_when_highlight_is_active(self):
        day = {"pr": {}, "pe": {}, "ev": []}
        moved = radar.normalize_vip30_promo_day(
            day, {"12345": {"pp": 1, "hl": 1}},
        )
        self.assertEqual(moved, 0)
        self.assertNotIn("12345", day["pr"])


if __name__ == "__main__":
    unittest.main()
