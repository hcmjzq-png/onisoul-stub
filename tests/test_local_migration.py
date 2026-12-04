from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.business.local_compat import local_migration as migration
from app.business.gameplay import GameplayService
from app.business.local_compat.local_state_debug import LocalStateDebug
from app.business.registry import Registry


class LocalMigrationTest(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.player = {"entity": {"created": True, "country": "country30"},
                       "resources": {"credit": {"amount": 1000}},
                       "navigator": {"id": "navi1", "colorIndex": "color1"},
                       "characters": {"1": {"baseId": "keep"}}, "buildings": {"1": {"keep": True}}}
        self.records = {}
        self.key = (migration.NAMESPACE, "local")
        self.tables = {"migrate": {"migrate_0001": {"interval": 300, "credit": 480, "upperRankAllowable": 0}},
                       "beginning_equipment": {"country30": {}, "country31": {}},
                       "navigator": {"navi1": {"usageType": "default", "color1": "item12_1"}}}
        self.game = GameplayService(catalog=SimpleNamespace(load=self.tables.__getitem__))
        self.service = migration.LocalMigration(self.game, clock=lambda: self.now)
        self.registry = Registry()
        self.service.register(self.registry)
        self.debug = LocalStateDebug(self.game, None)
        self.args = {"migratePlan": "migrate_0001", "countryId": "country31", "navigatorId": "navi1",
                     "colorIndex": "color1", "migrateKey": 0}
        for mocked in (patch.object(state, "atomic", self.atomic),
                       patch.object(state, "load", side_effect=lambda _: deepcopy(self.player)),
                       patch("app.environment.identity", return_value={"environment": "local-test"})):
            mocked.start()
            self.addCleanup(mocked.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys, **kwargs):
        self.assertEqual(player_ids, ("local",))
        unit = SimpleNamespace(players={"local": deepcopy(self.player)},
                               records={key: deepcopy(self.records.get(key)) for key in shared_keys})
        yield unit
        self.player = unit.players["local"]
        self.records.update(unit.records)

    def request(self, api=migration.MIGRATE, params=None, session=True):
        return self.registry.dispatch(api, self.args if params is None else params,
                                      {"playerId": "local"} if session else None)[1]

    def test_normal_migration_writes_cooldown_and_retries_without_second_charge(self):
        before = deepcopy(self.player)
        self.assertTrue(self.request()["succeeded"])
        self.assertEqual(self.player["entity"]["country"], "country31")
        self.assertEqual(self.player["resources"]["credit"]["amount"], 520)
        self.assertEqual(self.player["characters"], before["characters"])
        self.assertEqual(self.player["buildings"], before["buildings"])
        after = deepcopy(self.player)
        self.now += 1
        self.assertTrue(self.request()["succeeded"])
        self.assertEqual(self.player, after)
        status = self.request(migration.STATUS, {})
        self.assertEqual(status["migratableTime"], 1300.0)
        self.assertEqual(status["migratePlans"]["migrate_0001"]["reason"], {"0": "canNotMigrateYet"})

    def test_active_shared_national_ledger_prevents_country_transfer(self):
        self.records[migration.NATIONAL_ACTIVE] = {"active":True,"owner":"local"}
        before = deepcopy(self.player)
        self.assertFalse(self.request()["succeeded"])
        self.assertEqual(self.player,before)

    def test_debug_clear_readback_then_both_undos_restore_save(self):
        before = deepcopy(self.player)
        self.request()
        self.assertTrue(self.debug.request(migration.CLEAR, {}, {"playerId": "local"})["succeeded"])
        self.assertEqual(self.request(migration.STATUS, {})["migratableTime"], 0)
        record = self.records[("local_state_debug_v1", "local")]
        self.debug.finish("local", deepcopy(record), restore=True)
        self.assertEqual(self.request(migration.STATUS, {})["migratableTime"], 1300)
        self.service.finish("local")
        expected = {**before, migration.RETIRED: self.player[migration.RETIRED]}
        self.assertEqual(self.player, expected)
        self.assertFalse(self.request()["succeeded"])

    def test_missing_credit_invalid_target_key_color_and_nonlocal_never_write(self):
        before = deepcopy(self.player)
        invalid = ({"countryId": "unknown"}, {"migrateKey": 1}, {"migrateKey": False},
                   {"navigatorId": "unknown"}, {"colorIndex": "color99"}, {"migratePlan": {}})
        for update in invalid:
            self.assertFalse(self.request(params={**self.args, **update})["succeeded"])
        self.assertFalse(self.request(session=False)["succeeded"])
        with patch("app.environment.identity", return_value={"environment": "cloud"}):
            self.assertFalse(self.request()["succeeded"])
        self.assertEqual(self.player, before)
        self.assertFalse(any(self.records.values()))
        self.player["resources"]["credit"]["amount"] = 0
        before = deepcopy(self.player)
        self.assertFalse(self.request()["succeeded"])
        self.assertEqual(self.player, before)

    def test_active_event_is_locked_and_rejected_without_country_change(self):
        self.records[migration.TURF_ACTIVE] = {"eventId": "test", "closesAt": 1200}
        before = deepcopy(self.player)
        self.assertFalse(self.request()["succeeded"])
        self.assertEqual(self.player, before)
        self.assertIsNone(self.records.get(self.key))

    def test_keep_ends_checkpoint_but_cannot_bypass_cooldown_or_repeat_initial_gifts(self):
        self.request()
        self.service.finish("local", restore=False)
        after = deepcopy(self.player)
        self.assertFalse(self.request(params={**self.args, "countryId": "country30"})["succeeded"])
        self.assertEqual(self.player, after)
        self.now = 1301
        self.assertTrue(self.request(params={**self.args, "countryId": "country30"})["succeeded"])
        self.assertEqual(self.player["resources"]["credit"]["amount"], 40)
        self.assertEqual(self.player["characters"], after["characters"])

    def test_undo_refuses_changed_credit_or_country_and_keeps_everything(self):
        self.request()
        self.player["resources"]["credit"]["amount"] += 1
        before, records = deepcopy(self.player), deepcopy(self.records)
        with self.assertRaises(ValueError):
            self.service.finish("local")
        self.assertEqual(self.player, before)
        self.assertEqual(self.records, records)

    def test_clear_without_cooldown_is_not_a_fake_success_and_country_shape_matches_pc(self):
        self.assertFalse(self.debug.request(migration.CLEAR, {}, {"playerId": "local"})["succeeded"])
        result = self.request(migration.COUNTRIES, {"migratePlan": "migrate_0001"})
        self.assertEqual(result["selfCountry"], {"country": "country30", "rank": 0.0})
        self.assertEqual(result["countries"]["country31"], {"migratable": True, "rank": 0.0})
        self.assertFalse(result["countries"]["country30"]["migratable"])
