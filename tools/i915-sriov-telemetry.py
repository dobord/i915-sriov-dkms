#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Read experimental PF cache records. No driver loading or configuration writes."""
import argparse
import glob
import json
import math
from pathlib import Path
import re
import sys
import time

VALID_MASK = 0x1FFF
STALE = 1 << 31
MAX_VFS = 64
PP1_V1 = 0x50503101
CLASSES = {0: "render", 1: "copy", 2: "video", 3: "video-enhance", 4: "compute"}
THROTTLE = ["any", "pl1", "pl2", "pl4", "thermal", "prochot", "ratl",
            "vr_thermalert", "vr_tdc"]
EVENTS = ["cat_error", "engine_reset", "page_fault", "h2g_storm",
          "irq_storm", "doorbell_storm"]


def bounded(value, maximum=(1 << 32) - 1):
    result = int(value, 0) if isinstance(value, str) and value.startswith("0x") else int(value)
    if result < 0 or result > maximum:
        raise ValueError("integer outside protocol range")
    return result


def fields(text):
    result = {}
    for item in text.split():
        key, value = item.split("=", 1)
        if key in result:
            raise ValueError("duplicate key")
        result[key] = value
    return result


def parse_records(text):
    lines = text.splitlines()
    if not lines:
        raise ValueError("empty telemetry")
    header = fields(lines[0])
    if header.get("schema") != "1" or header.get("source") != "pf_cache":
        raise ValueError("unsupported telemetry schema/source")
    if header.get("transport") not in ("local", "guc_relay"):
        raise ValueError("unknown transport")
    records, errors = {}, []
    for line in lines[1:]:
        kind, payload = line.split(" ", 1)
        row = fields(payload)
        group = bounded(row["group"])
        target = bounded(row["target"])
        if kind == "error":
            code = int(row["code"])
            if code >= 0:
                raise ValueError("non-negative kernel error")
            errors.append({"group": group, "target": target, "errno": -code})
            continue
        if kind != "record" or group > 4:
            raise ValueError("unknown record")
        if (group < 2 and target != 0) or (group == 2 and target >= 32):
            raise ValueError("invalid record target")
        if group >= 3 and not 1 <= target <= MAX_VFS:
            raise ValueError("invalid VF target")
        valid = bounded(row["valid"])
        if valid & ~(VALID_MASK | STALE):
            raise ValueError("reserved validity bits")
        values = [bounded(item) for item in row["values"].split(",")]
        if len(values) != 13:
            raise ValueError("wrong value count")
        sample = bounded(row["host_sample_ns"], (1 << 64) - 1)
        age = bounded(row["age_ms"], (1 << 28) - 1)
        key = (group, target)
        if key in records:
            raise ValueError("duplicate record")
        records[key] = {"group": group, "target": target, "host_sample_ns": sample,
                        "age_ms": age, "valid": valid, "values": values}
    return {"header": header, "records": records, "errors": errors}


def value(row, index):
    if row is None or not row["valid"] & (1 << index):
        return None
    return row["values"][index]


def value64(row, index):
    lo, hi = value(row, index), value(row, index + 1)
    return None if lo is None or hi is None else lo | hi << 32


def metadata(row):
    return {"host_sample_ns": row["host_sample_ns"], "age_ms": row["age_ms"],
            "stale": bool(row["valid"] & STALE) or row["age_ms"] > 3000}


def percentage(row, previous, index, reset_index):
    if not previous or metadata(row)["stale"] or metadata(previous)["stale"]:
        return None
    current_count, old_count = value64(row, index), value64(previous, index)
    epoch, old_epoch = value(row, reset_index), value(previous, reset_index)
    dt = row["host_sample_ns"] - previous["host_sample_ns"]
    if (current_count is None or old_count is None or epoch is None or
            epoch != old_epoch or dt <= 0 or current_count < old_count):
        return None
    ratio = 100.0 * (current_count - old_count) / dt
    # Do not clamp suspect engine accounting to a plausible-looking percentage.
    return round(ratio, 3) if 0 <= ratio <= 100 else None


def gpu_power(caps, carrier):
    """Return one physical graphics-domain average, never a per-engine rate."""
    if not caps or not carrier or metadata(caps)["stale"] or metadata(carrier)["stale"]:
        return None
    if (value(caps, 0) not in (2, 3) or value(caps, 4) != 0 or
            not (value(caps, 6) or 0) & 1 or value(caps, 12) is None or
            value(caps, 12) != value(carrier, 5) or
            value(carrier, 0) != 0 or value(carrier, 1) != 0 or
            value(carrier, 6) != PP1_V1 or value(carrier, 7) is None or
            value(carrier, 8) != 14):
        return None
    ticks, ns = value(carrier, 9), value(carrier, 10)
    if not ticks or ns is None or not 500_000_000 <= ns <= 3_000_000_000:
        return None
    watts = ticks * 1_000_000_000 / (ns << 14)
    return round(watts, 6) if watts <= 256 else None


