"""Normal mounted journeys, with small explicit fixture rules (not production RNG)."""
from tests.test_audit_batch1_errors_missions import assert_failure
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

from app.business.card_issuance import CARD_ISSUANCE, CardChannel, CardIssuance
from app.business.character_skill_policy import AWAKENING_SLOTS
from app.business.registry import Registry
from app.business.travel_trade import TravelTrade, STATE_KEY, RECEIPTS
from app.state import StateConflictError
from tests import test_research331_d_trade as candidate
from tests.test_character_skill_generation import fixture_tables


class TravelTradeTests(unittest.TestCase):
    def setUp(self):
        self.fixture = candidate.ErrantryTest()
        self.fixture.setUp()
        f = self.fixture
        self.service, self.states, self.session, self.tables = f.service, f.states, f.session, f.tables
        self.tables["errantry_result_0001"] = {"result_0011": self.tables["errantry_result_0001"]["result_0011"]}
        self.tables["item07"][candidate.JEWEL].update(category="jewel", parameterId="jewel")
        player = self.saved()
        for card in player["characters"].values():
            card["int"], card["intAdd"] = 1000, 0
        self.states.save(player, self.session["playerId"])
        self.reload()

    def reload(self):
        self.trade = TravelTrade(self.service, clock=lambda: self.fixture.now)
        self.registry = Registry()
        self.trade.register(self.registry)

    def saved(self):
        return self.states.load(self.session["playerId"])

    def call(self, action, **changes):
        params = {"mapId": 0, "operationId": "a"*32}
        if action == "send3":
            params.update(buildingId="1", errantryId="errantry_00001")
        if action == "receive3":
            params.update(operationId="b"*32, journeyId=self.saved().get(STATE_KEY, {}).get("journeyId"))
        params.update(changes)
        status, body = self.registry.dispatch("politic/errantry/"+action, params, self.session)
        self.assertEqual(status, 200, body)
        # Transport clock advances on a replay; compare the business receipt.
        body.pop("now", None)
        return body

    def test_normal_route_cost_deadline_reload_claim_and_exact_retry(self):
        first = self.call("send3")
        self.assertTrue(first["succeeded"])
        stored = self.saved()
        self.assertEqual(stored["resources"]["gold"]["amount"], 3000)
        self.assertEqual(stored["actionPoints"]["politicPoint"]["point"], 15)
        self.assertEqual(first["dueTime"], 1900)
        self.assertEqual(self.call("send3"), first)
        self.assertEqual(self.saved(), stored)
        self.reload()
        self.assertEqual(self.call("getStatus3")["0"]["errantry"]["journeyId"], first["journeyId"])
        self.fixture.now = 1899
        self.assertFalse(self.call("receive3")["succeeded"])
        self.assertEqual(self.saved(), stored)
        self.fixture.now = 1900
        response = self.call("receive3")
        self.assertEqual(response["results"]["0"]["reward"], {candidate.PURPLE: 200, candidate.JEWEL: 1})
        claimed = self.saved()
        self.assertEqual(claimed["souls"]["purple"], 200)
        self.assertEqual(claimed["items"][candidate.JEWEL], 1)
        self.reload()
        self.assertEqual(self.call("receive3"), response)
        self.assertEqual(self.saved(), claimed)
        self.assertEqual(claimed["counters"]["errantryTimes"], 1)

    def test_next_journey_and_late_first_journey_cannot_claim_it(self):
        first = self.call("send3")
        self.fixture.now = 1900
        self.call("receive3")
        second = self.call("send3", operationId="c"*32)
        self.assertTrue(second["succeeded"])
        self.assertNotEqual(second["journeyId"], first["journeyId"])
        before = self.saved()
        self.fixture.now = 2800
        self.assertFalse(self.call("receive3", journeyId=first["journeyId"], operationId="d"*32)["succeeded"])
        self.assertFalse(self.call("send3")["succeeded"])
        self.assertEqual(self.saved(), before)
        self.assertTrue(self.call("receive3", operationId="e"*32)["succeeded"])
        self.assertEqual(self.saved()["items"][candidate.JEWEL], 2)

    def test_missing_nonce_wrong_owner_points_gold_intelligence_never_charge(self):
        baseline = self.saved()
        for change in ({"operationId": None}, {"operationId": "bad"}, {"mapId": 1},
                       {"buildingId": "999"}, {"errantryId": "missing"}):
            self.assertFalse(self.call("send3", **change)["succeeded"])
            self.assertEqual(self.saved(), baseline)
        for path, value in (("gold", 1999), ("point", 9), ("int", 999)):
            player = deepcopy(baseline)
            if path == "gold": player["resources"]["gold"]["amount"] = value
            elif path == "point": player["actionPoints"]["politicPoint"]["point"] = value
            else:
                for card in player["characters"].values(): card["int"] = value
            self.states.save(player, self.session["playerId"])
            self.assertFalse(self.call("send3")["succeeded"])
            self.assertEqual(self.saved(), player)

    def test_concurrent_distinct_intents_charge_once_and_claim_once(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            bodies = list(pool.map(lambda i: self.call("send3", operationId=f"{i:032x}"), range(24)))
        self.assertEqual(sum(row["succeeded"] for row in bodies), 1)
        self.fixture.now = 1900
        with ThreadPoolExecutor(max_workers=8) as pool:
            bodies = list(pool.map(lambda i: self.call("receive3", operationId=f"{i+100:032x}"), range(24)))
        self.assertEqual(sum(row["succeeded"] for row in bodies), 1)
        self.assertEqual(self.saved()["items"][candidate.JEWEL], 1)

    def test_nonce_is_bound_to_intent_and_early_receive_is_retryable(self):
        self.call("send3")
        before = self.saved()
        self.assertFalse(self.call("send3", errantryId="errantry_00002")["succeeded"])
        self.assertFalse(self.call("receive3", operationId="a"*32)["succeeded"])
        self.assertFalse(self.call("receive3")["succeeded"])
        self.assertEqual(self.saved(), before)
        self.fixture.now = 1900
        self.assertTrue(self.call("receive3")["succeeded"])

    def test_lock_all_normal_save_paths_for_deck_building_members_and_equips(self):
        self.call("send3")
        before = self.saved()
        member = next(iter(before[STATE_KEY]["deck"].values()))
        for change in (lambda p:p["buildings"]["1"].update(level=2),
                       lambda p:p["characters"][member].update(int=2000),
                       lambda p:p["characters"].pop(member),
                       lambda p:p["decks"]["politic"]["0"]["ids"].clear()):
            player = deepcopy(before);change(player)
            wrapped = self.service._guard("deck/setDecks", lambda params, session:self.service._save(player,self.session["playerId"]))
            assert_failure(self, wrapped({}, self.session))
            self.assertEqual(self.saved(), before)
        self.fixture.now=1900
        self.call("receive3")
        player=self.saved();player["characters"][member]["int"]=2000
        self.service._save(player,self.session["playerId"])
        self.assertEqual(self.saved()["characters"][member]["int"],2000)

    def test_equipment_projection_grade_gate_and_duplicate_rejection(self):
        player=self.saved();member=next(iter(player["characters"]))
        player["characters"][member]["int"]=999
        player["equips"]={"1":{"baseId":"e","int":10,"intAdd":2}}
        player["decks"]["politic"]["0"]["equip"]={"0":"1"}
        self.tables["equip"]={"e":{"equipGrade":1}}
        self.states.save(player,self.session["playerId"])
        view=self.call("getStatus3")["0"]
        self.assertEqual(view["totalIntelligence"],1009)
        self.tables["equip"]["e"]["equipGrade"]=10
        self.assertFalse(self.call("send3")["succeeded"])
        self.tables["equip"]["e"]["equipGrade"]=1
        self.assertTrue(self.call("send3")["succeeded"])
        before=self.saved();changed=deepcopy(before);changed["equips"]["1"]["int"]=20
        with self.assertRaises(ValueError): self.service._save(changed,self.session["playerId"])
        self.assertEqual(self.saved(),before)

    def test_auto_castle_can_depart_and_produce_without_moving_or_upgrading(self):
        player=self.saved();player["buildings"]["1"]["status"]="producing"
        player["produce"]["1"]={"productId":"castle"}
        self.tables["building"][player["buildings"]["1"]["buildingTypeId"]]["produceType"]="auto"
        self.states.save(player,self.session["playerId"])
        with patch.object(self.service.automatic_production,"active",return_value=None) as active:
            self.assertTrue(self.call("send3")["succeeded"])
            active.assert_called_once()
        player=self.saved();player["buildings"]["1"]["exp"]=100
        self.service._save(player,self.session["playerId"])
        self.assertEqual(self.saved()["buildings"]["1"]["exp"],100)
        player["buildings"]["1"]["level"]=2
        with self.assertRaises(ValueError):self.service._save(player,self.session["playerId"])

    def test_overflow_routes_whole_reward_once_and_save_conflict_preserves_claim(self):
        before = self.saved()
        with patch.object(self.service,"_save",side_effect=StateConflictError("test")):
            self.assertFalse(self.call("send3")["succeeded"])
        self.assertEqual(self.saved(),before)
        self.call("send3");self.fixture.now=1900
        player=self.saved();player["souls"]["purple"]=60000
        self.states.save(player,self.session["playerId"])
        with patch.object(self.service,"_save",side_effect=StateConflictError("test")):
            self.assertFalse(self.call("receive3")["succeeded"])
        self.assertEqual(self.saved(),player)
        response=self.call("receive3")
        self.assertTrue(response["succeeded"])
        self.assertEqual(response["toInbox"],{candidate.PURPLE:200,candidate.JEWEL:1})
        after=self.saved()
        self.assertEqual(after["souls"]["purple"],60000)
        self.assertEqual(after["items"],player["items"])
        self.assertEqual(len(after["socialInbox"]["pending"]),1)
        self.assertEqual(self.call("receive3"),response)
        self.assertEqual(self.saved(),after)

    def test_failure_result_and_frozen_rewards_survive_catalogue_changes(self):
        self.tables["errantry_result_0001"]={"failed":{"leastIntelligence":-100000,"rewardId":"reward07_0010"}}
        self.call("send3");self.fixture.now=1900
        self.tables["reward07_errantry"].clear()
        body=self.call("receive3")
        self.assertEqual(body["results"]["0"]["reward"],{candidate.JEWEL:1})
        self.assertEqual(self.saved()["souls"]["purple"],0)

    def test_grouped_weights_ungrouped_chance_quantity_and_atomic_missing_item(self):
        row=self.tables["reward07_errantry"]["reward07_0007"]
        row.update(group2="A",ratio1min=1,ratio1max=1,ratio2min=3,ratio2max=3)
        with patch("app.business.travel_trade.randbelow",return_value=2):
            # Ticket 2 selects the second weight interval; quantity RNG is 0.
            with patch("app.business.travel_trade.randbelow",side_effect=[2,0]):
                self.assertEqual(self.trade.reward("errantry_result_0001","result_0011"),{candidate.JEWEL:1})
        row.update(group2="none",ratio2min=0,ratio2max=100)
        with patch("app.business.travel_trade.randbelow",side_effect=[0,199,0]):
            self.assertEqual(self.trade.reward("errantry_result_0001","result_0011"),{candidate.PURPLE:200})
        row["itemId1"]="item07_9999999"
        before=self.saved()
        self.assertFalse(self.call("send3")["succeeded"])
        self.assertEqual(self.saved(),before)

    def test_status_is_read_only_and_normal_registry_mounts_all_four_apis(self):
        before=self.saved()
        status=self.call("getStatus3")["0"]
        self.assertEqual(status["availableBuildingId"],"1")
        self.assertFalse(status["errantry"]["isActive"])
        self.assertEqual(status["totalIntelligence"],1000)
        self.assertEqual(self.saved(),before)
        normal=Registry();self.service.register(normal)
        self.assertIn("politic/errantry/send3",normal.known())
        self.assertIn("politic/errantry/call3",normal.known())

    def test_cancel_no_refund_no_reward_retry_and_stale_cancel_cannot_end_next_trip(self):
        first=self.call("send3");before=self.saved()
        cancelled=self.call("call3",journeyId=first["journeyId"],operationId="c"*32)
        self.assertTrue(cancelled["succeeded"])
        after=self.saved()
        self.assertEqual(after["resources"],before["resources"])
        self.assertEqual(after["actionPoints"],before["actionPoints"])
        self.assertEqual(after["items"],before["items"])
        self.assertEqual(after["souls"],before["souls"])
        self.assertEqual(after["counters"].get("errantryTimes",0),0)
        self.assertEqual(self.call("call3",journeyId=first["journeyId"],operationId="c"*32),cancelled)
        second=self.call("send3",operationId="d"*32)
        before=self.saved()
        self.assertFalse(self.call("call3",journeyId=first["journeyId"],operationId="e"*32)["succeeded"])
        self.assertEqual(self.saved(),before)
        self.fixture.now=1900
        self.assertFalse(self.call("call3",journeyId=second["journeyId"],operationId="e"*32)["succeeded"])

    def test_awarded_character_gets_combat_presets_without_copying_debug_skills(self):
        before = self.saved()
        legacy = next(iter(before["characters"].values()))
        base = legacy["baseId"]
        legacy["skills"] = {"0": {"id": "synthetic-test-skill"}}
        self.states.save(before, self.session["playerId"])
        self.tables.update({name: rows for name, rows in fixture_tables().items() if name.startswith("skill")})
        row = self.tables["reward07_errantry"]["reward07_0007"]
        row.update(itemId1="item01_9999999", count1min=1, count1max=1)
        self.tables["item01"] = {"item01_9999999": dict(enable=True, category="character", parameterId=base)}
        start = self.call("send3")
        self.assertTrue(start["succeeded"])
        self.fixture.now = 1900
        self.assertTrue(self.call("receive3")["succeeded"])
        after = self.saved()["characters"]
        added = after.keys() - before["characters"].keys()
        self.assertEqual(len(added), 1)
        card = after[added.pop()]
        self.assertEqual(card[CARD_ISSUANCE], CardIssuance(CardChannel.TRAVEL, start["journeyId"]).record())
        skills = card["skills"]
        self.assertEqual({slot: row["learning"] for slot, row in skills.items()}, AWAKENING_SLOTS)
        self.assertTrue(all(self.tables["skill"][row["id"]]["rarity"] == 1 for row in skills.values()))
        self.assertEqual({key: after[key] for key in before["characters"]}, before["characters"])

    def test_receipt_limit_reserves_claim_and_corrupt_rewards_never_reset(self):
        player=self.saved();player[RECEIPTS]={f"{i:032x}":{}for i in range(2047)}
        self.states.save(player,self.session["playerId"])
        self.assertFalse(self.call("send3")["succeeded"])
        self.assertEqual(self.saved(),player)
        del player[RECEIPTS][f"{2046:032x}"]
        self.states.save(player,self.session["playerId"])
        self.assertTrue(self.call("send3")["succeeded"])
        self.fixture.now=1900;before=self.saved();corrupt=deepcopy(before)
        corrupt[STATE_KEY]["results"]["0"]["reward"][candidate.JEWEL]=-1
        self.states.save(corrupt,self.session["playerId"])
        self.assertFalse(self.call("receive3")["succeeded"])
        self.assertEqual(self.saved(),corrupt)
        self.states.save(before,self.session["playerId"])
        self.assertTrue(self.call("receive3")["succeeded"])
        self.assertEqual(len(self.saved()[RECEIPTS]),2048)


if __name__ == "__main__": unittest.main()
