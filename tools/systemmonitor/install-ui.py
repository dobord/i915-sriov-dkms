#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""VM107-specific UI setup; run only after backing up pages and closing the app."""
import importlib.util
import json
import os
from pathlib import Path
import pwd
import re
import shutil

root = Path(__file__).parent
spec = importlib.util.spec_from_file_location("make_page", root / "make-page.py")
page = importlib.util.module_from_spec(spec)
spec.loader.exec_module(page)
user = pwd.getpwnam("user")
home = Path(user.pw_dir)
pages = home / ".local/share/plasma-systemmonitor"
target = pages / "intel-sriov.page"
dropin = home / ".config/systemd/user/plasma-ksystemstats.service.d/intel-sriov.conf"
face = home / ".local/share/ksysguard/sensorfaces/org.dobord.intel.telemetrytable"
assert not target.exists() and not dropin.exists() and not face.exists(), \
    "Refusing to overwrite an existing integration"
snapshot = json.loads(Path("/run/intel-sriov-monitor/snapshot.json").read_text())
assert len(snapshot["sensors"]) > 300, "Expected the validated dual-GT, four-VF catalog"
target.write_text(page.build_page(snapshot))
shutil.copytree(root / "face", face)
overview = pages / "overview.page"
text = overview.read_text()
pattern = r"\[Face-IntelArc\]\[Appearance\]\n.*?(?=\n\[|\Z)"
replacement = (
    "[Face-IntelArc][Appearance]\n"
    "Title=Intel Arc Graphics — PF/VF\n"
    "chartFace=org.dobord.intel.telemetrytable\nshowTitle=true\n"
)
text, count = re.subn(pattern, replacement, text, count=1, flags=re.S)
assert count == 1, "Existing Intel overview card not found"
assert "[Face-IntelArc][Sensors]" not in text, "Unexpected existing Intel sensor assignment"
sensors = [
    "intel_sriov/bridge/status", "intel_sriov/gt0/actual_frequency_mhz",
    "intel_sriov/gt1/actual_frequency_mhz",
    "intel_sriov/gt0_engine0/pf_observed_busy_pct",
    "intel_sriov/gt1_engine10/pf_observed_busy_pct",
    "intel_sriov/gpu/power_w",
    "intel_sriov/gt0/caps_enabled_vfs",
]
text += "\n[Face-IntelArc][Sensors]\nhighPrioritySensorIds=" + json.dumps(sensors) + "\n"
text += "\n[Face-IntelArc][SensorLabels]\n"
labels = ["Связь с PF", "GT0: частота", "GT1: частота",
          "Render: наблюдение PF", "Video: наблюдение PF", "Мощность · PF + VF", "Включено VF"]
text += "".join(path + "=" + label + "\n" for path, label in zip(sensors, labels))
overview.write_text(text)
dropin.parent.mkdir(parents=True)
dropin.write_text(
    "[Service]\n"
    "Environment=QT_PLUGIN_PATH=/opt/intel-sriov-monitor/1.1/qt6/plugins\n"
)
for path in [target, overview, dropin.parent, dropin, face, face.parent, face.parent.parent] \
        + list(face.rglob("*")):
    os.chown(path, user.pw_uid, user.pw_gid)
    path.chmod(0o755 if path.is_dir() else 0o644)
print("PAGE=" + str(target))
print("USER_SERVICE_DROPIN=" + str(dropin))
