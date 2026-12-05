"""Normal PC item routes, distinct from the old trusted-context candidate."""
from __future__ import annotations
from tests.test_audit_batch1_errors_missions import assert_failure

from concurrent.futures import ThreadPoolExecutor
import copy
import unittest
from unittest.mock import patch

from app import state
from app.business.character_items import REMOVE, USE
from app.business.decks import character_wire
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from tests.test_research331_c_items import ItemCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState

STONE, BELL = "potion0000401", "potion0000201"


class CharacterItemTests(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions, self.catalog = MemoryState(), MemorySessions(), ItemCatalog()
        self.reload()
        self.session, _ = self.service._issue_login("normal-stones")
        self.service.create_player(dict(username="stones", countryId="country01",
                                        navigatorId="navi8000101", colorIndex="color1"), self.session)
        player = self.saved()
        player["characters"]["90"] = copy.deepcopy(player["characters"]["1"])
        self.stone_item = self.catalog.load("potion")[STONE]["itemID"]
        self.bell_item = self.catalog.load("potion")[BELL]["itemID"]
        player["items"].update({self.stone_item: 5, self.bell_item: 1})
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

    def call(self, api=USE, **changes):
        params = {"potionId": STONE if api == USE else BELL, "characterId": "90"}
        if api == USE:
            params["count"] = 5
        params.update(changes)
        status, body = self.registry.dispatch(api, params, self.session)
        self.assertEqual(status, 200, body)
        return body

    def test_normal_use_then_remove_refunds_and_reload(self):
        before = self.saved()
        body = self.call()
        self.assertNotIn("errorReason", body)
        self.assertEqual(body["potion"], {STONE: {"amount": 0.0}})
        self.assertEqual(body["character"]["atk"], before["characters"]["90"]["atk"] + 50)
        self.assertEqual(body["character"]["atkAdd"], 50)
        self.assertEqual(set(body["character"]["skills"]), {"0", "1", "2"})
        self.assertEqual(self.saved()["resources"], before["resources"])
        assert_failure(self, self.call())
        self.assertEqual(self.saved()["characters"]["90"]["atkAdd"], 50)
        removed = self.call(REMOVE)
        self.assertEqual(removed["addItems"], {"potion0000404": 1.0, STONE: 1.0})
        self.assertEqual(removed["character"], character_wire(before["characters"]["90"]))
        self.assertEqual(removed["changeItems"][BELL], {"amount": 0.0})
        after = self.saved()
        self.assertEqual(after["characters"]["90"], before["characters"]["90"])
        self.reload()
        self.session, _ = self.service._issue_login("normal-stones")
        _, cards = self.registry.dispatch("common/getCharacters", {}, self.session)
        self.assertEqual(cards["90"], removed["character"])
        assert_failure(self, self.call(REMOVE))
        self.assertEqual(self.saved(), after)

    def test_two_valid_same_parameter_uses_are_separate_operations(self):
        # Original PC has no nonce; do not pretend a body hash distinguishes
        # legitimate identical uses from an indistinguishable transport resend.
        self.assertNotIn("errorReason", self.call(count=1))
        self.assertNotIn("errorReason", self.call(count=1))
        self.assertEqual(self.saved()["items"][self.stone_item], 3)
        self.assertEqual(self.saved()["characters"]["90"]["atkAdd"], 20)

    def test_protected_and_assigned_target_can_use_items_without_consuming_card(self):
        player = self.saved()
        player["protectedCards"] = {"characters": ["90"]}
        player["decks"]["attack"]["0"]["ids"]["0"] = "90"
        self.save(player)
        self.assertNotIn("errorReason", self.call())
        self.assertNotIn("errorReason", self.call(REMOVE))
        self.assertEqual(self.saved()["decks"], player["decks"])
        self.assertEqual(self.saved()["protectedCards"], player["protectedCards"])
        self.assertEqual(self.saved()["characters"], player["characters"])

    def test_last_batch_concurrent_requests_consume_only_available_items(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.call(), range(2)))
        self.assertEqual(sum(body.get('succeeded') is not False for body in results), 1)
        self.assertEqual(self.saved()["characters"]["90"]["atkAdd"], 50)
        self.assertEqual(self.saved()["items"][self.stone_item], 0)

    def test_invalid_requests_leave_save_unchanged(self):
        for params in ({"characterId": 999}, {"count": 2}, {"count": True},
                       {"operationId": "fake"}, {"potionId": "potion0000304"}):
            before = self.saved()
            assert_failure(self, self.call(**params))
            self.assertEqual(self.saved(), before)

    def test_tail_stone_clips_five_points_and_full_stat_leaves_save_unchanged(self):
        player = self.saved()
        cap = self.catalog.load("characterLevel")["1_1"]["cap"]
        player["characters"]["90"]["atk"] = cap - 5
        self.save(player)
        result = self.call(count=1)
        self.assertEqual(result["potion"], {STONE: {"amount": 4.0}})
        self.assertEqual((result["character"]["atk"], result["character"]["atkAdd"]), (cap, 5))
        after = self.saved()
        self.assertEqual(result["character"], character_wire(after["characters"]["90"]))
        self.assertEqual(after["items"][self.stone_item], 4)
        assert_failure(self, self.call(count=1))
        self.assertEqual(self.saved(), after)
        removed = self.call(REMOVE)
        self.assertEqual(removed["addItems"], {})
        self.assertEqual(removed["character"], character_wire(player["characters"]["90"]))
        self.assertEqual(self.saved()["items"][self.bell_item], 0)

    def test_batch_consumes_only_through_the_tail_stone_and_replays_actual_result(self):
        player = self.saved()
        cap = self.catalog.load("characterLevel")["1_1"]["cap"]
        player["characters"]["90"]["atk"] = cap - 15
        self.save(player)
        operation_id = "0123456789abcdef0123456789abcdef"
        result = self.call(operationId=operation_id)
        self.assertEqual(result["potion"], {STONE: {"amount": 3.0}})
        self.assertEqual((result["character"]["atk"], result["character"]["atkAdd"]), (cap, 15))
        after = self.saved()
        self.assertEqual(after["items"][self.stone_item], 3)
        self.assertEqual(self.call(operationId=operation_id), result)
        self.assertEqual(self.saved(), after)

    def test_all_stat_stones_cap_each_stat_and_stop_after_the_last_one_fills(self):
        player = self.saved()
        cap = self.catalog.load("characterLevel")["1_1"]["cap"]
        stone = "potion0000416"
        item = self.catalog.load("potion")[stone]["itemID"]
        player["items"][item] = 10
        gaps = {"atk": 0, "def": 15, "int": 36}
        player["characters"]["90"].update({stat: cap - gap for stat, gap in gaps.items()})
        self.save(player)
        result = self.call(potionId=stone, count=10)
        self.assertEqual(result["potion"], {stone: {"amount": 6.0}})
        for stat, gap in gaps.items():
            self.assertEqual((result["character"][stat], result["character"][stat + "Add"]), (cap, gap))
        after = self.saved()
        self.assertEqual(after["items"][item], 6)
        self.assertEqual(result["character"], character_wire(after["characters"]["90"]))
        assert_failure(self, self.call(potionId=stone, count=1))
        self.assertEqual(self.saved(), after)

    def test_revision_conflict_does_not_spend_items_or_gain_stats(self):
        before = self.saved()
        with patch.object(self.service, "save_state", side_effect=state.StateConflictError("conflict")):
            assert_failure(self, self.call())
        self.assertEqual(self.saved(), before)


if __name__ == "__main__":
    unittest.main()
