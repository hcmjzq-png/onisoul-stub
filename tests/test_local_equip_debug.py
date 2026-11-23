from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.auth import check
from app.business.local_equip_debug import API, NAMESPACE, LocalEquipDebug


class LocalEquipDebugTest(unittest.TestCase):
    def setUp(self):
        self.key = (NAMESPACE, "test")
        self.base = "equip_00001_01"
        self.skill = "eskill1_01001_01"
        self.params = {"baseId": self.base, "status": {"grade": "1", "level": "2", "atk": "250"},
                       "skills": {"6": {"id": self.skill, "learning": "2"}}}
        self.player = {"entity": {"created": True}, "equips": {}, "counters": {"equipCount": 0}}
        self.record = None
        tables = {"equip": {self.base: {"atkMin": 180, "defMin": 0, "intMin": 0}},
                  "item16": {"item16_0000001": {"category": "equip", "enable": True, "parameterId": self.base}},
                  "equipGrade": {"1": {"levelCap": 2}, "2": {"levelCap": 3}},
                  "equipLevel": {"1_1": {"exp": 0}, "1_2": {"exp": 31}},
                  "equipSkill": {self.skill: {}}}
        self.game = SimpleNamespace(catalog=SimpleNamespace(load=tables.__getitem__),
                                    _possession_limits=lambda player: {"equip": {"result": 2}})
        self.equipment = LocalEquipDebug(self.game)
        transaction = patch("app.business.local_equip_debug.state.atomic", self.atomic)
        transaction.start()
        self.addCleanup(transaction.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        self.assertEqual(player_ids, ("test",))
        self.assertEqual(shared_keys, (self.key,))
        unit = SimpleNamespace(players={"test": deepcopy(self.player)}, records={self.key: deepcopy(self.record)})
        yield unit
        self.player, self.record = unit.players["test"], unit.records[self.key]

    def test_default_and_custom_blueprints_follow_the_original_tables(self):
        initial = self.equipment.blueprint(self.base, {}, {})
        self.assertEqual((initial["grade"], initial["level"], initial["atk"], initial["def"], initial["int"]),
                         (1, 1, 180, 0, 0))
        custom = self.equipment.blueprint(self.base, self.params["status"], self.params["skills"])
        self.assertEqual((custom["level"], custom["exp"], custom["atk"]), (2, 31, 250))
        self.assertEqual(custom["skills"]["6"], {"id": self.skill, "learning": 2, "level": 1, "exp": 0, "visible": True})
        for change in ({"baseId": "not installed"}, {"status": {"level": "3"}}, {"skills": {"7": {}}}):
            with self.assertRaises(ValueError):
                self.equipment.create("test", {**self.params, **change})
        self.assertFalse(self.player["equips"])

    def test_retries_reuse_the_card_and_recall_preserves_other_equipment(self):
        self.player["equips"]["7"] = {"baseId": "original"}
        self.player["counters"]["equipCount"] = 1
        original = deepcopy(self.player)
        self.equipment.create("test", self.params)
        created = deepcopy(self.player)
        self.equipment.create("test", self.params)
        self.assertEqual(self.player, created)
        self.assertEqual(self.player["counters"]["equipCount"], 2)
        self.assertEqual(self.record["lastId"], 8)
        self.equipment.finish("test", remove=True)
        self.assertEqual(self.player, original)
        self.equipment.create("test", self.params)
        self.assertEqual(self.record["lastId"], 9)
        self.equipment.finish("test", remove=False)
        with self.assertRaisesRegex(ValueError, "装备栏已满"):
            self.equipment.create("test", self.params)

    def test_recall_refuses_protected_or_equipped_items(self):
        self.equipment.create("test", self.params)
        for field, value in (("protectedCards", {"equips": ["1"]}),
                             ("decks", {"attack": {"0": {"equip": {"1": "1"}}}})):
            self.player[field] = value
            with self.assertRaisesRegex(ValueError, "已保护或正在编队"):
                self.equipment.finish("test", remove=True)
            self.assertTrue(self.record["active"])
            self.assertIn("1", self.player["equips"])
            del self.player[field]
        self.player["equips"]["1"]["atk"] += 1
        with self.assertRaisesRegex(ValueError, "已变化"):
            self.equipment.finish("test", remove=True)

    def test_gates_the_native_wrapper_to_local_sessions(self):
        with patch("app.business.local_equip_debug.enabled", return_value=True):
            self.assertIsNone(check(API, {"playerId": "test"}))
            self.assertFalse(check(API, None)["succeeded"])
        with patch("app.business.local_equip_debug.enabled", return_value=False):
            self.assertFalse(check(API, {"playerId": "test"})["succeeded"])
