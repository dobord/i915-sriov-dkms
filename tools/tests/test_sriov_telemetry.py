# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "i915-sriov-telemetry.py"
spec = importlib.util.spec_from_file_location("telemetry", SCRIPT)
t = importlib.util.module_from_spec(spec)
spec.loader.exec_module(t)


def line(group=0, target=0, valid=0x1fff, stamp=1_000_000_000, values=None, age=0):
    values = values if values is not None else [3, 4, 4, 4, 0, 0, 1, 12, 0, 1000, 128, 4, 0]
    return (f"record group={group} target={target} host_sample_ns={stamp} age_ms={age} "
            f"valid=0x{valid:x} values=" + ",".join(str(v) for v in values))


HEADER = "schema=1 source=pf_cache transport=guc_relay experimental=1\n"


class TelemetryTests(unittest.TestCase):
    def parse(self, *lines):
        return t.parse_records(HEADER + "\n".join(lines) + "\n")

    def test_capabilities_and_unknown_metrics(self):
        data = t.decode(self.parse(line()))
        self.assertTrue(data["available"])
        self.assertEqual(data["capabilities"]["caller_vfid"], 4)
        self.assertIsNone(data["gpu_total_utilization_pct"])

    def power(self, *, change=None, valid=0x7ff, age=0, policy=2, gt=0, target=0):
        caps = [policy, 4, 4, 4, gt, 0, 1, 12, 0, 1000, 256, 4, 0]
        # 12 J over 1.5 s, including a wrap to a small raw count.
        values = [0, 0, 0, 0, 1, 0, 0x50503101, 2, 14, 12 * 16384, 1500000000, 0, 0]
        for i, v in (change or {}).items():
            values[i] = v
        return t.decode(self.parse(line(values=caps),
                                   line(2, target, valid, values=values, age=age)))

    def test_device_power_one_snapshot_not_engine_or_vf(self):
        for policy in (2, 3):
            data = self.power(policy=policy)
            self.assertEqual(data["power_w"], 8.0)
            self.assertEqual(data["power_interval_ns"], 1500000000)
            self.assertIn("all VFs", data["power_scope"])
            self.assertNotIn("power_w", data["unsupported"])
            self.assertNotIn("power_w", data["engines"][0])

    def test_no_power_on_legacy_partial_or_invalid_interval(self):
        for params in [{"valid": 0x3f}, {"valid": 0x7ff | t.STALE}, {"age": 3001},
                       {"policy": 1}, {"gt": 1}, {"target": 1},
                       *({"valid": 0x7ff ^ (1 << i)} for i in range(5, 11)),
                       *({"change": {i: v}} for i, v in [(0, 2), (1, 1), (5, 1),
                         (6, 0), (8, 31), (9, 0), (9, 0xffffffff), (10, 0), (10, 3000000001)])]:
            with self.subTest(params=params):
                data = self.power(**params)
                self.assertIsNone(data["power_w"])
                self.assertIn("power_w", data["unsupported"])

    def test_invalid_not_fake_zero(self):
        data = t.decode(self.parse(line(), line(1, valid=1, values=[0] * 13)))
        self.assertEqual(data["gt"]["awake"], 0)
        self.assertIsNone(data["gt"]["actual_frequency_mhz"])
        self.assertIsNone(data["gt"]["rc6_ns"])

    def test_valid_zero(self):
        row = self.parse(line(1, valid=1, values=[0] * 13))["records"][(1, 0)]
        self.assertEqual(t.value(row, 0), 0)
        self.assertIsNone(t.value(row, 1))

    def test_error_policy_disabled(self):
        data = t.decode(self.parse("error group=0 target=0 code=-13"))
        self.assertFalse(data["available"])
        self.assertEqual(data["errors"][0]["errno"], 13)

    def test_all_vfs(self):
        rows = [line()]
        for vf in range(1, 5):
            rows += [line(3, vf, values=[4096, 0, 128, 16, 10, 100, 1, 0, 1000, 1, 0, 0, 0]),
                     line(4, vf, valid=0xfff, values=[0] * 13)]
        data = t.decode(self.parse(*rows))
        self.assertEqual(len(data["vfs"]), 4)
        self.assertEqual(data["vfs"][0]["ggtt_quota_bytes"], 4096)
        self.assertIsNone(data["vfs"][0]["engine_utilization_pct"])

    def test_engine_percentage(self):
        a = [0, 0, 100_000_000, 0, 1, 2] + [0] * 7
        b = [0, 0, 600_000_000, 0, 1, 2] + [0] * 7
        previous = self.parse(line(), line(2, 0, valid=0x3f, values=a))
        current = self.parse(line(stamp=2_000_000_000),
                             line(2, 0, valid=0x3f, stamp=2_000_000_000, values=b))
        data = t.decode(current, previous)
        self.assertEqual(data["engines"][0]["pf_observed_busy_pct"], 50.0)
        self.assertIsNone(data["gpu_total_utilization_pct"])

    def test_stale_reset_repeat_and_regression(self):
        a = [0, 0, 100, 0, 1, 2] + [0] * 7
        old = self.parse(line(2, 0, valid=0x3f, values=a))["records"][(2, 0)]
        for count, epoch, stamp, valid in [
                (500, 3, 2_000_000_000, 0x3f),
                (50, 2, 2_000_000_000, 0x3f),
                (500, 2, 1_000_000_000, 0x3f),
                (500, 2, 2_000_000_000, 0x3f | t.STALE)]:
            b = [0, 0, count, 0, 1, epoch] + [0] * 7
            new = self.parse(line(2, 0, valid=valid, stamp=stamp, values=b))["records"][(2, 0)]
            self.assertIsNone(t.percentage(new, old, 2, 5))

    def test_over_100_not_clamped(self):
        a = self.parse(line(2, valid=0x3f, values=[0] * 13))["records"][(2, 0)]
        b = [0, 0, 2_000_000_000, 0, 1, 0] + [0] * 7
        new = self.parse(line(2, valid=0x3f, stamp=2_000_000_000, values=b))["records"][(2, 0)]
        self.assertIsNone(t.percentage(new, a, 2, 5))

    def test_reserved_bits_duplicate_bad_target_and_overflow(self):
        for text in [line(valid=1 << 20), line(3, 0), line(2, 99),
                     line(values=[1 << 32] + [0] * 12),
                     line(values=[0] * 12), line() + "\n" + line()]:
            with self.assertRaises(ValueError):
                self.parse(text)

    def test_unknown_schema(self):
        with self.assertRaises(ValueError):
            t.parse_records(HEADER.replace("schema=1", "schema=2") + line())

    def test_partial_u64_is_invalid(self):
        row = self.parse(line(1, valid=1 << 9))["records"][(1, 0)]
        self.assertIsNone(t.value64(row, 9))

    def test_fdinfo_dedup_and_other_device_isolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for pid, pdev in [(100, "0000:01:00.0"), (101, "0000:01:00.0"),
                              (102, "0000:02:00.0")]:
                folder = root / str(pid) / "fdinfo"
                folder.mkdir(parents=True)
                text = (f"drm-pdev: {pdev}\ndrm-client-id: 8\n"
                        "drm-engine-render: 123 ns\ndrm-engine-capacity-video: 2\n"
                        "drm-total-system0: 1024 KiB\ndrm-active-system0: 0\n")
                (folder / "3").write_text(text)
                (folder / "4").write_text(text)
            data = t.local_clients("0000:01:00.0", root)
            self.assertEqual(len(data["clients"]), 1)
            self.assertEqual(data["clients"][0]["pids"], [100, 101])
            self.assertEqual(data["clients"][0]["engine_time_ns"], {"render": 123})
            self.assertEqual(data["clients"][0]["engine_capacity"], {"video": 2})
            self.assertEqual(data["clients"][0]["memory"]["system0"]["total_bytes"], 1048576)
            self.assertEqual(data["clients"][0]["memory"]["system0"]["active_bytes"], 0)


if __name__ == "__main__":
    unittest.main()
