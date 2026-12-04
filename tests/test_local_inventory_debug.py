from tests.test_audit_batch1_errors_missions import failure_message
from contextlib import contextmanager
from copy import deepcopy
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.auth import check
from app.business.gameplay import GameplayService
from app.business.local_compat.local_inventory_debug import API, NAMESPACE, LocalInventoryDebug, register
from app.business.player_services import PlayerServices
from app.business.registry import Registry


class InventoryDebugTests(unittest.TestCase):
    def setUp(self):
        self.player_id = "local"
        self.key = (NAMESPACE, self.player_id)
        self.item = "item07_0010003"
        self.potion = "potion0000103"
        self.player = {"entity": {"created": True}, "items": {}, "souls": {"purple": 168}}
        self.record = None
        tables = {"item07": {self.item: {"enable": True, "category": "consumable", "parameterId": self.potion, "nameId": "name"}},
                  "item07Message.json": {"name": {"tw": "恶鬼中回复药"}},
                  "potion": {self.potion: {"itemID": self.item}}}
        self.tables = tables
        self.game = SimpleNamespace(catalog=SimpleNamespace(load=tables.__getitem__))
        self.service = LocalInventoryDebug(self.game)
        tx = patch("app.business.local_compat.local_inventory_debug.state.atomic", self.atomic)
        tx.start()
        self.addCleanup(tx.stop)

    @contextmanager
    def atomic(self, *, shared_keys, player_ids=()):
        self.assertIn(player_ids, ((), (self.player_id,)))
        self.assertEqual(shared_keys, (self.key,))
        unit = SimpleNamespace(players={pid: deepcopy(self.player) for pid in player_ids},
                               records={self.key: deepcopy(self.record)})
        yield unit
        if player_ids:
            self.player = unit.players[self.player_id]
        self.record = unit.records[self.key]

    @contextmanager
    def routes(self):
        game = GameplayService(catalog=self.game.catalog, load_state=lambda _: {})

        def load(player_id):
            self.assertEqual(player_id, self.player_id)
            return deepcopy(self.player), False

        with (patch("app.business.local_compat.local_inventory_debug.environment.identity", return_value={"environment": "local-test"}),
              patch.object(game, "_load", side_effect=load),
              patch.object(game, "_save", side_effect=AssertionError("inventory read must not write"))):
            registry = Registry()
            register(registry, game)
            PlayerServices(game).register(registry)
            yield registry

    def test_registered_grant_reads_back_through_normal_potions_and_restores_the_baseline(self):
        self.player["items"][self.item] = 7
        original = deepcopy(self.player)
        params = {"ids": {self.item: 1}}
        session = {"playerId": self.player_id}
        with self.routes() as registry:
            status, ack = registry.dispatch(API, params, session)
            self.assertEqual(status, 200)
            self.assertEqual(set(ack), {"succeeded", "now"})
            self.assertIs(ack["succeeded"], True)
            self.assertIsInstance(ack["now"], float)
            status, body = registry.dispatch("politic/support_item/getPotions", {}, session)
            self.assertEqual(status, 200)
            self.assertIs(body["succeeded"], True)
            self.assertEqual(body["potions"][self.potion], {"amount": 8.0})
            self.assertEqual(self.record["changes"], {self.item: {"before": 7, "after": 8}})
            self.assertIs(registry.dispatch(API, params, session)[1]["succeeded"], True)
            self.assertEqual(self.player["items"][self.item], 8)
            self.service.restore(self.player_id)
            _, body = registry.dispatch("politic/support_item/getPotions", {}, session)
            self.assertEqual(body["potions"][self.potion], {"amount": 7.0})
        self.assertEqual(self.player, original)
        self.assertFalse(self.record["active"])

    def test_registered_grant_rejects_missing_session_and_nonlocal_environment(self):
        original = deepcopy(self.player)
        with self.routes() as registry:
            _, denied = registry.dispatch(API, {"ids": {self.item: 1}}, None)
            self.assertIs(denied["succeeded"], False)
            with patch("app.business.local_compat.local_inventory_debug.environment.identity", return_value={"environment": "cloud"}):
                _, denied = registry.dispatch(API, {"ids": {self.item: 1}}, {"playerId": self.player_id})
                self.assertIs(denied["succeeded"], False)
        self.assertEqual(self.player, original)
        self.assertIsNone(self.record)

    def test_commit_conflict_returns_failure_without_inventory_or_receipt_changes(self):
        original = deepcopy(self.player)

        @contextmanager
        def conflict(**keys):
            with self.atomic(**keys) as unit:
                yield unit
                raise state.StateConflictError("concurrent save")

        with self.routes() as registry, patch("app.business.local_compat.local_inventory_debug.state.atomic", conflict):
            status, body = registry.dispatch(API, {"ids": {self.item: 1}}, {"playerId": self.player_id})
        self.assertEqual(status, 200)
        self.assertIs(body["succeeded"], False)
        self.assertIn("retry", failure_message(self, body))
        self.assertEqual(self.player, original)
        self.assertIsNone(self.record)

    def test_unsupported_categories_and_invalid_quantities_do_not_partially_grant(self):
        original = deepcopy(self.player)
        invalid = [{self.item: 1, "item07_9999999": 1}, {}, {self.item: 0},
                   {self.item: True}, {self.item: "1"}]
        with self.routes() as registry:
            for ids in invalid:
                with self.subTest(ids=ids):
                    status, body = registry.dispatch(API, {"ids": ids}, {"playerId": self.player_id})
                    self.assertEqual(status, 200)
                    self.assertIs(body["succeeded"], False)
                    self.assertEqual(self.player, original)
                    self.assertIsNone(self.record)

    def test_resource_capacity_failure_does_not_leave_a_potion_or_receipt(self):
        self.player["resources"] = {"gold": {"amount": 10, "maxAmount": 12}}
        original = deepcopy(self.player)
        with self.routes() as registry:
            status, body = registry.dispatch(API, {"ids": {self.item: 1, "item11_0000101": 3}},
                                             {"playerId": self.player_id})
        self.assertEqual(status, 200)
        self.assertIs(body["succeeded"], False)
        self.assertIn("capacity", failure_message(self, body))
        self.assertEqual(self.player, original)
        self.assertIsNone(self.record)

    def test_grant_retries_once_and_preserves_unrelated_state_on_restore(self):
        changes = self.service.apply(self.player_id, {self.item: 2})
        self.assertEqual(changes, {self.item: {"before": None, "after": 2}})
        self.assertEqual(self.service.apply(self.player_id, {self.item: 2}), changes)
        self.assertEqual(self.player["items"][self.item], 2)
        self.player["souls"]["purple"] += 10
        self.service.restore(self.player_id)
        self.assertNotIn(self.item, self.player["items"])
        self.assertEqual(self.player["souls"]["purple"], 178)

    def test_restore_is_atomic_if_a_granted_item_was_used(self):
        self.service.apply(self.player_id, {"item11_0001101": 10, self.item: 2})
        self.player["items"][self.item] -= 1
        before = deepcopy(self.player)
        with self.assertRaisesRegex(ValueError, "已经使用或数量发生变化"):
            self.service.restore(self.player_id)
        self.assertEqual(self.player, before)
        self.assertTrue(self.record["active"])

    def test_keep_after_balance_changed_allows_a_different_grant_and_preserves_inventory(self):
        black_soul = "item11_0001601"
        self.player["souls"]["black"] = 0
        self.service.apply(self.player_id, {black_soul: 10000})
        self.player["souls"]["black"] = 50000
        before = deepcopy(self.player)

        with self.assertRaisesRegex(ValueError, "已经使用或数量发生变化"):
            self.service.restore(self.player_id)
        revision = self.record["_revision"]
        with self.assertRaisesRegex(ValueError, "本次补发记录已变化"):
            self.service.keep(self.player_id, revision + 1)
        self.assertTrue(self.record["active"])
        self.service.keep(self.player_id, revision)
        self.assertEqual(self.player, before)
        self.assertFalse(self.record["active"])

        with self.routes() as registry:
            _, ack = registry.dispatch(API, {"ids": {self.item: 1}}, {"playerId": self.player_id})
        self.assertIs(ack["succeeded"], True)
        self.assertEqual(self.player["items"][self.item], 1)
        self.service.restore(self.player_id)
        self.assertEqual(self.player, before)

    def test_authorization_limits_original_wrapper_to_local_authenticated_session(self):
        session = {"playerId": self.player_id}
        env = {"ONI_ENVIRONMENT": "local-test", "ONI_INSTANCE_ID": "local-test-private", "ONI_BUILD_ID": "test"}
        with patch.dict(os.environ, env):
            self.assertIsNone(check(API, session))
            self.assertFalse(check(API, None)["succeeded"])
            self.assertIsNone(check("debug/resetPlayer", session))
            self.assertFalse(check("debug/resetPlayer", None)["succeeded"])
            self.assertFalse(check("admin/inbox/present", session)["succeeded"])
        with patch.dict(os.environ, {**env, "ONI_ENVIRONMENT": "cloud"}):
            self.assertFalse(check(API, session)["succeeded"])
            self.assertFalse(check("debug/resetPlayer", session)["succeeded"])
