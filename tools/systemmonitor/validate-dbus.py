#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Run as the desktop user on its session bus, never as the privileged collector."""
import dbus
import json
import math
import sys

bus = dbus.SessionBus()
api = dbus.Interface(bus.get_object("org.kde.ksystemstats1", "/org/kde/ksystemstats1"),
                     "org.kde.ksystemstats1")
catalog = api.allSensors()
ids = [str(key) for key in catalog if str(key).startswith("intel_sriov/")]
assert len(ids) >= 450, len(ids)
values = {str(k): v for k, v in api.sensorData(dbus.Array(ids, signature="s"))}
health = str(values["intel_sriov/bridge/status"])
power = "intel_sriov/gpu/power_w"
assert int(catalog[power][4]) == 700  # UnitWatt
assert "intel_sriov/info/power_w" not in ids
if "--expect-platform" in sys.argv or "--no-platform-data" in sys.argv:
    keys = ["intel_sriov/platform/" + key for key in ("psys_w", "pl1_w", "pl1_pct")]
    assert all(int(catalog[key][4]) == 700 for key in keys[:2])
    assert catalog[keys[2]][4] == catalog["cpu/all/usage"][4]
    watts, limit, pct = (float(values[key]) for key in keys)
    if "--no-platform-data" in sys.argv:
        assert all(math.isnan(x) for x in (watts, limit, pct))
    else:
        assert 0 < watts <= 256 and 0 < limit <= 256
        assert math.isclose(pct, 100 * watts / limit, rel_tol=1e-6)
        print(f"PSys {watts:.2f} W / PL1 {limit:.2f} W ({pct:.1f}%)")
if "--expect-unavailable" in sys.argv:
    assert health.startswith("Нет данных:"), health
    assert math.isnan(float(values["intel_sriov/gt0/actual_frequency_mhz"]))
    assert math.isnan(float(values["intel_sriov/gt0_vf4/ggtt_quota_bytes"]))
    assert math.isnan(float(values[power]))
    print(json.dumps({"sensors": len(ids), "health": health, "old_values_invalidated": True},
                     ensure_ascii=False))
    sys.exit(0)
assert "2 GT" in health, health
if "--expect-power" in sys.argv:
    assert 0 < float(values[power]) <= 256, values[power]
if "--expect-no-power" in sys.argv:
    assert math.isnan(float(values[power]))
for gt in (0, 1):
    p = f"intel_sriov/gt{gt}/"
    assert float(values[p + "available"]) == 1
    assert float(values[p + "caps_caller_vfid"]) == 4
    assert float(values[p + "caps_enabled_vfs"]) == 4
    assert float(values[p + "caps_policy"]) == 3
    assert str(values[p + "errors"]) == "[]"
    # Unit IDs from the installed KSysGuard formatter API.
    assert int(catalog[p + "actual_frequency_mhz"][4]) == 302
    for vf in (1, 2, 3, 4):
        prefix = f"intel_sriov/gt{gt}_vf{vf}/"
        assert float(values[prefix + "ggtt_quota_bytes"]) > 0
        assert int(catalog[prefix + "ggtt_quota_bytes"][4]) == 100
        assert math.isnan(float(values[prefix + "engine_utilization_pct"]))
assert str(values["intel_sriov/info/temperature_c"]) == "Не поддерживается"
assert int(catalog["intel_sriov/info/temperature_c"][4]) in (-1, 0xFFFFFFFF)  # UnitInvalid
print(json.dumps({"sensors": len(ids), "health": health, "vf_ids": [1, 2, 3, 4],
                  "units_verified": True, "unsupported_values_not_zero": True},
                 ensure_ascii=False))
