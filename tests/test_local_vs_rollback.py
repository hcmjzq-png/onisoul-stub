from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from tools.local_vs_rollback import restore


class VsRollbackTest(TestCase):
    def setUp(self):
        original = dict(resources={"gold": {"amount": 1000}}, items={},
                        decks={"defense": {"0": {"ids": {"4": "1"}}}},
                        characters={"1": {"atk": 20}}, actionPoints={"point": 10},
                        localEquipDebugHighWater=7, unrelated={"quest": 4})
        self.before = {pid: deepcopy(original) for pid in ("actor", "rival")}
        self.after = deepcopy(self.before)
        self.after["actor"].update(resources={"gold": {"amount": 900}}, items={"reward": 1},
            localVsV1={"receipts": {"battle_intent_00001": {}}, "trophyOperations": {"claim_intent_000001": {}}})
        self.after["rival"]["characters"]["1"]["atk"] = 1
        self.rows = deepcopy(self.after)

    @contextmanager
    def atomic(self, *, player_ids):
        unit = SimpleNamespace(players={pid: deepcopy(self.rows[pid]) for pid in player_ids})
        yield unit
        self.rows.update(unit.players)

    def test_restores_cost_reward_fixture_and_retires_replays_preserving_unrelated_play(self):
        self.rows["actor"]["actionPoints"]["point"] = 11
        self.rows["actor"]["localEquipDebugHighWater"] = 9
        self.rows["actor"]["unrelated"]["quest"] = 5
        result = restore(dict(before=self.before, after=self.after), atomic=self.atomic)
        self.assertEqual(result["retired_operations"], 2)
        p = self.rows["actor"]
        self.assertEqual(p["resources"]["gold"]["amount"], 1000)
        self.assertEqual(p["items"], {})
        self.assertNotIn("localVsV1", p)
        self.assertEqual(self.rows["rival"]["characters"]["1"]["atk"], 20)
        self.assertEqual(p["actionPoints"]["point"], 11)
        self.assertEqual(p["localEquipDebugHighWater"], 9)
        self.assertEqual(p["unrelated"]["quest"], 5)
        self.assertEqual(set(p["normalVsUndoneV1"]), {"battle_intent_00001", "claim_intent_000001"})

    def test_conflicting_other_player_prevents_partial_restore(self):
        self.rows["rival"]["characters"]["1"]["atk"] = 99
        original = deepcopy(self.rows)
        with self.assertRaises(ValueError):
            restore(dict(before=self.before, after=self.after), atomic=self.atomic)
        self.assertEqual(self.rows, original)

    def test_equipment_attack_deck_and_office_fixture_restore_without_reverting_other_pages(self):
        self.after["actor"]["decks"]["attack"] = {"0": {"ids": {"0": "1"}, "equip": {"0": "3"}}}
        self.after["actor"]["countryRankId"] = "countryRank_001"
        self.rows = deepcopy(self.after)
        self.rows["actor"]["decks"]["attack"]["1"] = {"ids": {"0": "1"}}
        restore(dict(before=self.before, after=self.after), atomic=self.atomic)
        self.assertNotIn("countryRankId", self.rows["actor"])
        self.assertNotIn("0", self.rows["actor"]["decks"]["attack"])
        self.assertEqual(self.rows["actor"]["decks"]["attack"]["1"], {"ids": {"0": "1"}})

    def test_mismatched_player_scope_rejected(self):
        with self.assertRaises(ValueError):
            restore(dict(before=self.before, after={}), atomic=self.atomic)

    def test_default_store_refuses_nonlocal_environment_before_database_access(self):
        with patch("app.environment.identity", return_value={"environment": "cloud"}):
            with self.assertRaisesRegex(ValueError, "local-test only"):
                restore(dict(before=self.before, after=self.after))
