from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.business.local_compat import local_gigantic as giant
from app.business.gameplay import GameplayService


class GiganticTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.player = {"entity": {"created": True, "playerId": "local"}}
        tables = {"giganticRaidBoss": {giant.BOSS: {"minHp": 3840000000, "phase": 50, "firstCost": [40,0,0]}},
                  "defines": {"gigantic_chain_expire_time": {"value": 300}}}
        game = GameplayService(catalog=SimpleNamespace(load=tables.__getitem__))
        self.service = giant.LocalGigantic(game, clock=lambda:self.now)
        self.records = {}
        self.key = (giant.NAMESPACE,"local")
        self.serial = 0
        for mock in (patch.object(state,"atomic",self.atomic),
                     patch("app.environment.identity",return_value={"environment":"local-test"})):
            mock.start(); self.addCleanup(mock.stop)

    @contextmanager
    def atomic(self, *, player_ids,shared_keys):
        unit=SimpleNamespace(players={"local":deepcopy(self.player)}, records={k:deepcopy(self.records.get(k)) for k in shared_keys})
        yield unit
        self.player=unit.players["local"]; self.records.update(unit.records)

    def request(self,api,params=None,operation=None,session=True):
        self.serial+=1
        return self.service.request(api,{"operationId":operation or f"giant-intent-{self.serial:08}",**(params or {})},
                                    {"playerId":"local"} if session else None)

    def start(self):
        self.service.prepare("local")
        self.assertTrue(self.request(giant.ENTRY)["succeeded"])

    def test_normal_enrollment_and_64_bit_hp_read_leave_player_unchanged(self):
        before=deepcopy(self.player); self.start()
        body=self.request(giant.READ)
        self.assertEqual(body["hp"],3840000000)
        self.assertEqual(body["needPoint"],{"0":40,"1":0,"2":0})
        self.assertEqual((body["phase"],body["chain"],body["damage"]),(1,0,0))
        self.assertEqual(self.player,before)
        self.request(giant.ENTRY)
        self.assertEqual(len(self.records[self.key]["batches"]),1)

    def test_progress_and_inverse_restore_chain_then_phase_then_enrollment(self):
        self.start(); self.request(giant.CHAIN); self.request(giant.CHAIN)
        self.assertEqual(self.request(giant.READ)["chain"],2)
        self.request(giant.PHASE)
        body=self.request(giant.READ)
        self.assertEqual((body["phase"],body["chain"]),(2,0))
        self.assertEqual(body["damage"],0)
        self.service.undo("local")
        self.assertEqual(self.request(giant.READ)["chain"],2)
        for _ in range(3):self.service.undo("local")
        self.assertFalse(self.request(giant.READ)["succeeded"])
        self.service.finish("local")
        self.assertFalse(self.records[giant.GLOBAL]["active"])

    def test_same_intent_retry_conflict_and_undone_tombstone(self):
        self.start(); self.request(giant.CHAIN,operation="stable-chain-intent")
        before=deepcopy(self.records)
        self.request(giant.CHAIN,operation="stable-chain-intent")
        self.assertEqual(self.records,before)
        self.assertFalse(self.request(giant.PHASE,operation="stable-chain-intent")["succeeded"])
        self.service.undo("local")
        self.assertFalse(self.request(giant.CHAIN,operation="stable-chain-intent")["succeeded"])
        self.service.undo("local"); self.service.finish("local")
        self.start()
        self.assertFalse(self.request(giant.CHAIN,operation="stable-chain-intent")["succeeded"])

    def test_expired_chain_projects_zero_and_next_chain_restarts_at_one(self):
        self.start(); self.request(giant.CHAIN)
        self.now+=300
        before=deepcopy(self.records)
        self.assertEqual(self.request(giant.READ)["chain"],0)
        self.assertEqual(self.records,before)
        self.request(giant.CHAIN)
        self.assertEqual(self.request(giant.READ)["chain"],1)

    def test_max_phase_and_invalid_input_are_atomic(self):
        self.start(); self.records[giant.GLOBAL]["phase"]=50
        before=deepcopy(self.records)
        self.assertFalse(self.request(giant.PHASE)["succeeded"])
        self.assertFalse(self.request(giant.CHAIN,operation="short")["succeeded"])
        self.assertFalse(self.request(giant.READ,{"buildingTypeId":"cannon"})["succeeded"])
        self.assertFalse(self.request(giant.READ,{"difficulty":2})["succeeded"])
        self.assertEqual(self.records,before)

    def test_local_auth_expiry_enrollment_and_owner_gates(self):
        self.assertFalse(self.request(giant.PHASE)["succeeded"])
        self.service.prepare("local")
        self.assertFalse(self.request(giant.PHASE)["succeeded"])
        self.assertFalse(self.request(giant.ENTRY,session=False)["succeeded"])
        with patch("app.environment.identity",return_value={"environment":"cloud"}):
            self.assertFalse(self.request(giant.ENTRY)["succeeded"])
            with self.assertRaises(ValueError):self.service.prepare("local")
        self.request(giant.ENTRY); self.now+=1800
        self.assertFalse(self.request(giant.READ)["succeeded"])
        self.service.undo("local");self.service.finish("local")

    def test_shared_conflict_and_pending_operations_prevent_overwrite(self):
        self.start(); self.request(giant.CHAIN)
        with self.assertRaises(ValueError):self.service.finish("local")
        self.records[giant.GLOBAL]["hp"]+=1
        before=deepcopy(self.records)
        with self.assertRaises(ValueError):self.service.undo("local")
        self.assertEqual(self.records,before)

    def test_inactive_second_prepare_preserves_retired_intents_but_active_prepare_rejected(self):
        self.start()
        with self.assertRaises(ValueError):self.service.prepare("local")
        self.service.undo("local");self.service.finish("local")
        self.service.prepare("local")
        self.assertEqual(self.records[giant.GLOBAL]["participants"],[])
