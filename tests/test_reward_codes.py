from __future__ import annotations

import copy
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from unittest.mock import patch

from app import state
from app.business import eventcodes, invitations
from app.business.social_inbox_services import SocialInboxServices
from app.main import build_registry
from app.state.player import _default_state
from app.tables import TableCatalog
from tests.test_gameplay import FIXTURES


class RewardCodesTest(unittest.TestCase):
    def setUp(self):
        self.players = {}
        self.records = {}
        self.lock = threading.Lock()
        self.track(patch.object(state, "atomic", self.atomic))
        self.track(patch.object(state, "snapshot", self.snapshot))
        self.track(patch.object(state, "load", self.load))
        self.track(patch.object(state, "save", self.save))
        self.track(patch.object(invitations, "LOOKUPS", invitations.LookupBudget()))
        self.track(patch.dict("os.environ", {"ONI_ENVIRONMENT": "local-test", "ONI_INSTANCE_ID": "test-instance",
                                           "ONI_BUILD_ID": "test"}))
        catalog = TableCatalog(FIXTURES, FIXTURES / "table_list.tsv")
        fixtures = FIXTURES.parents[1] / "story_tutorial"
        reward_items = json.loads((fixtures / "item07.json").read_text(encoding="utf-8-sig"))["item07"]
        load = catalog.load
        catalog.load = lambda name: reward_items if name == "item07" else load(name)
        self.track(patch("app.business.gameplay.default_catalog", return_value=catalog))
        self.registry = build_registry()
        self.assertTrue(self.create("owner")["succeeded"])

    def track(self, context):
        value = context.start()
        self.addCleanup(context.stop)
        return value

    def load(self, pid):
        return copy.deepcopy(self.players.get(pid, _default_state(pid)))

    def save(self, player, pid):
        with self.lock:
            self.players[pid] = copy.deepcopy(player)

    @contextmanager
    def atomic(self, *, player_ids=(), shared_keys=(), create_players=()):
        with self.lock:
            assert set(player_ids) <= self.players.keys() | set(create_players)
            unit = state.UnitOfWork({pid: self.load(pid) for pid in player_ids},
                                   {key: copy.deepcopy(self.records.get(key)) for key in shared_keys})
            yield unit
            self.players.update(unit.players)
            self.records.update({key: row for key, row in unit.records.items() if row is not None})

    @contextmanager
    def snapshot(self, *, shared_keys=()):
        with self.lock:
            unit = state.UnitOfWork({}, {key: copy.deepcopy(self.records.get(key)) for key in shared_keys})
        yield unit

    def rpc(self, api, actor, **params):
        session = {"playerId": actor} if actor else None
        status, body = self.registry.dispatch(api, params, session)
        self.assertEqual(status, 200, body)
        return body

    def create(self, actor, code=""):
        return self.rpc(invitations.CREATE, actor, username=actor, invitationCode=code,
                        countryId="country01", navigatorId="navi8000101", colorIndex="color1")

    def code(self, actor="owner"):
        return self.rpc(invitations.MY_CODE, actor)["invitation"]["myCode"]

    def parcels(self, actor):
        return self.players[actor].get("socialInbox", {}).get("pending", {})

    def test_invitation_preview_and_native_shape(self):
        body = self.rpc(invitations.MY_CODE, "owner")
        self.assertNotIn("myCode", body)
        code = body["invitation"]["myCode"]
        self.assertTrue(invitations.CODE_PATTERN.fullmatch(code))
        self.assertEqual(self.code(), code)
        self.assertEqual(self.code("uncreated"), "")
        before = copy.deepcopy(self.records)
        self.assertEqual(self.rpc(invitations.GET_PLAYER, "fresh", code=code.lower())["invitation"], {"playerId": "owner"})
        self.assertEqual(self.rpc(invitations.GET_PLAYER, "owner", code=code)["invitation"], {})
        self.assertEqual(self.rpc(invitations.GET_PLAYER, "fresh", code="bad")["invitation"], {})
        self.assertEqual(self.rpc(invitations.GET_PLAYER, None, code=code)["errorReason"], "authentication required")
        self.assertEqual(self.records, before)
        self.assertNotIn("fresh", self.players)

    def test_code_collision_and_lookup_budget(self):
        self.create("another")
        code = self.code()
        with patch.object(invitations, "new_code", side_effect=[code, "AC23456789"]):
            self.assertEqual(self.code("another"), "AC23456789")
        self.assertEqual(self.records[(invitations.CODE, code)]["playerId"], "owner")
        now = [10]
        with patch.object(invitations, "LOOKUPS", invitations.LookupBudget(lambda: now[0])):
            for _ in range(12):
                self.rpc(invitations.GET_PLAYER, "fresh", code="invalid")
            self.assertEqual(self.rpc(invitations.GET_PLAYER, "fresh", code=code)["invitation"], {})
            now[0] += 60
            self.assertEqual(self.rpc(invitations.GET_PLAYER, "fresh", code=code)["invitation"], {"playerId": "owner"})

    def test_atomic_invitation_attribution_and_inviter_quota(self):
        gold = self.players["owner"]["resources"]["gold"]
        gold["amount"] = gold["maxAmount"]
        gold = copy.deepcopy(self.players["owner"]["resources"]["gold"])
        code = self.code()
        with patch.object(invitations, "settings", return_value={**invitations.settings(), "inviterRewardLimit": 1}):
            with ThreadPoolExecutor(max_workers=2) as threads:
                self.assertTrue(all(body["succeeded"] for body in threads.map(lambda p: self.create(p, code), ("alice", "bob"))))
        self.assertEqual(self.players["owner"]["resources"]["gold"], gold)
        self.assertEqual(len(self.parcels("owner")), 1)
        self.assertEqual(len(self.parcels("alice")), 1)
        self.assertEqual(len(self.parcels("bob")), 1)
        before = copy.deepcopy((self.players, self.records))
        self.assertTrue(self.create("alice", code)["succeeded"])
        self.assertFalse(self.create("owner", code)["succeeded"])
        self.assertFalse(self.create("fresh", "2222222222")["succeeded"])
        self.assertFalse(self.create("alice", self.code("bob"))["succeeded"])
        self.assertEqual(self.players, before[0])
        self.assertEqual(self.records[(invitations.RECEIPT, "alice")]["inviter"], "owner")
        self.assertNotIn((invitations.RECEIPT, "fresh"), self.records)

    def test_same_new_account_concurrency_and_failed_inviter_grant(self):
        code = self.code()
        with patch.object(SocialInboxServices, "stage_parcel", side_effect=["candidate-parcel", ValueError("failed grant")]):
            status, _ = self.registry.dispatch(invitations.CREATE,
                {"username": "fresh", "countryId": "country01", "navigatorId": "navi8000101", "invitationCode": code},
                {"playerId": "fresh"})
        self.assertEqual(status, 500)
        self.assertNotIn("fresh", self.players)
        self.assertNotIn((invitations.RECEIPT, "fresh"), self.records)
        self.assertEqual(self.parcels("owner"), {})
        with ThreadPoolExecutor(max_workers=2) as threads:
            self.assertTrue(all(body["succeeded"] for body in threads.map(lambda p: self.create(p, code), ("fresh", "fresh"))))
        self.assertEqual(len(self.parcels("owner")), 1)
        self.assertEqual(len(self.parcels("fresh")), 1)

    def test_eventcode_result_errors_and_environment(self):
        first, second = eventcodes.batches()
        self.assertEqual(self.rpc(eventcodes.USE, "owner", eventcode="bad")["error"], "invalid")
        self.assertEqual(self.rpc(eventcodes.USE, "fresh", eventcode=first)["error"], "ban")
        with patch.dict("os.environ", {"ONI_ENVIRONMENT": "cloud"}):
            self.assertEqual(self.rpc(eventcodes.USE, "owner", eventcode=first)["error"], "invalid")
        with patch.object(eventcodes.time, "time", return_value=eventcodes.batches()[second].expires_at):
            self.assertEqual(self.rpc(eventcodes.USE, "owner", eventcode=second)["error"], "expire")
        self.assertEqual(self.records, {})
        self.assertEqual(self.parcels("owner"), {})

    def test_eventcode_exhaustion_and_replay_under_concurrency(self):
        self.create("other")
        first, second = eventcodes.batches()
        batch = replace(eventcodes.batches()[first], code_limit=1)
        op = "stable-operation-0001"
        with patch.object(eventcodes, "batches", return_value={first: batch, second: batch}):
            with ThreadPoolExecutor(max_workers=2) as threads:
                results = list(threads.map(lambda a: self.rpc(eventcodes.USE, a, eventcode=first, operationId=op),
                                           ("owner", "other")))
            self.assertCountEqual([row["error"] for row in results], ["", "used"])
            winner = ("owner", "other")[next(i for i, row in enumerate(results) if not row["error"])]
            self.assertEqual(self.rpc(eventcodes.USE, winner, eventcode=first, operationId=op)["itemIds"], batch.rewards)
            self.assertEqual(self.rpc(eventcodes.USE, winner, eventcode=first)["error"], "used")
            self.assertEqual(self.rpc(eventcodes.USE, winner, eventcode=second, operationId=op)["error"], "invalid")
            self.assertEqual(self.rpc(eventcodes.USE, winner, eventcode=second)["error"], "used")
            self.assertEqual(len(self.parcels(winner)), 1)
        with patch.object(eventcodes, "batches", return_value={}):
            self.assertEqual(self.rpc(eventcodes.USE, winner, eventcode=first, operationId=op)["error"], "")

    def test_eventcode_pagination_and_full_inventory_still_queue(self):
        first, second = eventcodes.batches()
        gold = self.players["owner"]["resources"]["gold"]
        gold["amount"] = gold["maxAmount"]
        before = copy.deepcopy(gold)
        batches = eventcodes.batches()
        with patch.object(eventcodes.time, "time", return_value=100):
            self.assertEqual(self.rpc(eventcodes.USE, "owner", eventcode=first.lower())["error"], "")
        with (patch.object(eventcodes.time, "time", return_value=200),
              patch.object(eventcodes, "batches", return_value={second: replace(batches[second], rewards={"item11_0000101": 1})})):
            self.assertEqual(self.rpc(eventcodes.USE, "owner", eventcode=second)["error"], "")
        self.assertEqual(self.players["owner"]["resources"]["gold"], before)
        self.assertEqual(len(self.parcels("owner")), 2)
        logs = self.rpc(eventcodes.LOGS, "owner", start="0", end="-1")["logs"]
        self.assertEqual(logs["0"], {"eventcode": first, "name": eventcodes.batches()[first].name, "createdTime": 100.0})
        self.assertEqual(logs["1"]["eventcode"], second)
        self.assertEqual(self.rpc(eventcodes.LOGS, "owner", start=1, end=1)["logs"], {"1": logs["1"]})
        self.assertEqual(self.rpc(eventcodes.LOGS, "owner", fromTime=101, toTime=200)["logs"], {"1": logs["1"]})
        self.assertEqual(self.rpc(eventcodes.LOGS, "fresh")["logs"], {})
        self.assertFalse(self.rpc(eventcodes.LOGS, "owner", start=3, end=2)["succeeded"])
