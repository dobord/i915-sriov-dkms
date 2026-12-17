# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch


def load(name):
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


host = load("psys-host")
guest = load("collector")
ui = load("install-platform")


class PlatformTest(unittest.TestCase):
    start = (0, 100, 28_000_000)

    def test_fragmented_read_and_short_excursion(self):
        data = host.report(self.start, (800_000_000, 28_000_100, 28_000_000))
        with patch.object(guest.socket, "socket") as sock:
            sock.return_value.__enter__.return_value.recv.side_effect = [data[:5], data[5:]]
            psys = guest.platform_sample()
        rows = guest.project([], 1, "boot", platform=True, psys=psys)["sensors"]
        self.assertEqual({r["id"]: (r["value"], r["unit"]) for r in rows
                          if r["object"] == "platform"},
                         {"psys_w": (35, "W"), "pl1_w": (28, "W"), "pl1_pct": (125, "percent")})

    def test_missing_and_invalid_intervals(self):
        for sample in ((1_000_000_000, 50, 28_000_000), (1_000_000_000, 100, 28_000_000),
                       (3_000_000_000, 77_000_000, 28_000_000),
                       (1_000_000_000, 25_000_000, 35_000_000)):
            self.assertIsNone(host.report(self.start, sample))
        with patch.object(guest.socket, "socket") as sock:
            sock.return_value.__enter__.return_value.recv.side_effect = [b"PSY1", b""]
            self.assertIsNone(guest.platform_sample())
        rows = guest.project([], 1, "boot", platform=True)["sensors"]
        self.assertEqual([r["value"] for r in rows if r["object"] == "platform"], [None]*3)
        self.assertFalse(any(r["object"] == "platform"
                             for r in guest.project([], 1, "boot")["sensors"]))

    def test_only_extend_known_cpu_column(self):
        page = ('[Face-123][Sensors]\nhighPrioritySensorIds=["cpu/all/usage"]\n'
                '[page][row-0][column-0][section-0]\nface=Face-123\n'
                '[page][row-0][column-1]\n[Face-NvidiaRtx][Appearance]\nTitle=GPU\n')
        new = ui.migrate(page)
        self.assertIn("face=Face-PSys", new)
        self.assertTrue(new.endswith("[Face-NvidiaRtx][Appearance]\nTitle=GPU\n"))
        with self.assertRaises(ValueError):
            ui.migrate(new)
        with self.assertRaises(ValueError):
            ui.migrate(page.replace("cpu/all/usage", "memory/physical/used"))
