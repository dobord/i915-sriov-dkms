#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Generate a KDE System Monitor page from a validated collector sensor catalog."""
import json
from pathlib import Path
import sys


def build_page(snapshot):
    sensors = snapshot["sensors"]
    catalog = {f"intel_sriov/{s['object']}/{s['id']}": s for s in sensors}
    lines = ["[page]", "Title=Intel GPU — PF/VF", "icon=video-display",
             "version=1", "margin=2", "loadType=onstart", ""]
    row = 0

    def title(text):
        nonlocal row
        lines.extend([f"[page][row-{row}]", f"name=row-{row}", "isTitle=true",
                      "heightMode=minimum", "Title=" + text, ""])
        row += 1

    def panels(specs):
        nonlocal row
        lines.extend([f"[page][row-{row}]", f"name=row-{row}",
                      "isTitle=false", "heightMode=" + ("balanced" if any(s[2] for s in specs)
                                                      else "minimum"), ""])
        for column, (label, paths, graph) in enumerate(specs):
            paths = [p for p in paths if p in catalog or p == "intel_sriov/bridge/status"]
            face = f"Face-Intel-{row}-{column}"
            group = f"[page][row-{row}][column-{column}]"
            lines.extend([group, f"name=column-{column}", "showBackground=true", "",
                          group + "[section-0]", "name=section-0",
                          "isSeparator=false", "face=" + face, "",
                          f"[{face}][Appearance]", "Title=" + label, "showTitle=true",
                          "chartFace=" + ("org.kde.ksysguard.linechart" if graph
                                         else "org.dobord.intel.telemetrytable"), "",
                          f"[{face}][Sensors]",
                          "highPrioritySensorIds=" + json.dumps(paths, ensure_ascii=False), "",
                          f"[{face}][SensorLabels]"])
            for path in paths:
                # Qualify shared labels when multiple objects share a panel.
                sensor = catalog.get(path, {"name": "Связь с PF", "object": "bridge"})
                label = (sensor.get("object_name", sensor["object"]) + ": " if graph else "")
                lines.append(path + "=" + label + sensor["name"])
            lines.append("")
        row += 1

    title("Intel SR-IOV: данные гипервизора через GuC Relay")
    intro = [("Источник и ограничения",
              ["intel_sriov/bridge/status", "intel_sriov/gpu/power_w",
               "intel_sriov/info/notice"], False)]
    adapter = [p for p in catalog if p.startswith("intel_sriov/adapter/")]
    if adapter:
        intro.append(("Intel Arc — адаптер гостя", adapter, False))
    panels(intro)
    gt_ids = sorted({s["object"] for s in sensors if s["object"].startswith("gt")
                     and "_" not in s["object"]}, key=lambda v: int(v[2:]))
    panels([(f"{gt}: частоты", [f"intel_sriov/{gt}/{key}" for key in
                              ("actual_frequency_mhz", "requested_frequency_mhz",
                               "minimum_frequency_mhz", "maximum_frequency_mhz")], True)
            for gt in gt_ids])
    panels([(f"{gt}: наблюдаемые PF движки — не загрузка отдельной VF",
             [p for p in catalog if p.startswith(f"intel_sriov/{gt}_engine")
              and p.endswith("/pf_observed_busy_pct")], True) for gt in gt_ids])
    panels([(f"{gt}: RC6 (простой GT)", [f"intel_sriov/{gt}/rc6_observed_pct"], True)
            for gt in gt_ids])
    panels([("Неподдерживаемые измерения — не заменяются нулями",
             [p for p in catalog if p.startswith("intel_sriov/info/") and not p.endswith("/notice")], False)])
    # All available scalar GT/CAPS and engine observations are visible, not
    # merely hidden in the sensor selector.
    for gt in gt_ids:
        title(gt + ": параметры и состояние PF")
        for suffix, label in (("", "Частоты, RC6, ограничения и reset"), ("caps_", "Параметры протокола PF")):
            paths = [p for p in catalog if p.startswith(f"intel_sriov/{gt}/")
                     and p.rsplit("/", 1)[1].startswith("caps_") == bool(suffix)]
            panels([(label, paths, False)])
        engine_ids = sorted({s["object"] for s in sensors if s["object"].startswith(gt + "_engine")})
        for start in range(0, len(engine_ids), 2):
            panels([(engine, [p for p in catalog if p.startswith("intel_sriov/" + engine + "/")], False)
                    for engine in engine_ids[start:start + 2]])
    vf_ids = sorted({int(s["object"].split("_vf")[1]) for s in sensors if "_vf" in s["object"]})
    for vf in vf_ids:
        title(f"VF{vf}: квоты и состояние — НЕ фактически занятая память")
        # Split large VF records into readable sections, with one column per GT.
        for kind, label in (("config", "Квоты и планирование"), ("events", "События и raw-пороги"),
                            ("state", "Состояние и свежесть")):
            specs = []
            for gt in gt_ids:
                obj = f"{gt}_vf{vf}"
                paths = [p for p in catalog if p.startswith("intel_sriov/" + obj + "/")]
                def category(path):
                    key = path.rsplit("/", 1)[1]
                    if key.startswith(("event_", "threshold_")):
                        return "events"
                    if key.startswith(("state_", "events_")) or key in (
                            "host_sample_ns", "age_ms", "stale", "paused", "engine_utilization_pct"):
                        return "state"
                    return "config"
                specs.append((f"{obj}: {label}", [p for p in paths if category(p) == kind], False))
            panels(specs)
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    print(build_page(json.loads(Path(sys.argv[1]).read_text())), end="")
