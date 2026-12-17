#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Fixed-source GPU metadata and optional VM107 platform power."""
import importlib.util
import json
import os
from pathlib import Path
import socket
import struct
import sys
import time

LABELS = {
    "actual_frequency_mhz": "Фактическая частота",
    "requested_frequency_mhz": "Запрошенная частота PF",
    "minimum_frequency_mhz": "Минимальная частота",
    "maximum_frequency_mhz": "Максимальная частота",
    "boost_frequency_mhz": "Boost",
    "rp0_frequency_mhz": "RP0", "rp1_frequency_mhz": "RP1", "rpn_frequency_mhz": "RPn",
    "awake": "GT активен (0/1)", "rc6_ns": "Время RC6",
    "rc6_observed_pct": "RC6 — наблюдаемый простой",
    "throttle_flags": "Флаги ограничений", "throttle_reasons": "Причины ограничений",
    "device_reset_count": "Сбросы GPU", "age_ms": "Возраст выборки, мс",
    "host_sample_ns": "Время выборки PF, нс", "stale": "Устаревшая выборка",
    "policy": "Политика PF", "caller_vfid": "Номер этой VF",
    "enabled_vfs": "Включено VF", "driver_total_vfs": "Максимум VF",
    "gt_id": "Номер GT", "gt_type": "Тип GT", "engine_mask": "Маска движков",
    "graphics_version": "Версия графики", "graphics_ip_full": "Graphics IP (raw)",
    "sample_period_ms": "Период PF, мс", "request_budget_per_second": "Запросов/с на VF/GT",
    "export_vf_limit": "Лимит экспорта VF", "class_id": "Класс движка (raw)",
    "class": "Класс движка", "instance": "Экземпляр движка",
    "pf_observed_busy_ns": "Время работы (наблюдение PF)",
    "pf_observed_busy_pct": "Активность (наблюдение PF)",
    "scope": "Область счётчика", "ggtt_quota_bytes": "Квота GGTT (не занято)",
    "context_quota": "Квота контекстов", "doorbell_quota": "Квота doorbells",
    "execution_quantum_ms": "Квант исполнения, мс", "preemption_timeout_us": "Preemption, мкс",
    "schedule_if_idle": "Планировать при простое", "reset_engine_policy": "Политика сброса",
    "adverse_sample_period_ms": "Период событий, мс", "auto_provisioning": "Автоквоты (0/1)",
    "paused": "Приостановлена (0/1)", "state_flags": "Состояние (hex)",
    "cat_error": "CAT error", "engine_reset": "Сброс движка", "page_fault": "Page fault",
    "h2g_storm": "H2G storm", "irq_storm": "IRQ storm", "doorbell_storm": "Doorbell storm",
    "flr_in_progress": "FLR выполняется", "flr_start_pending": "FLR ожидает старта",
    "flr_done_received": "FLR done получен", "flr_finish_pending": "FLR ожидает завершения",
    "flr_sync_pending": "FLR ожидает синхронизации", "pause_in_progress": "Остановка выполняется",
    "paused_by_suspend": "Остановлена suspend", "flr_failed": "Ошибка FLR",
}
ENGINES = {"render": "Render", "copy": "Copy", "compute": "Compute",
           "video": "Video", "video-enhance": "Video Enhance", "unknown": "Другой движок"}
UNSUPPORTED = {
    "gpu_total_utilization_pct": "Общая загрузка GPU",
    "per_vf_engine_utilization_pct": "Загрузка каждой VF",
    "temperature_c": "Температура",
    "memory_bandwidth_bytes_per_second": "Пропускная способность памяти",
    "vf_memory_used_bytes": "Занятая память других VF",
}


def platform_sample():
    # A new connection for each sample prevents a backlog of old readings.
    deadline = time.monotonic() + 0.15
    try:
        with socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM) as conn:
            conn.settimeout(0.1)
            conn.connect((socket.VMADDR_CID_HOST, 907))
            data = b""
            while len(data) < 12:
                conn.settimeout(max(0.001, deadline - time.monotonic()))
                block = conn.recv(12 - len(data))
                if not block or time.monotonic() > deadline:
                    return None
                data += block
            tag, power, limit = struct.unpack("!4sII", data)
            if tag == b"PSY1" and 0 < power <= 256_000_000 and 0 < limit <= 256_000_000:
                return power / 1e6, limit / 1e6
    except (OSError, AttributeError):
        return None


