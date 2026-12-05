"""Evolution wire contract, actual grade table odds, costs and atomic failure."""
from __future__ import annotations
from tests.test_audit_batch1_errors_missions import assert_failure

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest
from unittest.mock import patch

from app import state
from app.business import character_collection
from app.business.character_evolution import API
from app.business.character_items import USE
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER, KINDS, character_wire
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from tests.test_character_powerup import BASE, SMALL, PowerUpCatalog
from tests.test_research331_c_items import ItemCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState

SKILL = "skill1_04001_01"


class EvolutionCatalog(PowerUpCatalog):
    def __init__(self):
        super().__init__()
        rows = json.loads((Path(__file__).parent / "fixtures/character_evolution/tables.json").read_text(encoding="utf8"))
        for name, data in rows.items():
            self.samples.setdefault(name, {}).update(data)


class CharacterEvolutionTests(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions, self.catalog = MemoryState(), MemorySessions(), EvolutionCatalog()
        self.reload()
        self.session, _ = self.service._issue_login("evolution")
        self.service.create_player(dict(username="evolve", countryId="country01",
                                        navigatorId="navi8000101", colorIndex="color1"), self.session)
        player = self.saved()
        for key in ("80", "90", "91"):
            player["characters"][key] = self.service._new_character(BASE, self.catalog.load("character")[BASE])
        player["characters"]["80"].update({"level": 50.0, "atk": 3210.0, "def": 3210.0, "int": 3210.0})
        player["resources"]["gold"]["amount"] = 100000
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

    def call(self, **changes):
        params = dict(baseId=80, materialId=90, itemId="empty")
        params.update(changes)
        status, result = self.registry.dispatch(API, params, self.session)
        self.assertEqual(status, 200, result)
        return result

    def reject(self, **changes):
        before = self.saved()
        assert_failure(self, self.call(**changes))
        self.assertEqual(self.saved(), before)

    def grade_two(self):
        player = self.saved()
        player["characters"]["80"].update(grade=2.0, level=60.0)
        self.save(player)

    def test_grade_one_success_cost_consumption_full_snapshot_and_reload(self):
        before = self.saved()
        result = self.call()
        self.assertEqual(result["result"], "succeeded")
        self.assertEqual(result["usedId"], 90.0)
        self.assertEqual(result["usedResources"], {"gold": 10000.0})
        self.assertEqual(result["grade"], 2.0)
        self.assertEqual(result["learningSkills"], {})
        after = self.saved()
        self.assertEqual(after[character_collection.HISTORY][BASE], 2)
        self.assertEqual(after["resources"]["gold"]["amount"], 90000)
        self.assertNotIn("90", after["characters"])
        self.assertEqual(after["counters"]["characterCount"], len(after["characters"]))
        self.assertEqual(result["characterData"], character_wire(after["characters"]["80"]))
        self.assertEqual((result["characterData"]["grade"], result["characterData"]["level"],
                          result["characterData"]["exp"]), (2.0, 1.0, 0.0))
        previous_wire = character_wire(before["characters"]["80"])
        for key in previous_wire.keys() - {"grade", "level", "exp"}:
            self.assertEqual(result["characterData"][key], previous_wire[key])
        self.reload()
        self.session, _ = self.service._issue_login("evolution")
        _, cards = self.registry.dispatch("common/getCharacters", {}, self.session)
        self.assertEqual(cards["80"], result["characterData"])
        _, album = self.registry.dispatch(character_collection.API, {}, self.session)
        self.assertEqual(album["101"], 2)
        self.reject()

    def test_75_percent_success_boundary_74_succeeds_75_fails(self):
        for draw, expected in ((74, "succeeded"), (75, "failed")):
            self.setUp()
            self.grade_two()
            before = self.saved()
            with patch("app.business.character_evolution.randbelow", return_value=draw) as rng:
                result = self.call()
                rng.assert_called_once_with(100)
            self.assertEqual(result["result"], expected)
            self.assertEqual(result["usedResources"], {"gold": 30000.0})
            self.assertNotIn("90", self.saved()["characters"])
            self.assertEqual(self.saved()["resources"]["gold"]["amount"], 70000)
            if expected == "failed":
                self.assertEqual(result["characterData"], character_wire(before["characters"]["80"]))
                self.assertEqual(result["grade"], 2.0)
                self.assertLess(self.saved()[character_collection.HISTORY][BASE], 3)
            else:
                self.assertEqual(result["grade"], 3.0)
                self.assertEqual(result["characterData"]["level"], 1.0)
                self.assertEqual(self.saved()[character_collection.HISTORY][BASE], 3)

    def test_evolution_keeps_stone_bonuses_and_opens_the_new_cap(self):
        self.catalog.samples["potion"] = ItemCatalog().load("potion")
        stone = "potion0000420"
        item = self.catalog.load("potion")[stone]["itemID"]
        levels = self.catalog.load("characterLevel")
        old_cap, new_cap = levels["1_50"]["cap"], levels["2_1"]["cap"]
        player = self.saved()
        bonuses = {"atk": 5, "def": 10, "int": 15}
        for stat, bonus in bonuses.items():
            player["characters"]["80"][stat] = old_cap
            player["characters"]["80"][stat + "Add"] = bonus
        player["items"][item] = 5
        self.save(player)

        params = {"characterId": 80, "potionId": stone, "count": 5}
        before = self.saved()
        _, refused = self.registry.dispatch(USE, params, self.session)
        assert_failure(self, refused)
        self.assertEqual(self.saved(), before)

        evolved = self.call()
        self.assertEqual(evolved["result"], "succeeded")
        for stat, bonus in bonuses.items():
            self.assertEqual((evolved["characterData"][stat], evolved["characterData"][stat + "Add"]),
                             (old_cap, bonus))

        status, result = self.registry.dispatch(USE, params, self.session)
        self.assertEqual(status, 200)
        self.assertEqual(result["potion"], {stone: {"amount": 1.0}})
        for stat, bonus in bonuses.items():
            self.assertEqual((result["character"][stat], result["character"][stat + "Add"]),
                             (new_cap, bonus + new_cap - old_cap))
        self.assertEqual(result["character"], character_wire(self.saved()["characters"]["80"]))

    def test_campaign_charges_one_tenth_on_success_and_failure(self):
        for draw, outcome in ((74, "succeeded"), (75, "failed")):
            with self.subTest(outcome=outcome):
                self.setUp()
                self.grade_two()
                self.catalog.samples["eventCoef"]["grade_up_cost_coef"]["value"] = 0.1
                self.catalog.samples["characterGrade"]["2"]["cost"] = 30_009
                player = self.saved()
                player["resources"]["gold"]["amount"] = 2_999
                self.save(player)
                with patch("app.business.character_evolution.randbelow", return_value=draw) as rng:
                    self.reject()
                    rng.assert_not_called()
                    player["resources"]["gold"]["amount"] = 3_000
                    self.save(player)
                    result = self.call()
                    rng.assert_called_once_with(100)
                self.assertEqual(result["result"], outcome)
                self.assertEqual(result["usedResources"], {"gold": 3_000.0})
                self.assertEqual(self.saved()["resources"]["gold"]["amount"], 0)
                self.assertNotIn("90", self.saved()["characters"])
                self.reject()

    def test_campaign_cost_rejects_unsupported_coefficients_before_draw(self):
        self.grade_two()
        event_cost = self.catalog.samples["eventCoef"]["grade_up_cost_coef"]
        for value in (0.5, 0, True, "0.1", None):
            with self.subTest(value=value), patch("app.business.character_evolution.randbelow") as rng:
                event_cost["value"] = value
                self.reject()
                rng.assert_not_called()

    def test_failed_outcome_cannot_be_rerolled_after_restart(self):
        self.grade_two()
        with patch("app.business.character_evolution.randbelow", return_value=99):
            result = self.call()
        self.assertEqual(result["result"], "failed")
        self.reload()
        self.session, _ = self.service._issue_login("evolution")
        with patch("app.business.character_evolution.randbelow") as rng:
            self.reject()
            rng.assert_not_called()
        # A different owned material is a new legitimate attempt.
        with patch("app.business.character_evolution.randbelow", return_value=0):
            self.assertEqual(self.call(materialId=91)["result"], "succeeded")

    def test_saved_skill_awakens_without_replacing_inherited_skills_or_stones(self):
        player = self.saved()
        card = player["characters"]["80"]
        card.update(atk=3310.0, atkAdd=100.0, combinedPoint=72.0)
        card["skills"] = {
            "0": {"id": SKILL, "learning": 1.0, "level": 3.0, "exp": 5.0, "visible": True},
            "1": {"id": "skill1_04006_01", "learning": 2.0, "level": 2.0, "exp": 7.0, "visible": True},
            "2": {"id": SKILL, "learning": 4.0, "level": 1.0, "exp": 0.0, "visible": True}}
        self.save(player)
        result = self.call()
        self.assertEqual(result["learningSkills"], {"1": card["skills"]["1"]})
        self.assertEqual(result["characterData"]["skills"], character_wire(card)["skills"])
        self.assertEqual((result["characterData"]["atk"], result["characterData"]["atkAdd"],
                          result["characterData"]["combinedPoint"]), (3310.0, 100.0, 72.0))

    def test_failure_neither_awakens_nor_modifies_skills(self):
        self.grade_two()
        player = self.saved()
        player["characters"]["80"]["skills"] = {"1": {"id": SKILL, "learning": 3.0,
            "level": 1.0, "exp": 0.0, "visible": True}}
        self.save(player)
        with patch("app.business.character_evolution.randbelow", return_value=99):
            result = self.call()
        self.assertEqual(result["learningSkills"], {})
        self.assertEqual(result["characterData"], character_wire(player["characters"]["80"]))

    def test_same_grade_material_and_wildcard_use_the_material_grade(self):
        self.grade_two()
        player = self.saved()
        player["characters"]["90"]["grade"] = 2.0
        self.save(player)
        with patch("app.business.character_evolution.randbelow") as rng:
            self.assertEqual(self.call()["result"], "succeeded")
            rng.assert_not_called()
        self.setUp()
        player = self.saved()
        wild = next(k for k, v in self.catalog.load("character").items() if v.get("characterCode") == 65535)
        player["characters"]["90"]["baseId"] = wild
        self.save(player)
        self.assertEqual(self.call()["result"], "succeeded")

    def test_invalid_request_is_atomic_and_does_not_draw(self):
        invalid = ({"baseId": 90}, {"materialId": 80}, {"materialId": True}, {"materialId": 90.5},
                   {"materialId": 999}, {"baseId": BASE}, {"itemId": "potion0000304"},
                   {"materialIds": [90]}, {"cost": 0})
        with patch("app.business.character_evolution.randbelow") as rng:
            for params in invalid:
                self.reject(**params)
            rng.assert_not_called()

    def test_wrong_character_or_nonmax_base_is_atomic(self):
        original = self.saved()
        player = copy.deepcopy(original)
        player["characters"]["90"]["baseId"] = SMALL
        self.save(player)
        self.reject()
        player = copy.deepcopy(original)
        player["characters"]["80"]["level"] = 49.0
        self.save(player)
        self.reject()

    def test_max_grade_is_not_silently_turned_into_reincarnation(self):
        with patch("app.business.character_evolution.randbelow") as rng:
            for grade in (7, 8, 9, 10):
                with self.subTest(grade=grade):
                    player = self.saved()
                    player["characters"]["80"].update(grade=float(grade), level=100.0)
                    self.save(player)
                    result = self.call()
                    assert_failure(self, result)
                    self.assertIn("最高开放至 G7", result["message"])
                    self.assertEqual(self.saved(), player)
            rng.assert_not_called()

    def test_g4_through_g7_charges_original_costs_and_records_album_history(self):
        player = self.saved()
        player["resources"]["gold"]["amount"] = 1_300_000
        self.save(player)
        transitions = ((4, 80, 300_000), (5, 90, 400_000), (6, 100, 600_000))
        remaining = 1_300_000
        for grade, cap, cost in transitions:
            with self.subTest(grade=grade):
                player = self.saved()
                player["characters"]["80"].update(grade=float(grade), level=float(cap))
                player["characters"]["90"] = self.service._new_character(BASE, self.catalog.load("character")[BASE])
                self.save(player)
                # Same-variant G1 material uses the original fixed odds of 35%, 20%, 10%.
                with patch("app.business.character_evolution.randbelow", return_value={4: 34, 5: 19, 6: 9}[grade]):
                    result = self.call()
                self.assertEqual(result["result"], "succeeded")
                self.assertEqual(result["usedResources"], {"gold": float(cost)})
                self.assertEqual((result["grade"], result["characterData"]["level"]), (grade + 1, 1))
                remaining -= cost
                saved = self.saved()
                self.assertEqual(saved["resources"]["gold"]["amount"], remaining)
                self.assertNotIn("90", saved["characters"])
                _, album = self.registry.dispatch(character_collection.API, {}, self.session)
                self.assertEqual(album["101"], grade + 1)

        self.reload()
        self.session, _ = self.service._issue_login("evolution")
        _, cards = self.registry.dispatch("common/getCharacters", {}, self.session)
        _, album = self.registry.dispatch(character_collection.API, {}, self.session)
        self.assertEqual((cards["80"]["grade"], album["101"]), (7, 7))

    def test_g6_original_odds_boundary_still_charges_and_cannot_raise_album(self):
        player = self.saved()
        player["characters"]["80"].update(grade=6.0, level=100.0)
        player["resources"]["gold"]["amount"] = 600_000
        self.save(player)
        with patch("app.business.character_evolution.randbelow", return_value=10):
            result = self.call()
        self.assertEqual((result["result"], result["grade"]), ("failed", 6))
        self.assertEqual(result["usedResources"], {"gold": 600_000.0})
        self.assertNotIn("90", self.saved()["characters"])
        _, album = self.registry.dispatch(character_collection.API, {}, self.session)
        self.assertEqual(album["101"], 6)

    def test_g4_numbered_wildcard_uses_its_tier_even_in_a_g1_save(self):
        player = self.saved()
        player["characters"]["80"].update(grade=4.0, level=80.0)
        wildcard = next(key for key, row in self.catalog.load("character").items()
                        if row.get("characterCode") == 65535)
        player["characters"]["90"].update(baseId=wildcard, grade=1.0)
        player["resources"]["gold"]["amount"] = 300_000
        self.save(player)
        # Original item message marks this offering as tier II, whose odds are 50% at G4.
        with patch("app.business.character_evolution.randbelow", return_value=49):
            result = self.call()
        self.assertEqual((result["result"], result["grade"]), ("succeeded", 5))
        self.assertNotIn("90", self.saved()["characters"])

    def test_protection_avatar_and_all_deck_pages_block_material_only(self):
        original = self.saved()
        for kind in KINDS:
            player = copy.deepcopy(original)
            player["decks"][kind]["2"] = {"ids": {"0": "90"}, "equip": {}, "tactics": {}}
            self.save(player)
            self.reject()
        player = copy.deepcopy(original)
        player["decks"]["avatar"]["id"] = "90"
        self.save(player)
        self.reject()
        player = copy.deepcopy(original)
        player["protectedCards"] = {"characters": ["90"]}
        self.save(player)
        self.reject()
        player = copy.deepcopy(original)
        player["protectedCards"] = {"characters": ["80"]}
        player["decks"]["attack"]["0"]["ids"]["0"] = "80"
        self.save(player)
        self.assertEqual(self.call()["result"], "succeeded")
        self.assertEqual(self.saved()["decks"], player["decks"])

    def test_insufficient_funds_missing_data_and_campaign_reject_before_draw(self):
        original = self.saved()
        player = copy.deepcopy(original)
        player["resources"]["gold"]["amount"] = 9999
        self.save(player)
        self.reject()
        self.save(original)
        for name in ("character", "characterGrade", "characterLevel", "eventCoef"):
            self.catalog.missing = name
            self.reject()
        self.catalog.missing = None
        self.catalog.samples["eventCoef"]["grade_up_success_coef"]["value"] = 2
        self.reject()

    def test_missing_awakening_skill_does_not_spend(self):
        player = self.saved()
        player["characters"]["80"]["skills"] = {"1": {"id": "not-a-skill", "learning": 2}}
        self.save(player)
        self.reject()

    def test_concurrent_attempts_with_last_material_commit_once(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.call(), range(2)))
        self.assertEqual(sum(body.get('succeeded') is not False for body in results), 1)
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], 90000)
        self.assertEqual(self.saved()["characters"]["80"]["grade"], 2.0)
        self.assertEqual(self.saved()[CHARACTER_DEBUG_HIGH_WATER], 91)

    def test_cas_conflict_can_retry_without_previous_cost_or_material_loss(self):
        before = self.saved()
        self.service.save_state = lambda *args: (_ for _ in ()).throw(state.StateConflictError("conflict"))
        assert_failure(self, self.call())
        self.assertEqual(self.saved(), before)
        self.service.save_state = self.states.save
        self.assertEqual(self.call()["result"], "succeeded")

    def test_evolved_card_can_strengthen_normally_using_grade_two_cost(self):
        self.assertEqual(self.call()["result"], "succeeded")
        # This regression checks ordinary growth after evolution; the compact
        # fixture covers its level path. Great/super ranks use full-table tests.
        with patch("app.business.growth_rules.randbelow", return_value=0) as draw:
            status, result = self.registry.dispatch("deck/powerUpCharacter",
                dict(baseId=80, materialIds=[91], itemId="empty"), self.session)
        draw.assert_called_once_with(100)
        self.assertEqual(status, 200)
        self.assertTrue(result["succeeded"], result)
        self.assertNotIn("errorReason", result)
        self.assertEqual(result["powerUpRank"], 1.0)
        self.assertEqual(result["usedResources"], {"gold": 342.0})
        self.assertEqual((result["characterData"]["grade"], result["characterData"]["level"],
                          result["characterData"]["exp"]), (2.0, 2.0, 372.0))


if __name__ == "__main__":
    unittest.main()
