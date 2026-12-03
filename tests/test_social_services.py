"""Isolated lifecycle tests. AtomicMemory is a contract test adapter, not a DB adapter."""
from tests.test_audit_batch1_errors_missions import assert_failure, failure_message
import copy
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from app import state
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from app.business.social_services import SocialServices
from app.business.social_inbox_services import SocialInboxServices
from app.state.player import search_player_rows
from app.tables import TableCatalog, MissingTableError
from tools.gameplay_smoke import MemoryState, MemorySessions

FIXTURES = Path(__file__).parent / "fixtures"


class AtomicMemory(MemoryState):
    def __init__(self):
        super().__init__()
        self.lock = threading.RLock()
        self.fail_commit = False

    def load(self, player_id):
        with self.lock:
            return super().load(player_id)

    def save(self, player, player_id):
        with self.lock:
            super().save(player, player_id)

    @contextmanager
    def transaction(self, ids):
        with self.lock:
            staged = {key: copy.deepcopy(self.rows.get(key, {})) for key in ids}
            yield staged
            if self.fail_commit:
                raise state.StateConflictError("injected commit conflict")
            # One publication after all validation, never two sequential saves.
            self.rows = {**self.rows, **copy.deepcopy(staged)}


class SocialServicesTest(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions = AtomicMemory(), MemorySessions()
        self.now = 1000.0
        self.tables = {n: json.loads((FIXTURES / "social" / (n + ".json")).read_text(encoding="utf-8"))
                       for n in ("defines", "playerLevel")}
        self.reload()
        self.people = []
        for name in ("social-a", "social-b", "social-c"):
            session, _ = self.service._issue_login(name)
            result = self.service.create_player(dict(username=name, countryId="country01",
                navigatorId="navi8000101", colorIndex="color1"), session)
            self.assertTrue(result["succeeded"])
            self.people.append(session)
        self.a, self.b, self.c = self.people

    def reload(self, atomic=True):
        path = FIXTURES / "gameplay" / "tables"
        self.service = GameplayService(catalog=TableCatalog(path, path / "table_list.tsv"),
            load_state=self.states.load, save_state=self.states.save, session_store=self.sessions)
        self.social = SocialServices(self.service, atomic_players=self.states.transaction if atomic else None,
                                     clock=lambda: self.now, search_rows=self.directory_rows)
        self.social.table = lambda name: self.tables[name]
        self.registry = self.service.register(Registry()).register_contract_defaults()
        self.social.register(self.registry)

    def directory_rows(self, actor, *, name, exact, country, levels, habit, limit, offset):
        matches = []
        for pid, player in self.states.rows.items():
            entity = player["entity"]
            if pid == actor or entity["created"] is not True or not entity["username"].strip():
                continue
            if name is not None and not (entity["username"] == name if exact else entity["username"].startswith(name)):
                continue
            if country and entity["country"] != country:
                continue
            if not levels[0] <= entity["level"] <= levels[1]:
                continue
            if habit and habit not in player.get("selfIntroduction", {}).get("habits", {}).values():
                continue
            matches.append(player)
        matches.sort(key=lambda player: player["entity"]["username"])
        return matches[offset:offset + limit]

    def call(self, name, actor=None, target=None, **params):
        if target is not None:
            params["friendPlayerId"] = target["playerId"]
        status, body = self.registry.dispatch("friend/" + name, params, actor)
        self.assertEqual(status, 200, body)
        return body

    def send(self):
        self.assertTrue(self.call("sendFriendOffer", self.a, self.b)["result"])

    def accept(self):
        self.send()
        self.assertTrue(self.call("feedbackFriendOffer", self.b, self.a, reply="ok")["result"])

    def test_search_native_rows_support_application_and_read_only_relationship_status(self):
        target = self.b["playerId"]
        query = {"type": "name", "conditions": {"playerName": "social-b"}}
        result = self.call("findFriends", self.a, **query)
        self.assertEqual(set(result), {target})
        self.assertEqual(set(result[target]), {"name", "country", "level", "baseId", "grade", "status"})
        self.assertEqual(result[target]["status"], "")
        self.assertTrue(self.call("sendFriendOffer", self.a, {"playerId": next(iter(result))})["result"])
        self.assertEqual(self.call("findFriends", self.a, **query)[target]["status"], "send")
        self.assertTrue(self.call("feedbackFriendOffer", self.b, self.a, reply="ok")["result"])
        before = copy.deepcopy(self.states.rows)
        self.assertEqual(self.call("findFriends", self.a, **query)[target]["status"], "ok")
        self.assertEqual(self.states.rows, before)

    def test_search_pages_country_and_exact_literal_unicode(self):
        other = self.states.load(self.c["playerId"])
        other["entity"].update(username="social-b城_", country="country02", level=7)
        other["selfIntroduction"] = {"habits": {"0": "habit0100101"}}
        self.states.save(other, self.c["playerId"])
        for pid, created, username in (("uncreated", False, "social-b-account"), ("blank", True, "　"),
                                       ("", True, "invalid-id")):
            empty = copy.deepcopy(other)
            empty["entity"].update(playerId=pid, created=created, username=username)
            self.states.rows[pid] = empty
        expected = [self.b["playerId"], self.c["playerId"]]
        for page, keys in ((1, expected[:1]), (2, expected[1:]), (3, [])):
            result = self.call("findFriends", self.a, type="name",
                               conditions={"playerName": "social-b", "page": page, "pageSize": 1})
            self.assertEqual(list(result), keys)
        cases = (("name", {"playerName": "social-b", "match": "exact"}, expected[:1]),
                 ("name", {"playerName": "social-b城", "match": "exact"}, []),
                 ("name", {"playerName": "social-b城_"}, expected[1:]),
                 ("name", {"playerName": "Social-b"}, []),
                 ("condition", {"country": "country02", "level": "higher", "habit": "habit0100101"}, expected[1:]),
                 ("condition", {"country": "country02", "level": "near", "habit": "habit0000101"}, []),
                 ("condition", {"country": "country01", "level": "near", "habit": "habit0000101"}, expected[:1]),
                 ("recommend", {}, expected))
        for mode, conditions, keys in cases:
            with self.subTest(conditions=conditions):
                self.assertEqual(list(self.call("findFriends", self.a, type=mode, conditions=conditions)), keys)

    def test_search_rejects_bad_filters_bounds_and_uncreated_sessions_before_query(self):
        uncreated, _ = self.service._issue_login("search-uncreated")
        with patch.object(self.social, "search_rows") as query:
            self.assertEqual(self.call("findFriends", self.a, type="name", conditions={"playerName": "　"}), {})
            for conditions in ({"playerName": "🎍" * 6}, {"playerName": "\ud800"},
                               {"playerName": "a", "page": 101}, {"playerName": "a", "pageSize": 65},
                               {"playerName": "a", "page": False}, {"playerName": "a", "country": "all'"},
                               {"playerName": "a", "match": []}, []):
                self.assertIn("errorReason", self.call("findFriends", self.a, type="name", conditions=conditions))
            for actor in (None, uncreated):
                self.assertIn("errorReason", self.call("findFriends", actor, type="recommend", conditions={}))
            query.assert_not_called()

    def test_search_storage_binds_literal_binary_ranges_and_paginates_persisted_rows(self):
        with patch("app.db.connection") as connection:
            cursor = connection.return_value.__enter__.return_value.cursor.return_value.__enter__.return_value
            cursor.fetchall.return_value = [{"player_id": "beta", "state_json": '{"entity": {}}'}]
            name = "城%_'!"
            prefix = name.encode()
            common = dict(name=name, country="country02", levels=(1, 7), habit="habit0100101", limit=8, offset=128)
            for exact, clause, name_parameters in (
                (False, "username_key >= UNHEX(%s) AND username_key < UNHEX(%s)", (prefix.hex(), (prefix + b"\xff").hex())),
                (True, "username_key = UNHEX(%s)", (prefix.hex(),)),
            ):
                rows = search_player_rows("alpha", exact=exact, **common)
                self.assertEqual(rows[0]["entity"]["playerId"], "beta")
                sql, args = cursor.execute.call_args.args
                self.assertIn(clause, sql)
                self.assertIn("JSON_TYPE(JSON_EXTRACT(state_json, '$.entity.created')) = 'BOOLEAN'", sql)
                self.assertIn("ORDER BY username_key, player_id LIMIT %s OFFSET %s", sql)
                self.assertNotIn(name, sql)
                self.assertEqual(args, ("alpha", "^country[0-9]{2}$", 1, 7, *name_parameters, "country02", "habit0100101", 8, 128))

    def test_lifecycle_lists_counts_profile_reload_and_dissolution(self):
        self.send()
        a_id, b_id = self.a["playerId"], self.b["playerId"]
        self.assertEqual(self.call("getFriends", self.a, option="send")[b_id]["status"], "send")
        self.assertEqual(self.call("getFriends", self.b, option="receive")[a_id]["status"], "receive")
        self.assertEqual(self.call("getFriends", self.a, option="ok"), {})
        self.assertEqual(self.call("updateFriendData", self.b)["count"], {"ok": 0., "send": 0., "receive": 1.})
        self.assertTrue(self.call("feedbackFriendOffer", self.b, self.a, reply="ok")["result"])
        self.reload()
        profile = self.call("getFriendProfile", self.a, self.b, forHTML=False)
        self.assertEqual(profile["status"], "ok")
        self.assertEqual(profile["username"], "social-b")
        self.assertEqual(profile["friendCount"], 1.)
        self.assertNotIn("resources", profile)
        self.assertNotIn("entity", profile)
        self.assertTrue(self.call("dissolutionFriend", self.b, self.a)["result"])
        self.reload()
        self.assertEqual(self.call("getFriends", self.a, option=""), {})
        self.assertEqual(self.call("getFriends", self.b, option=""), {})

    def test_retries_do_not_duplicate_state_or_client_counter_deltas(self):
        self.send()
        before = copy.deepcopy(self.states.rows)
        self.now += 1
        self.assertFalse(self.call("sendFriendOffer", self.a, self.b)["result"])
        self.assertEqual(before, self.states.rows)
        self.assertTrue(self.call("cancelFriendOffer", self.a, self.b)["result"])
        before = copy.deepcopy(self.states.rows)
        self.assertFalse(self.call("cancelFriendOffer", self.a, self.b)["result"])
        self.assertEqual(before, self.states.rows)
        self.accept()
        before = copy.deepcopy(self.states.rows)
        self.assertFalse(self.call("feedbackFriendOffer", self.b, self.a, reply="ok")["result"])
        self.assertEqual(before, self.states.rows)
        self.assertTrue(self.call("dissolutionFriend", self.a, self.b)["result"])
        before = copy.deepcopy(self.states.rows)
        self.assertFalse(self.call("dissolutionFriend", self.a, self.b)["result"])
        self.assertEqual(before, self.states.rows)

    def test_reject_retry_is_safe_failure_without_resurrection(self):
        self.send()
        self.assertTrue(self.call("feedbackFriendOffer", self.b, self.a, reply="excuse")["result"])
        before = copy.deepcopy(self.states.rows)
        self.assertFalse(self.call("feedbackFriendOffer", self.b, self.a, reply="excuse")["result"])
        self.assertEqual(before, self.states.rows)

    def test_authentication_self_unknown_and_wrong_direction_do_not_write(self):
        self.send()
        before = copy.deepcopy(self.states.rows)
        for name, actor, target, params in [
            ("sendFriendOffer", None, self.b, {}), ("sendFriendOffer", self.a, self.a, {}),
            ("sendFriendOffer", self.a, {"playerId": "missing"}, {}),
            ("feedbackFriendOffer", self.a, self.b, {"reply": "ok"}),
            ("feedbackFriendOffer", self.c, self.a, {"reply": "ok"}),
            ("feedbackFriendOffer", self.b, self.a, {"reply": "yes"}),
            ("cancelFriendOffer", self.b, self.a, {}),
            ("dissolutionFriend", self.a, self.b, {}),
            ("sendFriendOffer", self.b, self.a, {})]:
            with self.subTest(name=name, actor=actor):
                result = self.call(name, actor, target, **params)
                self.assertFalse(result["result"])
                self.assertIn("0", result["detail"])
                self.assertEqual(before, self.states.rows)

    def test_offer_and_accepted_caps_on_both_accounts_no_cost(self):
        before_resources = {p: copy.deepcopy(s["resources"]) for p, s in self.states.rows.items()}
        for side in ("send", "receive"):
            self.tables["defines"]["friendoffer_" + side + "_max"]["value"] = 0
            before = copy.deepcopy(self.states.rows)
            result = self.call("sendFriendOffer", self.a, self.b)
            self.assertEqual(result["detail"]["0"], "already reached " + side + " count")
            self.assertEqual(before, self.states.rows)
            self.tables["defines"]["friendoffer_" + side + "_max"]["value"] = 10
        self.send()
        self.tables["playerLevel"]["1"]["friend"] = 0
        before = copy.deepcopy(self.states.rows)
        self.assertFalse(self.call("feedbackFriendOffer", self.b, self.a, reply="ok")["result"])
        self.assertEqual(before, self.states.rows)
        self.assertEqual(before_resources, {p: s["resources"] for p, s in self.states.rows.items()})

    def test_transaction_commit_failure_rolls_back_both_players_then_retry(self):
        for name in ("sendFriendOffer", "feedbackFriendOffer", "dissolutionFriend"):
            before = copy.deepcopy(self.states.rows)
            self.states.fail_commit = True
            actor, target = (self.b, self.a) if name == "feedbackFriendOffer" else (self.a, self.b)
            self.assertFalse(self.call(name, actor, target, reply="ok")["result"])
            self.assertEqual(before, self.states.rows)
            self.states.fail_commit = False
            self.assertTrue(self.call(name, actor, target, reply="ok")["result"])

    def test_concurrent_duplicate_send_and_accept_and_reverse_requests(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.call("sendFriendOffer", self.a, self.b), range(20)))
        self.assertEqual(sum(r["result"] for r in results), 1)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.call("feedbackFriendOffer", self.b, self.a, reply="ok"), range(20)))
        self.assertEqual(sum(r["result"] for r in results), 1)
        self.assertEqual(len(self.states.load(self.a["playerId"])["friends"]), 1)
        self.assertTrue(self.call("dissolutionFriend", self.a, self.b)["result"])
        with ThreadPoolExecutor(max_workers=2) as pool:
            one = pool.submit(self.call, "sendFriendOffer", self.a, self.b)
            two = pool.submit(self.call, "sendFriendOffer", self.b, self.a)
            self.assertEqual(sum(r["result"] for r in (one.result(5), two.result(5))), 1)

    def test_missing_adapter_fails_and_expired_offer_clears_both_sides(self):
        self.reload(atomic=False)
        before = copy.deepcopy(self.states.rows)
        self.assertIn("atomic", self.call("sendFriendOffer", self.a, self.b)["detail"]["0"])
        self.assertEqual(before, self.states.rows)
        self.reload()
        self.send()
        self.now += 604800
        self.assertIn("expired", self.call("feedbackFriendOffer", self.b, self.a, reply="ok")["detail"]["0"])
        self.assertEqual(self.call("getFriends", self.a, option="send"), {})
        self.assertEqual(self.call("getFriends", self.b, option="receive"), {})
        self.assertTrue(all(not p["socialOffers"] for p in self.states.rows.values() if "socialOffers" in p))

    def test_competing_acceptances_cannot_exceed_capacity(self):
        self.assertTrue(self.call("sendFriendOffer", self.a, self.b)["result"])
        self.assertTrue(self.call("sendFriendOffer", self.c, self.b)["result"])
        self.tables["playerLevel"]["1"]["friend"] = 1
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda sender: self.call(
                "feedbackFriendOffer", self.b, sender, reply="ok"), (self.a, self.c)))
        self.assertEqual(sum(result["result"] for result in results), 1)
        saved = self.states.load(self.b["playerId"])
        self.assertEqual(len(saved["friends"]), 1)
        self.assertEqual(len(saved["socialOffers"]), 1)

    def test_profile_for_nonfriend_is_read_only_and_rejects_html_and_unknown(self):
        # Normalize existing players first; PlayerServices may persist schema normalization.
        self.call("updateFriendData", self.a)
        before = copy.deepcopy(self.states.rows)
        result = self.call("getFriendProfile", self.a, self.b, forHTML=False)
        self.assertEqual(result["status"], "")
        self.assertEqual(result["selfIntroduction"]["habits"], {"0": "none", "1": "none", "2": "none"})
        for target, html in ((self.b, True), ({"playerId": "missing"}, False)):
            assert_failure(self, self.call("getFriendProfile", self.a, target, forHTML=html))
        self.assertEqual(before, self.states.rows)

    def test_broken_pair_and_missing_row_vs_missing_table(self):
        self.send()
        self.states.rows[self.b["playerId"]]["socialOffers"] = {}
        before = copy.deepcopy(self.states.rows)
        self.assertFalse(self.call("cancelFriendOffer", self.a, self.b)["result"])
        self.assertEqual(before, self.states.rows)
        self.tables["defines"].pop("friendoffer_expire_time")
        self.assertIn("no stub response", failure_message(self, self.call("getFriends", self.a, option="")))
        self.social.table = SocialServices.table.__get__(self.social)
        with patch.object(self.service.catalog, "load", side_effect=MissingTableError("defines")):
            self.assertIn("stub has no assets", self.call("getFriends", self.a, option="")["errorReason"])

    def test_expiry_boundary_clears_and_invalid_timestamps_never_accept(self):
        self.send()
        created = self.now
        self.now = created + 604799
        self.assertEqual(self.call("updateFriendData", self.a)["count"]["send"], 1.)
        self.now = created + 604800
        result = self.call("updateFriendData", self.a)
        self.assertEqual(result["count"]["send"], 0.)
        self.assertEqual(result["remove"], {self.b["playerId"]: "expired"})
        self.assertFalse(self.call("feedbackFriendOffer", self.b, self.a, reply="ok")["result"])
        self.now = created + 1
        self.send()
        created = self.now
        for timestamp in (True, -1, self.now + 1, float("inf"), float("nan"), "1000"):
            self.states.rows[self.a["playerId"]]["socialOffers"][self.b["playerId"]]["createdAt"] = timestamp
            before_text = json.dumps(self.states.rows, sort_keys=True)
            self.assertFalse(self.call("feedbackFriendOffer", self.b, self.a, reply="ok")["result"])
            self.assertEqual(before_text, json.dumps(self.states.rows, sort_keys=True))
        self.states.rows[self.a["playerId"]]["socialOffers"][self.b["playerId"]]["createdAt"] = created + .5
        self.now += 1
        self.assertIn("timestamps", self.call("feedbackFriendOffer", self.b, self.a, reply="ok")["detail"]["0"])


