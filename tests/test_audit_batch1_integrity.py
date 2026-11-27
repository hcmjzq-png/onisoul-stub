"""Batch 1-A regressions, using memory state only; no live client or database."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.business import decks, placeholders
from app.business.production_modifiers import ProductionModifiers
from app.business.production_task_actions import LEGACY_RETRY_SECONDS, RECEIPTS
from app.business.registry import Registry
from app.business.travel_trade import TravelTrade
from app.main import build_registry
from app.state import StateConflictError
from tests import test_character_items as item_fixture
from tests import test_production_lifecycle as production_fixture
from tests import test_travel_trade as travel_fixture

ACCEL = production_fixture.ACCEL
DANGEROUS_WRITES = ("deck/setSkillSlot", "deck/setSkillcoins", "deck/gradeUpEquip",
                    "politic/map/switchMap", "politic/boosterPack/buy", "politic/boosterPack/buyWithItem",
                    "politic/mypage/playNineGridGacha", "politic/mypage/claimReward")


class AccelerationIntegrityTest(unittest.TestCase):
    def setUp(self):
        self.f = production_fixture.ProductionLifecycleTest()
        self.f.setUp()
        self.task = self.f.auto()
        player = self.f.saved()
        player["resources"]["credit"]["amount"] = 100
        self.f.save(player)

    def call(self, **params):
        return self.f.call(ACCEL, **{"buildingId": 1, "id": "produce_accel_0001",
                                    "count": "1", **params})

    def credit(self):
        return self.f.saved()["resources"]["credit"]["amount"]

    def test_explicit_receipt_replays_after_reload_expiry_and_harvest(self):
        first = self.call(operationId="a" * 32)
        self.assertTrue(first["succeeded"], first)
        saved = self.f.saved()
        self.f.now += LEGACY_RETRY_SECONDS + 1
        self.f.mount()
        self.assertEqual(self.call(operationId="a" * 32), first)
        self.assertEqual(self.f.saved(), saved)
        self.f.now = first["producings"]["1"]["dueTime"]
        self.assertTrue(self.f.call(production_fixture.HARVEST, buildingIds=[1])["succeeded"])
        saved = self.f.saved()
        self.assertEqual(self.call(operationId="a" * 32), first)
        self.assertEqual(self.f.saved(), saved)

    def test_explicit_key_conflict_and_invalid_key_never_charge(self):
        self.call(operationId="a" * 32)
        saved = self.f.saved()
        for params in ({"operationId": "a" * 32, "count": "2"},
                       {"operationId": ""}, {"operationId": None}, {"operationId": True}):
            with self.subTest(params=params):
                self.assertFalse(self.call(**params)["succeeded"])
                self.assertEqual(self.f.saved(), saved)

    def test_native_body_ten_resends_charge_once_even_after_reload(self):
        first = self.call()
        for retry in range(10):
            self.f.now += 3
            if retry == 4:
                self.f.mount()
            self.assertEqual(self.call(), first)
        self.assertEqual(self.credit(), 99)
        self.assertEqual(self.f.saved()["produce"]["1"]["dueTime"], self.task["dueTime"] - 600)
        self.assertEqual(self.call(count=1, buildingId=1.0), first)

    def test_different_native_clicks_and_late_old_retry_do_not_double_charge(self):
        self.call()
        second = self.call(id="produce_accel_0002")
        self.assertTrue(second["succeeded"], second)
        self.assertEqual(self.credit(), 96)
        saved = self.f.saved()
        self.assertFalse(self.call()["succeeded"])
        self.assertEqual(self.f.saved(), saved)
        self.assertEqual(self.call(id="produce_accel_0002"), second)

    def test_same_tier_new_explicit_clicks_and_target_times_are_distinct(self):
        for op in ("a" * 32, "b" * 32):
            self.assertTrue(self.call(operationId=op)["succeeded"])
        for _ in range(2):
            due = self.f.saved()["produce"]["1"]["dueTime"]
            result = self.call(expectedDueTime=due)
            self.assertTrue(result["succeeded"], result)
            self.assertEqual(self.call(expectedDueTime=due), result)
        self.assertEqual(self.credit(), 96)

    def test_short_window_expires_and_prunes_legacy_receipts(self):
        self.call()
        self.f.now += LEGACY_RETRY_SECONDS + 1
        self.assertTrue(self.call()["succeeded"])
        self.assertEqual(self.credit(), 98)
        self.assertEqual(len(self.f.saved()[RECEIPTS]["legacy"]), 1)

    def test_delayed_native_retry_cannot_debit_next_task_generation(self):
        self.call()
        player = self.f.saved()
        engine = self.f.service.automatic_production
        engine.plans(player)["1"]["generation"] = "next-cycle"
        self.f.save(player)
        saved = self.f.saved()
        self.assertFalse(self.call()["succeeded"])
        self.assertEqual(self.f.saved(), saved)

    def test_explicit_fifo_survives_json_key_sorting_and_replay_is_not_lru(self):
        with patch("app.business.production_task_actions.MAX_EXPLICIT_RECEIPTS", 2):
            first = self.call(operationId="f" * 32)
            second = self.call(operationId="a" * 32)
            self.assertEqual(self.call(operationId="f" * 32), first)
            self.f.save(json.loads(json.dumps(self.f.saved(), sort_keys=True)))
            self.f.mount()
            third = self.call(operationId="b" * 32)
            self.assertTrue(third["succeeded"], third)
            ledger = self.f.saved()[RECEIPTS]
            self.assertEqual(ledger["explicitOrder"], ["a" * 32, "b" * 32])
            self.assertEqual(set(ledger["explicit"]), {"a" * 32, "b" * 32})
            self.assertEqual(self.call(operationId="a" * 32), second)
            self.assertEqual(self.call(operationId="b" * 32), third)
            saved = self.f.saved()
            self.assertFalse(self.call(operationId="a" * 32, count="2")["succeeded"])
            self.assertEqual(self.f.saved(), saved)
            self.assertEqual(self.credit(), 97)
            self.assertTrue(self.call(operationId="c" * 32)["succeeded"])
            self.assertEqual(self.f.saved()[RECEIPTS]["explicitOrder"], ["b" * 32, "c" * 32])
            self.assertEqual(self.credit(), 96)

    def test_explicit_fifo_migrates_old_receipts_without_order_by_insertion_time(self):
        self.call(operationId="f" * 32)
        self.f.now += 1
        second = self.call(operationId="a" * 32)
        player = self.f.saved()
        del player[RECEIPTS]["explicitOrder"]
        self.f.save(json.loads(json.dumps(player, sort_keys=True)))
        self.f.mount()
        with patch("app.business.production_task_actions.MAX_EXPLICIT_RECEIPTS", 2):
            self.assertEqual(self.call(operationId="a" * 32), second)
            self.assertEqual(self.f.saved()[RECEIPTS]["explicitOrder"], ["f" * 32, "a" * 32])
            self.assertTrue(self.call(operationId="b" * 32)["succeeded"])
            ledger = self.f.saved()[RECEIPTS]
            self.assertEqual(ledger["explicitOrder"], ["a" * 32, "b" * 32])
            self.assertNotIn("f" * 32, ledger["explicit"])
            self.assertEqual(self.credit(), 97)

    def test_fifo_eviction_and_debit_both_roll_back_on_save_conflict(self):
        with patch("app.business.production_task_actions.MAX_EXPLICIT_RECEIPTS", 1):
            first = self.call(operationId="a" * 32)
            saved = self.f.saved()
            with patch.object(self.f.service, "_save", side_effect=StateConflictError("audit conflict")):
                self.assertFalse(self.call(operationId="b" * 32)["succeeded"])
            self.assertEqual(self.f.saved(), saved)
            self.assertEqual(self.call(operationId="a" * 32), first)
            self.assertTrue(self.call(operationId="b" * 32)["succeeded"])
            self.assertEqual(self.f.saved()[RECEIPTS]["explicitOrder"], ["b" * 32])
            self.assertEqual(self.credit(), 98)

    def test_legacy_capacity_refuses_extra_intents_without_evicting_window(self):
        with patch("app.business.production_task_actions.MAX_LEGACY_RECEIPTS", 1):
            self.call()
            saved = self.f.saved()
            self.assertFalse(self.call(count="2")["succeeded"])
            self.assertEqual(self.f.saved(), saved)

    def test_concurrent_native_and_explicit_requests_commit_once(self):
        for params in ({}, {"operationId": "c" * 32}):
            before = self.credit()
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda _: self.call(**params), range(8)))
            self.assertTrue(all(result == results[0] for result in results))
            self.assertTrue(results[0]["succeeded"], results[0])
            self.assertEqual(self.credit(), before - 1)

    def test_failed_cas_commits_neither_debit_nor_receipt(self):
        saved = self.f.saved()
        with patch.object(self.f.service, "_save", side_effect=StateConflictError("audit conflict")):
            self.assertFalse(self.call(operationId="d" * 32)["succeeded"])
        self.assertEqual(self.f.saved(), saved)
        self.assertTrue(self.call(operationId="d" * 32)["succeeded"])
        self.assertEqual(self.credit(), 99)


class PlaceholderIntegrityTest(unittest.TestCase):
    def test_dangerous_unimplemented_writes_are_honest_contract_errors(self):
        registry = Registry().register_contract_defaults()
        for api in DANGEROUS_WRITES:
            with self.subTest(api=api):
                params, session = {"token": "unchanged"}, {"playerId": "memory"}
                before = deepcopy((params, session))
                status, body = registry.dispatch(api, params, session)
                self.assertEqual(status, 200)
                self.assertIs(body["succeeded"], False)
                self.assertIn("尚未开放", body.get("errorReason", body.get("message", "")))
                if api in placeholders.RECOVERABLE_WRITES:
                    self.assertTrue(body["recoverable"])
                    self.assertNotIn("errorReason", body)
                self.assertIn(api, placeholders.BLOCKED_WRITES)
                self.assertEqual((params, session), before)

    def test_nonlocal_real_registry_mounts_growth_and_keeps_remaining_writes_blocked(self):
        # "cloud" is a registration-only fixture; any DB access fails this test.
        with patch.dict("os.environ", {"ONI_ENVIRONMENT": "cloud", "ONI_INSTANCE_ID": "audit-registry-fixture",
                                       "ONI_BUILD_ID": "audit-fixture"}), \
                patch("app.db.connection", side_effect=AssertionError("unexpected DB access")):
            registry = build_registry()
            for api in DANGEROUS_WRITES:
                with self.subTest(api=api):
                    if api in {"deck/setSkillSlot", "deck/setSkillcoins", "deck/gradeUpEquip"}:
                        # Item45 replaces these placeholders with owned-state
                        # services. Inspect registration only; do not touch SQL.
                        self.assertEqual(registry._handlers[api].__module__, "app.business.gameplay")
                        continue
                    self.assertEqual(registry._handlers[api].__module__, "app.business.placeholders")
                    status, body = registry.dispatch(api, {}, {"playerId": "audit-memory"})
                    self.assertEqual(status, 200)
                    self.assertIs(body["succeeded"], False)
                    self.assertIn("尚未开放", body.get("errorReason", body.get("message", "")))


class FormationIntegrityTest(unittest.TestCase):
    def setUp(self):
        self.player = {"characters": {str(i): {"baseId": "character", "voice": "voice", "grade": 2,
                                             "int": 1100, "intAdd": 100, "skills": {}}
                                      for i in range(1, 6)},
                       "equips": {str(i): {"baseId": "equip", "int": 30, "intAdd": 5}
                                  for i in range(1, 6)}, "tactics": {}}
        self.level = {"attackDeckCount": 1}
        self.player["decks"] = decks.initialize(self.player, self.level, {}, {})
        self.formation = self.player["decks"]["politic"]["0"]
        self.formation["ids"] = {str(i): i + 1 for i in range(5)}
        self.definitions = {"equip": {"equipGrade": 2}}
        service = SimpleNamespace(catalog=SimpleNamespace(load=lambda _: self.definitions))
        self.modifiers, self.trade = ProductionModifiers(service), TravelTrade(service)

    def totals(self):
        before = deepcopy(self.player)
        produced = self.modifiers.skills(self.player)[1]
        view = self.trade.deck_view(self.player)
        self.assertEqual(produced, view["totalIntelligence"])
        self.assertEqual(sum(v["int"] + v["intAdd"] for v in view["politicDeck"].values()), produced)
        self.assertEqual(self.player, before)
        return produced

    def test_full_partial_and_empty_equipment_have_consistent_nonduplicated_totals(self):
        for slots in ({}, {"0": "1", "2": "3", "1": "empty"},
                      {str(i): str(i + 1) for i in range(5)}):
            with self.subTest(slots=slots):
                self.formation["equip"] = slots
                self.assertEqual(self.totals(), 5500 + 30 * sum(v != "empty" for v in slots.values()))
                self.assertEqual(decks.validate(self.player["decks"], self.player, self.level), self.player["decks"])

    def test_equipment_grade_gate_matches_in_both_systems(self):
        self.formation["equip"] = {"0": "1"}
        for required, expected in ((1, 5530), (2, 5530), (3, 5500)):
            self.definitions["equip"]["equipGrade"] = required
            self.assertEqual(self.totals(), expected)

    def test_old_invalid_equipment_is_ignored_on_read_but_save_remains_strict(self):
        for slots, extra in (({"0": "1", "1": "1"}, 30), ({"0": 1.0, "1": "1"}, 30),
                             ({"0": "99"}, 0), ({"5": "1"}, 0), ({"0": None, "1": "2"}, 30)):
            self.formation["equip"] = slots
            before = deepcopy(self.player)
            with self.subTest(slots=slots):
                with self.assertRaises(ValueError):
                    decks.validate(self.player["decks"], self.player, self.level)
                self.assertEqual(self.totals(), 5500 + extra)
                self.assertEqual(self.player, before)
        for empty in (None, "empty"):
            self.formation["equip"] = {"0": "1", "1": "1", "2": "3"}
            if empty is None:
                self.formation["ids"].pop("0", None)
            else:
                self.formation["ids"]["0"] = empty
            before = deepcopy(self.player)
            with self.assertRaises(ValueError):
                decks.validate(self.player["decks"], self.player, self.level)
            self.assertEqual(self.totals(), 4400 + 60)
            self.assertEqual(self.player, before)
            # Bootstrap/read leaves the old formation intact so the UI can repair it.
            self.assertEqual(decks.initialize(self.player, self.level, {}, {}), self.player["decks"])

    def test_same_equipment_can_be_reused_across_distinct_decks(self):
        for kind in decks.KINDS:
            for formation in self.player["decks"][kind].values():
                formation["ids"], formation["equip"] = {"0": 1}, {"0": "1"}
        decks.validate(self.player["decks"], self.player, self.level)

    def test_malformed_old_equipment_slots_are_ignored_on_read(self):
        for slots in (None, [], "broken"):
            self.formation["equip"] = slots
            with self.subTest(slots=slots):
                self.assertEqual(self.totals(), 5500)
                with self.assertRaises(ValueError):
                    decks.validate(self.player["decks"], self.player, self.level)

    def test_first_eligible_owned_post_counts_duplicate_equipment_once(self):
        self.formation["equip"] = {"2": "1", "1": "1", "0": "1", "3": "2"}
        self.player["characters"]["1"]["grade"] = 1
        self.assertEqual(set(decks.equipped_cards(self.player, self.formation, self.definitions)), {"1", "3"})
        self.assertEqual(self.totals(), 5560)
        self.player["equips"]["2"]["baseId"] = "missing-definition"
        self.assertEqual(self.totals(), 5530)

    def test_grade_parser_matches_combat_integer_type_and_range_rules(self):
        self.formation["equip"] = {"0": "1"}
        for target, field in ((self.player["characters"]["1"], "grade"),
                              (self.definitions["equip"], "equipGrade")):
            for invalid in (None, True, "2", 1.5, 0, 11, float("nan"), float("inf")):
                with self.subTest(field=field, invalid=invalid):
                    target[field] = invalid
                    with self.assertRaisesRegex(ValueError, "integer parameter"):
                        decks.equipped_cards(self.player, self.formation, self.definitions)
            del target[field]
            with self.assertRaisesRegex(ValueError, "integer parameter required"):
                decks.equipped_cards(self.player, self.formation, self.definitions)
            target[field] = 2.0
            self.assertEqual(self.totals(), 5530)

    def test_real_ability_stone_growth_is_not_added_twice(self):
        fixture = item_fixture.CharacterItemTests()
        fixture.setUp()
        stone = "potion0000411"
        player = fixture.saved()
        player["characters"]["90"].update(int=1000.0, intAdd=0.0, skills={})
        player["items"][fixture.catalog.load("potion")[stone]["itemID"]] = 10
        fixture.save(player)
        result = fixture.call(potionId=stone, count=10)
        self.assertNotIn("errorReason", result)
        player = fixture.saved()
        self.assertEqual((player["characters"]["90"]["int"], player["characters"]["90"]["intAdd"]), (1100, 100))
        player["decks"]["politic"]["0"] = {"ids": {"0": 90}, "equip": {}, "tactics": {}}
        self.assertEqual(ProductionModifiers(fixture.service).skills(player)[1], 1100)
        self.assertEqual(TravelTrade(fixture.service).deck_view(player)["totalIntelligence"], 1100)


class HistoricalEquipmentRequestTest(unittest.TestCase):
    def test_manual_production_start_and_harvest_ignore_stale_equipment_slots(self):
        fixture = production_fixture.ProductionLifecycleTest()
        fixture.setUp()
        fixture.tables["equip"] = {"audit-equip": {"equipGrade": 1}}
        for slots in ({"0": "7", "1": "7"}, {"0": "7", "4": "8"}, {"0": "7", "1": "999"}):
            with self.subTest(slots=slots):
                bid = "building200_037_01_01_1_1"
                player = fixture.place(bid)
                card = deepcopy(player["characters"]["1"])
                card.update(int=1100, intAdd=100, grade=1, skills={})
                player["characters"].update({"1": card, "90": deepcopy(card)})
                player["equips"] = {"7": {"baseId": "audit-equip", "int": 30},
                                    "8": {"baseId": "audit-equip", "int": 9000}}
                formation = {"ids": {"0": 1, "1": 90}, "equip": slots, "tactics": {}}
                player["decks"]["politic"]["0"] = formation
                fixture.save(player)
                refused = fixture.call("deck/setDecks", decks=deepcopy(player["decks"]))
                self.assertRegex(refused["errorReason"], "duplicate equip|empty character slot|equip contains an unowned")
                self.assertEqual(fixture.saved(), player)
                self.assertEqual(ProductionModifiers(fixture.service).skills(player)[1], 2230)
                started = fixture.call(production_fixture.START, buildingId=1, productId=bid)
                self.assertTrue(started["succeeded"], started)
                fixture.now = fixture.saved()["produce"]["1"]["dueTime"]
                harvested = fixture.call(production_fixture.HARVEST, buildingIds=[1])
                self.assertTrue(harvested["succeeded"], harvested)
                self.assertTrue(harvested["producings"]["1"]["reward"])
                self.assertEqual(fixture.saved()["decks"]["politic"]["0"], formation)

    def test_mounted_travel_status_ignores_stale_equipment_without_rewriting_save(self):
        fixture = travel_fixture.TravelTradeTests()
        fixture.setUp()
        fixture.tables["equip"] = {"audit-equip": {"equipGrade": 1}}
        player = fixture.saved()
        member = next(iter(player["characters"]))
        player["characters"]["90"] = deepcopy(player["characters"][member])
        player["equips"] = {"7": {"baseId": "audit-equip", "int": 30},
                            "8": {"baseId": "audit-equip", "int": 9000}}
        for slots in ({"0": "7", "1": "7"}, {"0": "7", "4": "8"}, {"0": "7", "1": "999"}):
            with self.subTest(slots=slots):
                player["decks"]["politic"]["0"] = {
                    "ids": {"0": member, "1": 90}, "equip": slots, "tactics": {}}
                fixture.states.save(player, fixture.session["playerId"])
                before = fixture.saved()
                result = fixture.call("getStatus3")
                self.assertNotIn("errorReason", result)
                self.assertEqual(result["0"]["totalIntelligence"], 2030)
                self.assertEqual(fixture.saved(), before)


if __name__ == "__main__":
    unittest.main()
