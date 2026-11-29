"""PC three-slot contract, inheritance eligibility and single-save settlement."""
from __future__ import annotations
from tests.test_audit_batch1_errors_missions import assert_failure

import copy
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

from app import state
from app.business.character_inheritance import API
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER, KINDS, character_wire
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from tests.test_character_evolution import EvolutionCatalog
from tests.test_character_powerup import BASE
from tools.gameplay_smoke import MemorySessions, MemoryState

OLD, NEW = "skill1_04001_01", "skill1_04006_01"


class CharacterInheritanceTests(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions, self.catalog = MemoryState(), MemorySessions(), EvolutionCatalog()
        self.reload()
        self.session, _ = self.service._issue_login("inheritance")
        self.service.create_player(dict(username="inherit", countryId="country01",
                                        navigatorId="navi8000101", colorIndex="color1"), self.session)
        player = self.saved()
        for key, code in (("80", OLD), ("90", NEW), ("91", NEW)):
            card = self.service._new_character(BASE, self.catalog.load("character")[BASE])
            card.update(grade=2.0, atkAdd=100.0, atk=1350.0)
            card["skills"] = {"1": {"id": code, "learning": 2.0, "level": 4.0,
                                     "exp": 7.0, "visible": True}}
            player["characters"][key] = card
        player["resources"]["gold"]["amount"] = 10000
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
        params = dict(destCharacterId=80, destSkillSlot=1, srcCharacterId=90, srcSkillSlot=1, potionId="empty")
        params.update(changes)
        status, body = self.registry.dispatch(API, params, self.session)
        self.assertEqual(status, 200, body)
        return body

    def reject(self, **params):
        before = self.saved()
        assert_failure(self, self.call(**params))
        self.assertEqual(self.saved(), before)

    def test_success_uses_pc_types_copies_selected_skill_and_preserves_card(self):
        before = self.saved()
        with patch("app.business.character_inheritance.randbelow", return_value=94):
            body = self.call()
        self.assertIs(body["isSucceed"], True)
        self.assertEqual(body["removeCharacterId"], "90")
        self.assertEqual(body["useCost"], {"gold": 3000.0})
        self.assertEqual(body["useItems"], {})
        self.assertEqual(body["inheritPoint"], 0.0)
        after = self.saved()
        self.assertNotIn("90", after["characters"])
        self.assertEqual(after["resources"]["gold"]["amount"], 7000)
        self.assertEqual(after["characters"]["80"]["skills"]["1"], {
            "id": NEW, "learning": 2.0, "level": 1.0, "exp": 0.0, "visible": True})
        self.assertEqual(before["characters"]["90"]["skills"]["1"]["level"], 4.0)
        for key in before["characters"]["80"].keys() - {"skills"}:
            self.assertEqual(after["characters"]["80"][key], before["characters"]["80"][key])
        self.assertEqual(body["destCharacter"], character_wire(after["characters"]["80"]))
        self.assertEqual(after[CHARACTER_DEBUG_HIGH_WATER], 91)
        self.reload()
        self.session, _ = self.service._issue_login("inheritance")
        _, cards = self.registry.dispatch("common/getCharacters", {}, self.session)
        self.assertEqual(cards["80"], body["destCharacter"])
        self.reject()

    def test_95_boundary_failure_spends_and_preserves_dest(self):
        before = self.saved()
        with patch("app.business.character_inheritance.randbelow", return_value=95):
            body = self.call()
        self.assertIs(body["isSucceed"], False)
        self.assertEqual(body["inheritPoint"], 1.0)
        self.assertEqual(body["removeCharacterId"], "90")
        self.assertEqual(body["destCharacter"], character_wire(before["characters"]["80"]))
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], 7000)
        self.assertNotIn("90", self.saved()["characters"])
        with patch("app.business.character_inheritance.randbelow") as rng:
            self.reject()
            rng.assert_not_called()

    def test_tenth_failure_then_next_eligible_attempt_guaranteed_and_reset(self):
        player = self.saved()
        player["inheritPoint"] = 9
        self.save(player)
        with patch("app.business.character_inheritance.randbelow", return_value=99):
            self.assertEqual(self.call()["inheritPoint"], 10.0)
        with patch("app.business.character_inheritance.randbelow") as rng:
            body = self.call(srcCharacterId=91)
            rng.assert_not_called()
        self.assertIs(body["isSucceed"], True)
        self.assertEqual(body["inheritPoint"], 0.0)

    def test_guarantee_does_not_bypass_inherit_flag_class_grade_or_zero_chance(self):
        player = self.saved()
        player["inheritPoint"] = 10
        self.save(player)
        row = self.catalog.samples["skill"][NEW]
        original = copy.deepcopy(row)
        for changes in ({"inheritFlag": False}, {"inheritClass": ["not-a-troop"]},
                        {"inheritGrade": 3}, {"inheritRatio": 0}, {"inheritConditions": ["sex_valid_female"]}):
            row.clear(); row.update(original); row.update(changes)
            with patch("app.business.character_inheritance.randbelow") as rng:
                self.reject()
                rng.assert_not_called()

    def test_condition_gates_and_matching_bonus_follow_client_preview(self):
        # Synthetic permutations of the real row test the original condition grammar.
        row = self.catalog.samples["skill"][NEW]
        row["inheritConditions"] = ["sex_valid_male", "sex_invalid_female", "code_5_401"]
        with patch("app.business.character_inheritance.randbelow") as rng:
            self.assertIs(self.call()["isSucceed"], True)
            rng.assert_not_called()  # 95 + matching 5 = 100.

    def test_unsupported_condition_rejects_before_fee_or_draw(self):
        for condition in ("event_valid_today", "sex_broken_male", "sex"):
            self.catalog.samples["skill"][NEW]["inheritConditions"] = [condition]
            self.reject()

    def test_slot_mismatch_empty_unlearned_and_invalid_requests_do_not_spend(self):
        for changes in ({"srcSkillSlot": 0}, {"destSkillSlot": 0}, {"srcSkillSlot": 3},
                        {"destCharacterId": 90}, {"srcCharacterId": 999},
                        {"potionId": "potion0000605"}, {"srcSkillSlot": True}, {"cost": 0}):
            self.reject(**changes)
        player = self.saved()
        player["characters"]["90"]["skills"]["1"]["learning"] = 3.0
        self.save(player)
        self.reject()

    def test_same_physical_slot_with_different_learned_grade_never_spends(self):
        player = self.saved()
        player["characters"]["80"].update(grade=4.0)
        player["characters"]["90"].update(grade=4.0)
        player["characters"]["80"]["skills"]["1"]["learning"] = 4.0
        self.save(player)
        with patch("app.business.character_inheritance.randbelow") as rng:
            self.reject()
            rng.assert_not_called()

    def test_equal_g4_thresholds_allow_inheritance(self):
        player = self.saved()
        for key in ("80", "90"):
            player["characters"][key].update(grade=4.0)
            player["characters"][key]["skills"]["1"]["learning"] = 4.0
        self.save(player)
        with patch("app.business.character_inheritance.randbelow", return_value=0):
            self.assertEqual(self.call()["destCharacter"]["skills"]["1"]["learning"], 4.0)

    def test_dedicated_g1_material_inherits_into_corresponding_learned_g4(self):
        player = self.saved()
        donor = "chara1_02042_01"
        self.catalog.samples["character"][donor] = dict(
            self.catalog.samples["character"][BASE], id=donor, characterCode=60001,
        )
        player["characters"]["90"].update(baseId=donor, grade=1.0)
        player["characters"]["90"]["skills"]["1"]["learning"] = 1.0
        player["characters"]["80"]["skills"]["1"]["learning"] = 4.0
        self.save(player)
        self.reject()  # Recipient has not learned its G4 slot.
        player["characters"]["80"]["grade"] = 4.0
        self.save(player)
        self.reject(srcSkillSlot=0)
        self.reject(destCharacterId=90, srcCharacterId=80)
        with patch("app.business.character_inheritance.randbelow", return_value=0):
            body = self.call()
        self.assertIs(body["isSucceed"], True)
        self.assertEqual(body["removeCharacterId"], "90")
        self.assertEqual(body["destCharacter"]["skills"]["1"], {
            "id": NEW, "learning": 4.0, "level": 1.0, "exp": 0.0, "visible": True,
        })

    def test_material_protection_avatar_and_all_deck_pages(self):
        original = self.saved()
        for kind in KINDS:
            player = copy.deepcopy(original)
            player["decks"][kind]["1"] = {"ids": {"0": "90"}, "equip": {}, "tactics": {}}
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
        with patch("app.business.character_inheritance.randbelow", return_value=0):
            self.assertIs(self.call()["isSucceed"], True)
        self.assertEqual(self.saved()["decks"], player["decks"])

    def test_stored_or_duplicate_material_and_low_balance_are_atomic(self):
        player = self.saved()
        player["storedCharacters"] = {"90": player["characters"]["90"]}
        self.save(player)
        self.reject()
        del player["characters"]["90"]
        self.save(player)
        self.reject()
        self.setUp()
        player = self.saved(); player["resources"]["gold"]["amount"] = 2999; self.save(player)
        self.reject()

    def test_concurrent_last_donor_is_consumed_once(self):
        with patch("app.business.character_inheritance.randbelow", return_value=0):
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: self.call(), range(2)))
        self.assertEqual(sum(body.get('succeeded') is not False for body in results), 1)
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], 7000)

    def test_save_conflict_does_not_consume_or_replace_skill(self):
        before = self.saved()
        self.service.save_state = lambda *args: (_ for _ in ()).throw(state.StateConflictError("conflict"))
        with patch("app.business.character_inheritance.randbelow", return_value=0):
            assert_failure(self, self.call())
        self.assertEqual(self.saved(), before)

    def test_three_slot_wire_padding_is_read_only_and_preserves_real_slot_indices(self):
        before = self.saved()
        before["storedCharacters"] = {"100": copy.deepcopy(before["characters"]["80"])}
        self.save(before)
        for api, params in (("common/getCharacters", {}), ("common/getSelectCharacters", {"ids": [80]})):
            status, cards = self.registry.dispatch(api, params, self.session)
            self.assertEqual(status, 200)
            self.assertEqual(cards["80"]["skills"], {
                "0": {"id": "empty"}, "1": before["characters"]["80"]["skills"]["1"], "2": {"id": "empty"}})
        self.assertEqual(self.saved(), before)
        status, stored = self.registry.dispatch("deck/getCharactersInStore", {}, self.session)
        self.assertEqual(status, 200)
        self.assertEqual(stored["100"], character_wire(before["storedCharacters"]["100"]))
        self.assertEqual(self.saved(), before)
        with patch("app.business.character_inheritance.randbelow", return_value=0):
            result = self.call()
        self.assertEqual(set(result["destCharacter"]["skills"]), {"0", "1", "2"})
        self.assertEqual(set(self.saved()["characters"]["80"]["skills"]), {"1"})


if __name__ == "__main__":
    unittest.main()
