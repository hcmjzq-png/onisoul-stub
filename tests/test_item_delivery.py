from copy import deepcopy
import unittest

from app.business.decks import CHARACTER_DEBUG_HIGH_WATER
from app.business.gameplay import GameplayService
from app.business.item_delivery import EQUIP_HIGH_WATER
from tests import test_local_inventory_debug as inventory_tests


class GeneralInventoryDebugTests(unittest.TestCase):
    atomic = inventory_tests.InventoryDebugTests.atomic
    routes = inventory_tests.InventoryDebugTests.routes

    def setUp(self):
        inventory_tests.InventoryDebugTests.setUp(self)
        self.player.update(characters={"4": {"baseId": "existing"}}, equips={}, buildings={},
                           storedCharacters={"9": {"baseId": "stored"}}, tactics={},
                           counters={"characterCount": 1, "equipCount": 0, "buildingCount": 0, "nextBuildingId": 3})
        self.game._possession_limits = lambda _: {k: {"result": 10} for k in ("character", "equip", "building")}
        self.game._new_character = GameplayService._new_character.__get__(self.game)
        self.codes = {"character": "item01_0000101", "tactics": "item03_0000101", "draft": "item04_0200002",
                      "building": "item05_0200002", "ticket": "item06_0000101", "jewel": "item08_0101601",
                      "artifact": "item09_3000101", "product": "item10_0060001", "navigator": "item12_8000101",
                      "nearground": "item13_0000001", "farground": "item14_0000001",
                      "cannonShot": "item15_0000001", "equip": "item16_0000001"}
        self.bases = {"character": "chara", "tactics": "tactic", "draft": "draft2000002", "building": "farm",
                      "product": "product", "navigator": "navi", "cannonShot": "shot", "equip": "equip"}
        for category, code in self.codes.items():
            self.tables.setdefault(code[:6], {})[code] = {
                "enable": True, "category": category, "parameterId": self.bases.get(category, "none")}
        for category, base in self.bases.items():
            table = "cannon_shot" if category == "cannonShot" else category
            self.tables[table] = {base: {}}
        self.tables["character"]["chara"] = {"atk": 10, "def": 20, "int": 30, "voice": "voice"}
        self.tables["building"]["farm"] = {"durability": 100}
        self.tables["equip"]["equip"] = {"equipCode": 401, "rarity": 1,
            "atkMin": 1, "atkMax": 1, "defMin": 2, "defMax": 2, "intMin": 3, "intMax": 3}
        self.tables["equipSkillLot"] = {}
        self.tables["equipSkill"] = {"eskill1_01001_01": {"id": "eskill1_01001_01", "type": "battle",
            "rarity": 1, "inheritGrade": 1, "inheritClass": ["all"], "inheritConditions": [], "desc": "desc"}}
        self.tables["equipSkillMessage.json"] = {"desc": {"tw": "自身的攻击上升10%。"}}
        self.tables["equipGrade"] = {"1": {"levelCap": 1}}
        self.tables["equipLevel"] = {"1_1": {"exp": 0}}

    def test_mixed_categories_are_real_inventory_and_restore_except_retired_ids(self):
        before = deepcopy(self.player)
        quantities = {code: 2 for code in self.codes.values()}
        self.service.apply(self.player_id, quantities)
        self.assertEqual(set(self.player["characters"]), {"4", "10", "11"})
        self.assertEqual(self.player["equips"]["1"]["baseId"], "equip")
        self.assertEqual(self.player["buildings"]["3"]["deployedMapKey"], "none")
        self.assertEqual(self.player["tactics"], {"tactic": {"amount": 2}})
        self.assertEqual(self.player["items"][self.codes["draft"]], 2)
        after = deepcopy(self.player)
        self.service.apply(self.player_id, quantities)
        self.assertEqual(self.player, after)
        self.player["souls"]["purple"] += 1
        self.service.restore(self.player_id)
        before["souls"]["purple"] += 1
        before[CHARACTER_DEBUG_HIGH_WATER] = 11
        before[EQUIP_HIGH_WATER] = 2
        before["counters"]["nextBuildingId"] = 5
        self.assertEqual(self.player, before)

    def test_new_character_reference_blocks_entire_undo(self):
        self.service.apply(self.player_id, {self.codes["character"]: 1, self.codes["draft"]: 2})
        self.player["decks"] = {"avatar": {"id": 10}}
        before, receipt = deepcopy(self.player), deepcopy(self.record)
        with self.assertRaisesRegex(ValueError, "编队"):
            self.service.restore(self.player_id)
        self.assertEqual(self.player, before)
        self.assertEqual(self.record, receipt)

    def test_retired_instances_are_not_reused_by_the_next_batch(self):
        quantities = {self.codes[kind]: 1 for kind in ("character", "equip", "building")}
        self.service.apply(self.player_id, quantities)
        self.service.restore(self.player_id)
        self.service.apply(self.player_id, quantities)
        self.assertIn("11", self.player["characters"])
        self.assertIn("2", self.player["equips"])
        self.assertIn("4", self.player["buildings"])
        self.assertNotIn("10", self.player["characters"])
        self.assertNotIn("1", self.player["equips"])
        self.assertNotIn("3", self.player["buildings"])

    def test_capacity_failure_rolls_back_previous_draft_and_retirement_watermark(self):
        before = deepcopy(self.player)
        with self.assertRaisesRegex(ValueError, "capacity"):
            self.service.apply(self.player_id, {self.codes["draft"]: 2, self.codes["character"]: 10})
        self.assertEqual(self.player, before)
        self.assertIsNone(self.record)

    def test_normal_tactics_and_drafts_read_the_delivered_state(self):
        params = {self.codes["tactics"]: 3, self.codes["draft"]: 2}
        self.service.apply(self.player_id, params)
        game = GameplayService(catalog=self.game.catalog)
        self.assertEqual(game._draft_amounts(self.player), {"draft2000002": 2.0})
        with self.routes() as registry:
            self.assertEqual(registry.dispatch("common/getTactics", {}, {"playerId": self.player_id}),
                             (200, {"tactic": {"amount": 3}}))
        self.service.restore(self.player_id)
        self.assertEqual(game._draft_amounts(self.player), {})

    def test_disabled_definition_and_invalid_reference_reject_whole_batch(self):
        before = deepcopy(self.player)
        self.tables["item03"][self.codes["tactics"]]["parameterId"] = "missing"
        with self.assertRaisesRegex(ValueError, "reference"):
            self.service.apply(self.player_id, {self.codes["draft"]: 2, self.codes["tactics"]: 1})
        self.tables["item04"][self.codes["draft"]]["enable"] = False
        with self.assertRaisesRegex(ValueError, "disabled"):
            self.service.apply(self.player_id, {self.codes["draft"]: 2})
        self.assertEqual(self.player, before)
        self.assertIsNone(self.record)
