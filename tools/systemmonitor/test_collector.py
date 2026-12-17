# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("collector", Path(__file__).with_name("collector.py"))
c = importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class CollectorTest(unittest.TestCase):
    def source(self):
        return {"gt_id": 0, "available": True, "capabilities": {
            "stale": False, "caller_vfid": 4, "host_sample_ns": (1 << 60) + 1},
            "gt": {"stale": False, "actual_frequency_mhz": 300,
                   "rc6_ns": 2000000000, "rc6_observed_pct": None, "throttle_reasons": None},
            "engines": [], "vfs": [{"id": 4, "state_flags": 1 << 63,
                                   "ggtt_quota_bytes": 1000, "engine_utilization_pct": None,
                                   "adverse_events": {"cat_error": 3},
                                   "adverse_metadata": {"stale": True, "age_ms": 4001}}]}

    def rows(self, source):
        return {r["object"] + "/" + r["id"]: r for r in c.project([source], 10, "boot")["sensors"]}

    def test_numeric_units_and_no_fake_busy(self):
        rows = self.rows(self.source())
        self.assertEqual(rows["gt0/actual_frequency_mhz"]["unit"], "MHz")
        self.assertEqual(rows["gt0/rc6_ns"]["value"], 2)
        self.assertIsNone(rows["gt0/rc6_observed_pct"]["value"])
        self.assertIsNone(rows["gt0_vf4/engine_utilization_pct"]["value"])

    def test_u64_precision(self):
        rows = self.rows(self.source())
        self.assertEqual(rows["gt0/caps_host_sample_ns"]["value"], str((1 << 60) + 1))
        self.assertEqual(rows["gt0_vf4/state_flags"]["value"], "0x8000000000000000")

    def test_one_shared_power_sensor_even_with_two_gts(self):
        source = self.source()
        source["power_w"] = 8.4
        data = c.project([source, dict(source, gt_id=1, power_w=99)], 10, "boot")
        power, = [r for r in data["sensors"] if r["id"] == "power_w"]
        self.assertEqual((power["object"], power["unit"], power["value"]), ("gpu", "W", 8.4))
        source["capabilities"]["stale"] = True
        self.assertIsNone(self.rows(source)["gpu/power_w"]["value"])
        self.assertIsNone(self.rows(self.source())["gpu/power_w"]["value"])

    def test_stale_data_not_live(self):
        source = self.source()
        source["capabilities"]["stale"] = True
        rows = self.rows(source)
        self.assertEqual(rows["gt0/available"]["value"], 0)
        self.assertIsNone(rows["gt0/actual_frequency_mhz"]["value"])

    def test_events_have_separate_freshness(self):
        rows = self.rows(self.source())
        self.assertIsNone(rows["gt0_vf4/event_cat_error"]["value"])
        self.assertEqual(rows["gt0_vf4/ggtt_quota_bytes"]["value"], 1000)

    def test_missing_throttle_stays_text(self):
        self.assertEqual(self.rows(self.source())["gt0/throttle_reasons"]["type"], "text")

    def test_missing_nested_group_is_not_a_numeric_sensor(self):
        source = self.source()
        source["vfs"][0]["state"] = None
        self.assertNotIn("gt0_vf4/state", self.rows(source))

    def test_missing_source_has_unsupported_not_zero(self):
        data = c.project([], 10, "boot")
        self.assertIn("0 GT", data["status"])
        for row in data["sensors"]:
            self.assertEqual(row["type"], "text")


if __name__ == "__main__":
    unittest.main()
