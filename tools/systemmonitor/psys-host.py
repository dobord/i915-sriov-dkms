#!/usr/bin/python3
# SPDX-License-Identifier: MIT
"""Opt-in VM107 lab service. Export only PSys power and PL1; no requests."""
from pathlib import Path
import socket
import struct
import time


def now():
    return time.clock_gettime_ns(time.CLOCK_BOOTTIME)


def sample(zone=Path("/sys/class/powercap/intel-rapl:1")):
    if ((zone / "name").read_text().strip() != "psys" or
            (zone / "constraint_0_name").read_text().strip() != "long_term" or
            int((zone / "enabled").read_text()) != 1):
        raise ValueError("Expected enabled PSys with long-term constraint 0")
    limit = int((zone / "constraint_0_power_limit_uw").read_text())
    energy = int((zone / "energy_uj").read_text())
    return now(), energy, limit


def report(previous, current):
    if previous is None:
        return None
    stamp, energy, limit = current
    dt = stamp - previous[0]
    delta = energy - previous[1]
    # Skip a wrap/reset, configuration change or unexpectedly long interval.
    if (not 500_000_000 <= dt <= 2_000_000_000 or previous[1] < 0 or
            delta <= 0 or not 0 < limit <= 256_000_000 or previous[2] != limit):
        return None
    power = round(delta * 1_000_000_000 / dt)
    if 0 < power <= 256_000_000:
        return struct.pack("!4sII", b"PSY1", power, limit)


def main():
    previous = data = None
    deadline = 0
    with socket.socket(socket.AF_VSOCK, socket.SOCK_STREAM) as server:
        server.bind((socket.VMADDR_CID_HOST, 907))
        server.listen(4)
        while True:
            if now() >= deadline:
                try:
                    current = sample()
                    data = report(previous, current)
                    previous = current
                except (OSError, ValueError):
                    previous = data = None
                deadline = now() + 1_000_000_000
            server.settimeout(max(0.001, (deadline - now()) / 1e9))
            try:
                conn, (cid, _) = server.accept()
            except TimeoutError:
                continue
            with conn:
                if cid == 107 and data and now() < deadline:
                    conn.settimeout(0.05)
                    try:
                        conn.sendall(data)
                    except OSError:
                        pass


if __name__ == "__main__":
    main()
