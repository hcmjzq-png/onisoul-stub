import copy
from contextlib import contextmanager
from time import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.auth import check
from app.business.local_compat.local_raid_debug import API, NAMESPACE, POINTS, RAIDS, RANK_KEY, RaidScenario, points, snapshot


class RaidFixture:
    service = SimpleNamespace(_player_id=lambda session: (session or {}).get("playerId"),
                              _failure=lambda api, message: {"succeeded": False, "errorReason": message})

    @staticmethod
    def formation(player):
        return None

    @staticmethod
    def definition(kind, boss):
        return {"costBp": 20}

    @staticmethod
    def advance_index(ledger):
        index = ledger["nextIndex"]
        ledger["nextIndex"] += 1
        return index

    @classmethod
    def entries(cls, player, _):
        ledger = player[RAIDS]
        ledger["encounters"]["boss"] = {"index": cls.advance_index(ledger), "hp": 100}

    @staticmethod
    def ledger(player):
        return player[RAIDS]


class RaidDebugRestoreTests(unittest.TestCase):
    def setUp(self):
        self.player_id = "player"
        self.key = (NAMESPACE, self.player_id)
        player = {RAIDS: {"encounters": {"boss": {"index": 7, "hp": 40}},
                          "receipts": {}, "nextIndex": 8},
                  "actionPoints": {"battlePoint": {"point": 10, "maxPoint": 100, "confirmTime": 5}},
                  "tactics": {"used": {"amount": 4}, "unused": {"amount": 4}},
                  "souls": {"purple": 50, "white": 40}, POINTS: 80}
        original = snapshot(player)
        RaidFixture.entries(player, {})
        points(player).update(point=100, confirmTime=0)
        self.record = {"active": True, "original": original, "prepared": snapshot(player), "_revision": 2}
        self.player = player
        self.backend = RaidScenario(RaidFixture(), "boss", "purpleSoul")
        self.backend.state = SimpleNamespace(atomic=self.atomic)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        self.assertEqual(player_ids, (self.player_id,))
        self.assertEqual(shared_keys, (self.key, RANK_KEY))
        unit = SimpleNamespace(players={self.player_id: copy.deepcopy(self.player)},
                               records={self.key: copy.deepcopy(self.record), RANK_KEY: None})
        yield unit
        self.player, self.record = unit.players[self.player_id], unit.records[self.key]

    def settle(self):
        ledger = self.player[RAIDS]
        encounter = ledger["encounters"]["boss"]
        ledger["receipts"][str(encounter["index"])] = {"feed": {
            "information": {"defender": {"initHp": 100, "hp": 0},
                            "battle": {"usedTactics": {"attacker": {"first": "used"}}}},
            "log": {"defenderId": "boss", "winner": "attacker", "time": str(int(time()))},
            "result": {"point": 20, "payment": {"purpleSoul": 10},
                       "record": {"totalDamage": {"value": 125}}},
        }}
        encounter.update(hp=0, index=RaidFixture.advance_index(ledger))
        points(self.player)["point"] -= 20
        self.player["tactics"]["used"]["amount"] -= 1
        self.player["souls"]["purple"] += 10
        self.player[POINTS] += 20

    def test_restore_uses_new_entry_and_preserves_unrelated_changes(self):
        self.settle()
        self.player["tactics"]["unused"]["amount"] += 1
        self.player["souls"]["white"] += 1
        self.backend.restore(self.player_id)
        self.assertEqual(self.backend.encounter(self.player), {"index": 10, "hp": 100})
        self.assertEqual(self.player[RAIDS]["receipts"], {})
        self.assertEqual(self.record["previous"]["damage"], 125)
        self.assertEqual(points(self.player)["point"], 100)
        self.assertEqual(self.player["tactics"]["used"]["amount"], 4)
        self.assertEqual(self.player["souls"]["purple"], 50)
        self.assertEqual(self.player[POINTS], 80)
        self.settle()
        self.backend.restore(self.player_id, original=True)
        self.assertEqual(self.backend.encounter(self.player), {"index": 7, "hp": 40})
        self.assertEqual(self.player[RAIDS]["nextIndex"], 12)
        self.assertEqual(points(self.player)["point"], 10)
        self.assertEqual(self.player["tactics"]["unused"]["amount"], 5)
        self.assertEqual(self.player["souls"]["white"], 41)
        self.assertFalse(self.record["active"])

    def test_restore_preserves_checkpoint_when_consumed_tactic_changed_elsewhere(self):
        self.settle()
        self.player["tactics"]["used"]["amount"] += 2
        before = copy.deepcopy(self.player)
        with self.assertRaisesRegex(ValueError, "发生了其他变化"):
            self.backend.restore(self.player_id)
        self.assertEqual(self.player, before)
        self.assertTrue(self.record["active"])

    def test_rescue_flag_is_reversible_and_conflicting_prepare_preserves_checkpoint(self):
        self.backend.restore(self.player_id, original=True)
        self.backend.prepare(self.player_id, rescue=True)
        self.assertTrue(self.backend.encounter(self.player)["rescue"])
        before = copy.deepcopy((self.player, self.record))
        with self.assertRaisesRegex(ValueError, "先恢复"):
            self.backend.prepare(self.player_id, rescue=False)
        self.assertEqual((self.player, self.record), before)
        self.backend.restore(self.player_id, original=True)
        self.assertNotIn("rescue", self.backend.encounter(self.player))

    def test_native_request_prepares_once_and_rejects_unsupported_arguments(self):
        self.backend.restore(self.player_id, original=True)
        original = snapshot(self.player)
        params = {"monsterId": "boss", "options": {"rescue": False}}
        session = {"playerId": self.player_id}
        with patch("app.business.local_compat.local_raid_debug.enabled", return_value=True):
            self.assertIsNone(check(API, session))
            self.assertFalse(check(API, None)["succeeded"])
            for invalid in ({"monsterId": "other"}, {"options": {"rescue": 0}}):
                self.assertFalse(self.backend.request({**params, **invalid}, session)["succeeded"])
            self.assertEqual(snapshot(self.player), original)
            self.assertTrue(self.backend.request(params, session)["succeeded"])
            saved = snapshot(self.player)
            self.assertTrue(self.backend.request(params, session)["succeeded"])
            self.assertEqual(snapshot(self.player), saved)
        self.assertEqual(self.backend.encounter(self.player)["hp"], 100)
        self.assertEqual(points(self.player)["point"], 100)
        self.assertEqual(self.record["original"], original)
