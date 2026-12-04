from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.business.local_compat import local_lottery
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER


class LocalLotteryTests(unittest.TestCase):
    def setUp(self):
        self.pid = "player"
        self.session = {"playerId": self.pid}
        self.key = (local_lottery.NAMESPACE, self.pid)
        self.player = {"entity": {"created": True}, "souls": {"purple": 25, "red": 40},
                       "characters": {"5": {"baseId": "old"}}, "storedCharacters": {"9": {}},
                       "counters": {"characterCount": 1}, "decks": {}}
        self.record = None
        tables = {
            "lottery": {"oni": {"costType": "purple", "costAmount": 100},
                        "turf_war": {"costType": "red", "costAmount": 100}},
            "onoff_table": {"Onikuji_V": {"enable1": True}, "Onikuji_R": {"enable1": True}},
            "item01": {"item01_0032401": {"enable": True, "category": "character",
                                         "parameterId": "base", "nameId": "card"}},
            "character": {"base": {"rarity": "A"}},
            "item01Message.json": {"card": {"tw": "武将"}},
        }
        gameplay = SimpleNamespace(catalog=SimpleNamespace(load=tables.__getitem__),
                                   _player_id=lambda session: (session or {}).get("playerId"),
                                   _failure=lambda api, error: {"succeeded": False, "errorReason": error},
                                   _possession_limits=lambda player: {"character": {"result": 20}},
                                   _new_character=lambda base, definition, **kw: {"baseId": base, "skills": {}})
        self.service = local_lottery.LocalLottery(gameplay)
        self.params = {"lotteryId": "oni", "times": 2}
        for patched in (patch.object(local_lottery.state, "atomic", self.atomic),
                        patch.object(local_lottery, "choice", side_effect=lambda choices: choices[0])):
            patched.start()
            self.addCleanup(patched.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        self.assertEqual(player_ids, (self.pid,))
        self.assertEqual(shared_keys, (self.key,))
        unit = SimpleNamespace(players={self.pid: deepcopy(self.player)},
                               records={self.key: deepcopy(self.record)})
        yield unit
        self.player, self.record = unit.players[self.pid], unit.records[self.key]

    def test_prepare_draw_retry_and_restore_touch_only_issued_cards_and_soul(self):
        self.assertFalse(self.service.draw(self.params, None)["succeeded"])
        self.assertFalse(self.service.draw(self.params, self.session)["succeeded"])
        self.service.prepare(self.pid, "oni", 2)
        self.assertEqual(self.player["souls"]["purple"], 200)
        wrong = self.service.draw({"lotteryId": "turf_war", "times": 2}, self.session)
        self.assertFalse(wrong["succeeded"])
        first = self.service.draw(self.params, self.session)
        self.assertTrue(first["succeeded"])
        self.assertEqual(first["prizes"], {"0": {"item01_0032401": 1}, "1": {"item01_0032401": 1}})
        self.assertEqual(first["characters"].keys(), first["prizes"].keys())
        self.assertEqual(self.player["characters"].keys(), {"5", "10", "11"})
        again = self.service.draw(self.params, self.session)
        self.assertEqual(again["id"], first["id"])
        self.assertEqual(self.player["souls"]["purple"], 0)

        self.player["souls"]["red"] += 5
        self.player["characters"]["12"] = {"baseId": "unrelated"}
        self.service.restore(self.pid)
        self.assertEqual(self.player["souls"]["purple"], 200)
        self.assertEqual(self.player["characters"].keys(), {"5", "12"})
        second = self.service.draw(self.params, self.session)
        self.assertNotEqual(first["id"], second["id"])
        self.service.restore(self.pid, original=True)
        self.assertEqual(self.player["souls"], {"purple": 25, "red": 45})
        self.assertEqual(self.player["characters"].keys(), {"5", "12"})
        self.assertEqual(self.player["counters"]["characterCount"], 2)
        self.assertFalse(self.record["active"])

    def test_restore_rejects_protected_card_or_changed_balance_without_mutating(self):
        self.service.prepare(self.pid, "oni", 2)
        self.assertTrue(self.service.draw(self.params, self.session)["succeeded"])
        self.player["protectedCards"] = {"characters": ["10"]}
        before = deepcopy(self.player)
        with self.assertRaisesRegex(ValueError, "编队、保护"):
            self.service.restore(self.pid)
        self.assertEqual(self.player, before)
        self.player["souls"]["purple"] = 5
        with self.assertRaisesRegex(ValueError, "余额已被其他操作改变"):
            self.service.restore(self.pid, original=True)
        self.assertTrue(self.record["active"])

    def test_prepare_uses_exactly_the_requested_budget_and_restores_larger_balance(self):
        self.player["souls"]["purple"] = 900
        self.service.prepare(self.pid, "oni", 2)
        self.assertEqual(self.player["souls"]["purple"], 200)
        self.service.restore(self.pid, original=True)
        self.assertEqual(self.player["souls"]["purple"], 900)

    def test_draw_skips_retired_debug_character_ids(self):
        self.player[CHARACTER_DEBUG_HIGH_WATER] = 15
        self.service.prepare(self.pid, "oni", 2)
        self.assertTrue(self.service.draw(self.params, self.session)["succeeded"])
        self.assertEqual(set(self.player["characters"]), {"5", "16", "17"})