def project(sources, collected, boot_id, adapter=None, *, platform=False, psys=None):
    sensors = []

    def add(obj, obj_name, key, value, *, name=None, unit="", text=False, description=""):
        sensors.append({"object": obj, "object_name": obj_name, "id": key,
                        "name": name or LABELS.get(key, key), "unit": unit,
                        "type": "text" if text else "number", "value": value,
                        "description": description})

    def scalars(obj, title, values, prefix="", invalid=False):
        if not values:
            return
        # A stale record retains age/status for diagnosis, never live numeric values.
        bad = invalid or values.get("stale", False)
        for key, value in values.items():
            if isinstance(value, dict) or key in (
                    "id", "state", "adverse_events", "adverse_thresholds_raw", "adverse_metadata"):
                continue
            name, unit = LABELS.get(key, key), ""
            text = isinstance(value, (str, list)) or key in ("throttle_reasons", "class", "scope")
            if prefix == "threshold_":
                name = "Порог: " + name
            elif prefix == "event_":
                name = "События: " + name
            if key == "throttle_reasons":
                value = ", ".join(value) if value else ("нет" if value == [] else None)
            elif key == "scope":
                value = "PF; полный охват VF не подтверждён"
            elif key in ("host_sample_ns", "state_flags"):
                value = (hex(value) if key == "state_flags" else str(value)) if value is not None else None
                text = True  # Preserve u64 identity; do not round through a JSON double.
            elif key.endswith("_ns"):
                value = value / 1e9 if value is not None else None
                unit = "seconds"
            elif key.endswith("_mhz"):
                unit = "MHz"
            elif key.endswith("_bytes"):
                unit = "bytes"
            elif key.endswith("_pct"):
                unit = "percent"
            elif isinstance(value, bool):
                value = int(value)
            if bad and key not in ("age_ms", "stale"):
                value = None
            add(obj, title, prefix + key, value, name=name, unit=unit, text=text,
                description="Кэш PF через GuC Relay. Квоты не означают использование памяти; "
                            "счётчики PF не являются загрузкой конкретной VF.")

    if platform:
        power, limit = psys or (None, None)
        for key, name, unit, value in (
                ("psys_w", "Мощность платформы", "W", power),
                ("pl1_w", "Длительный лимит PL1", "W", limit),
                ("pl1_pct", "Мощность относительно PL1", "percent",
                 100 * power / limit if psys else None)):
            add("platform", "Платформа · PF", key, value, name=name, unit=unit,
                description="Intel RAPL PSys: хост и все ВМ, среднее за 1 с. "
                            "Кратковременно возможно превышение PL1.")

    available = 0
    for source in sources:
        gt_id = source.get("gt_id")
        if gt_id not in range(32):
            continue
        obj, title = f"gt{gt_id}", f"GT{gt_id} — Intel GPU"
        caps = source.get("capabilities") or {}
        good = bool(source.get("available")) and not caps.get("stale", True)
        available += int(good)
        add(obj, title, "available", int(good), name="Данные доступны (0/1)")
        add(obj, title, "status", "GuC Relay: данные PF" if good else "Нет свежих данных PF",
            name="Источник / состояние", text=True)
        add(obj, title, "errors", json.dumps(source.get("errors", []), ensure_ascii=False),
            name="Ошибки запросов", text=True)
        scalars(obj, title, caps, prefix="caps_", invalid=not good)
        scalars(obj, title, source.get("gt"), invalid=not good)
        if gt_id == 0:
            add("gpu", "Intel GPU — физический адаптер", "power_w",
                source.get("power_w") if good else None,
                name="Мощность GPU · PF + все VF", unit="W",
                description="Intel RAPL PP1: средняя мощность графики за интервал PF. "
                            "Общая для хоста и всех VF, не расход отдельной ВМ.")
        for engine in source.get("engines", []):
            engine_id = engine["id"]
            etitle = f"GT{gt_id} — {ENGINES.get(engine['class'], engine['class'])} {engine['instance']}"
            scalars(f"gt{gt_id}_engine{engine_id}", etitle, engine, invalid=not good)
        for vf in source.get("vfs", []):
            vf_obj, vf_title = f"gt{gt_id}_vf{vf['id']}", f"VF{vf['id']} — GT{gt_id}"
            scalars(vf_obj, vf_title, vf, invalid=not good)
            for key, prefix in (("adverse_events", "event_"), ("adverse_thresholds_raw", "threshold_"),
                                ("state", "state_"), ("adverse_metadata", "events_")):
                # Events have their own validity/freshness, independent of config.
                stale_events = (vf.get("adverse_metadata") or {}).get("stale", True)
                scalars(vf_obj, vf_title, vf.get(key), prefix=prefix,
                        invalid=not good or (key.startswith("adverse_") and stale_events))
    add("info", "Intel GPU — ограничения", "notice",
        "Счётчики PF ≠ точная загрузка VF; GGTT — квота, не занятая память",
        name="Важно", text=True)
    for key, label in (("pci", "PCI в госте"), ("pci_id", "Vendor / Device"),
                       ("driver", "Драйвер"), ("kernel", "Ядро гостя"),
                       ("render_node", "Render node"), ("memory", "Память")):
        if adapter is not None:
            add("adapter", "Intel Arc — адаптер гостя", key, adapter.get(key), name=label, text=True)
    for key, label in UNSUPPORTED.items():
        add("info", "Intel GPU — ограничения", key, "Не поддерживается", name=label, text=True)
    return {"schema": 1, "boot_id": boot_id, "collected_boottime_s": collected,
            "status": f"GuC PF → VF: {available} GT; policy задаёт хост",
            "sensors": sensors}


