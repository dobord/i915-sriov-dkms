#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Migrate the existing Intel card in a backed-up user profile, as its owner."""
import json
import os
from pathlib import Path
import tempfile

POWER = "intel_sriov/gpu/power_w"
OLD = "intel_sriov/info/power_w"
LABEL = "Мощность · PF + VF"


def migrate_page(text, overview):
    """Keep local cards, colors and other page edits intact."""
    lines = text.splitlines(keepends=True)
    anchor = "intel_sriov/gt0/caps_enabled_vfs" if overview else "intel_sriov/info/notice"
    section = ""
    changed = labels = removed = 0
    result = []
    for line in lines:
        if line.startswith("["):
            section = line.strip()
        if overview and not section.startswith("[Face-IntelArc]"):
            result.append(line)
            continue
        if line.startswith("highPrioritySensorIds="):
            ids = json.loads(line.split("=", 1)[1])
            if anchor in ids:
                ids.insert(ids.index(anchor), POWER)
                changed += 1
            elif not overview and OLD in ids:
                ids.remove(OLD)
                removed += 1
            else:
                result.append(line)
                continue
            line = "highPrioritySensorIds=" + json.dumps(ids) + "\n"
        elif not overview and line.startswith(OLD + "="):
            continue
        elif line.startswith(anchor + "=") and section.endswith("[SensorLabels]"):
            labels += 1
            result.append(f"{POWER}={LABEL}\n")
        result.append(line)
    if POWER in text or (changed, labels, removed) != (1, 1, int(not overview)):
        raise ValueError("Already migrated or unexpected Intel page layout")
    return "".join(result)


def migrate_rings(text):
    anchor = '                Detail { key: "caps_enabled_vfs"; caption: "Включено VF" }'
    if text.count(anchor) != 1 or "gpu/power_w" in text:
        raise ValueError("Unexpected GPU rings layout")
    return text.replace(anchor, '                Detail { key: "gpu/power_w"; caption: "Мощность · PF" }\n'
                        + anchor)


def main():
    if os.geteuid() == 0:
        raise SystemExit("Run as the desktop user after backing up pages and closing System Monitor")
    share = Path.home() / ".local/share"
    pages = share / "plasma-systemmonitor"
    overview = pages / "overview.page"
    detail = pages / "intel-sriov.page"
    old = overview.read_text()
    updates = {overview: migrate_page(old, True), detail: migrate_page(detail.read_text(), False)}
    if "chartFace=org.dobord.gpu.rings" in old:
        rings = share / "ksysguard/sensorfaces/org.dobord.gpu.rings/contents/ui/FullRepresentation.qml"
        updates[rings] = migrate_rings(rings.read_text())
    for path, data in updates.items():
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as out:
            out.write(data)
            os.fchmod(out.fileno(), path.stat().st_mode & 0o777)
        os.replace(out.name, path)


if __name__ == "__main__":
    main()
