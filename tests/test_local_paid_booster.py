from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.business.local_compat import local_paid_booster as paid
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER
from app.business.gameplay import GameplayService
from app.business.local_compat.local_state_debug import LocalStateDebug, NAMESPACE as DEBUG_NAMESPACE


class PaidBoosterTest(unittest.TestCase):
    def setUp(self):
        self.player = {"entity": {"created": True}, "characters": {}, "equips": {}, "items": {},
                       "counters": {"characterCount": 0}, "resources": {"credit": {"amount": 100}}}
        self.tables = {"booster_packs": {paid.PACK: {"credit": 50, "creditSingleA": 25, "creditSingleB": 35,
                                                   "creditSingleC": 50, "creditSingleD": 50, "creditSingleE": 50}},
                       "item01": {code: {"enable": True, "category": "character", "parameterId": "card"} for code in paid.POOL},
                       "character": {"card": {"atk": 10, "def": 20, "int": 30, "voice": "voice"}}}
        self.tables["booster_packs"][paid.CLASSIC_PACK] = {
            **self.tables["booster_packs"][paid.PACK], "giftQuantity": 10, "giftCredit": 500,
            "creditGiftA": 250, "creditGiftB": 350,
        }
        self.game = GameplayService(catalog=SimpleNamespace(load=self.tables.__getitem__))
        self.game._possession_limits = lambda _: {"character": {"result": 2}}
        self.service = paid.LocalPaidBooster(self.game, choose=lambda pool: pool[0])
        self.debug = LocalStateDebug(self.game, None)
        self.records = {}
        self.key = (paid.NAMESPACE, "local")
        for mocked in (patch.object(state, "atomic", self.atomic),
                       patch.object(state, "snapshot", self.atomic),
                       patch.object(state, "load", lambda _: deepcopy(self.player)),
                       patch("app.environment.identity", return_value={"environment": "local-test"})):
            mocked.start(); self.addCleanup(mocked.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys, **kwargs):
        unit = SimpleNamespace(players={"local": deepcopy(self.player)},
                               records={key: deepcopy(self.records.get(key)) for key in shared_keys})
        yield unit
        self.player = unit.players["local"]; self.records.update(unit.records)

    def buy(self, operation="paid-intent-00000001", cost=25, **kwargs):
        return self.service.buy({"boosterPackId": paid.PACK, "quantity": 1, "cost": cost,
                                 "operationId": operation, **kwargs}, {"playerId": "local"})

    def test_real_purchase_charges_grants_and_advances_server_read_range(self):
        self.service.prepare("local")
        body = self.buy()
        self.assertTrue(body["succeeded"])
        self.assertEqual(body["credit"]["amount"], 75)
        self.assertEqual(body["items"], {"0": {paid.POOL[0]: 1}})
        self.assertEqual(len(body["characters"]), 1)
        self.assertEqual(self.service.read({}, {"playerId": "local"})["creditStepCount"]["singleRange"], "rangeB")
        self.assertEqual(self.player[paid.STEPS], {"single": 1, "gift": 0})

    def test_retries_do_not_charge_or_award_twice_and_next_intent_uses_next_price(self):
        self.service.prepare("local")
        self.buy(); before = deepcopy(self.player)
        self.assertEqual(self.buy()["credit"]["amount"], 75)
        self.assertEqual(self.player, before)
        self.assertTrue(self.buy("paid-intent-00000002", 35)["succeeded"])
        self.assertEqual(self.player["resources"]["credit"]["amount"], 40)
        self.assertEqual(len(self.player["characters"]), 2)

    def test_stale_quote_refreshes_price_without_any_mutation(self):
        self.service.prepare("local"); self.buy()
        before, records = deepcopy(self.player), deepcopy(self.records)
        body = self.buy("paid-intent-00000002", 25)
        self.assertEqual(body["ErrorCode"], 1)
        self.assertEqual(body["creditStepCount"]["singleRange"], "rangeB")
        self.assertEqual((self.player, self.records), (before, records))

    def test_reset_and_two_level_undo_preserve_original_balance_inventory_and_retired_ids(self):
        before = deepcopy(self.player); self.service.prepare("local"); self.buy()
        ready = deepcopy(self.player)
        self.assertTrue(self.debug.request(paid.RESET, {}, {"playerId": "local"})["succeeded"])
        self.assertEqual(self.service.ranges(self.player)["singleRange"], "rangeA")
        self.debug.finish("local", self.records[(DEBUG_NAMESPACE, "local")], restore=True)
        self.assertEqual(self.player, ready)
        self.service.finish("local")
        retired = self.player.pop(paid.OPERATIONS)
        self.assertEqual(retired["paid-intent-00000001"]["status"], "undone")
        self.assertGreater(self.player.pop(CHARACTER_DEBUG_HIGH_WATER), 0)
        self.assertEqual(self.player, before)

    def test_undo_tombstone_rejects_late_purchase_after_new_test_starts(self):
        self.service.prepare("local"); self.buy(); self.service.finish("local")
        self.service.prepare("local"); before = deepcopy(self.player)
        self.assertFalse(self.buy()["succeeded"])
        self.assertEqual(self.player, before)
        self.assertTrue(self.buy("paid-intent-00000002")["succeeded"])

    def test_used_prize_or_changed_balance_rejects_whole_undo(self):
        self.service.prepare("local"); self.buy()
        self.player["protectedCards"] = {"characters": ["1"]}
        with self.assertRaises(ValueError): self.service.finish("local")
        self.player.pop("protectedCards"); self.player["resources"]["credit"]["amount"] += 1
        before, records = deepcopy(self.player), deepcopy(self.records)
        with self.assertRaises(ValueError): self.service.finish("local")
        self.assertEqual((self.player, self.records), (before, records))

    def test_capacity_and_credit_fail_atomically(self):
        self.service.prepare("local")
        self.player["characters"] = {"1": {}, "2": {}}
        before = deepcopy(self.player)
        self.assertFalse(self.buy()["succeeded"]); self.assertEqual(self.player, before)
        self.player["characters"] = {}; self.player["resources"]["credit"]["amount"] = 24
        before = deepcopy(self.player)
        self.assertFalse(self.buy()["succeeded"]); self.assertEqual(self.player, before)

    def test_invalid_or_unprepared_and_nonlocal_requests_fail_without_writes(self):
        before = deepcopy(self.player)
        self.assertFalse(self.buy()["succeeded"])
        self.assertFalse(self.debug.request(paid.RESET, {}, {"playerId": "local"})["succeeded"])
        self.service.prepare("local")
        for args in ({"boosterPackId": "unknown"}, {"quantity": 10}, {"operationId": "short"}):
            self.assertFalse(self.buy(**args)["succeeded"])
        with patch("app.environment.identity", return_value={"environment": "cloud"}):
            self.assertFalse(self.buy()["succeeded"])
        self.assertEqual(self.player, before)
