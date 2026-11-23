from contextlib import contextmanager
from copy import deepcopy
import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.auth import check
from app.business.local_inventory_debug import API, NAMESPACE, LocalInventoryDebug


class InventoryDebugTests(unittest.TestCase):
    def setUp(self):
        self.player_id = "local"
        self.key = (NAMESPACE, self.player_id)
        self.item = "item07_0010003"
        self.player = {"entity": {"created": True}, "items": {}, "souls": {"purple": 168}}
        self.record = None
        tables = {"item07": {self.item: {"category": "consumable", "parameterId": "potion", "nameId": "name"}},
                  "item07Message.json": {"name": {"tw": "恶鬼中回复药"}},
                  "potion": {"potion": {"itemID": self.item}}}
        gameplay = SimpleNamespace(catalog=SimpleNamespace(load=tables.__getitem__))
        self.service = LocalInventoryDebug(gameplay)
        tx = patch("app.business.local_inventory_debug.state.atomic", self.atomic)
        tx.start()
        self.addCleanup(tx.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        self.assertEqual(player_ids, (self.player_id,))
        self.assertEqual(shared_keys, (self.key,))
        unit = SimpleNamespace(players={self.player_id: deepcopy(self.player)},
                               records={self.key: deepcopy(self.record)})
        yield unit
        self.player, self.record = unit.players[self.player_id], unit.records[self.key]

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

    def test_authorization_limits_original_wrapper_to_local_authenticated_session(self):
        session = {"playerId": self.player_id}
        env = {"ONI_ENVIRONMENT": "local-test", "ONI_INSTANCE_ID": "local-test-private", "ONI_BUILD_ID": "test"}
        with patch.dict(os.environ, env):
            self.assertIsNone(check(API, session))
            self.assertFalse(check(API, None)["succeeded"])
            self.assertFalse(check("debug/debugDeleteAllCharacter", session)["succeeded"])
        with patch.dict(os.environ, {**env, "ONI_ENVIRONMENT": "cloud"}):
            self.assertFalse(check(API, session)["succeeded"])
