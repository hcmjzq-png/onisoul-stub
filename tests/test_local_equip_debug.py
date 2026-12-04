from tests.test_audit_batch1_errors_missions import failure_message
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.auth import check
from app import state
from app.business.gameplay import GameplayService
from app.business.local_compat.local_equip_debug import API, NAMESPACE, LocalEquipDebug, register
from app.business.player_services import PlayerServices
from app.business.registry import Registry


class LocalEquipDebugTest(unittest.TestCase):
    def setUp(self):
        self.key = (NAMESPACE, "test")
        self.base = "equip_00001_01"
        self.skill = "eskill1_01001_01"
        self.params = {"baseId": self.base, "status": {"grade": "1", "level": "2", "atk": "250"},
                       "skills": {"6": {"id": self.skill, "learning": "2"}}}
        self.player = {"entity": {"created": True}, "equips": {}, "counters": {"equipCount": 0}}
        self.record = None
        tables = {"equip": {self.base: {"equipCode": 401, "rarity": 1,
                                       "atkMin": 180, "atkMax": 180, "defMin": 0,
                                       "defMax": 0, "intMin": 0, "intMax": 0}},
                  "item16": {"item16_0000001": {"category": "equip", "enable": True, "parameterId": self.base}},
                  "equipGrade": {"1": {"levelCap": 2}, "2": {"levelCap": 3}},
                  "equipLevel": {"1_1": {"exp": 0}, "1_2": {"exp": 31}},
                  "equipSkillLot": {self.base: {"id": self.base, "id1a": self.skill,
                                               "rate1a": 100, "view1a": 1, "grade1a": 1}},
                  "equipSkill": {self.skill: {"id": self.skill, "type": "battle", "rarity": 1,
                                             "inheritGrade": 1, "inheritClass": ["all"],
                                             "inheritConditions": [], "desc": "desc"}},
                  "equipSkillMessage.json": {"desc": {"tw": "自身的攻击上升10%。"}}}
        self.game = SimpleNamespace(catalog=SimpleNamespace(load=tables.__getitem__),
                                    _possession_limits=lambda player: {"equip": {"result": 2}})
        self.equipment = LocalEquipDebug(self.game)
        transaction = patch("app.business.local_compat.local_card_debug.state.atomic", self.atomic)
        transaction.start()
        self.addCleanup(transaction.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        self.assertEqual(player_ids, ("test",))
        self.assertEqual(shared_keys, (self.key,))
        unit = SimpleNamespace(players={"test": deepcopy(self.player)}, records={self.key: deepcopy(self.record)})
        yield unit
        self.player, self.record = unit.players["test"], unit.records[self.key]

    @contextmanager
    def routes(self):
        """Use the real registration, guards and normal inventory projection."""
        game = GameplayService(catalog=self.game.catalog, load_state=lambda _: {})

        def load(player_id):
            self.assertEqual(player_id, "test")
            return deepcopy(self.player), False

        with (patch("app.business.local_compat.local_card_debug.environment.identity", return_value={"environment": "local-test"}),
              patch.object(game, "_load", side_effect=load),
              patch.object(game, "_save", side_effect=AssertionError("inventory read must not write")),
              patch.object(game, "_possession_limits", side_effect=self.game._possession_limits)):
            registry = Registry()
            register(registry, game)
            PlayerServices(game).register(registry)
            yield registry

    def test_native_default_request_is_committed_and_read_as_a_bare_inventory_map(self):
        # PC DebugMakeEquipMenu default button, captured 2026-11-24.
        params = {"baseId": self.base, "status": {}, "skills": {}}
        self.record = {"_revision": 4, "active": False, "lastId": 2}
        session = {"playerId": "test"}
        with self.routes() as registry:
            status, ack = registry.dispatch(API, params, session)
            self.assertEqual(status, 200)
            self.assertEqual(set(ack), {"succeeded", "now"})
            self.assertIs(ack["succeeded"], True)
            self.assertIsInstance(ack["now"], float)
            status, inventory = registry.dispatch("common/getEquips", {}, session)
            self.assertEqual(status, 200)
            self.assertEqual(inventory, {"3": self.record["equipment"]})
            self.assertEqual((inventory["3"]["grade"], inventory["3"]["level"], inventory["3"]["atk"],
                              inventory["3"]["def"], inventory["3"]["int"]), (1, 1, 180, 0, 0))
            self.assertEqual(inventory["3"]["skills"]["1"]["id"], self.skill)
            self.assertEqual(self.player["counters"]["equipCount"], 1)
            self.equipment.finish("test", remove=True)
            self.assertEqual(registry.dispatch("common/getEquips", {}, session), (200, {}))
            self.assertEqual(self.player["counters"]["equipCount"], 0)
            self.assertFalse(self.record["active"])
            self.assertEqual(self.record["lastId"], 3)

    def test_registered_native_request_rejects_missing_session_and_nonlocal_environment(self):
        original = deepcopy(self.player)
        with self.routes() as registry:
            _, denied = registry.dispatch(API, self.params, None)
            self.assertIs(denied["succeeded"], False)
            with patch("app.business.local_compat.local_card_debug.environment.identity", return_value={"environment": "cloud"}):
                _, denied = registry.dispatch(API, self.params, {"playerId": "test"})
                self.assertIs(denied["succeeded"], False)
        self.assertEqual(self.player, original)
        self.assertIsNone(self.record)

    def test_commit_conflict_returns_failure_without_a_card_or_receipt(self):
        original = deepcopy(self.player)

        @contextmanager
        def conflict(**keys):
            with self.atomic(**keys) as unit:
                yield unit
                raise state.StateConflictError("concurrent save")

        with self.routes() as registry, patch("app.business.local_compat.local_card_debug.state.atomic", conflict):
            status, body = registry.dispatch(API, self.params, {"playerId": "test"})
        self.assertEqual(status, 200)
        self.assertIs(body["succeeded"], False)
        self.assertIn("retry", failure_message(self, body))
        self.assertEqual(self.player, original)
        self.assertIsNone(self.record)

    def test_recall_preserves_changes_to_other_cards_resources_and_decks(self):
        self.equipment.create("test", self.params)
        instance = str(self.record["lastId"])
        self.player["equips"]["19"] = {"baseId": "another-request"}
        self.player["counters"].update(equipCount=2, characterCount=7)
        self.player["resources"] = {"gold": {"amount": 1234}}
        self.player["characters"] = {"7": {"baseId": "original-character"}}
        self.player["protectedCards"] = {"equips": ["19"]}
        self.player["decks"] = {"attack": {"0": {"equip": {"1": "19"}}}}
        expected = deepcopy(self.player)
        expected["equips"].pop(instance)
        expected["counters"]["equipCount"] = 1
        self.equipment.finish("test", remove=True)
        self.assertEqual(self.player, expected)
        self.assertFalse(self.record["active"])

    def test_a_fresh_handler_does_not_reuse_a_recalled_instance_number(self):
        self.record = {"_revision": 4, "active": False, "lastId": 2}
        params = {"baseId": self.base, "status": {}, "skills": {}}
        self.equipment.create("test", params)
        self.assertEqual(self.record["lastId"], 3)
        self.equipment.finish("test", remove=True)
        fresh = LocalEquipDebug(self.game)
        fresh.create("test", params)
        self.assertEqual(set(self.player["equips"]), {"4"})
        self.assertEqual(self.record["lastId"], 4)
        self.assertEqual(self.player["counters"]["equipCount"], 1)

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
        original["localEquipDebugHighWater"] = 8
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
        with patch("app.business.local_compat.local_equip_debug.enabled", return_value=True):
            self.assertIsNone(check(API, {"playerId": "test"}))
            self.assertFalse(check(API, None)["succeeded"])
        with patch("app.business.local_compat.local_equip_debug.enabled", return_value=False):
            self.assertFalse(check(API, {"playerId": "test"})["succeeded"])
