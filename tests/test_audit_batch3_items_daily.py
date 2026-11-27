"""Batch 3-A: in-memory request replay, FIFO, delivery and CAS regression.

All tables are repository fixtures or explicit synthetic boundary values. No
runtime directory, MySQL connection, local client or GUI is used by this suite.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timezone
import json
import threading
import unittest
from unittest.mock import patch

from app import state
from app.business.account_daily_policy import login_stamps
from app.business.account_progress_daily import STAMP_RECEIPTS, AccountProgressDaily
from app.business.card_growth_services import ITEM_USE_RECEIPTS, OperationReceipts
from app.business.character_items import SKILL, USE
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from app.business.social_inbox_services import SocialInboxServices
from tests.test_character_skill_items import CODE, PEARL, TrainingCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState

STAMP = "common/stampLoginSheet"
STONE = "potion0000401"
NOW = int(datetime(2026, 11, 27, 6, tzinfo=timezone.utc).timestamp())


class AuditCatalog(TrainingCatalog):
    def load(self, name):
        rows = super().load(name)
        # Synthetic headroom for 514 real settlements, not initial game values.
        if name == "characterLevel":
            rows["1_1"]["cap"] = 100000
        if name == "skillLevel":
            for row in rows.values():
                row["normal"] = 1000000
        return rows


class AuditBatch3ItemsDailyTests(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions, self.catalog = MemoryState(), MemorySessions(), AuditCatalog()
        self.service = self.make_service()
        self.registry = self.service.register(Registry()).register_contract_defaults()
        SocialInboxServices(self.service).register(self.registry)
        self.session, _ = self.service._issue_login("audit-batch3-items-daily")
        result = self.service.create_player(dict(username="batch3", countryId="country01",
            navigatorId="navi8000101", colorIndex="color1"), self.session)
        self.assertIs(result.get("succeeded"), True)
        player = self.saved()
        player["characters"]["90"] = deepcopy(player["characters"]["1"])
        player["characters"]["90"]["skills"] = {"1": {"id": CODE, "learning": 1.0,
            "level": 1.0, "exp": 0.0, "visible": True}}
        self.items = {api: self.catalog.load("potion")[potion]["itemID"]
                      for api, potion in ((USE, STONE), (SKILL, PEARL))}
        player["items"].update({item: 1000 for item in self.items.values()})
        player["counters"]["characterCount"] = len(player["characters"])
        self.save(player)
        self.now = NOW
        self.daily = login_stamps(self.service, now=self.now)
        self.daily.clock = lambda: self.now
        self.daily.register(self.registry)

    def make_service(self, **storage):
        return GameplayService(catalog=self.catalog, load_state=storage.get("load", self.states.load),
            save_state=storage.get("save", self.states.save), session_store=self.sessions)

    def saved(self):
        return self.states.load(self.session["playerId"])

    def save(self, player):
        self.states.save(player, self.session["playerId"])

    @staticmethod
    def request(api, op=None, **changes):
        params = {} if api == STAMP else dict(characterId="90", count=1,
                                               potionId=STONE if api == USE else PEARL)
        if api == SKILL:
            params["slot"] = "2"
        if op is not None:
            params["operationId"] = f"{op:032x}"
        return {**params, **changes}

    def call(self, api, op=None, registry=None, **changes):
        status, body = (registry or self.registry).dispatch(api, self.request(api, op, **changes), self.session)
        self.assertEqual(status, 200, body)
        return body

    def rejected(self, response):
        self.assertIs(response.get("succeeded"), False, response)
        self.assertTrue(response.get("message") or response.get("errorReason"), response)

    def receipt_rows(self, player, api):
        return (player.get("accountProgress", {}).get(STAMP_RECEIPTS, []) if api == STAMP
                else player.get(ITEM_USE_RECEIPTS, []))

    def prepare_full_gold(self, room=0):
        player = self.saved()
        gold = player["resources"]["gold"]
        gold["amount"] = gold["maxAmount"] - room
        self.save(player)
        return self.saved()

    def test_item_success_is_replayed_exactly_read_only_after_reload(self):
        for index, api in enumerate((USE, SKILL), 1):
            with self.subTest(api=api):
                before = self.saved()
                with patch("app.protocol.envelope._now", return_value=1000.0):
                    first = self.call(api, index)
                self.assertIs(first.get("succeeded"), True)
                after = self.saved()
                self.assertEqual(after["items"][self.items[api]], before["items"][self.items[api]] - 1)
                # Re-read JSON as persistence does; token rotation is not intent.
                self.save(json.loads(json.dumps(after, sort_keys=True)))
                service = self.make_service()
                registry = service.register(Registry())
                with patch.object(service, "_save", side_effect=AssertionError("replay saved")), \
                        patch("app.protocol.envelope._now", return_value=9000.0):
                    replay = self.call(api, index, registry=registry, token="reconnected")
                self.assertEqual(replay, first)
                self.assertEqual(self.saved(), after)
                first["character"]["atk"] = -1
                self.assertEqual(self.call(api, index), replay)

    def test_item_intent_and_cross_endpoint_conflicts_never_spend(self):
        for index, api in enumerate((USE, SKILL), 1):
            self.assertIs(self.call(api, index).get("succeeded"), True)
            before = self.saved()
            for changes in ({"count": 5}, {"count": True}, {"characterId": "1"},
                            {"potionId": "potion0000402"}, {"unexpected": 1}):
                self.rejected(self.call(api, index, **changes))
                self.assertEqual(self.saved(), before)
            if api == SKILL:
                self.rejected(self.call(api, index, slot="1"))
                self.assertEqual(self.saved(), before)
        self.rejected(self.call(SKILL, 1))

    def test_bad_operation_ids_and_legacy_continuous_clicks(self):
        for api in (USE, SKILL, STAMP):
            for bad in (None, "fake", "A" * 32, "0" * 33, 1):
                before = self.saved()
                self.rejected(self.call(api, operationId=bad))
                self.assertEqual(self.saved(), before)
        for api in (USE, SKILL):
            before = self.saved()
            for _ in range(2):
                self.assertIs(self.call(api).get("succeeded"), True)
            self.assertEqual(self.saved()["items"][self.items[api]], before["items"][self.items[api]] - 2)
        self.assertNotIn(ITEM_USE_RECEIPTS, self.saved())

    def test_item_fifo_over_512_keeps_new_uses_and_does_not_refresh_replays(self):
        for api in (USE, SKILL):
            with self.subTest(api=api):
                # Separate the two endpoint runs while retaining real game state.
                player = self.saved()
                player.pop(ITEM_USE_RECEIPTS, None)
                self.save(player)
                for index in range(1, 514):
                    result = self.call(api, index)
                    self.assertIs(result.get("succeeded"), True, result)
                after = self.saved()
                rows = self.receipt_rows(after, api)
                self.assertEqual(len(rows), 512)
                self.assertEqual([row["operationId"] for row in rows],
                                 [f"{index:032x}" for index in range(2, 514)])
                self.assertEqual(self.call(api, 2), rows[0]["response"])
                self.assertEqual(self.saved(), after)
                self.assertIs(self.call(api, 514).get("succeeded"), True)
                self.assertEqual(self.receipt_rows(self.saved(), api)[0]["operationId"], f"{3:032x}")
                # Outside the documented window this ID is a new use.
                self.assertIs(self.call(api, 1).get("succeeded"), True)
                self.assertEqual(self.saved()["items"][self.items[api]], after["items"][self.items[api]] - 2)

    def test_concurrent_same_item_id_spends_once_and_all_replay_success(self):
        for index, api in enumerate((USE, SKILL), 1):
            before = self.saved()
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda _: self.call(api, index), range(12)))
            self.assertTrue(all(result == results[0] for result in results))
            self.assertIs(results[0].get("succeeded"), True)
            self.assertEqual(self.saved()["items"][self.items[api]], before["items"][self.items[api]] - 1)

    def test_failed_item_validation_or_save_leaves_no_receipt(self):
        for api in (USE, SKILL):
            before = self.saved()
            self.rejected(self.call(api, 1, count=1001))
            self.assertEqual(self.saved(), before)
            with patch.object(self.service, "save_state", side_effect=state.StateConflictError("CAS")):
                self.rejected(self.call(api, 1))
            self.assertEqual(self.saved(), before)
            with patch.object(self.service, "save_state", side_effect=OSError("disk")):
                status, _ = self.registry.dispatch(api, self.request(api, 1), self.session)
                self.assertEqual(status, 500)
            self.assertEqual(self.saved(), before)

    def test_item_lost_response_after_commit_retries_original_success(self):
        for index, api in enumerate((USE, SKILL), 1):
            save = self.service._save
            def lose_response(player, pid):
                save(player, pid)
                raise RuntimeError("response lost after commit")
            with patch.object(self.service, "_save", side_effect=lose_response):
                self.assertEqual(self.registry.dispatch(api, self.request(api, index), self.session)[0], 500)
            after = self.saved()
            result = self.call(api, index)
            self.assertEqual(result, self.receipt_rows(after, api)[-1]["response"])
            self.assertEqual(self.saved(), after)

    def test_stamp_cap_credits_room_and_parcels_exact_overflow(self):
        for room in (0, 35, 100, 120):
            with self.subTest(room=room):
                # Rebuild only in-memory fixtures for independent day-one cases.
                self.setUp()
                before = self.prepare_full_gold(room)
                first = self.call(STAMP, 1)
                self.assertIs(first.get("succeeded"), True)
                after = self.saved()
                gold = after["resources"]["gold"]
                direct = min(room, 100)
                self.assertEqual(gold["amount"], before["resources"]["gold"]["amount"] + direct)
                self.assertLessEqual(gold["amount"], gold["maxAmount"])
                pending = after.get("socialInbox", {}).get("pending", {})
                self.assertEqual(len(pending), int(room < 100))
                if pending:
                    self.assertEqual(next(iter(pending.values()))["rewards"], {"item11_0000101": 100.0 - direct})
                    self.assertEqual(len(after["socialInboxIssuances"]["grants"]), 1)
                self.assertEqual(self.call(STAMP, 1), first)
                self.assertEqual(self.saved(), after)
                self.rejected(self.call(STAMP, 2))
                self.rejected(self.call(STAMP))  # Existing legacy same-day contract.
                self.assertEqual(self.saved(), after)

    def test_stamp_overflow_can_be_received_once_via_existing_inbox(self):
        self.prepare_full_gold(35)
        first = self.call(STAMP, 1)
        after = self.saved()
        parcel_id = next(iter(after["socialInbox"]["pending"]))
        page = self.registry.dispatch("inbox/getParcels", {"start": 0, "end": -1}, self.session)[1]
        self.assertEqual(page["parcels"][parcel_id]["rewards"], {"item11_0000101": 65.0})
        params = {"responses": {parcel_id: "accept"}}
        denied = self.registry.dispatch("inbox/resolveParcels", params, self.session)[1]
        self.assertIn(parcel_id, denied["failed"])
        self.assertEqual(self.saved(), after)
        player = self.saved()
        player["resources"]["gold"]["amount"] -= 65
        self.save(player)
        result = self.registry.dispatch("inbox/resolveParcels", params, self.session)[1]
        self.assertEqual(result["successful"][parcel_id]["rewards"], {"item11_0000101": 65.0})
        claimed = self.saved()
        repeated = self.registry.dispatch("inbox/resolveParcels", params, self.session)[1]
        self.assertEqual(repeated["successful"][parcel_id]["rewards"], {})
        self.assertEqual(self.call(STAMP, 1), first)
        self.assertEqual(self.saved(), claimed)
        self.assertFalse(claimed["socialInbox"]["pending"])

    def test_all_four_stamp_resources_preserve_direct_plus_parcel_total(self):
        for item, resource in (("item11_0000101", "gold"), ("item11_0000201", "wood"),
                               ("item11_0000301", "food"), ("item11_0000401", "iron")):
            with self.subTest(resource=resource):
                self.setUp()
                self.daily.plan = replace(self.daily.plan, rewards=(
                    replace(self.daily.plan.rewards[0], item_id=item),))
                player = self.saved()
                balance = player["resources"][resource]
                balance["amount"] = balance["maxAmount"] - 17
                self.save(player)
                self.assertIs(self.call(STAMP, 1).get("succeeded"), True)
                after = self.saved()
                self.assertEqual(after["resources"][resource]["amount"], balance["maxAmount"])
                parcel = next(iter(after["socialInbox"]["pending"].values()))
                self.assertEqual(parcel["rewards"], {item: 83.0})
                self.assertEqual(after["resources"].keys(), player["resources"].keys())

    def test_stamp_does_not_accept_client_date_or_reward_overrides(self):
        before = self.saved()
        for change in ({"date": NOW}, {"campaign": "forged"}, {"count": 1000},
                       {"reward": 1}, {"playerId": "other"}):
            self.rejected(self.call(STAMP, 1, **change))
            self.assertEqual(self.saved(), before)
        self.rejected(self.call("common/getLoginStampSheet", 1))

    def test_stamp_replay_is_exact_read_only_and_dates_or_plan_conflicts_reject(self):
        first = self.call(STAMP, 1)
        after = self.saved()
        self.now += 3600
        with patch.object(self.service, "_save", side_effect=AssertionError("replay saved")):
            self.assertEqual(self.call(STAMP, 1, token="reconnected"), first)
        self.assertEqual(self.saved(), after)
        self.now += 86400
        self.rejected(self.call(STAMP, 1))
        self.assertEqual(self.saved(), after)
        self.assertIs(self.call(STAMP, 2).get("succeeded"), True)
        self.daily.plan = replace(self.daily.plan, revision="different")
        before = self.saved()
        self.rejected(self.call(STAMP, 2))
        self.assertEqual(self.saved(), before)

    def test_stamp_fifo_over_512_across_monthly_plans_never_locks_account(self):
        index, now = 1, NOW
        # Start at each month's first day, then issue its fourteen legal stamps.
        while index <= 514:
            daily = login_stamps(self.service, now=now)
            now = daily.plan.starts_at
            for day in range(14):
                daily = login_stamps(self.service, now=now + day * 86400)
                daily.register(self.registry)
                result = self.call(STAMP, index)
                self.assertIs(result.get("succeeded"), True, result)
                index += 1
                if index > 514:
                    break
            now = daily.plan.ends_at
        after = self.saved()
        rows = self.receipt_rows(after, STAMP)
        self.assertEqual(len(rows), 512)
        self.assertEqual([row["operationId"] for row in rows], [f"{i:032x}" for i in range(3, 515)])
        self.assertEqual(self.call(STAMP, 514), rows[-1]["response"])
        self.assertEqual(self.saved(), after)

    def test_stamp_save_and_parcel_failure_roll_back_claim_credit_and_receipt(self):
        before = self.prepare_full_gold(35)
        with patch.object(self.service, "save_state", side_effect=state.StateConflictError("CAS")):
            self.rejected(self.call(STAMP, 1))
        self.assertEqual(self.saved(), before)
        with patch("app.business.social_inbox_services.SocialInboxServices.stage_parcel", side_effect=ValueError("bad parcel")):
            self.rejected(self.call(STAMP, 1))
        self.assertEqual(self.saved(), before)
        with patch.object(self.service, "save_state", side_effect=OSError("disk")):
            self.assertEqual(self.registry.dispatch(STAMP, self.request(STAMP, 1), self.session)[0], 500)
        self.assertEqual(self.saved(), before)
        self.assertIs(self.call(STAMP, 1).get("succeeded"), True)

    def test_stamp_lost_response_and_concurrent_retries_never_duplicate_parcels(self):
        self.prepare_full_gold(35)
        save = self.service._save
        def lose_response(player, pid):
            save(player, pid)
            raise RuntimeError("response lost after commit")
        with patch.object(self.service, "_save", side_effect=lose_response):
            self.assertEqual(self.registry.dispatch(STAMP, self.request(STAMP, 1), self.session)[0], 500)
        after = self.saved()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.call(STAMP, 1), range(12)))
        self.assertTrue(all(row == results[0] for row in results))
        self.assertIs(results[0].get("succeeded"), True)
        self.assertEqual(self.saved(), after)
        self.assertEqual(len(after["socialInbox"]["pending"]), 1)
        self.assertEqual(len(self.receipt_rows(after, STAMP)), 1)

    def test_distinct_services_cas_winner_has_only_its_receipt_and_one_settlement(self):
        for api in (USE, SKILL, STAMP):
            with self.subTest(api=api):
                before = self.prepare_full_gold(35) if api == STAMP else self.saved()
                rows = {self.session["playerId"]: {**deepcopy(before), "_revision": 0}}
                lock, gate = threading.Lock(), threading.Barrier(2)
                def load(pid):
                    with lock:
                        snapshot = deepcopy(rows[pid])
                    gate.wait(timeout=10)
                    return snapshot
                def save(player, pid):
                    with lock:
                        if player.get("_revision", 0) != rows[pid]["_revision"]:
                            raise state.StateConflictError("CAS")
                        rows[pid] = {**deepcopy(player), "_revision": rows[pid]["_revision"] + 1}
                registries = []
                for _ in range(2):
                    service = self.make_service(load=load, save=save)
                    registry = service.register(Registry())
                    login_stamps(service, now=NOW).register(registry)
                    registries.append(registry)
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(pool.map(lambda pair: self.call(api, pair[0], registry=pair[1]),
                                            enumerate(registries, 1)))
                self.assertEqual(sum(row.get("succeeded") is True for row in results), 1)
                loser = next(row for row in results if row.get("succeeded") is False)
                self.rejected(loser)
                winner = results.index(next(row for row in results if row.get("succeeded") is True)) + 1
                committed = rows[self.session["playerId"]]
                receipt_rows = self.receipt_rows(committed, api)
                self.assertEqual(committed["_revision"], 1)
                self.assertEqual([row["operationId"] for row in receipt_rows], [f"{winner:032x}"])
                if api == STAMP:
                    self.assertEqual(len(committed["socialInbox"]["pending"]), 1)
                    self.assertEqual(committed["resources"]["gold"]["amount"], before["resources"]["gold"]["maxAmount"])
                else:
                    self.assertEqual(committed["items"][self.items[api]], before["items"][self.items[api]] - 1)

    def test_receipt_corruption_does_not_reset_protection_or_spend(self):
        for api in (USE, SKILL, STAMP):
            for bad in (None, {}, [{"operationId": "bad"}], [None] * 513):
                player = self.saved()
                if api == STAMP:
                    player.setdefault("accountProgress", {})[STAMP_RECEIPTS] = bad
                else:
                    player[ITEM_USE_RECEIPTS] = bad
                self.save(player)
                before = self.saved()
                self.rejected(self.call(api, 1))
                self.assertEqual(self.saved(), before)
            player = self.saved()
            player.pop(ITEM_USE_RECEIPTS, None)
            player.get("accountProgress", {}).pop(STAMP_RECEIPTS, None)
            self.save(player)

    def test_fifo_list_survives_json_sorted_storage_without_becoming_lru(self):
        receipts = OperationReceipts([])
        response = {"succeeded": True, "now": 1.0}
        for op in (10, 2, 9):
            receipts = OperationReceipts(receipts.record(f"{op:032x}", "a" * 64, response))
        restored = OperationReceipts(json.loads(json.dumps(receipts.rows, sort_keys=True)))
        self.assertEqual([row["operationId"] for row in restored.rows], [f"{i:032x}" for i in (10, 2, 9)])


if __name__ == "__main__":
    unittest.main()
