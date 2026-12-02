from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.business import character_collection, ordinary_lottery as lottery
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER, character_payload
from app.business.gameplay import GameplayService

BASE = "chara1_99999_01"


class OrdinaryLotteryTests(unittest.TestCase):
    def setUp(self):
        self.player = {"entity": {"created": True}, "souls": {"purple": 50000},
                       "characters": {"1": {"baseId": "old"}}, "storedCharacters": {"20": {}},
                       "items": {}, "counters": {}, CHARACTER_DEBUG_HIGH_WATER: 30}
        self.tables = {
            "lottery": {"oni": {"costType": "purple", "costAmount": 100, "prize": "lottery_oni"}},
            "onoff_table": {"Onikuji_V": {"enable1": True}, "onikuji100": {"enable1": True}},
            "lottery_oni": {"1": {"id": "item01_0000001", "weight": 3, "amount": 1},
                            "2": {"id": "item04_0000001", "weight": 7, "amount": 3},
                            "3": {"id": "item01_0000002", "weight": 100, "amount": 1}},
            "item01": {"item01_0000001": {"enable": True, "category": "character", "parameterId": BASE},
                       "item01_0000002": {"enable": False, "category": "character", "parameterId": BASE}},
            "item04": {"item04_0000001": {"enable": True, "category": "draft", "parameterId": "draft1"}},
            "character": {BASE: {"atk": 1, "def": 2, "int": 3}}, "draft": {"draft1": {}},
        }
        self.limit = 200
        service = SimpleNamespace(catalog=SimpleNamespace(load=self.tables.__getitem__),
            _player_id=lambda session: (session or {}).get("playerId"),
            _failure=lambda api, error: {"succeeded": False, "errorReason": error},
            _possession_limits=lambda player: {"character": {"result": self.limit}})
        service._new_character = GameplayService._new_character.__get__(service)
        self.lottery = lottery.OrdinaryLottery(service)
        self.session = {"playerId": "p"}
        self.params = {"lotteryId": "oni", "times": 2, "operationId": "a"*32}
        patched = patch.object(lottery.state, "atomic", self.atomic)
        patched.start(); self.addCleanup(patched.stop)

    @contextmanager
    def atomic(self, *, player_ids):
        self.assertEqual(player_ids, ("p",))
        unit = SimpleNamespace(players={"p": deepcopy(self.player)})
        yield unit
        self.player = unit.players["p"]

    def test_mixed_original_weights_quantities_and_monotonic_ids(self):
        with patch.object(lottery, "randbelow", side_effect=[2, 3]) as random:
            result = self.lottery.draw(self.params, self.session)
        self.assertTrue(result["succeeded"])
        self.assertEqual([call.args for call in random.call_args_list], [(10,), (10,)])
        self.assertEqual(result["prizes"], {"0": {"item01_0000001": 1}, "1": {"item04_0000001": 3}})
        self.assertEqual(result["characters"]["0"], character_payload(self.player["characters"]["31"]))
        self.assertEqual(self.player[character_collection.HISTORY], {BASE: 1})
        self.assertEqual(self.player["souls"]["purple"], 49800)
        self.assertEqual(self.player["items"], {"item04_0000001": 3})
        self.assertEqual(self.player[CHARACTER_DEBUG_HIGH_WATER], 31)
        self.assertEqual(self.player["dailyMissionsV1"]["counts"], {"daily_mission_9": 1})
        self.assertEqual(len(self.player["ordinaryLotteryV1"]["last"]["excluded"]), 1)

    def test_failure_after_first_prize_is_atomic(self):
        before = deepcopy(self.player)
        # The first draw adds a card and its history to the draft. The second
        # hits capacity and rolls back both.
        self.limit = 2
        with patch.object(lottery, "randbelow", side_effect=[0, 0]):
            result = self.lottery.draw(self.params, self.session)
        self.assertFalse(result["succeeded"])
        self.assertEqual(self.player, before)

    def test_new_click_draws_again_but_retries_return_exact_receipt_after_reload(self):
        with patch.object(lottery, "randbelow", return_value=9):
            first = self.lottery.draw(self.params, self.session)
            before = deepcopy(self.player)
            self.lottery = lottery.OrdinaryLottery(self.lottery.service)
            replay = self.lottery.draw(self.params, self.session)
            self.assertEqual({k:v for k,v in replay.items() if k!="now"},
                             {k:v for k,v in first.items() if k!="now"})
            self.assertEqual(self.player,before)
            second = self.lottery.draw({**self.params,"operationId":"b"*32}, self.session)
        self.assertNotEqual(first["id"], second["id"])
        self.assertEqual(self.player["items"]["item04_0000001"], 12)
        self.assertEqual(self.player["souls"]["purple"], 49600)
        self.assertEqual(self.player["ordinaryLotteryV1"]["drawCount"], 4)

    def test_nonce_missing_or_reused_with_other_intent_cannot_charge(self):
        before=deepcopy(self.player)
        self.assertFalse(self.lottery.draw({"lotteryId":"oni","times":2},self.session)["succeeded"])
        self.assertEqual(self.player,before)
        with patch.object(lottery,"randbelow",return_value=9): self.lottery.draw(self.params,self.session)
        before=deepcopy(self.player)
        self.assertFalse(self.lottery.draw({**self.params,"times":1},self.session)["succeeded"])
        self.assertEqual(self.player,before)

    def test_invalid_counts_closed_pool_no_soul_and_no_login_never_mutate(self):
        before = deepcopy(self.player)
        for count in (None, True, "2", 0, 1.5, 11, 99, 101):
            self.assertFalse(self.lottery.draw({**self.params, "times": count}, self.session)["succeeded"])
        self.assertFalse(self.lottery.draw(self.params, None)["succeeded"])
        self.assertFalse(self.lottery.draw({**self.params, "lotteryId": "missing"}, self.session)["succeeded"])
        self.assertEqual(self.player, before)
        self.player["souls"]["purple"] = 99
        before = deepcopy(self.player)
        self.assertFalse(self.lottery.draw(self.params, self.session)["succeeded"])
        self.assertEqual(self.player, before)

    def test_100_draws_and_full_cards_still_allow_noncharacter_awards(self):
        self.limit = 1
        with patch.object(lottery, "randbelow", return_value=9):
            result = self.lottery.draw({**self.params, "times": 100}, self.session)
        self.assertTrue(result["succeeded"])
        self.assertEqual(len(result["prizes"]), 100)
        self.assertEqual(result["characters"], {})
        self.assertEqual(self.player["items"]["item04_0000001"], 300)

    def test_broken_reference_exclusion_and_pool_configuration_fail_closed(self):
        self.tables["draft"].clear()
        config = self.lottery.configuration("oni", 1)
        self.assertEqual(config[3], [("item01_0000001", 3, 1, "character")])
        self.tables["item01"]["item01_0000001"]["enable"] = False
        before = deepcopy(self.player)
        self.assertFalse(self.lottery.draw(self.params, self.session)["succeeded"])
        self.assertEqual(self.player, before)

    def test_explicit_factory_skills_are_not_rerolled_by_lottery(self):
        self.lottery.service._new_character = lambda base, row, **kw: {"baseId": base, "skills": {"1": {"id": "fake"}}}
        with patch.object(lottery, "randbelow", return_value=0):
            result = self.lottery.draw(self.params, self.session)
        self.assertEqual(result["characters"]["0"]["skills"], {"1": {"id": "fake"}})
