"""C-group isolated registration, real small table samples and state invariants."""
from tests.test_audit_batch1_errors_missions import assert_failure, failure_message
import copy
import json
import hashlib
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from app import state
from app.business import character_collection
from app.business.card_growth_services import CardGrowthServices, SOUL_COLORS
from app.business.gameplay import GameplayService
from app.business.decks import character_wire
from app.business.registry import Registry
from app.protocol.envelope import parse_params
from app.tables import TableCatalog, MissingTableError
from tools.gameplay_smoke import MemorySessions, MemoryState

FIXTURES = Path(__file__).parent / "fixtures"


class GrowthCatalog(TableCatalog):
    def __init__(self):
        directory = FIXTURES / "gameplay" / "tables"
        super().__init__(directory, directory / "table_list.tsv")
        self.samples = {name: json.loads((FIXTURES / "card_growth" / (name + ".json")).read_text(encoding="utf-8"))[name]
                        for name in ("character", "equip", "defines", "tactics")}

    def load(self, name):
        if name in ("equip", "tactics"):
            return copy.deepcopy(self.samples[name])
        rows = super().load(name)
        return {**rows, **copy.deepcopy(self.samples.get(name, {}))}


class CardGrowthTest(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions = MemoryState(), MemorySessions()
        self.reload()
        self.session, _ = self.service._issue_login("c-card-growth")
        self.service.create_player(dict(username="C test", countryId="country01",
                                        navigatorId="navi8000101", colorIndex="color1"), self.session)
        p = self.saved()
        p["characters"]["90"] = copy.deepcopy(p["characters"]["1"])
        p["characters"]["91"] = copy.deepcopy(p["characters"]["1"])
        p["characters"]["90"]["baseId"] = "chara1_00001_01"
        p["characters"]["91"]["baseId"] = "chara1_00002_01"
        p["equips"] = {"80": {"baseId": "equip_00000_01", "grade": 1.0}}
        p["characterStore"] = {"nextOpenLimit": 3600, "lastOpenDate": 0}
        p["counters"]["characterCount"] = len(p["characters"])
        self.save(p)

    def reload(self):
        self.service = GameplayService(catalog=GrowthCatalog(), load_state=self.states.load,
                                       save_state=self.states.save, session_store=self.sessions)
        self.registry = self.service.register(Registry()).register_contract_defaults()

    def saved(self):
        return self.states.load(self.session["playerId"])

    def save(self, value):
        self.states.save(value, self.session["playerId"])

    def call(self, api, **params):
        status, body = self.registry.dispatch(api, params, self.session)
        self.assertEqual(status, 200)
        return body

    def transfer(self, into=None, out=None, **params):
        return self.call("deck/transferStoreCharacters", toStoreIds=into or [], toCharacterIds=out or [], **params)

    def test_sale_prices_ids_and_reload(self):
        before = self.saved()["resources"]["gold"]["amount"]
        result = self.call("deck/sellCharacters", characterIds=[90, "91"])
        self.assertEqual(result["sellPrice"], 600.0)
        self.assertEqual(result["characterIds"], {"0": 90.0, "1": 91.0})
        self.assertEqual(self.call("deck/sellEquips", equipIds=[80])["sellPrice"], 150.0)
        self.reload()
        self.assertNotIn("90", self.call("common/getCharacters"))
        self.assertEqual(self.call("common/getEquips"), {})
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], before + 750)

    def test_sale_retry_cannot_pay_twice_even_after_login(self):
        self.call("deck/sellCharacters", characterIds=[90])
        self.session, _ = self.service._issue_login("c-card-growth")
        before = self.saved()
        assert_failure(self, self.call("deck/sellCharacters", characterIds=[90]))
        self.assertEqual(self.saved(), before)

    def test_character_collection_keeps_old_grade_after_warehouse_transfer_and_sale(self):
        player = self.saved()
        player.pop(character_collection.HISTORY)
        player["characters"]["90"]["grade"] = 7.0
        player["characters"]["91"]["grade"] = 3.0
        self.save(player)
        with patch("app.business.card_growth_services.time.time", return_value=10000):
            self.assertTrue(self.transfer(into=[90])["succeeded"])
        before = self.saved()
        self.assertIn("90", before["storedCharacters"])
        self.assertNotIn(character_collection.HISTORY, before)
        self.assertEqual(self.call(character_collection.API)["101"], 7)
        self.assertEqual(self.saved(), before)
        with patch("app.business.card_growth_services.time.time", return_value=13601):
            self.assertTrue(self.transfer(out=[90])["succeeded"])
        self.assertTrue(self.call("deck/sellCharacters", characterIds=[90])["succeeded"])
        self.reload()
        self.assertNotIn("90", self.saved()["characters"])
        self.assertEqual(self.saved()[character_collection.HISTORY], {"chara1_00001_01": 7})
        self.assertEqual(self.call(character_collection.API)["101"], 7)

    def test_invalid_batch_has_no_partial_sale(self):
        before = self.saved()
        for ids in ([90, 999], [90, "090"], [True], [90.5], [], "90", [90] * 9):
            assert_failure(self, self.call("deck/sellCharacters", characterIds=ids))
            self.assertEqual(self.saved(), before)

    def test_avatar_all_deck_kinds_and_protection_block_sale(self):
        for kind in ("attack", "defense", "politic", "quest", "strategy", "siege"):
            p = self.saved(); p["decks"][kind]["0"]["ids"]["0"] = 90.0; self.save(p)
            before = self.saved()
            assert_failure(self, self.call("deck/sellCharacters", characterIds=[90]))
            self.assertEqual(self.saved(), before)
            p["decks"][kind]["0"]["ids"].pop("0"); self.save(p)
        assert_failure(self, self.call("deck/sellCharacters", characterIds=[self.saved()["decks"]["avatar"]["id"]]))
        self.call("deck/setCharacterProtect", characterIds=[90], enable=True)
        assert_failure(self, self.call("deck/sellCharacters", characterIds=[90]))
        self.call("deck/setEquipProtect", equipIds=[80], enable=True)
        assert_failure(self, self.call("deck/sellEquips", equipIds=[80]))

    def test_equipped_card_and_gold_overflow_atomic_rejection(self):
        p = self.saved(); p["decks"]["quest"]["0"]["equip"]["0"] = "80"; self.save(p)
        assert_failure(self, self.call("deck/sellEquips", equipIds=[80]))
        p["resources"]["gold"]["amount"] = p["resources"]["gold"]["maxAmount"]; self.save(p)
        before = self.saved()
        self.assertIn("overflow", failure_message(self, self.call("deck/sellCharacters", characterIds=[90])))
        self.assertEqual(self.saved(), before)

    def test_transfer_rejects_protection_in_both_directions_and_preserves_record(self):
        self.call("deck/setCharacterProtect", characterIds=[90], enable=True)
        original = self.saved()["characters"]["90"]
        before = self.saved()
        self.assertIn("protected", self.transfer([91, 90])["errorReason"])
        self.assertEqual(self.saved(), before)
        self.call("deck/setCharacterProtect", characterIds=[90], enable=False)
        with patch("app.business.card_growth_services.time.time", return_value=10000):
            result = self.transfer([90])
        self.assertEqual(result["characterCount"], 1.0)
        self.assertEqual(result["lastOpenDate"], 10000.0)
        self.assertEqual(result["nextOpenLimit"], 3600.0)
        self.reload()
        self.assertEqual(self.call("deck/getCharactersInStore")["90"], character_wire(original))
        self.assertNotIn("90", self.call("common/getCharacters"))
        self.call("deck/setCharacterProtect", characterIds=[90], enable=True)
        before = self.saved()
        with patch("app.business.card_growth_services.time.time", return_value=13601):
            self.assertIn("protected", self.transfer([91], [90])["errorReason"])
            self.assertEqual(self.saved(), before)
            self.call("deck/setCharacterProtect", characterIds=[90], enable=False)
            self.assertTrue(self.transfer(out=[90])["succeeded"])
        self.assertEqual(self.saved()["characters"]["90"], original)
        self.assertEqual(self.saved()["counters"]["characterCount"], len(self.saved()["characters"]))

    def test_cooldown_boundary_retry_and_atomic_swap(self):
        with patch("app.business.card_growth_services.time.time", return_value=10000):
            self.transfer([90])
            before = self.saved()
            assert_failure(self, self.transfer([90]))
            self.assertEqual(self.saved(), before)
        with patch("app.business.card_growth_services.time.time", return_value=13600):
            self.assertIn("cooling", failure_message(self, self.transfer([91], [90])))
            self.assertEqual(self.saved(), before)
        with patch("app.business.card_growth_services.time.time", return_value=13601):
            self.assertTrue(self.transfer([91], [90])["succeeded"])
        self.assertEqual(set(self.saved()["storedCharacters"]), {"91"})

    def test_transfer_rejects_invalid_sources_and_incomplete_saved_extension(self):
        before = self.saved()
        for into, out in (([90, 999], []), ([90], [90]), ([], [90]), ([], []), ([1], [])):
            assert_failure(self, self.transfer(into, out))
            self.assertEqual(self.saved(), before)
        for info in ({"nextOpenLimit": -1}, {"nextOpenLimit": 3600, "extendSlot": 1}):
            p = self.saved(); p["characterStore"] = info; self.save(p)
            before = self.saved()
            assert_failure(self, self.transfer([90]))
            self.assertEqual(self.saved(), before)

    def test_legacy_transfer_uses_table_cooldown_in_read_and_write(self):
        player = self.saved()
        player.pop("characterStore")
        self.save(player)
        before = self.saved()
        self.assertEqual(self.call("deck/getCharacterStoreInfo")["nextOpenLimit"], 3600.0)
        self.assertEqual(self.saved(), before)
        with patch("app.business.card_growth_services.time.time", return_value=10000):
            self.assertEqual(self.transfer([90])["nextOpenLimit"], 3600.0)

    def test_transfer_receipt_blocks_old_request_after_inverse_move_and_reload(self):
        op = "a" * 32
        with patch("app.business.card_growth_services.time.time", return_value=10000):
            self.assertTrue(self.transfer([90], operationId=op)["succeeded"])
        self.reload()
        self.session, _ = self.service._issue_login("c-card-growth")
        with patch("app.business.card_growth_services.time.time", return_value=13601):
            self.assertIn("already used", self.transfer(out=[90], operationId=op)["errorReason"])
            self.assertTrue(self.transfer(out=[90], operationId="b" * 32)["succeeded"])
        committed = self.saved()
        with patch("app.business.card_growth_services.time.time", return_value=17202):
            self.assertIn("already committed", self.transfer([90], operationId=op)["errorReason"])
            self.assertEqual(self.saved(), committed)
            self.assertTrue(self.transfer([90], operationId="c" * 32)["succeeded"])

    def test_transfer_counts_active_saved_slots_and_rejects_expired_overflow(self):
        player = self.saved()
        player["storedCharacters"] = {str(i): copy.deepcopy(player["characters"]["90"]) for i in range(1000, 1100)}
        player["characterStore"].update(extendSlot=1, extendLimit=10000)
        self.save(player)
        before = self.saved()
        with patch("app.business.card_growth_services.time.time", return_value=10001):
            self.assertIn("capacity", self.transfer([90])["errorReason"])
        self.assertEqual(self.saved(), before)
        with patch("app.business.card_growth_services.time.time", return_value=10000):
            self.assertEqual(self.transfer([90])["characterCount"], 101.0)

    def test_transfer_rejects_a_formation_reference_in_either_source(self):
        player = self.saved()
        player["storedCharacters"] = {"91": player["characters"].pop("91")}
        player["decks"]["siege"]["0"]["ids"]["0"] = 90.0
        player["decks"]["strategy"]["1"]["ids"]["0"] = 91.0
        self.save(player)
        before = self.saved()
        for into, out in (([90], []), ([], [91])):
            self.assertIn("deck/avatar", self.transfer(into, out)["errorReason"])
            self.assertEqual(self.saved(), before)

    def test_capacity_both_directions_and_duplicate_inventory(self):
        p = self.saved()
        p["storedCharacters"] = {str(i): copy.deepcopy(p["characters"]["90"]) for i in range(1000, 1100)}
        self.save(p); before = self.saved()
        self.assertIn("capacity", failure_message(self, self.transfer([90])))
        self.assertEqual(self.saved(), before)
        with patch.object(self.service, "_possession_limits", return_value={"character": {"result": 0}}):
            self.assertIn("capacity", failure_message(self, self.transfer(out=[1000])))
        self.assertEqual(self.saved(), before)
        with patch.object(self.service, "_possession_limits",
                          return_value={"character": {"result": len(p["characters"])}}):
            self.assertTrue(self.transfer([90], [1000])["succeeded"])
        self.assertEqual(self.saved()["storedCharacters"]["90"], before["characters"]["90"])
        p = before
        p["storedCharacters"]["90"] = copy.deepcopy(p["characters"]["90"]); self.save(p)
        self.assertIn("duplicate inventory", self.transfer([91])["errorReason"])
        before = self.saved()
        self.assertIn("duplicate inventory", self.call("deck/sellCharacters", characterIds=[90])["errorReason"])
        self.assertEqual(self.saved(), before)

    def test_authentication_and_cross_account(self):
        before = self.saved()
        for api, params in (("deck/sellCharacters", {"characterIds": [90]}),
                            ("deck/transferStoreCharacters", {"toStoreIds": [90], "toCharacterIds": []}),
                            ("politic/lottery/getSouls", {})):
            self.assertIn("errorReason", self.registry.dispatch(api, params, None)[1])
        other, _ = self.service._issue_login("other-c-user")
        self.service.create_player(dict(username="other", countryId="country01", navigatorId="navi8000101", colorIndex="color1"), other)
        result = self.registry.dispatch("deck/sellCharacters", {"characterIds": [90], "playerId": self.session["playerId"]}, other)[1]
        assert_failure(self, result)
        self.assertEqual(self.saved(), before)

    def test_concurrent_sale_or_transfer_serializes_one_winner(self):
        before_gold = self.saved()["resources"]["gold"]["amount"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.call("deck/sellCharacters", characterIds=[90]), range(2)))
        self.assertEqual(sum(r.get('succeeded') is not False for r in results), 1)
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], before_gold + 300)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.transfer([91], operationId="a" * 32), range(2)))
        self.assertEqual(sum(r.get('succeeded') is not False for r in results), 1)
        self.assertEqual(len(self.saved()["cardGrowthOperations"]), 1)

    def test_revision_conflict_does_not_commit_or_report_success(self):
        before = self.saved()
        with patch.object(self.service, "save_state", side_effect=state.StateConflictError("conflict")):
            assert_failure(self, self.call("deck/sellCharacters", characterIds=[90]))
            assert_failure(self, self.transfer([90], operationId="a" * 32))
        self.assertEqual(self.saved(), before)

    def test_transfer_save_failure_rolls_back_move_time_counter_and_receipt(self):
        before = self.saved()
        op = "a" * 32
        params = {"toStoreIds": [90], "toCharacterIds": [], "operationId": op}
        with patch.object(self.service, "save_state", side_effect=RuntimeError("write failed")):
            status, result = self.registry.dispatch("deck/transferStoreCharacters", params, self.session)
        self.assertEqual(status, 500)
        self.assertFalse(result["succeeded"])
        self.assertEqual(self.saved(), before)
        self.assertTrue(self.transfer([90], operationId=op)["succeeded"])

    def test_missing_table_distinct_from_missing_row(self):
        before = self.saved()
        original = self.service.catalog.load
        def load(name):
            if name == "equip":
                raise MissingTableError("equip")
            return original(name)
        with patch.object(self.service.catalog, "load", side_effect=load):
            self.assertIn("stub has no assets", self.call("deck/sellEquips", equipIds=[80])["errorReason"])
        p = self.saved(); p["equips"]["80"]["baseId"] = "missing-row"; self.save(p)
        self.assertIn("no stub response", failure_message(self, self.call("deck/sellEquips", equipIds=[80])))
        self.assertEqual(self.saved()["resources"], before["resources"])

    def test_souls_bare_numeric_balance_no_grants(self):
        p = self.saved(); p["souls"] = {"red": 17}; self.save(p)
        before = self.saved()
        result = self.call("politic/lottery/getSouls")
        self.assertEqual(set(result), set(SOUL_COLORS))
        self.assertEqual(result["red"], 17.0)
        self.assertTrue(all(type(v) is float for v in result.values()))
        self.assertEqual(sum(result.values()), 17.0)
        self.assertEqual(self.saved(), before)
        self.reload()
        self.assertEqual(self.call("politic/lottery/getSouls"), result)

    def seed_tactics(self):
        p = self.saved()
        p["tactics"] = {"card1_00001_01": {"amount": 10}, "card1_00002_01": {"amount": 3}}
        self.save(p)

    def tactic_sale(self, quantities=None, operation_id="sale-1", session=None):
        return CardGrowthServices(self.service).sell_tactics_with_receipt(
            {"tactics": quantities if quantities is not None else {"card1_00001_01": 2}},
            self.session if session is None else session, operation_id=operation_id)

    def test_tactic_sale_partial_batch_and_client_subtraction_roundtrip(self):
        self.seed_tactics()
        before = self.saved()
        result = self.tactic_sale({"card1_00001_01": 2, "card1_00002_01": 3})
        self.assertEqual(result["sellPrice"], 80.0)
        self.assertEqual(result["tactics"], {"card1_00001_01": 2.0, "card1_00002_01": 3.0})
        self.reload()
        self.session, _ = self.service._issue_login("c-card-growth")
        after = self.call("common/getTactics")
        for key, sold in result["tactics"].items():
            self.assertEqual(after[key]["amount"], before["tactics"][key]["amount"] - sold)
        self.assertEqual(self.call("politic/mypage/getPlayerProfile")["tacticCount"], 8.0)
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], before["resources"]["gold"]["amount"] + 80)

    def test_tactic_receipt_survives_reload_replenishment_and_changed_table(self):
        self.seed_tactics()
        self.tactic_sale()
        p = self.saved(); p["tactics"]["card1_00001_01"]["amount"] = 100; self.save(p)
        self.reload()
        self.service.catalog.samples["tactics"]["card1_00001_01"]["sellPrice"] = 99
        before = self.saved()
        repeated = self.tactic_sale()
        self.assertIn("already committed", failure_message(self, repeated))
        self.assertEqual(self.saved(), before)
        # The same quantities are a valid second intent with a NEW trusted ID.
        self.assertEqual(self.tactic_sale(operation_id="sale-2")["sellPrice"], 198.0)
        self.assertEqual(self.saved()["tactics"]["card1_00001_01"]["amount"], 98)

    def test_tactic_receipt_id_cannot_be_reused_for_changed_quantities(self):
        self.seed_tactics(); self.tactic_sale()
        before = self.saved()
        self.assertIn("already used", failure_message(self, self.tactic_sale({"card1_00001_01": 3})))
        self.assertEqual(self.saved(), before)

    def test_tactic_invalid_batch_and_insufficient_stock_atomic(self):
        self.seed_tactics(); before = self.saved()
        for quantities in ({}, [], {"card1_00001_01": 0}, {"card1_00001_01": True},
                           {"card1_00001_01": 1.5}, {"card1_00001_01": -1},
                           {"card1_00001_01": 2, "card1_00002_01": 4},
                           {"card1_00001_01": 2, "unknown": 1}, {1: 1},
                           {str(i): 1 for i in range(9)}):
            assert_failure(self, self.tactic_sale(quantities))
            self.assertEqual(self.saved(), before)
        self.assertTrue(self.tactic_sale()["succeeded"])  # rejected attempt did not reserve ID

    def test_tactic_references_all_groups_and_gold_overflow(self):
        self.seed_tactics()
        for kind in ("attack", "defense", "politic", "quest", "strategy", "siege"):
            p = self.saved(); p["decks"][kind]["0"]["tactics"]["0"] = "card1_00001_01"; self.save(p)
            before = self.saved()
            self.assertIn("referenced", failure_message(self, self.tactic_sale()))
            self.assertEqual(self.saved(), before)
            p["decks"][kind]["0"]["tactics"].pop("0"); self.save(p)
        p = self.saved(); p["resources"]["gold"]["amount"] = p["resources"]["gold"]["maxAmount"]; self.save(p)
        before = self.saved()
        self.assertIn("overflow", failure_message(self, self.tactic_sale()))
        self.assertEqual(self.saved(), before)

    def test_tactic_concurrent_same_receipt_and_distinct_intents(self):
        self.seed_tactics(); gold = self.saved()["resources"]["gold"]["amount"]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.tactic_sale(), range(2)))
        self.assertEqual(sum(r.get('succeeded') is not False for r in results), 1)
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], gold + 20)
        self.assertEqual(len(self.saved()["cardGrowthTacticSales"]), 1)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda i: self.tactic_sale({"card1_00001_01": 5}, f"next-{i}"), range(2)))
        self.assertEqual(sum(r.get('succeeded') is not False for r in results), 1)
        self.assertEqual(self.saved()["tactics"]["card1_00001_01"]["amount"], 3)

    def test_tactic_conflict_and_save_failure_leave_no_receipt_or_spending(self):
        self.seed_tactics(); before = self.saved()
        with patch.object(self.service, "save_state", side_effect=state.StateConflictError("conflict")):
            assert_failure(self, self.tactic_sale())
        self.assertEqual(self.saved(), before)
        with patch.object(self.service, "save_state", side_effect=RuntimeError("storage unavailable")):
            with self.assertRaises(RuntimeError):
                self.tactic_sale()
        self.assertEqual(self.saved(), before)
        self.assertTrue(self.tactic_sale()["succeeded"])

    def test_tactic_auth_account_scope_and_missing_identity(self):
        self.seed_tactics(); before = self.saved()
        for identity in (None, "", "has spaces", "x" * 129, 123, "中文"):
            assert_failure(self, self.tactic_sale(operation_id=identity))
        self.assertIn("errorReason", self.tactic_sale(session={}))
        other, _ = self.service._issue_login("other-tactic-user")
        self.service.create_player(dict(username="other", countryId="country01", navigatorId="navi8000101", colorIndex="color1"), other)
        assert_failure(self, self.tactic_sale(session=other))
        self.assertEqual(self.saved(), before)
        # Receipts are player-local; a matching ID cannot reveal another player's result.
        self.tactic_sale()
        assert_failure(self, self.tactic_sale(session=other))

    def test_tactic_missing_assets_and_missing_row_are_distinct(self):
        self.seed_tactics(); before = self.saved(); original = self.service.catalog.load
        def load(name):
            if name == "tactics":
                raise MissingTableError("tactics")
            return original(name)
        with patch.object(self.service.catalog, "load", side_effect=load):
            self.assertIn("stub has no assets", self.tactic_sale()["errorReason"])
        self.service.catalog.samples["tactics"].pop("card1_00002_01")
        self.assertIn("no stub response", failure_message(self, self.tactic_sale({"card1_00001_01": 1, "card1_00002_01": 1})))
        self.assertEqual(self.saved(), before)

    def test_tactic_ledger_limit_never_evicts_old_receipts(self):
        self.seed_tactics(); self.tactic_sale()
        p = self.saved()
        for i in range(1023):
            key = hashlib.sha256(f"historic-{i}".encode()).hexdigest()
            p["cardGrowthTacticSales"][key] = {"quantities": {}, "payload": {}}
        self.save(p); before = self.saved()
        self.assertIn("archive required", failure_message(self, self.tactic_sale(operation_id="new-sale")))
        self.assertIn("already committed", failure_message(self, self.tactic_sale()))
        self.assertEqual(self.saved(), before)

    def test_public_tactic_sale_parses_native_form_and_requires_retry_identity(self):
        self.seed_tactics()
        api = "deck/sellTactics"
        stock = {"card1_00001_01": 2, "card1_00002_01": 1}
        before = self.saved()
        self.assertIn("errorReason", self.call(api, tactics=stock))
        self.assertIn("errorReason", self.call(api, tactics=stock, operationId="invalid"))
        self.assertEqual(self.saved(), before)
        form = urlencode({"params": json.dumps({"token": self.session["token"],
                                                 "tactics": stock, "operationId": "a" * 32})})
        params = parse_params(form.encode(), "application/x-www-form-urlencoded")
        result = self.call(api, **params)
        self.assertEqual(result["sellPrice"], 40.0)
        self.assertEqual(result["tactics"], {"card1_00001_01": 2.0, "card1_00002_01": 1.0})
        committed = self.saved()
        self.assertEqual(committed["resources"]["gold"]["amount"], before["resources"]["gold"]["amount"] + 40)
        self.assertEqual(self.call("common/getTactics")["card1_00001_01"]["amount"], 8)
        self.assertIn("already committed", self.call(api, **params)["errorReason"])
        self.assertEqual(self.saved(), committed)
        self.assertTrue(self.call(api, tactics=stock, operationId="b" * 32)["succeeded"])

    def test_tactic_two_service_instances_cas_loser_retries_from_receipt(self):
        self.seed_tactics(); before = self.saved()
        barrier, save_lock = threading.Barrier(2), threading.Lock()
        def synchronized_load(player_id):
            snapshot = self.states.load(player_id)
            barrier.wait(timeout=5)
            return snapshot
        def cas_save(player, player_id):
            with save_lock:
                current = self.states.load(player_id)
                revision = current.get("_revision", 0)
                if player.get("_revision", 0) != revision:
                    raise state.StateConflictError("competing instance committed")
                self.states.save({**player, "_revision": revision + 1}, player_id)
        instances = [GameplayService(catalog=GrowthCatalog(), load_state=synchronized_load,
                                     save_state=cas_save, session_store=self.sessions) for _ in range(2)]
        def run(service):
            params = {"tactics": {"card1_00001_01": 2}, "operationId": "a" * 32}
            return service.register(Registry()).dispatch("deck/sellTactics", params, self.session)[1]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(run, instances))
        self.assertEqual(sum(r.get('succeeded') is not False for r in results), 1)
        committed = self.saved()
        self.assertEqual(committed["resources"]["gold"]["amount"], before["resources"]["gold"]["amount"] + 20)
        self.assertEqual(len(committed["cardGrowthTacticSales"]), 1)
        instances[0].load_state = self.states.load
        self.assertIn("already committed", failure_message(self, run(instances[0])))
        self.assertEqual(self.saved(), committed)


if __name__ == "__main__":
    unittest.main()
