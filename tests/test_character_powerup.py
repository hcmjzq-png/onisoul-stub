"""Original table samples, normal registration and strengthening transactions."""
from __future__ import annotations
from tests.test_audit_batch1_errors_missions import assert_failure

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest
from unittest.mock import patch

from app import state
from app.business.character_powerup import API
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER, KINDS, character_wire
from app.business.gameplay import GameplayService
from app.business.item_delivery import ItemDelivery
from app.business.registry import Registry
from app.tables import MissingTableError, TableCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState

FIXTURES = Path(__file__).parent / "fixtures"
SMALL = "chara1_00003_01"  # Oni, materialPoint=12.
BASE = "chara1_00001_01"  # Oni, 1250 each stat, materialPoint=500.
HUMAN = "chara1_00006_01"  # Human, materialPoint=60.


class PowerUpCatalog(TableCatalog):
    def __init__(self):
        directory = FIXTURES / "gameplay/tables"
        super().__init__(directory, directory / "table_list.tsv")
        directory = FIXTURES / "character_powerup"
        self.samples = {name: json.loads((directory / f"{name}.json").read_text(encoding="utf8"))[name]
                        for name in ("character", "characterLevel", "characterGrade", "eventCoef", "item01")}
        self.missing = None

    def load(self, name):
        if name == self.missing:
            raise MissingTableError(name)
        if name in self.samples:
            if name in ("character", "item01"):
                return {**super().load(name), **self.samples[name]}
            return self.samples[name]
        return super().load(name)