def main():
    # All paths and PCI source are fixed. No shell, requests, local PIDs or RPC.
    viewer = Path(__file__).with_name("telemetry.py")
    spec = importlib.util.spec_from_file_location("telemetry", viewer)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    boot_id = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    previous = {}
    directory = Path("/run/intel-sriov-monitor")
    pci = Path("/sys/bus/pci/devices/0000:01:00.0")
    adapter = {"pci": pci.name,
               "pci_id": pci.joinpath("vendor").read_text().strip() + ":" +
                         pci.joinpath("device").read_text().strip(),
               "driver": Path("/sys/module/i915/version").read_text().strip(),
               "kernel": os.uname().release,
               "render_node": str(Path("/dev/dri/by-path/pci-0000:01:00.0-render").resolve()),
               "memory": "UMA / системная; GGTT — квота, не занятое"}
    while True:
        sources = []
        for path in sorted(Path("/sys/kernel/debug/dri/0000:01:00.0").glob("gt[0-9]*/iov/telemetry")):
            gt_id = int(path.parent.parent.name[2:])
            try:
                snapshot = module.parse_records(path.read_text())
                decoded = module.decode(snapshot, previous.get(str(path)))
                previous[str(path)] = snapshot
                sources.append({"gt_id": gt_id, **decoded})
            except (OSError, ValueError, KeyError) as exc:
                previous.pop(str(path), None)
                sources.append({"gt_id": gt_id, "available": False, "errors": [str(exc)]})
        platform = sys.argv[1:] == ["--platform"]
        psys = platform_sample() if platform else None
        data = project(sources, time.clock_gettime(time.CLOCK_BOOTTIME), boot_id, adapter,
                       platform=platform, psys=psys)
        tmp = directory / "snapshot.tmp"
        with tmp.open("w") as stream:
            json.dump(data, stream, ensure_ascii=False, allow_nan=False)
            stream.write("\n")
        os.chmod(tmp, 0o640)
        os.replace(tmp, directory / "snapshot.json")
        time.sleep(1)


if __name__ == "__main__":
    main()
