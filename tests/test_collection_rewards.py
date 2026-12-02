from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.business import character_collection
from app.business.card_issuance import CARD_ISSUANCE, CardChannel, CardIssuance
from app.business.collection_rewards import CLAIMS, LEGACY, NAMESPACE, OPERATIONS, REWARD_APIS, CollectionServices
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER
from app.business.gameplay import GameplayService
from app.business.registry import Registry


def reward(item, count=1):
    return {"itemId1": item, "group1": "A", "ratio1min": 1, "ratio1max": 1,
            "count1min": count, "count1max": count}


class CollectionRewardTests(unittest.TestCase):
    def setUp(self):
        self.key = (NAMESPACE, "local")
        self.record = None
        self.jewels = [f"item08_010160{i}" for i in range(1, 6)]
        self.artifacts = [f"item09_300010{i}" for i in range(1, 4)]
        self.series = "series08_01016"
        self.card, self.potion = "item01_0162501", "item07_0010003"
        self.base = "chara1_01625_01"
        self.tables = {
            "jewelSeries": {self.series: {"category": 1, "items": self.jewels, "needAmount": 5,
                                           "rewardFirst": "first", "reward": "repeat"}},
            "artifactSeries": {"series09_30001": {"category": 30, "items": self.artifacts,
                                                  "rewardFirst": "first", "reward": "repeat"}},
            "reward04_mypage": {"first": reward(self.card), "repeat": reward(self.potion, 2)},
            "reward99_country": {},
            "item01": {self.card: {"enable": True, "category": "character", "parameterId": self.base}},
            "character": {self.base: {"atk": 10, "def": 20, "int": 30, "voice": "voice"}},
            "item07": {self.potion: {"enable": True, "category": "consumable", "parameterId": "potion"}},
            "potion": {"potion": {"itemID": self.potion}},
        }
        self.player = {"entity": {"created": True, "country": "country30", "playerId": "local"}, "characters": {},
                       "equips": {}, "items": dict.fromkeys(self.jewels, 2),
                       "counters": {"characterCount": 0}, "resources": {"gold": {"amount": 10}}}
        self.game = GameplayService(catalog=SimpleNamespace(load=self.tables.__getitem__))
        self.game._possession_limits = lambda _: {"character": {"result": 2}}
        self.service = CollectionServices(self.game, random_number=lambda n: 0)
        self.registry = Registry()
        self.service.register(self.registry)
        for p in (patch.object(state, "atomic", self.atomic), patch.object(state, "load", lambda _: deepcopy(self.player)),
                  patch("app.environment.identity", return_value={"environment": "local-test"})):
            p.start()
            self.addCleanup(p.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        self.assertEqual(player_ids, ("local",))
        self.assertEqual(shared_keys, (self.key,))
        unit = SimpleNamespace(players={"local": deepcopy(self.player)}, records={self.key: deepcopy(self.record)})
        yield unit
        self.player, self.record = unit.players["local"], unit.records[self.key]

    def claim(self, operation="intent-collection-0001", kind="jewel", series=None):
        return self.registry.dispatch(REWARD_APIS[kind], {"seriesId": series or self.series, "operationId": operation},
                                      {"playerId": "local"})[1]

    def test_native_remainders_reconstruct_full_counts_and_claims_update_atomically(self):
        before = self.service.projection(self.player, "jewel", self.series)
        self.assertEqual(before, {"items": dict.fromkeys(self.jewels, 0.0), "payableCount": 2.0, "receiveCount": 0.0})
        body = self.claim()
        self.assertTrue(body["succeeded"])
        self.assertEqual(body["series"], {self.series: {"payable": 1.0, "receive": 1.0}})
        self.assertEqual(body["reward"], {self.card: 1.0})
        self.assertEqual(body["toInbox"], {})
        self.assertEqual([self.player["items"][item] for item in self.jewels], [1] * 5)
        self.assertEqual(len(self.player["characters"]), 1)
        card = next(iter(self.player["characters"].values()))
        self.assertEqual(card[CARD_ISSUANCE], CardIssuance(CardChannel.COLLECTION, f"jewel:{self.series}:first").record())
        self.assertEqual(self.player[CLAIMS]["jewel"][self.series], 1)

    def test_same_operation_retries_without_spending_but_next_click_uses_repeat_reward(self):
        first = self.claim()
        saved = deepcopy(self.player)
        self.assertEqual(self.claim()["reward"], first["reward"])
        self.assertEqual(self.player, saved)
        repeated = self.claim("intent-collection-0002")
        self.assertEqual(repeated["reward"], {self.potion: 2.0})
        self.assertEqual(repeated["series"][self.series], {"payable": 0.0, "receive": 2.0})
        self.assertEqual(self.player["items"][self.potion], 2)
        self.assertEqual(len(self.player["characters"]), 1)

    def test_insufficient_piece_is_rejected_but_full_reward_is_queued_once(self):
        self.player["items"][self.jewels[-1]] = 0
        before = deepcopy(self.player)
        self.assertFalse(self.claim()["succeeded"])
        self.assertEqual(self.player, before)
        self.assertIsNone(self.record)
        self.player["items"][self.jewels[-1]] = 2
        self.player["characters"] = {"1": {}, "2": {}}
        before = deepcopy(self.player)
        response=self.claim()
        self.assertTrue(response["succeeded"])
        self.assertEqual(response["toInbox"],{self.card:1})
        self.assertEqual(self.player["characters"],before["characters"])
        self.assertEqual(len(self.player["socialInbox"]["pending"]),1)
        self.assertEqual([self.player["items"][item]for item in self.jewels],[1]*5)
        saved=deepcopy(self.player)
        self.assertEqual(self.claim()["toInbox"],response["toInbox"])
        self.assertEqual(self.player,saved)

    def test_legacy_and_regular_stock_consume_together_and_undo_preserves_tombstone(self):
        row = self.tables["jewelSeries"][self.series]
        row["items"] = [self.jewels[0]]
        self.player["items"] = {self.jewels[0]: 3}
        self.player[LEGACY] = {"jewel": {self.series: {self.jewels[0]: 2}}}
        before = deepcopy(self.player)
        self.assertTrue(self.claim()["succeeded"])
        self.assertEqual(character_collection.projection(self.player), {"162501": 1})
        self.assertEqual(self.player["items"][self.jewels[0]], 0)
        self.assertEqual(self.player[LEGACY]["jewel"][self.series][self.jewels[0]], 0)
        self.player["resources"]["gold"]["amount"] += 1
        self.service.restore("local")
        expected = deepcopy(before)
        expected["resources"]["gold"]["amount"] += 1
        expected[CHARACTER_DEBUG_HIGH_WATER] = 1
        expected[OPERATIONS] = deepcopy(self.player[OPERATIONS])
        self.assertEqual(self.player, expected)
        self.assertEqual(character_collection.projection(self.player), {})
        self.assertTrue(next(iter(self.player[OPERATIONS].values()))["undone"])
        self.assertFalse(self.claim()["succeeded"])
        self.assertFalse(self.record["active"])

    def test_multiple_claims_undo_in_reverse_and_protected_prize_blocks_every_change(self):
        self.claim()
        self.claim("intent-collection-0002")
        self.player["protectedCards"] = {"characters": ["1"]}
        before = deepcopy(self.player)
        with self.assertRaisesRegex(ValueError, "保护"):
            self.service.restore("local")
        self.assertEqual(self.player, before)
        self.assertTrue(self.record["active"])
        self.player.pop("protectedCards")
        self.service.restore("local")
        self.assertEqual([self.player["items"][item] for item in self.jewels], [2] * 5)
        self.assertNotIn(self.potion, self.player["items"])
        self.assertFalse(self.player["characters"])
        self.assertNotIn(CLAIMS, self.player)

    def test_artifact_consumes_one_each_and_weighted_group_selects_only_one_prize(self):
        self.player["items"] = dict.fromkeys(self.artifacts, 1)
        self.tables["reward04_mypage"]["first"].update(
            itemId2=self.potion, group2="A", ratio2min=3, ratio2max=3, count2min=2, count2max=4)
        self.service.random_number = lambda n: n - 1
        # Registry holds the same service instance.
        body = self.claim(kind="artifact", series="series09_30001")
        self.assertEqual(body["reward"], {self.potion: 4.0})
        self.assertFalse(self.player["characters"])
        self.assertEqual([self.player["items"][item] for item in self.artifacts], [0] * 3)

    def test_missing_identity_wrong_series_and_missing_auth_cannot_write(self):
        before = deepcopy(self.player)
        api = REWARD_APIS["jewel"]
        for params, session in (({"seriesId": self.series}, {"playerId": "local"}),
                                ({"seriesId": "unknown", "operationId": "intent-collection-0001"}, {"playerId": "local"}),
                                ({"seriesId": self.series, "operationId": "intent-collection-0001"}, None)):
            self.assertFalse(self.registry.dispatch(api, params, session)[1]["succeeded"])
        with patch("app.environment.identity", return_value={"environment": "cloud"}):
            self.assertFalse(self.claim()["succeeded"])
        self.assertEqual(self.player, before)
        self.assertIsNone(self.record)

    def test_operation_cannot_be_reused_for_a_different_kind_or_series(self):
        self.claim()
        before = deepcopy(self.player)
        self.assertFalse(self.claim(kind="artifact", series="series09_30001")["succeeded"])
        self.assertEqual(self.player, before)
