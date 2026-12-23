import sys
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "collector"))
import radar


class Response:
    def __init__(self, code, body, obj=None):
        self.status_code, self.text, self.obj = code, body, obj
    def json(self):
        return self.obj


class CounterRecovery(unittest.TestCase):
    def test_empty_map_is_not_zero_or_measurement(self):
        with patch.object(radar, "http_get", return_value=Response(200, "{}", {})):
            r = radar.read_counter("12345")
        self.assertEqual((r[1], r[2], r[4]), (None, None, "counter_empty_map"))

    def test_real_zero_and_sparse_phone_are_measured(self):
        for payload, expected in [({"view": 0, "phoneview": 0}, (0, 0, "counter_measured")),
                                  ({"view": 9}, (9, 0, "counter_sparse_phone"))]:
            with patch.object(radar, "http_get", return_value=Response(200, "payload", payload)):
                r = radar.read_counter("12345")
            self.assertEqual((r[1], r[2], r[4]), expected)

    def test_failure_not_a_valid_empty_map(self):
        for code, body, obj, outcome in [(403, "forbidden", None, "counter_forbidden"),
             (200, "", None, "counter_empty_body"), (200, "[]", [], "counter_no_metrics"),
             (200, "null fields", {"view": None, "phoneview": None}, "counter_no_metrics"),
             (200, "bad value", {"view": -1}, "counter_invalid_metrics")]:
            with patch.object(radar, "http_get", return_value=Response(code, body, obj)):
                r = radar.read_counter("12345")
            self.assertEqual((r[1], r[2], r[4]), (None, None, outcome))

    def test_retry_replaces_observation_and_keeps_missing_unknown(self):
        calls = Counter()
        def reader(a, *, attempts=3):
            calls[a] += 1
            if a == "12345" and attempts == 1:
                return a, 8, 2, 20, "counter_measured"
            if a in ("12345", "12346"):
                return a, None, None, 10, "counter_empty_map"
            return a, 5, 0, 10, "counter_sparse_phone"
        s = Counter()
        r = radar.collect_counter_results(["12345", "12346", "12347"], reader=reader, stats=s)
        self.assertEqual(calls, Counter({"12345": 2, "12346": 2, "12347": 1}))
        self.assertEqual(r, [("12345", 8, 2, 20), ("12346", None, None, 10), ("12347", 5, 0, 10)])
        self.assertEqual(s["measured_ok"], 2)
        self.assertEqual(s["counter_empty_map"], 1)
        self.assertEqual(s["counter_retry_recovered"], 1)

    def test_recurring_empty_skips_only_immediate_retry(self):
        calls = Counter()
        def reader(a, *, attempts=3):
            calls[a] += 1
            if a == "12347":
                return a, 9, 1, 20, "counter_measured"
            if a == "12348" and attempts == 3:
                return a, None, None, 10, "counter_err"
            if a == "12348":
                return a, 3, 1, 20, "counter_measured"
            return a, None, None, 10, "counter_empty_map"
        s = Counter()
        result = radar.collect_counter_results(
            ["12345", "12346", "12347", "12348"], reader=reader, stats=s,
            known_empty={"12345", "12347", "12348"})
        self.assertEqual(calls, {"12345": 1, "12346": 2, "12347": 1, "12348": 2})
        self.assertEqual(s["counter_retry_suppressed_repeated_empty"], 1)
        self.assertEqual(s["counter_retry_recovered"], 1)
        self.assertIsNone(result[0][1])
        self.assertEqual(result[2][1], 9)

    def test_retry_limit(self):
        calls = Counter()
        def reader(a, *, attempts=3):
            calls[attempts] += 1
            return a, None, None, 10, "counter_empty_map"
        s = Counter()
        with patch.object(radar, "COUNTER_RETRY_CAP", 2):
            r = radar.collect_counter_results(["12345", "12346", "12347"], reader=reader, stats=s)
        self.assertEqual(calls, {3: 3, 1: 2})
        self.assertEqual(s["counter_empty_map"], 3)

    def test_source_denial_stops_followup_requests(self):
        ids = [str(10000 + i) for i in range(3813)]
        calls = Counter()
        def reader(a, *, attempts=3):
            calls[a] += 1
            return a, None, None, 10, "counter_forbidden"
        s = Counter()
        results = radar.collect_counter_results(ids, reader=reader, stats=s)
        self.assertEqual(len(results), len(ids))
        self.assertLessEqual(sum(calls.values()), radar.COUNTER_WORKERS * 10)
        self.assertEqual(s["counter_retry_attempted"], 0)
        self.assertEqual(s["counter_forbidden"] + s["counter_skipped_source"], len(ids))
        self.assertTrue(all(r[1] is None for r in results))

    def test_counter_diagnostics_tracks_confirmed_gaps_and_sparse_phone(self):
        state = {}
        ads = {"a": {"act": 1, "c": "A", "m": 1, "p": 2},
               "b": {"act": 1, "c": "A", "p": 2}}
        first = radar.counter_diagnostics(state, ads, ["a"],
                    {"a": "counter_empty_map", "b": "counter_sparse_phone"}, 100)
        self.assertEqual(first["by_company_priority"]["A:hot"]["empty_after_previous_measurement"], 1)
        self.assertEqual(first["by_company_priority"]["A:cold"]["phone_missing_after_positive"], 1)
        again = radar.counter_diagnostics(state, ads, ["a"], {"a": "counter_empty_map"}, 200)
        self.assertEqual(again["active_ads_with_repeated_empty"], 1)
        recovered = radar.counter_diagnostics(state, ads, ["a"], {"a": "counter_measured"}, 300)
        self.assertEqual(recovered["active_ads_with_recent_empty"], 0)
        radar.counter_diagnostics(state, ads, ["a"], {"a": "counter_empty_map"}, 400)
        ads["a"]["act"] = 0
        self.assertEqual(radar.counter_diagnostics(state, ads, [], {}, 500)["active_ads_with_recent_empty"], 0)

    def test_inventory_full_but_measurement_coverage_partial(self):
        s = Counter(measure_hot=3116, measured_ok=2978, counter_empty_map=138)
        h = radar.collection_health(True, True, s)
        self.assertTrue(h["inventory_complete"])
        self.assertTrue(h["collection_complete"])
        self.assertEqual(h["counter_unavailable"], 138)
        self.assertEqual(radar.collection_quality(True, True, s), "partial")
        s["counter_empty_map"] -= 1
        self.assertFalse(radar.collection_health(True, True, s)["collection_complete"])

    def test_real_outage_and_incomplete_inventory_still_fail(self):
        s = Counter(measure_hot=10, measured_ok=0, counter_empty_map=10)
        self.assertFalse(radar.collection_health(True, True, s)["collection_complete"])
        s = Counter(measure_hot=10, measured_ok=10)
        self.assertFalse(radar.collection_health(False, True, s)["collection_complete"])
        self.assertFalse(radar.collection_health(True, False, s)["collection_complete"])
        s["extra_err"] = 1
        self.assertFalse(radar.collection_health(True, True, s)["collection_complete"])
        del s["extra_err"]
        self.assertTrue(radar.collection_health(True, True, s)["collection_complete"])
        self.assertEqual(radar.collection_quality(True, True, s), "full")


if __name__ == "__main__":
    unittest.main()
