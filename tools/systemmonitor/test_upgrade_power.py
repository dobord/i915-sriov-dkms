# SPDX-License-Identifier: MIT
import importlib.util
from pathlib import Path
import unittest

spec = importlib.util.spec_from_file_location("upgrade", Path(__file__).with_name("upgrade-power.py"))
upgrade = importlib.util.module_from_spec(spec)
spec.loader.exec_module(upgrade)


class PowerMigrationTests(unittest.TestCase):
    def test_existing_overview_keeps_unrelated_card(self):
        other = '[Face-Other][Sensors]\nhighPrioritySensorIds=["gpu/gpu3/power"]\n'
        page = ('[Face-IntelArc][Sensors]\n'
                'highPrioritySensorIds=["intel_sriov/gt0/caps_enabled_vfs"]\n'
                '[Face-IntelArc][SensorLabels]\n'
                'intel_sriov/gt0/caps_enabled_vfs=VFs\n' + other)
        new = upgrade.migrate_page(page, True)
        self.assertTrue(new.endswith(other))
        self.assertIn('["intel_sriov/gpu/power_w", "intel_sriov/gt0/caps_enabled_vfs"]', new)
        with self.assertRaises(ValueError):
            upgrade.migrate_page(new, True)

    def test_detail_replaces_unsupported_entry(self):
        page = ('[Face-Intel-1-0][Sensors]\n'
                'highPrioritySensorIds=["intel_sriov/bridge/status", "intel_sriov/info/notice"]\n'
                '[Face-Intel-1-0][SensorLabels]\nintel_sriov/info/notice=Notice\n'
                '[Face-Intel-5-0][Sensors]\n'
                'highPrioritySensorIds=["intel_sriov/info/power_w", "intel_sriov/info/temperature_c"]\n'
                '[Face-Intel-5-0][SensorLabels]\nintel_sriov/info/power_w=Power\n')
        new = upgrade.migrate_page(page, False)
        self.assertNotIn(upgrade.OLD, new)
        self.assertIn('["intel_sriov/info/temperature_c"]', new)
        self.assertIn('["intel_sriov/bridge/status", "intel_sriov/gpu/power_w",', new)
        with self.assertRaises(ValueError):
            upgrade.migrate_page(page.replace("info/notice", "info/other"), False)