def decode(snapshot, previous=None):
    rows = snapshot["records"]
    old = previous["records"] if previous else {}
    caps = rows.get((0, 0))
    available = caps is not None and value(caps, 0) in (1, 2, 3)
    carrier = rows.get((2, 0))
    watts = gpu_power(caps, carrier)
    result = {
        "available": available, "experimental": True,
        "host_sample_clock": "CLOCK_BOOTTIME",
        "source": "PF driver cache", "transport": snapshot["header"]["transport"],
        "errors": snapshot["errors"],
        "gpu_total_utilization_pct": None,
        "power_w": watts,
        "power_scope": "Intel RAPL PP1, physical GPU shared by PF and all VFs"
                       if watts is not None else None,
        "power_interval_ns": value(carrier, 10) if watts is not None else None,
        "unsupported": {
            "gpu_total_utilization_pct": "PF engine accounting coverage of VF work is unverified",
            "per_vf_engine_utilization_pct": "no verified per-VF host busy-time source in v1",
            "temperature_c": "no sensor transport implemented in v1",
            "memory_bandwidth_bytes_per_second": "no verified counter in v1",
            "vf_memory_used_bytes": "GGTT quota is not resident/used memory",
        },
        "capabilities": None, "gt": None, "engines": [], "vfs": [],
    }
    if watts is None:
        result["unsupported"]["power_w"] = "no fresh shared PP1 interval on this GT"
    if caps:
        result["capabilities"] = {
            **metadata(caps),
            **{name: value(caps, i) for i, name in enumerate([
                "policy", "caller_vfid", "enabled_vfs", "driver_total_vfs", "gt_id",
                "gt_type", "engine_mask", "graphics_version", "graphics_ip_full",
                "sample_period_ms", "request_budget_per_second", "export_vf_limit",
                "device_reset_count"])},
        }
    gt = rows.get((1, 0))
    if gt:
        flags = value(gt, 11)
        result["gt"] = {
            **metadata(gt),
            **{name: value(gt, i) for i, name in enumerate([
                "awake", "actual_frequency_mhz", "requested_frequency_mhz",
                "minimum_frequency_mhz", "maximum_frequency_mhz", "boost_frequency_mhz",
                "rp0_frequency_mhz", "rp1_frequency_mhz", "rpn_frequency_mhz"])},
            "rc6_ns": value64(gt, 9),
            "rc6_observed_pct": percentage(gt, old.get((1, 0)), 9, 12),
            "throttle_flags": flags,
            "throttle_reasons": None if flags is None else
                [name for i, name in enumerate(THROTTLE) if flags & 1 << i],
            "device_reset_count": value(gt, 12),
        }
    for (group, target), row in sorted(rows.items()):
        if group == 2:
            cls = value(row, 0)
            result["engines"].append({
                **metadata(row), "id": target, "class_id": cls,
                "class": CLASSES.get(cls, "unknown"), "instance": value(row, 1),
                "pf_observed_busy_ns": value64(row, 2),
                "pf_observed_busy_pct": percentage(row, old.get((group, target)), 2, 5),
                "scope": "PF observed; coverage of VF work not established",
                "device_reset_count": value(row, 5),
            })
        elif group == 3:
            events = rows.get((4, target))
            state = value64(row, 11)
            result["vfs"].append({
                **metadata(row), "id": target,
                "ggtt_quota_bytes": value64(row, 0),
                **{name: value(row, i) for i, name in enumerate([
                    "context_quota", "doorbell_quota", "execution_quantum_ms",
                    "preemption_timeout_us", "schedule_if_idle", "reset_engine_policy",
                    "adverse_sample_period_ms", "auto_provisioning", "paused"], 2)},
                "state_flags": state,
                "state": None if state is None else {
                    "flr_in_progress": bool(state & 1),
                    "flr_start_pending": bool(state & 2),
                    "flr_done_received": bool(state & 4),
                    "flr_finish_pending": bool(state & 8),
                    "flr_sync_pending": bool(state & 16),
                    "pause_in_progress": bool(state & 32),
                    "paused_by_suspend": bool(state & 64),
                    "flr_failed": bool(state & (1 << 63)),
                },
                "adverse_events": {name: value(events, i) for i, name in enumerate(EVENTS)},
                "adverse_thresholds_raw": {name: value(events, i + 6)
                                           for i, name in enumerate(EVENTS)},
                "adverse_metadata": metadata(events) if events else None,
                "engine_utilization_pct": None,
            })
    return result


