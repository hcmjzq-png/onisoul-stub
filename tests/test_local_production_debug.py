from tests.test_audit_batch1_errors_missions import failure_message
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.auth import check
from app.business.gameplay import GameplayService
from app.business.local_compat.local_production_debug import API, LocalProductionDebug, NAMESPACE, register
from app.business.registry import Registry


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
            "occupiedGrids": {},
            "actionPoints": {"politicPoint": {"point": 39}},
        }

        def active(player, key):
            return player["buildings"][key], {"name": "田地"}, player["plans"][key], player["produce"][key]

        self.engine = SimpleNamespace(now=lambda: self.clock, active=active)
        self.game = SimpleNamespace(_production_for=lambda player, key: self.engine,
                                    catalog=SimpleNamespace(load=lambda _: {}))
        self.production = LocalProductionDebug(self.game)
        tx = patch("app.business.local_compat.local_production_debug.state.atomic", self.atomic)
        tx.start()
        self.addCleanup(tx.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        self.assertEqual(player_ids, ("local",))
        self.assertEqual(shared_keys, (self.key,))
        unit = SimpleNamespace(players={"local": deepcopy(self.player)}, records={self.key: deepcopy(self.record)})
        yield unit
        self.player, self.record = unit.players["local"], unit.records[self.key]

    @contextmanager
    def routes(self):
        """Keep real registration, guards and both normal map timer projections."""
        game = GameplayService(catalog=self.game.catalog, load_state=lambda _: {})

        def load(player_id):
            self.assertEqual(player_id, "local")
            return deepcopy(self.player), False

        with (patch("app.business.local_compat.local_production_debug.environment.identity", return_value={"environment": "local-test"}),
              patch.object(game, "_load", side_effect=load),
              patch.object(game, "_save", side_effect=AssertionError("map read must not write")),
              patch.object(game, "_production_for", side_effect=self.game._production_for),
              patch.object(game, "_map_size", return_value=(100, 100)),
              patch.object(game, "_possession_limits", return_value={}),
              patch.object(game.automatic_production, "restore", return_value=False)):
            registry = Registry()
            register(registry, game)
            registry.register("politic/map/getMapData", game._guard("politic/map/getMapData", game.get_map_data))
            yield registry

    def test_registered_acceleration_reads_back_and_restores_both_map_timer_projections(self):
        original = deepcopy(self.player)
        session = {"playerId": "local"}
        with self.routes() as registry:
            status, ack = registry.dispatch(API, {}, session)
            self.assertEqual(status, 200)
            self.assertEqual(set(ack), {"succeeded", "now"})
            self.assertIs(ack["succeeded"], True)
            self.assertIsInstance(ack["now"], float)
            status, mapped = registry.dispatch("politic/map/getMapData", {}, session)
            self.assertEqual(status, 200)
            self.assertIs(mapped["succeeded"], True)
            self.assertEqual(mapped["producings"], self.player["produce"])
            self.assertEqual(mapped["tasks"]["producings"], mapped["producings"])
            self.assertEqual([mapped["producings"][key]["dueTime"] for key in ("1", "2", "3")], [100, 100, 80])
            self.assertEqual([self.player["plans"][key]["dueTime"] for key in ("1", "2", "3")], [100, 100, 80])
            self.assertEqual(self.player["resources"], original["resources"])
            self.assertEqual(self.player["actionPoints"], original["actionPoints"])
            receipt = deepcopy(self.record)
            self.clock = 105
            self.assertIs(registry.dispatch(API, {}, session)[1]["succeeded"], True)
            self.assertEqual(self.record, receipt)
            self.production.finish("local", restore=True)
            _, mapped = registry.dispatch("politic/map/getMapData", {}, session)
            self.assertEqual(mapped["producings"], original["produce"])
            self.assertEqual(mapped["tasks"]["producings"], original["produce"])
        self.assertEqual(self.player, original)
        self.assertFalse(self.record["active"])

    def test_registered_acceleration_rejects_missing_session_and_nonlocal_environment(self):
        original = deepcopy(self.player)
        with self.routes() as registry:
            _, denied = registry.dispatch(API, {}, None)
            self.assertIs(denied["succeeded"], False)
            with patch("app.business.local_compat.local_production_debug.environment.identity", return_value={"environment": "cloud"}):
                _, denied = registry.dispatch(API, {}, {"playerId": "local"})
                self.assertIs(denied["succeeded"], False)
        self.assertEqual(self.player, original)
        self.assertIsNone(self.record)

    def test_commit_conflict_leaves_no_acceleration_or_receipt(self):
        original = deepcopy(self.player)

        @contextmanager
        def conflict(**keys):
            with self.atomic(**keys) as unit:
                yield unit
                raise state.StateConflictError("concurrent save")

        with self.routes() as registry, patch("app.business.local_compat.local_production_debug.state.atomic", conflict):
            status, body = registry.dispatch(API, {}, {"playerId": "local"})
        self.assertEqual(status, 200)
        self.assertIs(body["succeeded"], False)
        self.assertIn("retry", failure_message(self, body))
        self.assertEqual(self.player, original)
        self.assertIsNone(self.record)

    def test_no_pending_main_city_task_succeeds_without_opening_a_receipt(self):
        self.player["produce"]["1"]["dueTime"] = self.player["plans"]["1"]["dueTime"] = self.clock
        self.player["buildings"]["2"]["deployedMapKey"] = "another-map"
        self.player["buildings"]["4"] = {"deployedMapKey": "map001", "status": "waiting"}
        self.player["produce"]["4"] = {"dueTime": 180}
        original = deepcopy(self.player)
        self.record = {"active": False, "_revision": 2}
        with self.routes() as registry:
            status, body = registry.dispatch(API, {}, {"playerId": "local"})
        self.assertEqual(status, 200)
        self.assertIs(body["succeeded"], True)
        self.assertEqual(self.player, original)
        self.assertEqual(self.record, {"active": False, "_revision": 2})

    def test_missing_settlement_plan_rejects_the_whole_batch_without_partial_timers(self):
        original = deepcopy(self.player)
        active = self.engine.active

        def missing_plan(player, key):
            if key == "2":
                raise ValueError("no stub response: production settlement plan missing")
            return active(player, key)

        with self.routes() as registry, patch.object(self.engine, "active", side_effect=missing_plan):
            status, body = registry.dispatch(API, {}, {"playerId": "local"})
        self.assertEqual(status, 200)
        self.assertIs(body["succeeded"], False)
        self.assertIn("settlement plan missing", failure_message(self, body))
        self.assertEqual(self.player, original)
        self.assertIsNone(self.record)

    def test_restore_preserves_later_unrelated_resources_points_and_production(self):
        original = deepcopy(self.player)
        self.production.apply("local")
        self.player["resources"]["credit"]["amount"] = 24
        self.player["actionPoints"]["politicPoint"]["point"] = 40
        self.player["produce"]["3"]["dueTime"] = self.player["plans"]["3"]["dueTime"] = 85
        self.player["buildings"]["4"] = {"deployedMapKey": "another-map", "status": "producing"}
        self.player["produce"]["4"] = {"dueTime": 300}
        expected = deepcopy(self.player)
        for key in ("1", "2"):
            expected["produce"][key]["dueTime"] = original["produce"][key]["dueTime"]
            expected["plans"][key]["dueTime"] = original["plans"][key]["dueTime"]
        self.production.finish("local", restore=True)
        self.assertEqual(self.player, expected)
        self.assertFalse(self.record["active"])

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
        with patch("app.business.local_compat.local_production_debug.enabled", return_value=True):
            self.assertIsNone(check(API, {"playerId": "local"}))
            self.assertFalse(check(API, None)["succeeded"])
        with patch("app.business.local_compat.local_production_debug.enabled", return_value=False):
            self.assertFalse(check(API, {"playerId": "local"})["succeeded"])
