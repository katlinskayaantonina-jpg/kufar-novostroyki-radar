import sys
import unittest
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "collector"))
from listing_status import (observe_absence, confirm_missing, detail_observation,
                            probe_missing_details, detail_pause_until, next_detail_pause)


class ListingStatus(unittest.TestCase):
    def test_first_absence_is_suspect_second_confirms(self):
        s = {"act": 1, "ls": 10000}
        self.assertFalse(observe_absence(s, 10010, covered=True))
        self.assertEqual((s["act"], s["suspect"], s["miss"]), (1, 1, 1))
        self.assertFalse(observe_absence(s, 10020, covered=False))
        self.assertEqual(s["miss"], 1)
        self.assertTrue(observe_absence(s, 10030, covered=True))
        confirm_missing(s, 10030, "inventory")
        self.assertEqual((s["act"], s["gone_at"], s["gone_source"]), (0, 10030, "inventory"))

    def test_old_uncovered_listing_is_not_current_or_removed(self):
        s = {"act": 1, "ls": 100}
        self.assertFalse(observe_absence(s, 10000, covered=False))
        self.assertEqual((s["act"], s["suspect"]), (1, 1))
        self.assertNotIn("miss", s)

    def test_seen_in_other_source_does_not_count_absence(self):
        s = {"act": 1, "ls": 10000, "miss": 1}
        self.assertFalse(observe_absence(s, 10010, covered=True, seen_elsewhere=True))
        self.assertNotIn("miss", s)

    def test_direct_only_exact_missing_response(self):
        def resp(code, url="https://re.kufar.by/vi/12345", history=None, text=""):
            return SimpleNamespace(status_code=code, url=url, history=history or [], text=text)
        self.assertEqual(detail_observation("12345", resp(404)), "missing")
        self.assertEqual(detail_observation("12345", resp(410)), "missing")
        self.assertEqual(detail_observation("12345", resp(200, "https://re.kufar.by/vi/flat/12345", [1])), "present")
        for r in [resp(404, "https://re.kufar.by/"), resp(404, history=[1]), resp(500), resp(200, text="<h1>Объявление удалено</h1>")]:
            self.assertEqual(detail_observation("12345", r), "unknown")
        self.assertEqual(detail_observation("12345", resp(429)), "blocked")
        self.assertEqual(detail_observation("12345", resp(403)), "blocked")

    def test_verified_control_and_cap(self):
        data = {"123": {"ls": 10}, "456": {"ls": 20}}
        calls = []
        def reader(a, _):
            calls.append(a)
            return "present" if a == "999" else "missing"
        stats = Counter()
        self.assertEqual(probe_missing_details(data, ["999"], 10000, headers={}, stats=stats, reader=reader, limit=60, sleeper=lambda _: None), ["123"])
        self.assertEqual(calls, ["999", "123", "999"])
        self.assertEqual(data["123"]["direct_checked_at"], 10000)
        self.assertNotIn("direct_checked_at", data["456"])

    def test_failed_controls_and_rate_limit_never_remove(self):
        for results in [iter(["unknown"]), iter(["present", "missing", "unknown"]), iter(["present", "blocked"])]:
            data = {"123": {"ls": 1}}
            self.assertEqual(probe_missing_details(data, ["999"], 10000, headers={}, stats=Counter(), reader=lambda *_: next(results), sleeper=lambda _: None), [])
            self.assertNotIn("direct_checked_at", data["123"])

    def test_spacing_and_cap(self):
        calls, pauses = [], []
        def reader(a, _):
            calls.append(a)
            return "present" if a == "999" else "missing"
        stats = Counter()
        data = {"123": {"ls": 1}, "456": {"ls": 2}}
        self.assertEqual(probe_missing_details(data, ["999", "888"], 100000, headers={}, stats=stats,
                         reader=reader, limit=60, sleeper=pauses.append), ["123"])
        self.assertEqual(calls, ["999", "123", "999"])
        self.assertEqual(pauses, [10, 10])
        self.assertEqual(next_detail_pause(100000, stats), 101800)

    def test_block_stops_and_respects_retry_after(self):
        calls = []
        def reader(a, _):
            calls.append(a)
            return "present" if a == "999" else ("blocked", 36000)
        data = {"123": {"ls": 1}, "456": {"ls": 2}}
        stats = Counter()
        self.assertEqual(probe_missing_details(data, ["999"], 100000, headers={}, stats=stats,
                         reader=reader, sleeper=lambda _: None), [])
        self.assertEqual(calls, ["999", "123"])
        self.assertEqual(next_detail_pause(100000, stats), 136000)
        self.assertNotIn("direct_checked_at", data["123"])

    def test_pause_survives_previous_restriction(self):
        self.assertEqual(detail_pause_until({"last_run": 100000, "stats": {"status_detail_blocked": 1}}, {}), 121600)
        self.assertEqual(detail_pause_until({"status_detail_pause_until": 136000}, {"status_detail_pause_until": 121600}), 136000)
        self.assertEqual(next_detail_pause(100000, {"status_detail_control_failed": 1}), 107200)


if __name__ == "__main__":
    unittest.main()