def local_clients(pci, proc=Path("/proc")):
    """Only local guest clients. Never extrapolate them into other VFs."""
    clients = {}
    denied = 0
    for process in proc.iterdir():
        if not process.name.isdigit():
            continue
        try:
            files = list((process / "fdinfo").iterdir())
        except OSError:
            denied += 1
            continue
        for path in files:
            try:
                text = path.read_text()
            except OSError:
                continue
            if not re.search(r"^drm-pdev:\s+" + re.escape(pci) + r"\s*$", text, re.M):
                continue
            match = re.search(r"^drm-client-id:\s+(\d+)\s*$", text, re.M)
            if not match:
                continue
            entry = clients.setdefault(match[1], {"client_id": int(match[1]),
                                                   "pids": set(), "engine_time_ns": {},
                                                   "engine_capacity": {}, "memory": {}})
            entry["pids"].add(int(process.name))
            for engine, number in re.findall(r"^drm-engine-([^:]+):\s+(\d+)\s+ns\s*$",
                                             text, re.M):
                entry["engine_time_ns"][engine] = max(
                    entry["engine_time_ns"].get(engine, 0), int(number))
            for engine, number in re.findall(r"^drm-engine-capacity-([^:]+):\s+(\d+)\s*$",
                                             text, re.M):
                entry["engine_capacity"][engine] = max(
                    entry["engine_capacity"].get(engine, 0), int(number))
            for stat, region, number, unit in re.findall(
                    r"^drm-(total|shared|active|resident|purgeable)-([^:]+):\s+"
                    r"(\d+)(?:[ \t]+(KiB|B))?[ \t]*$", text, re.M):
                number = int(number)
                converted = number * 1024 if unit == "KiB" else (
                    number if unit == "B" or number == 0 else None)
                if converted is not None:
                    memory = entry["memory"].setdefault(region, {})
                    memory[stat + "_bytes"] = max(memory.get(stat + "_bytes", 0), converted)
    for entry in clients.values():
        entry["pids"] = sorted(entry["pids"])
    return {"scope": "this OS only; deduplicated DRM clients, not all GPU/VF work",
            "memory_note": "shared objects may be counted by multiple different clients",
            "processes_unreadable": denied, "clients": list(clients.values())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--pci", default="0000:01:00.0",
                        help="PCI identity in this OS (default: tested guest Intel VF)")
    parser.add_argument("--debugfs-root", type=Path, default=Path("/sys/kernel/debug/dri"))
    parser.add_argument("--read-file", type=Path, help="parse a saved single-GT telemetry record")
    parser.add_argument("--local-clients", action="store_true",
                        help="also read this OS's DRM fdinfo; may require root")
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--count", type=int, default=1, help="0 = continuous JSON lines")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]", args.pci):
        parser.error("invalid PCI identity")
    if not math.isfinite(args.interval) or args.interval < 0.5 or args.count < 0:
        parser.error("interval must be >= 0.5 seconds and count >= 0")
    previous = {}
    attempt, any_available = 0, False
    while args.count == 0 or attempt < args.count:
        paths = [args.read_file] if args.read_file else [
            Path(p) for p in sorted(glob.glob(
                str(args.debugfs_root / args.pci / "gt[0-9]*" / "iov" / "telemetry")))]
        output = {"schema": 1, "local_pci": args.pci, "gt_sources": []}
        for path in paths:
            try:
                snapshot = parse_records(path.read_text())
                decoded = decode(snapshot, previous.get(str(path)))
                output["gt_sources"].append({"path": str(path), **decoded})
                previous[str(path)] = snapshot
                any_available |= decoded["available"]
            except (OSError, ValueError, KeyError) as exc:
                output["gt_sources"].append({"path": str(path), "available": False,
                                              "error": str(exc)})
        if not paths:
            output["error"] = "Telemetry debugfs file absent: old driver, wrong PCI, or unmounted debugfs"
        if args.local_clients:
            output["local_drm"] = local_clients(args.pci)
        print(json.dumps(output, sort_keys=True), flush=True)
        attempt += 1
        if args.count == 0 or attempt < args.count:
            time.sleep(args.interval)
    return 0 if any_available else 2


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        raise SystemExit(130)