class CharacterPowerUpTests(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions, self.catalog = MemoryState(), MemorySessions(), PowerUpCatalog()
        self.reload()
        self.session, _ = self.service._issue_login("character-powerup")
        self.service.create_player(dict(username="powerup", countryId="country01",
                                        navigatorId="navi8000101", colorIndex="color1"), self.session)
        player = self.saved()
        for key, base in (("80", BASE), ("90", SMALL), ("91", SMALL)):
            player["characters"][key] = self.service._new_character(base, self.catalog.load("character")[base])
        player["counters"]["characterCount"] = len(player["characters"])
        self.save(player)

    def reload(self):
        self.service = GameplayService(catalog=self.catalog, load_state=self.states.load,
                                       save_state=self.states.save, session_store=self.sessions)
        self.registry = self.service.register(Registry()).register_contract_defaults()

    def saved(self):
        return self.states.load(self.session["playerId"])

    def save(self, player):
        self.states.save(player, self.session["playerId"])

    def call(self, materials=None, **changes):
        params = dict(baseId=80, materialIds=[90] if materials is None else materials, itemId="empty")
        params.update(changes)
        with patch("app.business.growth_rules.randbelow", return_value=0):
            status, result = self.registry.dispatch(API, params, self.session)
        self.assertEqual(status, 200, result)
        return result

    def reject_unchanged(self, materials=None, **changes):
        before = self.saved()
        assert_failure(self, self.call(materials, **changes))
        self.assertEqual(self.saved(), before)

    def test_normal_callback_without_level_then_separate_new_intent(self):
        before = self.saved()
        result = self.call()
        self.assertNotIn("errorReason", result)
        self.assertEqual(result["usedIds"], {"0": 90.0})
        self.assertEqual(result["usedResources"], {"gold": 20.0})
        self.assertEqual(result["addExp"], 18.0)
        self.assertEqual(result["powerUpRank"], 1.0)
        self.assertEqual(result["addLevel"], 0.0)
        self.assertEqual(result["addParams"], {"atk": 0.0, "def": 0.0, "int": 0.0})
        self.assertEqual(result["characterData"], character_wire(self.saved()["characters"]["80"]))
        self.assertEqual(result["characterData"]["exp"], 18.0)
        self.assertEqual(self.saved()["resources"]["gold"]["amount"],
                         before["resources"]["gold"]["amount"] - 20)
        self.reject_unchanged()
        self.reload()
        self.session, _ = self.service._issue_login("character-powerup")
        self.reject_unchanged()
        result = self.call([91])
        self.assertEqual(result["characterData"]["level"], 2.0)
        self.assertEqual(result["characterData"]["exp"], 5.0)
        self.assertEqual(result["addParams"], {"atk": 40.0, "def": 40.0, "int": 40.0})
        _, cards = self.registry.dispatch("common/getCharacters", {}, self.session)
        self.assertEqual(cards["80"], result["characterData"])
        self.assertNotIn("90", cards)
        self.assertNotIn("91", cards)

    def test_eight_materials_and_exact_batch_cost(self):
        player = self.saved()
        for key in range(90, 98):
            player["characters"][str(key)] = copy.deepcopy(player["characters"]["90"])
        self.save(player)
        result = self.call(list(range(90, 98)))
        self.assertNotIn("errorReason", result)
        self.assertEqual(result["usedResources"], {"gold": 160.0})
        self.assertEqual(result["addExp"], 144.0)
        self.assertEqual(result["characterData"]["level"], 5.0)
        self.assertEqual(result["characterData"]["exp"], 4.0)

    def test_cross_attribute_material_has_no_one_point_five_bonus(self):
        player = self.saved()
        player["characters"]["90"] = self.service._new_character(HUMAN, self.catalog.load("character")[HUMAN])
        self.save(player)
        result = self.call()
        self.assertEqual(result["addExp"], 60.0)
        self.assertEqual(result["characterData"]["level"], 2.0)
        self.assertEqual(result["characterData"]["exp"], 29.0)

    def test_multiple_levels_preserve_skill_stones_grade_and_existing_stats(self):
        player = self.saved()
        target = player["characters"]["80"]
        target.update(atk=1350.0, atkAdd=100.0, combinedPoint=77.0)
        target["skills"] = {"0": {"id": "skill0000001", "learning": 1.0, "level": 3.0,
                                   "exp": 9.0, "visible": True}}
        player["characters"]["90"] = self.service._new_character(BASE, self.catalog.load("character")[BASE])
        self.save(player)
        result = self.call()
        self.assertEqual(result["addExp"], 750.0)
        self.assertEqual(result["addLevel"], 12.0)
        self.assertEqual(result["addParams"], {"atk": 480.0, "def": 480.0, "int": 480.0})
        after = result["characterData"]
        self.assertEqual((after["level"], after["exp"], after["atk"]), (13.0, 18.0, 1830.0))
        for field in ("atkAdd", "grade", "combinedPoint", "skills", "voice", "purchasedVoiceId"):
            self.assertEqual(after[field], character_wire(target)[field])

    def test_levelled_material_points_and_single_truncation(self):
        player = self.saved()
        player["characters"]["90"].update(level=2.0, exp=0.0)
        self.save(player)
        result = self.call()
        self.assertEqual(result["addExp"], 40.0)  # (15 + 12) * 1.5 -> 40.5 -> 40.
        self.assertEqual(result["characterData"]["exp"], 9.0)

    def test_grade_two_material_uses_grade_two_table_row(self):
        player = self.saved()
        player["characters"]["90"]["grade"] = 2.0
        self.save(player)
        result = self.call()
        self.assertEqual(result["addExp"], 7804.0)  # (5191 + 12) * 1.5, truncated once.
        self.assertEqual((result["characterData"]["level"], result["characterData"]["exp"]), (45.0, 153.0))

    def test_grade_two_base_uses_its_own_cost_exp_and_stat_growth(self):
        player = self.saved()
        player["characters"]["80"]["grade"] = 2.0
        player["characters"]["90"] = self.service._new_character(BASE, self.catalog.load("character")[BASE])
        self.save(player)
        result = self.call()
        self.assertEqual(result["usedResources"], {"gold": 342.0})
        self.assertEqual((result["characterData"]["level"], result["characterData"]["exp"]), (2.0, 372.0))
        self.assertEqual(result["addParams"], {"atk": 20.0, "def": 20.0, "int": 20.0})

    def test_special_materials_and_special_base_cards_are_rejected(self):
        original = self.saved()
        special = {value["characterCode"]: key for key, value in self.catalog.load("character").items()
                   if value.get("characterCode") in (60000, 60001, 65535)}
        for code in (60000, 60001, 65535):
            player = copy.deepcopy(original)
            player["characters"]["80"]["baseId"] = special[code]
            self.save(player)
            self.reject_unchanged()
        for code in (60001, 65535):
            player = copy.deepcopy(original)
            player["characters"]["90"]["baseId"] = special[code]
            self.save(player)
            self.reject_unchanged()

    def test_late_growth_table_error_keeps_all_gold_and_materials(self):
        player = self.saved()
        player["characters"]["90"] = self.service._new_character(BASE, self.catalog.load("character")[BASE])
        self.save(player)
        self.catalog.samples["characterLevel"].pop("1_6")
        self.reject_unchanged()

    def test_cap_no_extra_growth_and_next_request_rejected(self):
        player = self.saved()
        player["characters"]["80"].update(level=49.0, exp=0.0)
        player["characters"]["90"]["grade"] = 2.0
        self.save(player)
        result = self.call()
        self.assertEqual(result["characterData"]["level"], 50.0)
        self.assertEqual(result["characterData"]["exp"], 0.0)
        self.assertEqual(result["addParams"], {"atk": 40.0, "def": 40.0, "int": 40.0})
        self.reject_unchanged([91])

    def test_protected_avatar_and_every_deck_page_cannot_be_material(self):
        original = self.saved()
        for kind in KINDS:
            player = copy.deepcopy(original)
            player["decks"][kind]["1"] = {"ids": {"0": "90"}, "equip": {}, "tactics": {}}
            self.save(player)
            self.reject_unchanged()
        player = copy.deepcopy(original)
        player["decks"]["avatar"]["id"] = "90"
        self.save(player)
        self.reject_unchanged()
        player = copy.deepcopy(original)
        player["protectedCards"] = {"characters": ["90"]}
        self.save(player)
        self.reject_unchanged()

    def test_base_in_deck_or_protected_is_upgraded_without_consuming_references(self):
        player = self.saved()
        player["decks"]["attack"]["0"]["ids"]["0"] = "80"
        player["protectedCards"] = {"characters": ["80"]}
        self.save(player)
        self.assertNotIn("errorReason", self.call())
        self.assertEqual(self.saved()["decks"], player["decks"])
        self.assertEqual(self.saved()["protectedCards"], player["protectedCards"])

    def test_invalid_or_foreign_request_is_atomic(self):
        for ids in ([], [90, "090"], [80], [True], [90.5], [999], "90", list(range(90, 99))):
            self.reject_unchanged(ids)
        for changes in ({"baseId": BASE}, {"baseId": 999}, {"itemId": "potion0000001"},
                        {"cost": 0}, {"baseId": True}, {"itemId": None}):
            self.reject_unchanged(**changes)
        player = self.saved()
        player["resources"]["gold"]["amount"] = 19
        self.save(player)
        self.reject_unchanged()

    def test_stored_or_duplicate_inventory_identity_is_rejected(self):
        player = self.saved()
        player.setdefault("storedCharacters", {})["90"] = player["characters"]["90"]
        self.save(player)
        self.reject_unchanged()
        del player["characters"]["90"]
        self.save(player)
        self.reject_unchanged()

    def test_missing_table_row_or_nonordinary_campaign_is_not_empty_success(self):
        for table in ("character", "characterGrade", "characterLevel", "eventCoef"):
            self.catalog.missing = table
            self.reject_unchanged()
        self.catalog.missing = None
        row = self.catalog.samples["characterLevel"].pop("1_2")
        self.reject_unchanged()
        self.catalog.samples["characterLevel"]["1_2"] = row
        self.catalog.samples["eventCoef"]["power_up_exp_coef"]["value"] = 2
        self.reject_unchanged()

    def test_two_requests_contending_for_one_material_commit_only_once(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.call(), range(2)))
        self.assertEqual(sum(body.get('succeeded') is not False for body in results), 1)
        self.assertEqual(self.saved()["characters"]["80"]["exp"], 18.0)
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], 4980)

    def test_save_conflict_cannot_spend_or_consume_and_can_retry(self):
        before = self.saved()
        self.service.save_state = lambda *args: (_ for _ in ()).throw(state.StateConflictError("conflict"))
        assert_failure(self, self.call())
        self.assertEqual(self.saved(), before)
        self.service.save_state = self.states.save
        self.assertNotIn("errorReason", self.call())

    def test_highest_consumed_id_not_reused_by_tutorial_or_general_delivery(self):
        self.assertNotIn("errorReason", self.call([90, 91]))
        player = self.saved()
        self.assertEqual(player[CHARACTER_DEBUG_HIGH_WATER], 91)
        items = self.catalog.load("item01")
        item = next(key for key, value in items.items() if value.get("category") == "character"
                    and value.get("enable") is True)
        self.service._grant_tutorial_cards(player, {item: 1})
        self.assertIn("92", player["characters"])
        ItemDelivery(self.service).instances(player, "character", SMALL, 1)
        self.assertIn("93", player["characters"])
        self.save(player)
        self.reject_unchanged([90, 91])

    def test_other_player_material_ids_are_not_owned_by_this_session(self):
        session, _ = self.service._issue_login("other-owner")
        self.service.create_player(dict(username="other", countryId="country01",
                                        navigatorId="navi8000101", colorIndex="color1"), session)
        other_before = self.states.load(session["playerId"])
        status, body = self.registry.dispatch(API, dict(baseId=80, materialIds=[90], itemId="empty"), session)
        self.assertEqual(status, 200)
        assert_failure(self, body)
        self.assertEqual(self.states.load(session["playerId"]), other_before)


if __name__ == "__main__":
    unittest.main()
