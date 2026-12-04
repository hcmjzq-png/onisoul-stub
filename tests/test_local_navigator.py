from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.business.local_compat import local_navigator as nav
from app.business.gameplay import GameplayService
from app.business.local_compat.local_state_debug import LocalStateDebug, NAMESPACE as DEBUG_NAMESPACE
from app.business.registry import Registry


class LocalNavigatorTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.default = {"id": "navi8000101", "colorIndex": "color1"}
        self.rental = {"navigatorId": "navi8001101", "colorIndex": "color1", "token": "session-a"}
        self.player = {"entity": {"created": True}, "navigator": deepcopy(self.default),
                       "resources": {"credit": {"amount": 500}}, "buildings": {"1": {"kept": True}}}
        self.records = {}
        self.key = (nav.NAMESPACE, "local")
        self.debug_key = (DEBUG_NAMESPACE, "local")
        self.tables = {"navigator": {
            "navi8000101": {"usageType": "default", "color1": "item12_8000101", "color2": "none"},
            "navi8001101": {"usageType": "rental", "credit": 238, "color1": "item12_8001101", "color1Image": "image"}},
            "defines": {"rental_navigator_validity_period": {"value": 2592000}}}
        self.game = GameplayService(catalog=SimpleNamespace(load=self.tables.__getitem__))
        self.service = nav.LocalNavigator(self.game, clock=lambda: self.now)
        self.debug = LocalStateDebug(self.game, None)
        self.debug.actions[nav.NEAR] = self.service.near
        self.registry = Registry()
        self.registry.register("common/getPlayerParams", self.normal_read)
        self.registry.register("politic/map/getMapData", self.normal_read)
        self.service.register(self.registry)
        for mocked in (patch.object(state, "atomic", self.atomic),
                       patch.object(state, "load", side_effect=lambda _: deepcopy(self.player)),
                       patch("app.environment.identity", return_value={"environment": "local-test"})):
            mocked.start()
            self.addCleanup(mocked.stop)

    def normal_read(self, _params, _session):
        return {"succeeded": True, "navigators": {"activeNavigator": deepcopy(self.player["navigator"])},
                "buildings": deepcopy(self.player["buildings"])}

    @contextmanager
    def atomic(self, *, player_ids, shared_keys, **kwargs):
        self.assertEqual(player_ids, ("local",))
        unit = SimpleNamespace(players={"local": deepcopy(self.player)},
                               records={key: deepcopy(self.records.get(key)) for key in shared_keys})
        yield unit
        self.player = unit.players["local"]
        self.records.update(unit.records)

    def request(self, name, params=None, session=True):
        api = name if "/" in name else nav.PREFIX + name
        return self.registry.dispatch(api, self.rental if params is None else params,
                                      {"playerId": "local"} if session else None)[1]

    def lease(self):
        return self.player[nav.LEASES]["navi8001101"]["color1"]

    def hire_and_activate(self):
        self.assertTrue(self.request("hireNavigator")["succeeded"])
        self.assertTrue(self.request("activateNavigator")["succeeded"])

    def test_hire_uses_original_cost_period_and_retries_without_double_charge(self):
        response = self.request("hireNavigator")
        self.assertEqual(response["credit"]["amount"], 262)
        self.assertEqual(self.lease()["expireAt"], 2593000)
        before = deepcopy(self.player)
        self.assertEqual(self.request("hireNavigator")["credit"], response["credit"])
        self.assertEqual(self.player, before)
        self.assertEqual(len(self.records[self.key]["batches"]), 1)

    def test_native_details_and_activation_return_actual_owned_lease(self):
        before = self.request("getNavigatorDetails", {"navigatorId": "navi8001101"})
        self.assertEqual(before["navigatorDetails"]["color1"]["status"], "hirable")
        self.assertFalse(self.request("activateNavigator")["succeeded"])
        self.hire_and_activate()
        after = self.request("getNavigatorDetails", {"navigatorId": "navi8001101"})
        self.assertEqual(after["navigatorDetails"], {"color1": {"status": "active", "expireAt": 2593000.0}})
        usable = self.request("getUsableNavigators", {})
        self.assertEqual(usable["activeNavigatorId"], "navi8001101")
        self.assertEqual(set(usable["navigatorIds"].values()), set(self.tables["navigator"]))

    def test_expiry_falls_back_and_normal_map_reports_notice_once(self):
        self.hire_and_activate()
        self.now = self.lease()["expireAt"]
        status = self.request("common/getPlayerParams", {})
        self.assertEqual(status["navigators"]["activeNavigator"], self.default)
        first = self.request("politic/map/getMapData", {})
        self.assertEqual(first["navigators"]["expiredNavigators"], {"navi8001101": {}})
        self.assertEqual(self.request("politic/map/getMapData", {})["expiredNavigators"], {})
        self.assertEqual(self.lease()["state"], "expired")
        self.assertFalse(self.request("activateNavigator")["succeeded"])

    def test_debug_near_expiry_and_notice_fold_into_undo_then_lease_undo_restores_save(self):
        baseline = deepcopy(self.player)
        self.hire_and_activate()
        ready = deepcopy(self.player)
        response = self.debug.request(nav.NEAR, {}, {"playerId": "local"})
        self.assertTrue(response["succeeded"])
        self.assertEqual(self.lease()["expireAt"], self.now + nav.NEAR_SECONDS)
        self.now += nav.NEAR_SECONDS
        self.request("politic/map/getMapData", {})
        self.assertEqual(self.player["navigator"], self.default)
        self.debug.finish("local", deepcopy(self.records[self.debug_key]), restore=True)
        self.assertEqual(self.player, ready)
        self.service.finish("local")
        self.assertEqual(self.player, {**baseline, nav.RETIRED: self.player[nav.RETIRED]})
        self.assertFalse(self.records[self.key]["active"])

    def test_invalid_color_image_key_insufficient_credit_and_nonlocal_do_not_write(self):
        baseline = deepcopy(self.player)
        for update in ({"navigatorId": {}}, {"navigatorId": "unknown"}, {"colorIndex": "color1Image"},
                       {"colorIndex": "color9"}):
            self.assertFalse(self.request("hireNavigator", {**self.rental, **update})["succeeded"])
        self.assertFalse(self.request("hireNavigator", session=False)["succeeded"])
        with patch("app.environment.identity", return_value={"environment": "cloud"}):
            self.assertFalse(self.request("hireNavigator")["succeeded"])
        self.assertEqual(self.player, baseline)
        self.player["resources"]["credit"]["amount"] = 0
        baseline = deepcopy(self.player)
        self.assertFalse(self.request("hireNavigator")["succeeded"])
        self.assertEqual(self.player, baseline)

    def test_old_session_cannot_replay_undone_writes_but_reload_can_start_new_test(self):
        self.hire_and_activate()
        self.service.finish("local")
        baseline = deepcopy(self.player)
        self.assertFalse(self.request("hireNavigator")["succeeded"])
        self.assertFalse(self.request("activateNavigator")["succeeded"])
        self.assertEqual(self.player, baseline)
        self.assertTrue(self.request("hireNavigator", {**self.rental, "token": "session-b"})["succeeded"])

    def test_consumed_credit_conflict_refuses_entire_undo(self):
        self.hire_and_activate()
        self.player["resources"]["credit"]["amount"] += 1
        before, records = deepcopy(self.player), deepcopy(self.records)
        with self.assertRaises(ValueError):
            self.service.finish("local")
        self.assertEqual(self.player, before)
        self.assertEqual(self.records, records)

    def test_failed_normal_map_does_not_consume_expiry_notice(self):
        self.hire_and_activate()
        self.now = self.lease()["expireAt"]
        self.service.reader("politic/map/getMapData", lambda *_: {"succeeded": False}, {}, {"playerId": "local"})
        self.assertTrue(self.lease()["notice"])
        self.assertEqual(self.request("politic/map/getMapData", {})["expiredNavigators"], {"navi8001101": {}})

    def test_expiry_during_map_read_returns_fallback_with_the_notice(self):
        self.hire_and_activate()

        def slow_map(*args):
            result = self.normal_read(*args)
            self.now = self.lease()["expireAt"]
            return result

        result = self.service.reader("politic/map/getMapData", slow_map, {}, {"playerId": "local"})
        self.assertEqual(result["navigators"]["activeNavigator"], self.default)
        self.assertEqual(result["navigators"]["expiredNavigators"], {"navi8001101": {}})

    def test_default_only_reads_preserve_original_save_and_no_lease_is_fake_near_success(self):
        baseline = deepcopy(self.player)
        self.assertFalse(self.debug.request(nav.NEAR, {}, {"playerId": "local"})["succeeded"])
        result = self.request("politic/map/getMapData", {})
        self.assertEqual(result["navigators"]["activeNavigator"], self.default)
        self.assertEqual(self.player, baseline)
        self.assertFalse(any(self.records.values()))
