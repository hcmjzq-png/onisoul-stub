from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.auth import check
from app.business.local_production_debug import API, LocalProductionDebug, NAMESPACE


class LocalProductionDebugTest(unittest.TestCase):
    def setUp(self):
        self.key = (NAMESPACE, "local")
        self.clock = 100
        self.record = None
        self.player = {
            "entity": {"created": True, "currentMapKey": "map001"},
            "buildings": {key: {"deployedMapKey": "map001", "status": "producing"} for key in ("1", "2", "3")},
            "produce": {"1": {"dueTime": 150}, "2": {"dueTime": 200}, "3": {"dueTime": 80}},
            "plans": {"1": {"generation": "first", "dueTime": 150},
                      "2": {"generation": "second", "dueTime": 200},
                      "3": {"generation": "already ready", "dueTime": 80}},
            "resources": {"credit": {"amount": 12}},
        }

        def active(player, key):
            return player["buildings"][key], {"name": "田地"}, player["plans"][key], player["produce"][key]

        engine = SimpleNamespace(now=lambda: self.clock, active=active)
        self.production = LocalProductionDebug(SimpleNamespace(_production_for=lambda player, key: engine))
        tx = patch("app.business.local_production_debug.state.atomic", self.atomic)
        tx.start()
        self.addCleanup(tx.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        self.assertEqual(player_ids, ("local",))
        self.assertEqual(shared_keys, (self.key,))
        unit = SimpleNamespace(players={"local": deepcopy(self.player)}, records={self.key: deepcopy(self.record)})
        yield unit
        self.player, self.record = unit.players["local"], unit.records[self.key]

    def test_acceleration_is_retry_safe_and_restores_only_pending_timers(self):
        original = deepcopy(self.player)
        changes = self.production.apply("local")
        self.assertEqual(set(changes), {"1", "2"})
        self.assertEqual(self.player["produce"]["1"]["dueTime"], 100)
        self.assertEqual(self.player["plans"]["1"]["dueTime"], 100)
        self.assertEqual(self.player["resources"], original["resources"])
        self.clock = 105
        self.assertEqual(self.production.apply("local"), changes)
        self.production.finish("local", restore=True)
        self.assertEqual(self.player, original)
        self.assertFalse(self.record["active"])

    def test_restore_does_not_touch_new_production_after_harvest(self):
        self.production.apply("local")
        self.player["plans"]["2"]["generation"] = "new batch"
        current = deepcopy(self.player)
        with self.assertRaisesRegex(ValueError, "有收获或变动"):
            self.production.finish("local", restore=True)
        self.assertEqual(self.player, current)
        self.assertTrue(self.record["active"])
        self.production.finish("local", restore=False)
        self.assertEqual(self.player, current)
        self.assertFalse(self.record["active"])

    def test_authentication_and_local_environment_are_required(self):
        with patch("app.business.local_production_debug.enabled", return_value=True):
            self.assertIsNone(check(API, {"playerId": "local"}))
            self.assertFalse(check(API, None)["succeeded"])
        with patch("app.business.local_production_debug.enabled", return_value=False):
            self.assertFalse(check(API, {"playerId": "local"})["succeeded"])
