"""R07/R11/R13: atomic payouts, frozen periods and bounded historical feeds."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
from threading import Barrier, RLock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app import state
from app.business.card_issuance import CARD_ISSUANCE, CardChannel, CardIssuance
from app.business.gameplay import GameplayService
from app.business.raid_battles import EXECUTE, RANK_KEY, STARTER
from app.business.raid_settlement import (ARCHIVE_TRIGGER, RECEIPT_KEEP, RECEIPT_WINDOW,
    TZ, RaidSettlement, archive_key, archive_receipts, fixed_rewards, operation_digest,
    read_rankings, source_tables)
from app.business.reward_delivery import grant_or_parcel
from app.state.transactions import _keys
from tests.test_raid_gameplay import Raids, player, request
from tests.test_audit_batch1_gacha_evo import small_catalog


def stamp(value):
    return int(datetime.fromisoformat(value).replace(tzinfo=TZ).timestamp())


class FixRaids(Raids):
    def definition(self, table, code):
        row = super().definition(table, code)
        if table == "raidBoss":
            row.update(punishSoulFix=[12, 12], punishPointFix=[40, 40],
                punishSoulFixOwnerRatio=1, punishSoulFixFriendRatio=1,
                punishPointFixOwnerRatio=1, punishPointFixFriendRatio=.25)
        return row


class RaidSettlementTests(TestCase):
    def setUp(self):
        self.now = stamp("2026-11-30T00:00:01")
        self.rows = {pid: player(pid) for pid in ("owner", "friend", "other", "outsider")}
        self.records = {RANK_KEY: None}
        self.lock, self.capacity, self.fail_commit, self.lose_ack = RLock(), 1000, None, None
        self.tables = source_tables()
        self.skill_tables = small_catalog().tables
        self.service = SimpleNamespace(_player_id=lambda s: (s or {}).get("playerId"),
            _prepare_state=lambda p, pid: deepcopy(p),
            _failure=lambda api, message, **kw: {"errorReason": message, **kw.get("payload", {})},
            catalog=SimpleNamespace(load=lambda name: {"soul_limit": {"value": 60000}}
                                    if name == "defines" else self.skill_tables.get(name, self.tables.get(name, {}))),
            _possession_limits=lambda p: {"character": {"result": self.capacity}})
        self.service._new_character = GameplayService._new_character.__get__(self.service)
        self.raid = FixRaids(self.service, clock=lambda: self.now, atomic=self.atomic)
        self.raid.ranking_reader = lambda: deepcopy(self.records[RANK_KEY])
        self.settlement = RaidSettlement(self.raid)
        self.raid.spawn(self.rows["owner"])
        self.loader = patch("app.business.raid_battles.state.load", side_effect=lambda pid: deepcopy(self.rows[pid]))
        self.loader.start()
        self.addCleanup(self.loader.stop)

    @contextmanager
    def atomic(self, *, player_ids=(), shared_keys=()):
        # Storage contract: ordered locks, fresh values, no writes after failure.
        with self.lock:
            _keys(player_ids, shared_keys)
            for pid in player_ids:
                if pid not in self.rows:
                    raise ValueError(f"no stub response: missing player {pid}")
            unit = SimpleNamespace(players={pid: deepcopy(self.rows[pid]) for pid in player_ids},
                                   records={key: deepcopy(self.records.get(key)) for key in shared_keys})
            before = deepcopy(unit)
            yield unit
            if self.fail_commit and self.fail_commit(unit):
                raise state.StateConflictError("injected commit failure")
            # Match storage's managed revisions, including unchanged readbacks.
            for kind in ("players", "records"):
                for key, value in getattr(unit, kind).items():
                    original = getattr(before, kind)[key]
                    if value is not None and value != original:
                        value["_revision"] = (original or {}).get("_revision", 0) + 1
            self.rows.update(unit.players)
            self.records.update(unit.records)
            if self.lose_ack and self.lose_ack(unit):
                self.lose_ack = None
                raise state.StateConflictError("durable commit, lost acknowledgement")

    def attack(self, pid="owner", index=None, operation=None):
        index = index or self.current()["index"]
        params = request("owner", index)
        if operation:
            params["operationId"] = operation
        return self.raid.call(EXECUTE, self.raid.execute, params, {"playerId": pid})

    def current(self):
        return self.rows["owner"]["localRaidV1"]["encounters"][STARTER]

    def assert_attack_replay(self, actual, expected):
        # Transport now is freshly stamped; receipt/business content must replay
        # exactly even if archiving crosses a wall-clock second.
        self.assertIs(type(actual["now"]), float)
        self.assertEqual({k: v for k, v in actual.items() if k != "now"},
                         {k: v for k, v in expected.items() if k != "now"})

    def rescue(self):
        for pid in ("friend", "other"):
            self.rows["owner"]["friends"][pid] = {}
            self.rows[pid]["friends"]["owner"] = {}
        self.current()["rescue"] = True

    def score(self, pid, amount, day="2026-11-29", country="30"):
        p = self.rows[pid]
        p["entity"]["country"] = country
        p["raidBossPoint"] = p.get("raidBossPoint", 0) + amount
        self.raid.record_score(p, amount, stamp(day + "T12:00:00"), self.records)

    def test_all_contributors_and_non_attacking_finder_paid_once(self):
        self.rescue()
        self.attack("friend")
        self.current()["participants"]["outsider"] = dict(attackCount=1, totalDamage=0)
        # Past valid damage remains earned even after the friendship ends.
        self.rows["owner"]["friends"].pop("friend")
        self.rows["friend"]["friends"].pop("owner")
        self.raid.damage = 100
        result = self.attack("other", 2, "last_hit_operation_0001")
        self.assertNotIn("errorReason", result)
        self.assertEqual(self.rows["owner"]["souls"]["purple"], 12)
        self.assertEqual(self.rows["owner"]["raidBossPoint"], 40)
        self.assertEqual(self.rows["friend"]["souls"]["purple"], 162)
        self.assertEqual(self.rows["friend"]["raidBossPoint"], 40)
        self.assertEqual(self.rows["other"]["souls"]["purple"], 150)
        self.assertEqual(self.rows["other"]["raidBossPoint"], 90)
        awards = self.current()["participantAwards"]
        self.assertEqual(set(awards), {"owner", "friend", "other"})
        self.assertTrue(awards["other"]["includedInAttack"])
        self.assertTrue(awards["friend"]["issuanceId"].endswith(":friend:participantAward"))
        before = deepcopy((self.rows, self.records))
        self.assert_attack_replay(self.attack("other", 2, "last_hit_operation_0001"), result)
        self.assertEqual((self.rows, self.records), before)
        self.assertEqual(self.records[RANK_KEY]["players"]["friend"]["days"]["2026-11-30"], 40)

    def test_finder_who_also_attacks_receives_one_fix_and_killer_no_extra(self):
        self.rescue()
        self.attack()
        self.attack("friend")
        self.raid.damage = 100
        self.attack("other")
        self.assertEqual(self.rows["owner"]["souls"]["purple"], 162)
        self.assertEqual(len(self.current()["participantAwards"]), 3)
        self.assertEqual(self.current()["participants"]["owner"]["attackCount"], 1)

    def test_full_soul_capacity_parcels_every_recipient_including_last_hit(self):
        self.rescue()
        self.attack("friend")
        for pid in ("owner", "friend", "other"):
            self.rows[pid]["souls"]["purple"] = 60000
        self.raid.damage = 100
        first = self.attack("other", 2)
        for pid, count in (("owner", 12), ("friend", 12), ("other", 150)):
            p = self.rows[pid]
            self.assertEqual(p["souls"]["purple"], 60000)
            parcels = p["socialInbox"]["pending"]
            self.assertEqual(len(parcels), 1)
            self.assertEqual(next(iter(parcels.values()))["rewards"], {"item11_0001101": count})
        before = deepcopy((self.rows, self.records))
        self.assert_attack_replay(self.attack("other", 2), first)
        self.assertEqual((self.rows, self.records), before)

    def test_concurrent_finish_and_retries_never_double_grant(self):
        self.rescue()
        self.attack("friend")
        self.raid.damage = 100
        barrier = Barrier(8)
        def finish(i):
            barrier.wait()
            return self.attack("other" if i % 2 else "owner", 2)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(finish, range(8)))
        self.assertTrue(any("errorReason" not in r for r in results))
        self.assertEqual(self.current()["hp"], 0)
        self.assertEqual(len(self.current()["participantAwards"]), 3 if "other" in self.current()["participants"] else 2)
        total_souls = sum(self.rows[p]["souls"]["purple"] for p in ("owner", "friend", "other"))
        killer = next(p for p, r in self.current()["participantAwards"].items() if r.get("includedInAttack"))
        expected = 150 + 150 + (24 if killer == "other" else 12)
        self.assertEqual(total_souls, expected)
        self.assertEqual(self.rows["owner"]["localRaidV1"]["defeated"][STARTER], 1)

    def test_mid_participant_delivery_failure_and_commit_failure_roll_back_all(self):
        self.rescue()
        self.attack("friend")
        self.raid.damage = 100
        before = deepcopy((self.rows, self.records))
        def fail(service, p, rewards, **kw):
            if kw["authority"] == "raid-participant" and p["entity"]["playerId"] == "owner":
                raise ValueError("injected recipient failure")
            return grant_or_parcel(service, p, rewards, **kw)
        with patch("app.business.raid_battles.grant_or_parcel", side_effect=fail):
            self.assertIn("errorReason", self.attack("other", 2))
        self.assertEqual((self.rows, self.records), before)
        self.fail_commit = lambda unit: bool(unit.players.get("owner", {}).get("localRaidV1", {}).get(
            "encounters", {}).get(STARTER, {}).get("participantAwards"))
        self.assertIn("warning", self.attack("other", 2))
        self.assertEqual((self.rows, self.records), before)
        self.fail_commit = None
        self.assertNotIn("errorReason", self.attack("other", 2))

    def test_missing_past_participant_fails_closed_without_losing_award(self):
        self.rescue()
        self.attack("friend")
        del self.rows["friend"]
        self.raid.damage = 100
        before = deepcopy((self.rows, self.records))
        self.assertIn("errorReason", self.attack("other", 2))
        self.assertEqual((self.rows, self.records), before)

    def test_defeat_lost_commit_ack_retries_the_durable_receipt(self):
        self.rescue()
        self.attack("friend")
        self.raid.damage = 100
        self.lose_ack = lambda unit: unit.players.get("owner", {}).get("localRaidV1", {}).get(
            "encounters", {}).get(STARTER, {}).get("hp") == 0
        self.assertIn("warning", self.attack("other", 2))
        before = deepcopy((self.rows, self.records))
        result = self.attack("other", 2)
        self.assertEqual(result["result"]["point"], 90)
        self.assertEqual((self.rows, self.records), before)

    def test_daily_real_source_rewards_frozen_and_exact_retry(self):
        self.score("owner", 100)
        self.score("friend", 50)
        self.score("other", 1, country="31")
        before = deepcopy(self.rows)
        frozen = self.settlement.freeze("daily", "2026-11-29")
        self.assertEqual(self.rows, before)  # Freeze alone never grants inventory.
        self.assertEqual([r["rank"] for r in frozen["rows"]], [1, 2, 1])
        self.records[RANK_KEY]["players"]["friend"]["days"]["2026-11-29"] = 10000
        result = self.settlement.settle_period("daily", "2026-11-29")
        self.assertEqual(result["rows"], frozen["rows"])
        self.assertTrue(result["complete"])
        self.assertEqual(result["awards"]["owner"]["rules"], ["raidBoss_personal_daily_1"])
        self.assertEqual(result["awards"]["other"]["rules"], ["raidBoss_personal_daily_1"])
        self.assertEqual(result["awards"]["friend"]["rules"], ["raidBoss_personal_daily_2"])
        self.assertGreater(len(self.rows["owner"]["characters"]), 1)
        scope = CardIssuance(CardChannel.RAID_RANKING, "daily:2026-11-29:raidBoss_personal_daily_1")
        for key in self.rows["owner"]["characters"].keys() - before["owner"]["characters"].keys():
            self.assertEqual(self.rows["owner"]["characters"][key][CARD_ISSUANCE], scope.record())
        before = deepcopy((self.rows, self.records))
        self.assertEqual(self.settlement.settle_period("daily", "2026-11-29"), result)
        self.assertEqual((self.rows, self.records), before)

    def test_weekly_boundaries_competition_ties_and_daily_independence(self):
        self.score("owner", 100, "2026-11-23")
        self.score("friend", 100, "2026-11-29")
        self.score("owner", 999, "2026-11-22")
        self.score("owner", 999, "2026-11-30")
        weekly = self.settlement.settle_period("weekly", "2026-11-23")
        self.assertEqual([r["score"] for r in weekly["rows"]], [100, 100])
        self.assertEqual([r["rank"] for r in weekly["rows"]], [1, 1])
        self.assertEqual(weekly["awards"]["friend"]["rules"], ["raidBoss_personal_1"])
        daily = self.settlement.settle_period("daily", "2026-11-29")
        self.assertEqual(set(daily["paid"]), {"friend"})
        self.assertNotEqual(daily["awards"]["friend"]["rewards"], weekly["awards"]["friend"]["rewards"])
        for kind, start in (("weekly", "2026-11-24"), ("daily", "2026-11-30"),
                            ("unknown", "2026-11-29"), ("weekly", "2026-11-30")):
            with self.subTest(kind=kind, start=start), self.assertRaises(ValueError):
                self.settlement.settle_period(kind, start)

    def test_national_active_reward_group_and_country_prize_only_once(self):
        self.score("owner", 100, country="30")
        self.score("friend", 50, country="30")
        self.score("other", 120, country="31")
        result = self.settlement.settle_period("national", "2026-11-23")
        self.assertEqual(result["countries"], [dict(country="30", score=150, rank=1),
                                               dict(country="31", score=120, rank=2)])
        self.assertEqual(result["awards"]["other"]["rules"], ["raidBoss_national_14", "raidBossNationalCountry_2"])
        self.assertEqual(result["awards"]["owner"]["rules"], ["raidBoss_national_15", "raidBossNationalCountry_1"])
        self.assertEqual(result["awards"]["friend"]["rules"], ["raidBoss_national_16", "raidBossNationalCountry_1"])
        before = deepcopy((self.rows, self.records))
        self.assertEqual(self.settlement.settle_period("national", "2026-11-23"), result)
        self.assertEqual((self.rows, self.records), before)

    def test_ranking_full_character_storage_uses_original_whole_reward_parcel(self):
        self.score("owner", 100)
        self.capacity = 1
        result = self.settlement.settle_period("weekly", "2026-11-23")
        expected = result["awards"]["owner"]["rewards"]
        self.assertEqual(result["paid"]["owner"]["toInbox"], expected)
        self.assertEqual(len(self.rows["owner"]["characters"]), 1)
        self.assertEqual(len(self.rows["owner"]["socialInbox"]["pending"]), 1)
        parcel = next(iter(self.rows["owner"]["socialInbox"]["pending"].values()))
        self.assertEqual(parcel["rewards"], expected)
        self.assertEqual(parcel[CARD_ISSUANCE],
                         CardIssuance(CardChannel.RAID_RANKING, "weekly:2026-11-23:raidBoss_personal_1").record())

    def test_concurrent_daily_and_weekly_settlements_zero_double_credit(self):
        self.score("owner", 100)
        barrier = Barrier(8)
        def settle(i):
            barrier.wait()
            return self.settlement.settle_period("daily" if i % 2 else "weekly",
                                                 "2026-11-29" if i % 2 else "2026-11-23")
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(settle, range(8)))
        self.assertTrue(all(r["complete"] for r in results))
        amounts = {}
        for result in (results[0], results[1]):
            for code, count in result["awards"]["owner"]["rewards"].items():
                amounts[code] = amounts.get(code, 0) + count
        expected_cards = sum(count for code, count in amounts.items() if code.startswith("item01_"))
        self.assertEqual(len(self.rows["owner"]["characters"]), 1 + expected_cards)
        for code, count in amounts.items():
            if code.startswith("item07_"):
                self.assertEqual(self.rows["owner"]["items"][code], count)

    def test_interrupted_period_resumes_from_frozen_per_user_receipts(self):
        self.score("owner", 100)
        self.score("friend", 50)
        def fail(service, p, rewards, **kw):
            if p["entity"]["playerId"] == "owner":
                raise ValueError("injected second payment failure")
            return grant_or_parcel(service, p, rewards, **kw)
        with patch("app.business.raid_settlement.grant_or_parcel", side_effect=fail), self.assertRaises(ValueError):
            self.settlement.settle_period("daily", "2026-11-29")
        saved = deepcopy(self.rows["friend"])
        self.records[RANK_KEY]["players"]["friend"]["days"]["2026-11-29"] = 99999
        result = self.settlement.settle_period("daily", "2026-11-29")
        self.assertTrue(result["complete"])
        self.assertEqual(self.rows["friend"], saved)
        self.assertEqual(result["awards"]["friend"]["rules"], ["raidBoss_personal_daily_2"])

    def test_rank_queries_do_no_transactions_no_rollover_and_no_rewards(self):
        self.score("owner", 100)
        ledger = self.rows["owner"]["localRaidV1"]
        ledger["scoreWeek"] = "2026-11-23"
        ledger["trophyClaims"] = {"old": {}}
        before = deepcopy((self.rows, self.records))
        with patch.object(self.raid, "atomic", side_effect=AssertionError("GET used a write transaction")):
            for daily, national in ((False, False), (True, False), (False, True)):
                for brief in (True, False):
                    result = self.raid.rank_request("ranking/read", daily, national, brief,
                        dict(term="last", startIndex=0, endIndex=9, stopIndex=9), {"playerId": "owner"})
                    self.assertNotIn("errorReason", result)
        self.assertEqual((self.rows, self.records), before)

    def test_empty_ranking_reader_only_selects_and_never_reserves_key(self):
        class Cursor:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def execute(inner, sql, args): self.assertTrue(sql.startswith("SELECT "))
            def fetchone(self): return None
        @contextmanager
        def connection():
            yield SimpleNamespace(cursor=Cursor)
        with patch("app.business.raid_settlement.db.connection", connection):
            self.assertEqual(read_rankings(), {})

    @patch("app.protocol.envelope.time.time", return_value=2000000000)
    def test_over_ten_thousand_closed_receipts_archive_without_blocking_attack(self, _clock):
        self.raid.damage = 100
        first = self.attack(operation="initial_operation_00001")
        old = deepcopy(self.rows["owner"]["localRaidV1"]["receipts"]["1"])
        ledger = self.rows["owner"]["localRaidV1"]
        old["closedAt"] = self.now - RECEIPT_WINDOW - 10
        old["feed"]["process"] = {"large": "x" * 2048}
        ledger["receipts"] = {str(i): dict(deepcopy(old), entryIndex=i) for i in range(1, 10021)}
        ledger["operations"] = {f"historical_operation_{i:06}": ["owner", i, 0] for i in range(1, 10021)}
        ledger["nextIndex"] = 10021
        self.raid.spawn(self.rows["owner"])
        self.raid.damage = 40
        before_size = len(json.dumps(ledger["receipts"]))
        result = self.attack(index=10021, operation="new_active_operation_001")
        self.assertNotIn("errorReason", result)
        ledger = self.rows["owner"]["localRaidV1"]
        archive = self.records[archive_key("owner")]
        self.assertLessEqual(len(ledger["receipts"]), RECEIPT_KEEP)
        self.assertLess(len(json.dumps(ledger["receipts"])), before_size // 20)
        self.assertLess(len(json.dumps(archive)), 1_200_000)
        self.assertEqual(archive["count"], 10021 - RECEIPT_KEEP)
        self.assertEqual(len(archive["digest"]), 64)
        self.assertEqual(archive["operations"][operation_digest("historical_operation_000001")], ["owner", 1, 0])
        saved = deepcopy((self.rows, self.records))
        self.assert_attack_replay(self.attack(index=10021, operation="new_active_operation_001"), result)
        self.assertEqual((self.rows, self.records), saved)
        self.assertIn("errorReason", self.attack(index=10022, operation="historical_operation_000001"))
        self.assertEqual((self.rows, self.records), saved)
        self.assertIn("warning", self.attack(index=1))
        self.assertEqual((self.rows, self.records), saved)
        self.assertIn("payment", first["result"])

    def test_archive_keeps_active_recent_and_unknown_unsettled_legacy_receipts(self):
        self.attack()
        ledger = self.rows["owner"]["localRaidV1"]
        live = deepcopy(ledger["receipts"]["1"])
        old = dict(deepcopy(live), settled=True, closedAt=self.now - RECEIPT_WINDOW - 1)
        ledger["receipts"].update({str(i): dict(deepcopy(old), entryIndex=i)
                                    for i in range(2, ARCHIVE_TRIGGER + 10)})
        ledger["receipts"]["recent"] = dict(deepcopy(old), closedAt=self.now - 1)
        ledger["receipts"]["unknown"] = {"deckIndex": 0, "feed": {}}
        archive_receipts(ledger, {}, self.now)
        self.assertEqual(ledger["receipts"]["1"], live)
        self.assertIn("recent", ledger["receipts"])
        self.assertIn("unknown", ledger["receipts"])
        self.assertEqual(self.attack(index=1)["result"]["point"], 60)

    def test_expired_v1_receipts_compact_but_unproven_legacy_stays(self):
        receipts = {}
        for i in range(ARCHIVE_TRIGGER + 1):
            receipts[str(i)] = dict(settlementVersion=1, settled=False, limitDate=1,
                owner="owner", entryIndex=i, feed={"old": i})
        receipts["legacy"] = dict(settled=False, limitDate=1, feed={})
        ledger = dict(receipts=receipts)
        archive = {}
        archive_receipts(ledger, archive, self.now)
        self.assertLessEqual(len(receipts), RECEIPT_KEEP)
        self.assertIn("legacy", receipts)
        self.assertGreater(archive["count"], 0)

    def test_original_sources_checksum_rows_and_reward_slots(self):
        root = Path(__file__).parents[1] / "app/business/raid_data"
        manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
        for name, info in manifest["tables"].items():
            raw = (root / (name + ".json")).read_bytes()
            self.assertEqual(sha256(raw).hexdigest(), info["subsetSha256"])
            self.assertEqual(len(json.loads(raw)), info["rows"])
            self.assertEqual(len(info["sourceSha256"]), 64)
        for rule in self.tables["ranking_reward"].values():
            self.assertTrue(fixed_rewards(self.tables["reward08_ranking_current"][rule["reward"]]))
        self.assertFalse(self.tables["ranking"]["RANKING_050001"]["status"])
        self.assertTrue(self.tables["ranking"]["RANKING_050002"]["status"])
        with self.assertRaises(ValueError):
            fixed_rewards(dict(itemId1="item07_0010001", group1="none", ratio1min=99,
                               ratio1max=100, count1min=1, count1max=1))

    def test_period_exceeding_transaction_record_limit_pays_in_bounded_units(self):
        # A nationwide snapshot must not attempt to lock every winner at once.
        for i in range(260):
            pid = f"ranker_{i:03}"
            self.rows[pid] = player(pid)
            self.score(pid, 1000 - i)
        self.capacity = 1
        result = self.settlement.settle_period("national", "2026-11-23")
        self.assertTrue(result["complete"])
        self.assertEqual(len(result["paid"]), 260)
        self.assertTrue(all(len(self.rows[pid]["socialInbox"]["pending"]) == 1
                            for pid in result["paid"]))

    def test_unrelated_encounter_missing_participant_does_not_block_target(self):
        # Other boss histories are outside this attack's payout/lock footprint.
        ledger = self.rows["owner"]["localRaidV1"]
        ledger["encounters"]["retired_boss"] = dict(index=999, hp=0, limitDate=1,
            participants={"deleted": dict(attackCount=1, totalDamage=1)})
        self.assertNotIn("errorReason", self.attack())

    def test_ranking_commit_failure_does_not_record_paid_or_credit_inventory(self):
        self.score("owner", 100)
        frozen = self.settlement.freeze("daily", "2026-11-29")
        before = deepcopy((self.rows, self.records))
        self.fail_commit = lambda unit: "owner" in unit.players
        with self.assertRaises(state.StateConflictError):
            self.settlement.settle_period("daily", "2026-11-29")
        self.assertEqual((self.rows, self.records), before)
        self.fail_commit = None
        result = self.settlement.settle_period("daily", "2026-11-29")
        self.assertEqual(result["rows"], frozen["rows"])
        self.assertTrue(result["complete"])

    def test_ranking_lost_commit_ack_resumes_without_double_credit(self):
        self.score("owner", 100)
        self.lose_ack = lambda unit: "owner" in unit.players
        with self.assertRaises(state.StateConflictError):
            self.settlement.settle_period("daily", "2026-11-29")
        before = deepcopy(self.rows)
        self.assertTrue(self.settlement.settle_period("daily", "2026-11-29")["complete"])
        self.assertEqual(self.rows, before)

    def test_ranking_delivery_is_self_contained_without_external_reward_tables(self):
        self.score("owner", 100)
        self.service.catalog.load = lambda name: self.skill_tables.get(name, {})
        result = self.settlement.settle_period("weekly", "2026-11-23")
        self.assertTrue(result["complete"])
        self.assertGreater(len(self.rows["owner"]["characters"]), 1)
        self.assertEqual(self.service.catalog.load("item01"), {})
