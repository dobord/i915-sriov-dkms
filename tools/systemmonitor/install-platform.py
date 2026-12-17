#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Extend the VM107 Overview CPU column as the desktop user."""
import os
from pathlib import Path
import re
import shutil
import tempfile


def migrate(text):
    column = "[page][row-0][column-0]"
    anchor = "[page][row-0][column-1]\n"
    sections = re.findall(re.escape(column) + r"\[section-(\d+)\]\n", text)
    match = re.search(re.escape(column) + r"\[section-0\]\nface=(Face-[\w-]+)\n", text)
    if (sections != ["0"] or not match or text.count(anchor) != 1 or
            "Face-PSys" in text or not re.search(
                re.escape("[" + match[1] + "][Sensors]") +
                r'\n(?:[^\[\n][^\n]*\n)*?highPrioritySensorIds=\["cpu/all/usage"\]\n', text)):
        raise ValueError("Unexpected CPU layout or platform already installed")
    return """[Face-PSys][Appearance]
Title=Платформа · PF
chartFace=org.dobord.psys

[Face-PSys][Sensors]
highPrioritySensorIds=["intel_sriov/platform/psys_w","intel_sriov/platform/pl1_w","intel_sriov/platform/pl1_pct"]

""" + text.replace(anchor, f"""{column}[section-1]
isSeparator=true
name=section-1

{column}[section-2]
face=Face-PSys
isSeparator=false
name=section-2

""" + anchor)


if __name__ == "__main__":
    if not os.geteuid():
        raise SystemExit("Back up the profile, close System Monitor and run as its owner")
    share = Path.home() / ".local/share"
    page = share / "plasma-systemmonitor/overview.page"
    face = share / "ksysguard/sensorfaces/org.dobord.psys"
    data = migrate(page.read_text())
    with tempfile.NamedTemporaryFile(mode="w", dir=page.parent, delete=False) as out:
        out.write(data)
        os.fchmod(out.fileno(), page.stat().st_mode & 0o777)
    try:
        shutil.copytree(Path(__file__).with_name("platform-face"), face)
        os.replace(out.name, page)
    finally:
        Path(out.name).unlink(missing_ok=True)