class SocialInboxServicesTest(unittest.TestCase):
    def setUp(self):
        self.h = SocialServicesTest()
        self.h.setUp()
        self.attach()
        self.seed()

    def attach(self):
        self.inbox = SocialInboxServices(self.h.service)
        self.inbox.register(self.h.registry)

    def seed(self):
        row = self.h.states.load(self.h.a["playerId"])
        row["socialInbox"] = json.loads((FIXTURES / "social" / "inbox-resource-parcels.json").read_text(encoding="utf-8"))
        self.h.states.save(row, self.h.a["playerId"])

    def saved(self):
        return self.h.states.load(self.h.a["playerId"])

    def call(self, name, actor=None, **params):
        code, body = self.h.registry.dispatch("inbox/" + name, params, self.h.a if actor is None else actor)
        self.assertEqual(code, 200, body)
        return body

    def resolve(self, requests=None, **extra):
        return self.call("resolveParcels", responses={"synthetic-resource-1": "accept"} if requests is None else requests, **extra)

    def test_query_claim_retry_reload_query_lifecycle(self):
        listing = self.call("getParcels", start=0, end=499)
        self.assertEqual(listing["totalCount"], 2.)
        self.assertEqual(list(listing["parcels"]), ["synthetic-resource-2", "synthetic-resource-1"])
        before = self.saved()["resources"]
        got = self.resolve()
        self.assertEqual(got["successful"]["synthetic-resource-1"]["rewards"], {"item11_0000101": 7., "item11_0000201": 3.})
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], before["gold"]["amount"] + 7)
        self.h.reload(); self.attach()
        snapshot = self.saved()
        self.assertEqual(self.resolve()["successful"]["synthetic-resource-1"], {"rewards": {}})
        self.assertEqual(self.saved(), snapshot)
        self.assertEqual(self.call("getParcels", start=0, end=-1)["totalCount"], 1.)
        self.assertNotIn("resolved", self.call("getParcels", start=0, end=-1))

    def test_owned_parcel_only_and_request_cannot_supply_rewards(self):
        before = copy.deepcopy(self.h.states.rows)
        self.assertIn("synthetic-resource-1", self.call("resolveParcels", actor=self.h.b,
            responses={"synthetic-resource-1": "accept"})["failed"])
        self.assertIn("errorReason", self.call("resolveParcels", actor={}, responses={"synthetic-resource-1": "accept"}))
        self.assertEqual(before, self.h.states.rows)
        self.resolve(rewards={"item11_0000101": 999999}, playerId=self.h.b["playerId"])
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], before[self.h.a["playerId"]]["resources"]["gold"]["amount"] + 7)

    def test_concurrent_claim_credits_and_returns_delta_once(self):
        before = self.saved()["resources"]["gold"]["amount"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.resolve(), range(30)))
        self.assertEqual(sum(r["successful"]["synthetic-resource-1"]["rewards"].get("item11_0000101", 0) for r in results), 7)
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], before + 7)

    def test_save_conflict_rolls_back_reward_and_tombstone(self):
        before = self.saved()
        with patch.object(self.h.service, "save_state", side_effect=state.StateConflictError("injected")):
            result = self.resolve({"synthetic-resource-1": "accept", "synthetic-resource-2": "accept"})
        assert_failure(self, result)
        self.assertEqual(before, self.saved())
        self.assertEqual(self.resolve()["failed"], {})

    def test_commit_succeeds_but_response_fails_then_retry_cannot_credit_again(self):
        original_save = self.h.service.save_state
        before = self.saved()["resources"]["gold"]["amount"]

        def commit_then_fail(player, player_id):
            original_save(player, player_id)
            raise RuntimeError("simulated lost response after commit")

        with patch.object(self.h.service, "save_state", side_effect=commit_then_fail):
            status, _ = self.h.registry.dispatch("inbox/resolveParcels",
                {"responses": {"synthetic-resource-1": "accept"}}, self.h.a)
        self.assertEqual(status, 500)
        self.h.reload(); self.attach()
        self.assertEqual(self.resolve()["successful"]["synthetic-resource-1"]["rewards"], {})
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], before + 7)

    def test_parcel_atomic_overflow_and_mixed_batch(self):
        row = self.saved()
        row["resources"]["wood"]["amount"] = row["resources"]["wood"]["maxAmount"]
        self.h.states.save(row, self.h.a["playerId"])
        result = self.resolve({"synthetic-resource-1": "accept", "synthetic-resource-2": "accept", "foreign": "accept"})
        self.assertEqual(set(result["failed"]), {"synthetic-resource-1", "foreign"})
        saved = self.saved()
        self.assertEqual(saved["resources"]["gold"], row["resources"]["gold"])
        self.assertEqual(saved["resources"]["food"]["amount"], 5)
        self.assertIn("synthetic-resource-1", saved["socialInbox"]["pending"])
        self.assertNotIn("synthetic-resource-1", saved["socialInbox"]["resolved"])
        saved["resources"]["wood"]["amount"] -= 3
        self.h.states.save(saved, self.h.a["playerId"])
        retry = self.resolve({"synthetic-resource-1": "accept", "synthetic-resource-2": "accept"})
        self.assertEqual(retry["failed"], {})
        self.assertEqual(retry["successful"]["synthetic-resource-2"]["rewards"], {})
        self.assertEqual(self.saved()["resources"]["wood"]["amount"], saved["resources"]["wood"]["maxAmount"])
        self.assertEqual(self.saved()["resources"]["food"]["amount"], 5)

    def test_unknown_reward_decline_invalid_amount_and_expiry_metadata_stay_pending(self):
        for record in ({"createdTime": 1, "rewards": {"item01_unknown": 1}},
                       {"createdTime": 1, "rewards": {"item11_0000101": True}},
                       {"createdTime": 1, "rewards": {"item11_0000101": -1}},
                       {"createdTime": 1, "rewards": {"item11_0000101": 1.5}},
                       {"createdTime": float("inf"), "rewards": {"item11_0000101": 1}},
                       {"createdTime": 1, "expiresAt": 2, "rewards": {"item11_0000101": 1}}):
            row = self.saved(); row["socialInbox"]["pending"]["synthetic-resource-1"] = record
            self.h.states.save(row, self.h.a["playerId"])
            before = self.saved()
            result = self.resolve()
            self.assertIn("synthetic-resource-1", result["failed"])
            self.assertEqual(before, self.saved())
        self.seed()
        before = self.saved()
        self.assertIn("synthetic-resource-1", self.resolve({"synthetic-resource-1": "reject"})["failed"])
        self.assertEqual(before, self.saved())

    def test_mixed_admin_parcel_grants_experience_and_potion_once(self):
        item, potion = "item07_0010001", "potion0000101"
        load_table = self.h.service.catalog.load
        definitions = {
            "item07": {item: {"category": "consumable", "parameterId": potion, "enable": True}},
            "potion": {potion: {"itemID": item}},
        }

        def load(name):
            return definitions[name] if name in definitions else load_table(name)

        rewards = {"item11_0000201": 3, "item11_0000501": 9, item: 2}
        source = {"kind": "administrator", "authority": "test", "reference": "mixed parcel"}
        player_id = self.h.a["playerId"]
        with patch.object(self.h.service.catalog, "load", side_effect=load):
            with self.h.states.transaction((player_id,)) as rows:
                player = rows[player_id]
                wood = player["resources"]["wood"]
                wood["amount"] = wood["maxAmount"]
                parcel = self.inbox.stage_parcel(
                    player, issuance_id="mixed", source=source, rewards=rewards, created_time=1000)
            before = self.saved()
            listing = self.call("getParcels", start=0, end=-1)
            self.assertEqual(listing["parcels"][parcel]["rewards"], rewards)
            self.assertIn(parcel, self.resolve({parcel: "accept"})["failed"])
            self.assertEqual(self.saved(), before)

            before["resources"]["wood"]["amount"] -= 3
            self.h.states.save(before, player_id)
            self.assertEqual(self.resolve({parcel: "accept"})["successful"][parcel]["rewards"], rewards)
            after = self.saved()
            self.assertEqual(after["entity"]["exp"], before["entity"]["exp"] + 9)
            self.assertEqual(after["items"][item], before["items"].get(item, 0) + 2)
            self.assertEqual(after["resources"]["wood"]["amount"], before["resources"]["wood"]["amount"] + 3)
            with self.h.states.transaction((player_id,)) as rows:
                self.assertEqual(self.inbox.stage_parcel(rows[player_id], issuance_id="mixed",
                    source=source, rewards=rewards, created_time=2000), parcel)
            self.assertEqual(self.resolve({parcel: "accept"})["successful"][parcel]["rewards"], {})
            self.assertEqual(self.saved(), after)

    def test_reused_ids_are_not_new_parcels_and_no_old_mail_migration(self):
        self.resolve()
        row = self.saved()
        row["socialInbox"]["pending"]["synthetic-resource-1"] = {"createdTime": 2000, "rewards": {"item11_0000101": 999}}
        self.h.states.save(row, self.h.a["playerId"])
        before = self.saved()
        self.assertIn("errorReason", self.resolve())
        self.assertEqual(before, self.saved())
        row.pop("socialInbox"); row["inbox"] = {"old-mail": {"rewards": {"item11_0000101": 999}}}
        self.h.states.save(row, self.h.a["playerId"])
        self.assertEqual(self.call("getParcels", start=0, end=-1)["totalCount"], 0.)

    def test_pagination_and_empty_invalid_requests(self):
        self.assertEqual(list(self.call("getParcels", start=1, end=1)["parcels"]), ["synthetic-resource-1"])
        self.assertEqual(self.call("getParcels", start=2, end=499)["parcels"], {})
        self.assertEqual(self.resolve({})["successful"], {})
        for requests in ([], None, {"": "accept"}, {str(i): "accept" for i in range(501)}):
            assert_failure(self, self.call("resolveParcels", responses=requests))
        for start, end in ((True, 0), (-1, 1), (2, 1), (0, 500), (0, -2)):
            assert_failure(self, self.call("getParcels", start=start, end=end))

    def test_plugin_can_resolve_more_than_ui_batch_size(self):
        row = self.saved()
        row["socialInbox"]["pending"] = {str(i): {"createdTime": 1000, "rewards": {"item11_0000101": 1}} for i in range(500)}
        self.h.states.save(row, self.h.a["playerId"])
        result = self.resolve({str(i): "accept" for i in range(500)})
        self.assertEqual(len(result["successful"]), 500)
        self.assertEqual(result["failed"], {})
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], row["resources"]["gold"]["amount"] + 500)


if __name__ == "__main__":
    unittest.main()
