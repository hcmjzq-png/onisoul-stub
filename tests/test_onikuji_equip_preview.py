from copy import deepcopy
import unittest

from tools.build_onikuji_equip_client import enable_equip


class EquipPreviewTableTests(unittest.TestCase):
    def test_only_the_active_equip_switch_is_enabled(self):
        source = {"onoff_table": {
            "enable_type": {"open": "enable2"},
            "equip": {"enable1": False, "enable2": False},
            "Onikuji_B": {"enable1": True, "enable2": False},
        }}
        expected = deepcopy(source)
        expected["onoff_table"]["equip"]["enable2"] = True
        enable_equip(source)
        self.assertEqual(source, expected)
        enable_equip(source)
        self.assertEqual(source, expected)

    def test_malformed_gate_does_not_change_tables(self):
        source = {"onoff_table": {"enable_type": {"open": "enable1"}, "equip": {"enable1": 0}}}
        before = deepcopy(source)
        with self.assertRaises(ValueError):
            enable_equip(source)
        self.assertEqual(source, before)
