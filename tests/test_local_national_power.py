from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.business.local_compat import local_national_power as nation
from app.business.gameplay import GameplayService
from app.business.gigantic_settlement import POWER_GAIN_SECONDS, power_country_ranks, power_records


class NationalPowerTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.player = {"entity": {"created": True, "playerId": "local", "username": "tester", "country": "country30"},
                       "resources": {"gold": {"amount": 5000}},
                       "buildings": {"1": {"buildingTypeId": "building", "level": 1, "deployedMapKey": "map001", "status": "none"}}}
        tables = {"building": {"building": {"grade": 1,"kokudakaMin": 10,"kokudakaMax": 10}}}
        self.game = GameplayService(catalog=SimpleNamespace(load=tables.__getitem__))
        self.service = nation.LocalNationalPower(self.game, clock=lambda:self.now)
        self.records = {}
        self.key = (nation.NAMESPACE,"local")
        self.serial = 0
        for mocked in (patch.object(state,"atomic",self.atomic), patch.object(state,"snapshot",self.snapshot),
                       patch("app.environment.identity",return_value={"environment":"local-test"})):
            mocked.start();self.addCleanup(mocked.stop)

    @contextmanager
    def atomic(self, *, player_ids,shared_keys):
        unit=SimpleNamespace(players={"local":deepcopy(self.player)},
                             records={key:deepcopy(self.records.get(key)) for key in shared_keys})
        yield unit
        self.player=unit.players["local"];self.records.update(unit.records)

    @contextmanager
    def snapshot(self, *, player_ids, shared_keys):
        yield SimpleNamespace(players={"local": deepcopy(self.player)},
                              records={key: deepcopy(self.records.get(key)) for key in shared_keys})

    def request(self,api,params=None,operation=None,session=True):
        self.serial+=1
        params={"operationId":operation or f"nation-intent-{self.serial:08}",**(params or {})}
        return self.service.request(api,params,{"playerId":"local"} if session else None)

    def donate(self,**kwargs):
        return self.request(nation.DONATE,{"category":"gold","article":{"item11_0000101":1000}},**kwargs)

    def test_explicit_period_uses_real_city_and_does_not_change_player(self):
        before=deepcopy(self.player);self.service.prepare("local")
        self.assertEqual(self.player,before)
        self.assertEqual(self.records[nation.GLOBAL]["kokudaka"],10)
        body=self.request(nation.READ)
        self.assertEqual(body["nationalPower"],0)
        self.assertEqual(body["dedication"],0)
        self.assertFalse(body["siegeResult"]["enable"])

    def test_normal_donation_charges_gold_and_real_shared_rank_readback(self):
        self.service.prepare("local")
        body=self.donate()
        self.assertTrue(body["succeeded"])
        self.assertEqual(self.player["resources"]["gold"]["amount"],4000)
        self.assertEqual(body["dedication"],{"point":1.0,"limit":100.0,"rank":1.0})
        self.assertEqual(self.request(nation.RANK)["brief"]["score"],1)
        self.assertEqual(self.request(nation.READ)["nationalPower"],1)

    def test_debug_add_switch_and_reset_use_same_real_rank_ledger_and_reverse_undo(self):
        before=deepcopy(self.player);self.service.prepare("local")
        self.donate()
        self.assertEqual(self.request(nation.ADD,{"score":7})["score"],8)
        self.request(nation.SWITCH)
        self.donate()
        self.assertEqual(self.request(nation.READ)["nationalPower"],9)
        self.assertEqual(self.request(nation.RANK)["brief"]["score"],8)
        self.assertEqual(self.request(nation.RESET)["score"],0)
        self.assertEqual(self.request(nation.READ)["nationalPower"],0)
        self.service.undo("local")
        self.assertEqual(self.request(nation.RANK)["brief"]["score"],8)
        self.assertEqual(self.request(nation.READ)["nationalPower"],9)
        for _ in range(4):self.service.undo("local")
        self.service.finish("local")
        retired=self.player.pop(nation.OPERATIONS)
        self.assertTrue(all(row["status"]=="undone" for row in retired.values()))
        self.assertEqual(self.player,before)
        self.assertFalse(self.records[nation.GLOBAL]["active"])

    def test_same_click_retry_and_changed_payload_do_not_reapply(self):
        self.service.prepare("local")
        first=self.donate(operation="fixed-nation-intent")
        before,records=deepcopy(self.player),deepcopy(self.records)
        self.assertEqual(self.donate(operation="fixed-nation-intent")["gainPoint"],first["gainPoint"])
        self.assertEqual((self.player,self.records),(before,records))
        self.assertFalse(self.request(nation.ADD,{"score":7},operation="fixed-nation-intent")["succeeded"])
        self.assertEqual((self.player,self.records),(before,records))

    def test_switch_retry_does_not_toggle_twice(self):
        self.service.prepare("local")
        for _ in range(2):self.request(nation.SWITCH,operation="fixed-switch-intent")
        self.assertFalse(self.records[nation.GLOBAL]["rankingEnabled"])
        self.assertEqual(len(self.records[self.key]["batches"]),1)

    def test_undone_intent_is_rejected_instead_of_repeating_spend(self):
        self.service.prepare("local");self.donate(operation="fixed-nation-intent");self.service.undo("local")
        before=deepcopy(self.player)
        self.assertFalse(self.donate(operation="fixed-nation-intent")["succeeded"])
        self.assertEqual(self.player,before)

    def test_invalid_articles_scores_balance_and_cap_fail_atomically(self):
        self.service.prepare("local")
        before,records=deepcopy(self.player),deepcopy(self.records)
        for params in ({"category":"character","article":{}},{"category":"gold","article":{"item11_0000101":1001}},
                       {"category":"gold","article":{"item11_0000101":6000}}):
            self.assertFalse(self.request(nation.DONATE,params)["succeeded"])
        self.assertFalse(self.request(nation.ADD,{"score":100001})["succeeded"])
        self.assertEqual((self.player,self.records),(before,records))
        self.records[nation.GLOBAL]["rows"]["local"]["point"]=100
        self.assertFalse(self.donate()["succeeded"])

    def test_authentication_period_and_country_gates_preserve_state(self):
        self.assertFalse(self.donate()["succeeded"])
        self.service.prepare("local");before=deepcopy(self.player)
        self.assertFalse(self.donate(session=False)["succeeded"])
        with patch("app.environment.identity",return_value={"environment":"cloud"}):
            self.assertFalse(self.donate()["succeeded"])
        self.now+=1800
        self.assertFalse(self.request(nation.READ)["succeeded"])
        self.assertEqual(self.player,before)
        self.now=1000;self.player["entity"]["country"]="country31"
        self.assertFalse(self.donate()["succeeded"])

    def test_gold_or_shared_state_conflict_refuses_entire_undo(self):
        self.service.prepare("local");self.donate()
        self.player["resources"]["gold"]["amount"]+=1
        before,records=deepcopy(self.player),deepcopy(self.records)
        with self.assertRaises(ValueError):self.service.undo("local")
        self.assertEqual((self.player,self.records),(before,records))
        self.player["resources"]["gold"]["amount"]-=1
        self.records[nation.GLOBAL]["rankingEnabled"]=False
        before,records=deepcopy(self.player),deepcopy(self.records)
        with self.assertRaises(ValueError):self.service.undo("local")
        self.assertEqual((self.player,self.records),(before,records))

    def test_finish_requires_undo_and_expired_test_can_still_be_restored(self):
        self.service.prepare("local");self.donate()
        with self.assertRaises(ValueError):self.service.finish("local")
        self.now+=1800
        self.service.undo("local");self.service.finish("local")
        self.assertEqual(self.player["resources"]["gold"]["amount"],5000)

    def test_history_is_not_fabricated_from_current_period(self):
        self.service.prepare("local")
        self.assertFalse(self.request(nation.RANK,{"term":"last"})["succeeded"])

    def test_gigantic_bonus_uses_real_national_base_and_expires_without_mutation(self):
        self.service.prepare("local")
        self.request(nation.ADD, {"score": 10})
        event = dict(id="raid", start=100, close=self.now + 1)
        ranks = power_country_ranks({"country30": {"phase": 2, "hp": 1}})
        event["settlement"] = dict(powerCountryRanks=ranks, nationalPowerGains=power_records(event, ranks))
        self.records[nation.GIGANTIC_EVENTS] = {"events": {"raid": event}}
        self.assertEqual(self.request(nation.READ)["nationalPower"], 10)

        self.now += 1
        before = deepcopy((self.player, self.records))
        view = self.request(nation.READ, {"country": "country31", "gainPercent": 200})
        self.assertEqual((view["nationalPowerBase"], view["nationalPowerBonus"], view["nationalPower"]), (10, 3, 13))
        self.assertEqual((view["kokudaka"], view["dedication"], view["nationalPowerGain"]["countryId"]), (10, 10, "country30"))
        self.assertEqual(self.request(nation.RANK)["brief"]["score"], 13)
        self.assertEqual((self.player, self.records), before)

        result = self.donate()
        self.assertEqual((result["gainPoint"], result["dedication"]["point"], result["nationalPower"]), (1, 11, 14))
        self.assertEqual(self.player["resources"]["gold"]["amount"], 4000)
        self.assertEqual(self.records[nation.GIGANTIC_EVENTS], before[1][nation.GIGANTIC_EVENTS])
        self.now += POWER_GAIN_SECONDS
        self.records[nation.GLOBAL]["end"] = self.now + 1
        view = self.request(nation.READ)
        self.assertEqual((view["nationalPower"], view["nationalPowerGain"]), (11, None))
