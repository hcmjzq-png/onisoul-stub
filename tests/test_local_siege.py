from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from threading import RLock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app.business.gameplay import GameplayService
from app.business.local_compat.local_siege import BLACK_SOUL, CATEGORY, EXECUTE, GET_STATUS, LocalSiege, UNLOCK
from app.business.registry import Registry
from app.protocol import envelope


class SiegeTests(TestCase):
    def setUp(self):
        self.now = 500.0
        self.records = {}
        self.lock = RLock()
        self.tables = {
            "reward99_country": {},
            "country_setting": {c: {"attribute": "human"} for c in ("country01", "country02")},
            "battleCost": {"price": {"category": 3, "index": 1, "range": [0, -1],
                                     "gold": 100, "food": 20, "wood": 0, "iron": 0}},
            "siege_bet_rate": {f"item11_0000{i}01": {"rate": 1000, "limit": 25} for i in (2, 3, 4)},
            "siegeBattle_trophy": {"first": {"id": "first", "clearAmount": 3, "clearReward": "trophy"}},
            "reward06_trophy": {"trophy": dict(group1="none", itemId1=BLACK_SOUL, ratio1min=100,
                                              ratio1max=100, count1min=7, count1max=7)},
            "defines": {k: {"value": v} for k, v in {"critical_activate_ratio": 0,
                        "critical_effect_ratio": 1.5, "soul_limit": 60000}.items()},
            "commonEffect": {},
            "item01": {"item": {"parameterId": "card", "nameId": "name"}},
            "item01Message.json": {"name": {"tw": "原表测试武将"}},
            "character": {"card": dict(characterCode=16, troopClass="foot", attribute="human", sex="male")},
        }
        deck = {"ids": {"0": "1"}, "equip": {}, "tactics": {}}
        player = dict(entity=dict(playerId="a", username="tester", country="country02", level=20, created=True),
                      unlockBits=UNLOCK, characters={"1": {"baseId": "card", "grade": 1, "level": 1,
                        "atk": 100, "def": 100, "int": 100, "voice": "none", "skills": {}}},
                      decks={"siege": {"0": deepcopy(deck), "1": deepcopy(deck)}},
                      resources={k: dict(amount=30000, maxAmount=50000) for k in ("gold", "wood", "food", "iron")},
                      souls={"black": 0}, tactics={})
        self.players = {"a": player, "locked": deepcopy(player)}
        self.players["locked"].update(unlockBits=0, entity=dict(player["entity"], playerId="locked"))
        self.service = GameplayService(catalog=SimpleNamespace(load=lambda name: self.tables[name]))
        self.registry = Registry()
        for api in ("common/getEventStatuses", "deck/getDecks"):
            self.registry.register(api, lambda params, session: {"succeeded": True, "turfWar": {"status": "open"}})
        self.mode = patch("app.environment.identity", return_value={"environment": "local-test"})
        self.mode.start()
        self.addCleanup(self.mode.stop)
        stamp = patch.object(envelope, "_now", side_effect=lambda: self.now)
        stamp.start()
        self.addCleanup(stamp.stop)
        self.siege = LocalSiege(self.service, clock=lambda: self.now, atomic=self.atomic, snapshot=self.snapshot)
        self.siege.register(self.registry)

    @contextmanager
    def snapshot(self, *, player_ids=(), shared_keys=()):
        with self.lock:
            yield SimpleNamespace(players={k: deepcopy(self.players[k]) for k in player_ids},
                                  records={k: deepcopy(self.records.get(k)) for k in shared_keys})

    @contextmanager
    def atomic(self, **kwargs):
        with self.snapshot(**kwargs) as unit:
            yield unit
            self.players.update(unit.players)
            self.records.update(unit.records)

    def request(self, api, params=None, who="a", succeeds=True):
        status, result = self.registry.dispatch(api, params or {}, {"playerId": who} if who else None)
        self.assertEqual(status, 200, result)
        if succeeds:
            self.assertIsNot(result.get("succeeded"), False, result)
        else:
            self.assertIs(result["succeeded"], False)
        return result

    def enroll(self):
        event = self.siege.start()
        self.request("siege/enter")
        return event

    def bet(self, status, **extra):
        params = dict(spot=1, food=1000, wood=0, iron=0, siegeTicket=status["siegeTicket"])
        params.update(extra)
        return self.request("siege/openingBet", params), params

    def fight(self, status):
        params = dict(battleInformation=dict(battleType="SIEGE_BATTLE", rivalId=status["rival"]["playerId"]))
        return self.request(EXECUTE, params), params

    def test_registered_lifecycle_persists_and_replays(self):
        self.assertNotIn("siege", self.request("common/getEventStatuses"))
        event = self.siege.start()
        self.assertNotIn("siege", self.request("common/getEventStatuses", who="locked"))
        self.assertEqual(self.request("common/getEventStatuses")["siege"]["status"], "open")
        self.assertFalse(self.request("siege/getBrief")["isEntry"])
        self.request("siege/enter", who=None, succeeds=False)
        self.request("siege/enter", who="locked", succeeds=False)
        self.request("siege/enter")
        self.request("siege/enter")
        self.assertTrue(self.request("deck/getDecks")["isEntrySiege"])
        self.assertEqual(self.request("siege/getPairings")["pairings"]["0"]["defender"]["0"], "country01")
        status = self.request(GET_STATUS)
        self.assertEqual(status["selfDeck"]["4"]["baseId"], "card")
        _, bet = self.bet(status)
        self.request("siege/openingBet", bet)
        self.request("siege/openingBet", dict(bet, wood=1000), succeeds=False)
        battle, execute = self.fight(status)
        self.assertEqual(self.request(EXECUTE, execute), battle)
        self.assertEqual(battle["log"]["winner"], "attacker")
        self.assertEqual(self.players["a"]["resources"]["food"]["amount"], 28980)
        self.assertEqual(self.players["a"]["resources"]["gold"]["amount"], 29900)
        saved = self.request(GET_STATUS)
        self.assertEqual(saved["record"]["globalTotalScore"], 2)
        self.assertEqual(saved["situation"]["spots"]["1"]["attackerScore"], 2)
        self.assertEqual(battle["result"]["siege"]["afterPower"], 2)
        rank = self.request("ranking/getRankersInSiege", dict(role="all", term="current", startIndex=0, endIndex=9))
        self.assertEqual(rank["myRecord"]["rank"], 1)
        payout = {"siegeTicket": saved["siegeTicket"]}
        self.assertEqual(self.request("siege/discharge", payout)["gainBlackSoul"], 2)
        self.assertEqual(self.request("siege/discharge", payout)["gainBlackSoul"], 2)
        self.assertEqual(self.players["a"]["souls"]["black"], 2)
        self.now = event["end"]
        self.assertEqual(self.request("common/getEventStatuses")["siege"]["status"], "close")
        self.assertEqual(self.request("siege/getSiegeResultLog")["winner"]["day0"], "attacker")
        self.assertEqual(self.players["a"]["souls"]["black"], 2)
        self.request("siege/lookSiegeResult")
        self.request("siege/lookSiegeResult")
        self.assertEqual(self.players["a"]["souls"]["black"], 6)
        self.siege.start()
        self.assertEqual(self.request("ranking/getRankersInSiege", dict(role="all", term="last"))["entries"], 1)

    def test_cap_forgery_rollback_and_full_inventory_only_award_once(self):
        self.enroll()
        status = self.request(GET_STATUS)
        self.request("siege/openingBet", dict(spot=4, food=1000, wood=0, iron=0,
                                             siegeTicket=status["siegeTicket"]), succeeds=False)
        self.request(EXECUTE, dict(battleInformation=dict(battleType="SIEGE_BATTLE",
                     rivalId="0" * 32)), succeeds=False)
        self.bet(status)
        self.players["a"]["resources"]["gold"]["amount"] = 0
        self.request(EXECUTE, dict(battleInformation=dict(battleType="SIEGE_BATTLE",
                     rivalId=status["siegeTicket"])), succeeds=False)
        self.assertEqual(self.request(GET_STATUS)["record"]["won"], 0)
        self.players["a"]["resources"]["gold"]["amount"] = 2000
        params = dict(battleInformation=dict(battleType="SIEGE_BATTLE", rivalId=status["siegeTicket"]))
        with ThreadPoolExecutor(max_workers=2) as pool:
            first, second = list(pool.map(lambda p: self.request(EXECUTE, p), [params, params]))
        self.assertEqual(first, second)
        self.assertEqual(self.players["a"]["resources"]["gold"]["amount"], 1900)
        saved = self.request(GET_STATUS)
        self.players["a"]["souls"]["black"] = 60000
        with patch("app.business.local_compat.local_siege.grant_or_parcel", side_effect=ValueError("forced failure")):
            self.request("siege/discharge", {"siegeTicket": saved["siegeTicket"]}, succeeds=False)
        self.assertEqual(self.request(GET_STATUS)["charge"], saved["charge"])
        body = self.request("siege/discharge", {"siegeTicket": saved["siegeTicket"]})
        self.assertEqual(body["gainBlackSoul"], 0)
        self.assertEqual(self.players["a"]["souls"]["black"], 60000)
        pending = self.players["a"]["socialInbox"]["pending"]
        self.assertEqual(len(pending), 1)
        self.request("siege/discharge", {"siegeTicket": saved["siegeTicket"]})
        self.assertEqual(len(self.players["a"]["socialInbox"]["pending"]), 1)

    def test_trophy_claim_replays_by_operation(self):
        self.enroll()
        status = self.request(GET_STATUS)
        self.bet(status)
        for _ in range(3):
            self.fight(self.request(GET_STATUS))
        self.assertEqual(self.request("trophy/getTrophyProgress", {"access": "siegeBattle"})[CATEGORY]["status"], "complete")
        claim = {"access": "siegeBattle", "category": CATEGORY, "operationId": "siege_trophy_00001"}
        result = self.request("trophy/completeTrophy", claim)
        self.assertEqual(result["rewards"], {BLACK_SOUL: 7})
        self.assertEqual(self.request("trophy/completeTrophy", claim), result)
        self.assertEqual(self.players["a"]["souls"]["black"], 7)
