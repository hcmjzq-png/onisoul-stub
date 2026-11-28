"""Skill pearl EXP, one-based PC slots and original table evolution links."""
from __future__ import annotations
from tests.test_audit_batch1_errors_missions import assert_failure

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest

from app.business.character_items import SKILL
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from tests.test_research331_c_items import ItemCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState

CODE = "skill1_04006_01"
PEARL = "potion0000701"


class TrainingCatalog(ItemCatalog):
    def __init__(self):
        super().__init__()
        self.training = json.loads((Path(__file__).parent / "fixtures/character_items/training.json").read_text(encoding="utf8"))

    def load(self, name):
        if name in ("skill", "skillLevel"):
            return copy.deepcopy(self.training[name])
        return {**super().load(name), **copy.deepcopy(self.training.get(name, {}))}


class CharacterSkillItemTests(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions, self.catalog = MemoryState(), MemorySessions(), TrainingCatalog()
        self.reload()
        self.session, _ = self.service._issue_login("skill-pearls")
        self.service.create_player(dict(username="pearls", countryId="country01",
                                        navigatorId="navi8000101", colorIndex="color1"), self.session)
        player = self.saved()
        player["characters"]["90"] = copy.deepcopy(player["characters"]["1"])
        player["characters"]["90"]["skills"] = {"1": {"id": CODE, "learning": 1.0,
            "level": 1.0, "exp": 0.0, "visible": True}}
        self.item = self.catalog.load("potion")[PEARL]["itemID"]
        player["items"][self.item] = 5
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
        params = dict(characterId="90", potionId=PEARL, slot="2", count=5)
        params.update(changes)
        status, body = self.registry.dispatch(SKILL, params, self.session)
        self.assertEqual(status, 200, body)
        return body

    def reject(self, **params):
        before = self.saved()
        assert_failure(self, self.call(**params))
        self.assertEqual(self.saved(), before)

    def test_five_pearls_grant_375_exp_and_use_original_next_level_column(self):
        before = self.saved()
        body = self.call()
        self.assertNotIn("errorReason", body)
        self.assertEqual(body["addPoint"], 375.0)
        self.assertEqual(body["potion"], {PEARL: {"amount": 0.0}})
        skill = body["character"]["skills"]["1"]
        self.assertEqual((skill["id"], skill["level"], skill["exp"]), (CODE, 4.0, 25.0))
        self.assertEqual(self.saved()["resources"], before["resources"])
        self.assertEqual(self.saved()["characters"]["90"]["atk"], before["characters"]["90"]["atk"])
        self.reload()
        self.session, _ = self.service._issue_login("skill-pearls")
        _, cards = self.registry.dispatch("common/getCharacters", {}, self.session)
        self.assertEqual(cards["90"], body["character"])
        self.reject()

    def test_hard_skills_use_slow_curves_with_real_pearl_inventory(self):
        for curve, fallback in (("hard1", "verySlow"), ("hard2", "exSlow"), ("hard3", "superSlow")):
            with self.subTest(curve=curve):
                player = self.saved()
                player["characters"]["90"]["skills"]["1"].update(level=1.0, exp=0.0)
                player["items"][self.item] = 1
                self.save(player)
                self.catalog.training["skill"][CODE]["levelUpType"] = curve
                self.catalog.training["skillLevel"]["2"][fallback] = 60
                self.catalog.training["skillLevel"]["3"][fallback] = 100
                skill = self.call(count=1)["character"]["skills"]["1"]
                self.assertEqual((skill["level"], skill["exp"]), (2.0, 15.0))
                self.assertEqual(self.saved()["items"][self.item], 0)

    def test_change_level_follows_next_skill_id_and_carries_excess_exp(self):
        player = self.saved()
        player["characters"]["90"]["skills"]["1"].update(level=19.0, exp=1490.0)
        self.save(player)
        body = self.call(count=1)
        skill = body["character"]["skills"]["1"]
        self.assertEqual((skill["id"], skill["level"], skill["exp"]), ("skill1_04007_01", 1.0, 65.0))
        self.assertEqual(skill["learning"], 1.0)

    def test_terminal_skill_cap_is_saved_and_subsequent_use_is_rejected(self):
        player = self.saved()
        skill = player["characters"]["90"]["skills"]["1"]
        skill.update(id="skill1_04010_01", level=19.0,
                     exp=float(self.catalog.load("skillLevel")["20"]["normal"] - 10))
        self.save(player)
        body = self.call(count=1)
        learned = body["character"]["skills"]["1"]
        self.assertEqual((learned["level"], learned["exp"]), (20.0, 0.0))
        self.reject(count=1)

    def test_missing_late_level_row_or_cycle_does_not_consume_pearl(self):
        player = self.saved()
        player["characters"]["90"]["skills"]["1"].update(exp=99.0)
        self.save(player)
        self.catalog.training["skillLevel"].pop("3")
        self.reject(count=1)
        self.setUp()
        player = self.saved()
        player["characters"]["90"]["skills"]["1"].update(level=19.0, exp=1490.0)
        self.save(player)
        self.catalog.training["skill"][CODE]["changeId"] = CODE
        self.reject(count=1)

    def test_pc_slot_is_one_based_and_unlearned_skill_cannot_be_trained(self):
        for params in ({"slot": "0"}, {"slot": "1"}, {"slot": True}, {"slot": "4"},
                       {"potionId": []}, {"potionId": "potion0000401"}, {"count": 0}, {"count": 10}):
            self.reject(**params)
        player = self.saved()
        player["characters"]["90"]["skills"]["1"]["learning"] = 2
        self.save(player)
        self.reject()

    def test_native_large_batches_and_use_all_accept_actual_inventory_count(self):
        for count in (2, 10, 50, 100, 500):
            with self.subTest(count=count):
                self.setUp()
                player = self.saved()
                player["items"][self.item] = count
                self.save(player)
                body = self.call(count=count)
                self.assertNotIn("errorReason", body)
                self.assertEqual(body["addPoint"], float(count * 75))
                self.assertEqual(self.saved()["items"][self.item], 0)

    def test_last_batch_concurrent_calls_settle_once_from_inventory(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.call(), range(2)))
        self.assertEqual(sum(body.get('succeeded') is not False for body in results), 1)
        self.assertEqual(self.saved()["items"][self.item], 0)
        self.assertEqual(self.saved()["characters"]["90"]["skills"]["1"]["level"], 4.0)


if __name__ == "__main__":
    unittest.main()
