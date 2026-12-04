"""Original data + production inventory/inbox paths, no DB/server/client needed."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from functools import partial
import hashlib
import json
import os
from pathlib import Path
from threading import Barrier, RLock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app.business.card_issuance import CARD_ISSUANCE, CardChannel, CardIssuance
from app.business.gigantic_raids import KEY, LEDGER, ENTRY, EVENT_RESULT, EXECUTE
from app.business.gigantic_reward_tables import DATA, fixed_reward, freeze_tables, original_table
from app.business.gigantic_schedule import GiganticSchedule
from app.business.gigantic_settlement import POWER_GAIN_SECONDS, GiganticSettlement, country_gains
from app.business.item_delivery import ItemDelivery
from app.business.local_compat.local_gigantic_schedule import LocalGiganticSchedule
from app.business.mission_chain import UNLOCK_BITS
from app.business.reward_delivery import RewardDelivery, grant_or_parcel
from app.business.social_inbox_services import SocialInboxServices
from tests import test_account_progress_services as account
from tests import test_gigantic_raids as combat


class SettlementTests(TestCase):
    def setUp(self):
        f = self.f = account.AccountProgressTrophyTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.level(20)
        data = json.loads((Path(__file__).parent / "fixtures/gigantic-rewards.json").read_text(encoding="utf-8"))
        for name, rows in data.items():
            f.trophy_tables.setdefault(name, {}).update(rows)
        f.trophy_tables.update(giganticRaidBoss={"giant": deepcopy(combat.ROW)},
            giganticLuckyCount={"count_2": dict(id="count_2", count=2, contributePoint=50)})
        f.trophy_tables["defines"]["gigantic_chain_expire_time"] = {"value": 300}
        self.service, self.now, self.lock = f.service, 1100, RLock()
        self.service._unlock_bits = lambda _: UNLOCK_BITS["unlockGiganticRaidBoss"]
        self.rows = {}
        for pid, country in (("alice", "country01"), ("bob", "country01"), ("chen", "country01"),
                             ("idle", "country01"), ("zero", "country01"), ("eve", "country02")):
            player = deepcopy(f.saved())
            player["entity"].update(playerId=pid, username=pid, country=country)
            player["actionPoints"]["battlePoint"].update(point=100, maxPoint=100, confirmTime=0)
            player.update(souls={"black": 0, "purple": 0}, tactics={})
            self.rows[pid] = player
        self.records, self.writes, self.reads = {KEY: None}, 0, 0
        self.raids = combat.Giants(self.service, clock=lambda: self.now, atomic=self.atomic,
            snapshot=self.snapshot, schedule=GiganticSchedule({"boss": "giant",
                "windows": [{"start": 1000, "end": 2000}, {"start": 10000, "end": 11000}]}))
        self.settlement = GiganticSettlement(self.raids)

    @contextmanager
    def atomic(self, *, player_ids=(), shared_keys=()):
        with self.lock:
            unit = SimpleNamespace(players={p: deepcopy(self.rows[p]) for p in player_ids},
                records={k: deepcopy(self.records.get(k)) for k in shared_keys})
            before = deepcopy(unit)
            yield unit
            if unit != before:
                self.writes += 1
            self.rows.update(unit.players)
            self.records.update(unit.records)

    @contextmanager
    def snapshot(self, *, player_ids=(), shared_keys=()):
        with self.lock:
            self.reads += 1
            yield SimpleNamespace(players={p: deepcopy(self.rows[p]) for p in player_ids},
                records={k: deepcopy(self.records.get(k)) for k in shared_keys})

    def call(self, action, pid="alice", params=None, api=EVENT_RESULT):
        return self.raids.call_giant(api, action, params or {}, {"playerId": pid})

    def enter(self, pid="alice"):
        result = self.call(self.raids.enter, pid, api=ENTRY)
        self.assertTrue(result["succeeded"], result)
        return self.current()["id"]

    def current(self):
        return self.records[KEY]["events"][self.raids.current_window(self.records[KEY], self.now).id]

    def score(self, pid, contribution, damage, *, attacks=1, points=0):
        self.enter(pid)
        country = self.rows[pid]["entity"]["country"]
        self.current()["countries"][country]["members"][pid].update(
            contribution=contribution, damage=damage, maxDamage=damage, attacks=attacks, points=points)
        self.rows[pid][LEDGER]["events"][self.current()["id"]]["points"] = points

    def close(self):
        self.now = 2010

    def receipts(self, pid="alice", eid="1000"):
        return self.rows[pid][LEDGER]["events"][eid].get("settlementReceipts", {})

    def test_country_scope_ties_and_nonattacker_boundaries(self):
        self.score("alice", 500, 100)
        self.score("bob", 500, 90)
        self.score("chen", 400, 90)
        self.score("eve", 10000, 1000)
        self.score("idle", 99999, 0, attacks=0)
        self.score("zero", 0, 0)
        self.close()
        before = set(self.rows["alice"]["characters"])
        self.settlement.run("1000")
        e = self.records[KEY]["events"]["1000"]
        ranks = e["settlement"]["ranks"]["country01"]
        self.assertEqual([(r["playerId"], r["rank"]) for r in ranks["contribution"]],
                         [("alice", 1), ("bob", 1), ("chen", 3)])
        self.assertEqual([(r["playerId"], r["rank"]) for r in ranks["maxDamage"]],
                         [("alice", 1), ("bob", 2), ("chen", 2)])
        self.assertEqual(self.receipts("idle"), {})
        self.assertEqual(self.receipts("zero"), {})
        for pid in ("alice", "bob", "eve"):
            award = next(r for r in self.receipts(pid).values() if r["category"] == "contribution")
            self.assertEqual(award["rewardId"], "reward08_36_00001")
        cards = [card for key, card in self.rows["alice"]["characters"].items() if key not in before]
        self.assertIn(CardIssuance(CardChannel.GIGANTIC, "1000:contribution:reward08_36_00001").record(),
                      [card[CARD_ISSUANCE] for card in cards])
        for api in ("ranking/getRankersInGiganticRaidBoss", "ranking/getRankersOfMaxDamageInGiganticRaidBoss"):
            result = self.call(partial(self.raids.ranking, api=api), params={"country": "country02"})
            self.assertEqual(result["entries"], 3)
            self.assertNotIn("eve", [r["playerId"] for r in result["rankers"].values()])
        self.rows["alice"]["entity"]["country"] = "country02"
        self.assertEqual(self.call(self.raids.event_result)["contribute"]["self"]["rank"], 1)

    def test_all_16_award_tiers_exact_slots_and_real_inventory(self):
        frozen = freeze_tables()
        counts = dict(contribution=11, maxDamage=5)
        for category, tiers in frozen["tiers"].items():
            self.assertEqual(len(tiers), counts[category])
            for tier in tiers:
                with self.subTest(tier=tier["id"]):
                    raw = frozen["rewards"][tier["reward"]]
                    expected = {raw[f"itemId{i}"]: raw[f"count{i}min"] for i in range(1, 11)
                                if raw.get(f"itemId{i}") not in (None, "", "none")}
                    player = deepcopy(self.rows["alice"])
                    before = deepcopy(player)
                    amounts = fixed_reward(raw)
                    self.assertEqual(amounts, expected)
                    RewardDelivery(self.service).validate(amounts)
                    overflow = grant_or_parcel(self.service, player, amounts,
                        issuance_id="tier:" + tier["id"], authority="gigantic-settlement", reference="1000", created_time=2010)
                    self.assertEqual(overflow, {})
                    for code, amount in expected.items():
                        if code == "item11_0001601":
                            self.assertEqual(player["souls"]["black"] - before["souls"]["black"], amount)
                        elif code.startswith("item01"):
                            base = RewardDelivery(self.service).definition(code)["parameterId"]
                            self.assertEqual(sum(c["baseId"] == base for c in player["characters"].values()) -
                                             sum(c["baseId"] == base for c in before["characters"].values()), amount)
                        else:
                            base = RewardDelivery(self.service).definition(code)["parameterId"]
                            self.assertEqual(player["tactics"][base]["amount"] - before["tactics"].get(base, {}).get("amount", 0), amount)

    def test_all_contribution_tiers_and_max_damage_tiers_select_from_frozen_rank(self):
        # 80 same-country actors reach every inclusive boundary, plus a foreign
        # actor whose greater score must not shift any home-country award.
        template = deepcopy(self.rows["alice"])
        for index in range(1, 81):
            pid = f"p{index:03}"
            self.rows[pid] = deepcopy(template)
            self.rows[pid]["entity"].update(playerId=pid, username=pid)
            self.score(pid, 1000-index, 1000-index)
        self.score("eve", 100000, 100000)
        self.close()
        self.settlement.run()
        for category, tiers in freeze_tables()["tiers"].items():
            for tier in tiers:
                for rank in {tier["low"], tier["high"]}:
                    receipts = self.receipts(f"p{rank:03}")
                    award = next(r for r in receipts.values() if r["category"] == category)
                    self.assertEqual(award["rewardId"], tier["reward"])
                    self.assertEqual(award["rank"], rank)
        self.assertEqual(len(self.receipts("p021")), 1)  # max damage only through 20

    def test_full_inventory_parcel_and_redemption_of_retired_original_prize(self):
        self.score("alice", 100, 10)
        self.rows["alice"]["souls"]["black"] = 999999999
        # Soul cap forces the entire contribution bundle into ONE parcel.
        self.close()
        self.settlement.run()
        contribution = next(r for r in self.receipts().values() if r["category"] == "contribution")
        self.assertEqual(contribution["rewards"], contribution["toInbox"])
        player = self.rows["alice"]
        parcels = SocialInboxServices.ledger(player)["pending"]
        self.assertEqual(len(parcels), 1)
        parcel = next(iter(parcels.values()))
        self.assertEqual(parcel["rewards"], contribution["rewards"])
        player["souls"]["black"] = 0
        parcel_id = next(iter(parcels))
        claimed = SocialInboxServices(self.service).resolve(player, {"responses": {parcel_id: "accept"}})
        self.assertFalse(claimed["failed"])
        self.assertEqual(player["souls"]["black"], 20000)
        before = deepcopy(player)
        self.assertEqual(SocialInboxServices(self.service).resolve(player,
            {"responses": {parcel_id: "accept"}})["successful"][parcel_id]["rewards"], {})
        self.assertEqual(player, before)
        self.assertEqual(RewardDelivery(self.service).definition("item01_0204001")["enable"], False)
        with self.assertRaises(ValueError):
            ItemDelivery(self.service).definition("item01_0204001")

    def test_character_capacity_alone_routes_contribution_to_inbox(self):
        self.score("alice", 100, 10)
        original = self.service._possession_limits
        self.close()
        with patch.object(self.service, "_possession_limits", side_effect=lambda p: {
                **original(p), "character": {"result": len(p["characters"])}}):
            self.settlement.run()
        self.assertTrue(next(r for r in self.receipts().values() if r["category"] == "contribution")["toInbox"])

    def test_nine_unclaimed_targets_and_pending_safely_close_after_retention(self):
        self.score("alice", 100, 10, points=1000000000)
        mine = self.rows["alice"][LEDGER]["events"]["1000"]
        mine["extraRewards"] = {"old-lucky": dict(status="pending", rewardId="safe-old"),
                                "missing": dict(status="pending", rewardId="missing-source")}
        self.f.trophy_tables["reward15_gigantic"] = {"safe-old": dict(id="safe-old", group1="none",
            ratio1min=100, ratio1max=100, itemId1="item11_0001601", count1min=7, count1max=7)}
        self.now = 9999
        self.settlement.run()
        mine = self.rows["alice"][LEDGER]["events"]["1000"]
        self.assertEqual(len(mine["claims"]), 9)
        self.assertEqual(len(self.receipts()), 12)  # 2 ranking + 9 targets + 1 pending
        self.assertEqual(mine["extraRewards"]["old-lucky"]["reward"], {"item11_0001601": 7})
        self.assertEqual(mine["extraRewards"]["missing"]["status"], "pending")
        before = deepcopy((self.rows, self.records))
        for _ in range(100):
            self.settlement.run()
        self.assertEqual((self.rows, self.records), before)
        self.f.trophy_tables["reward15_gigantic"]["missing-source"] = deepcopy(self.f.trophy_tables["reward15_gigantic"]["safe-old"])
        self.settlement.run()
        self.assertEqual(len(self.receipts()), 13)
        self.assertEqual(self.records[KEY]["events"]["1000"]["settlement"]["users"]["alice"], "complete")

    def test_manual_target_before_close_is_not_reissued(self):
        self.score("alice", 100, 10, points=1000000000)
        params = dict(access="giganticRaidBoss", category="giganticRaidBossPoint", eventId="1000", operationId="a"*32)
        result = self.call(self.raids.claim_target, params=params)
        self.assertTrue(result["succeeded"], result)
        self.close()
        self.settlement.run()
        self.assertEqual(sum(r["category"].startswith("target:") for r in self.receipts().values()), 8)

    def test_100_repeats_concurrent_workers_and_reconstructed_service_zero_double_grants(self):
        self.score("alice", 100, 10)
        self.score("eve", 100, 10)
        self.close()
        barrier = Barrier(4)
        def run(_):
            barrier.wait()
            return GiganticSettlement(self.raids).run()
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(run, range(4)))
        before = deepcopy((self.rows, self.records))
        writes = self.writes
        for _ in range(100):
            GiganticSettlement(self.raids).run()
        self.assertEqual((self.rows, self.records), before)
        self.assertEqual(self.writes, writes)
        self.assertEqual(len(self.receipts()), 2)

    def test_grant_receipt_and_parcel_rollback_then_retry(self):
        self.score("alice", 100, 10, points=1000000000)
        self.close()
        from app.business import gigantic_settlement as module
        original, calls = module.grant_or_parcel, []
        def fail_after_first(*args, **kwargs):
            calls.append(kwargs["issuance_id"])
            if len(calls) == 2:
                raise ValueError("simulated delivery failure")
            return original(*args, **kwargs)
        before = deepcopy(self.rows)
        with patch.object(module, "grant_or_parcel", side_effect=fail_after_first):
            with self.assertRaisesRegex(ValueError, "simulated delivery failure"):
                self.settlement.run()
        self.assertEqual(self.rows, before)
        self.assertFalse(self.records[KEY]["events"]["1000"]["settlement"]["users"])
        self.settlement.run()
        self.assertEqual(len(self.receipts()), 11)

    def test_repeated_result_ranking_and_status_gets_are_strictly_read_only(self):
        self.score("alice", 100, 10, points=1000000000)
        self.close()
        before, writes = deepcopy((self.rows, self.records)), self.writes
        with patch.object(self.service, "_prepare_state", side_effect=AssertionError("GET prepared state")), \
             patch("app.business.gigantic_settlement.grant_or_parcel", side_effect=AssertionError("GET awarded")):
            for _ in range(100):
                self.assertTrue(self.call(self.raids.event_result)["succeeded"])
                self.call(self.raids.statuses)
                self.call(partial(self.raids.ranking, api="ranking/getRankersInGiganticRaidBoss"))
        self.assertEqual((self.rows, self.records), before)
        self.assertEqual(self.writes, writes)
        self.assertEqual(self.reads, 300)

    def test_47_country_gains_follow_kills_and_original_percentages(self):
        template = deepcopy(self.rows["alice"])
        for index in range(1, 48):
            pid, country = f"n{index:02}", f"country{index:02}"
            self.rows[pid] = deepcopy(template)
            self.rows[pid]["entity"].update(playerId=pid, username=pid, country=country)
            self.score(pid, index, index)
            boss = self.current()["countries"][country]
            boss.update(phase=47 if index == 1 else 48-index+1, hp=0 if index == 1 else 100)
        self.close()
        self.settlement.run()
        for rank in range(1, 48):
            expected = 30 if rank == 1 else 25 if rank == 2 else 20 if rank == 3 else \
                       15 if rank <= 10 else 10 if rank <= 30 else 5 if rank <= 40 else 3
            result = self.call(self.raids.event_result, f"n{rank:02}")
            self.assertEqual((result["countryRank"], result["gainRatio"]), (rank, expected))
            record = country_gains(self.records[KEY], f"country{rank:02}", self.now)[0]
            self.assertEqual(record["gainPercent"], expected)
            self.assertTrue(record["active"])
            self.assertEqual(record["validUntil"], 2010 + POWER_GAIN_SECONDS)
            self.assertEqual(result["nationalPowerGain"], record)
        result = self.call(partial(self.raids.ranking, api="ranking/getRankersOfCountriesInGiganticRaidBoss"), params={"endIndex": 46})
        self.assertEqual(result["entries"], 47)
        for row in result["rankers"].values():
            self.assertEqual(row["countryId"], row["country"])
        self.assertEqual(result["rankers"]["0"]["countryId"], "country47")

    def test_country_gain_lifecycle_legacy_snapshot_and_overlap_without_writes(self):
        self.score("alice", 100, 10)
        self.score("eve", 1000, 10)
        self.current()["countries"]["country01"].update(phase=2, hp=0)
        self.current()["countries"]["country02"].update(phase=3, hp=100)
        self.close()
        self.assertEqual(self.call(self.raids.event_result)["nationalPowerGain"]["status"], "unsettled")
        self.settlement.run()
        frozen = self.records[KEY]["events"]["1000"]["settlement"]
        del frozen["powerCountryRanks"]
        frozen["nationalPowerGains"]["country01"].update(rank=2, gainPercent=25, status="pendingIntegration")
        self.now = 10001
        self.score("alice", 1000, 10)
        self.score("eve", 100, 10)
        self.current()["countries"]["country01"].update(phase=2, hp=100)
        self.current()["countries"]["country02"].update(phase=3, hp=100)
        self.now = 11010
        self.settlement.run("10000")
        store = self.records[KEY]
        before = deepcopy(store)
        for now, statuses in ((2009, ["scheduled", "scheduled"]), (2010, ["active", "scheduled"]),
                              (11010, ["active", "superseded"]), (2010 + POWER_GAIN_SECONDS, ["expired", "active"]),
                              (11010 + POWER_GAIN_SECONDS, ["expired", "expired"])):
            rows = country_gains(store, "country01", now)
            self.assertEqual([row["status"] for row in rows], statuses)
            self.assertEqual([(row["rank"], row["gainPercent"]) for row in rows], [(1, 30), (2, 25)])
        self.assertEqual(store, before)

    def test_native_scene_refusal_omits_success_fields_and_preserves_history(self):
        from app.business.gigantic_raids import READ

        expected = deepcopy((self.rows, self.records))
        refused = self.call(self.raids.information, api=READ)
        self.assertEqual((refused["succeeded"], refused["recoverable"], refused["sceneExit"]), (False, True, "politic"))
        self.assertIn("enrollment required", refused["message"])
        for key in ("monsterId", "hp", "phase", "errorReason"):
            self.assertNotIn(key, refused)
        self.assertEqual((self.rows, self.records), expected)

        event_id = self.enter()
        self.now = 1990
        expected = deepcopy((self.rows, self.records))
        for action, api in ((self.raids.enter, ENTRY), (self.raids.information, READ)):
            self.assertEqual(self.call(action, api=api)["sceneExit"], "politic")
        self.assertNotIn("sceneExit", self.raids.call_giant(READ, self.raids.information, {}, None))
        self.assertEqual((self.rows, self.records), expected)
        self.now = 2010
        self.assertEqual(self.call(self.raids.information, api=READ)["sceneExit"], "politic")
        self.assertTrue(self.call(self.raids.information, params={"eventId": event_id}, api=READ)["succeeded"])

    def test_current_next_versions_fixed_per_event_and_legacy_freeze(self):
        self.score("alice", 100, 10)
        frozen = deepcopy(self.current()["rewardTables"])
        self.close()
        with patch.dict(os.environ, ONISOUL_GIGANTIC_RANKING_VERSION="next"):
            self.settlement.run()
            self.assertEqual(self.records[KEY]["events"]["1000"]["rewardTables"], frozen)
            self.now = 10001
            self.enter("bob")
            self.assertEqual(self.current()["rewardTables"]["version"], "next")
        # Historical snapshots remain usable even with a bad future config.
        with patch.dict(os.environ, ONISOUL_GIGANTIC_RANKING_VERSION="invalid"):
            self.settlement.run("1000")
        self.assertEqual(self.records[KEY]["events"]["1000"]["rewardTables"], frozen)

    def test_legacy_event_freezes_once_and_rank_snapshot_survives_live_record_mutation(self):
        self.score("alice", 100, 10)
        del self.current()["rewardTables"]
        self.close()
        self.settlement.run()
        event = self.records[KEY]["events"]["1000"]
        version = event["rewardTables"]["sha256"]
        event["countries"]["country01"]["members"]["alice"].update(contribution=0, maxDamage=0)
        result = self.call(self.raids.event_result)
        self.assertEqual(result["contribute"]["self"]["value"], 100)
        self.settlement.run()
        self.assertEqual(event["rewardTables"]["sha256"], version)

    def test_country_migration_before_settlement_keeps_enrollment_country_and_pending_mapping(self):
        self.score("alice", 100, 10, points=1000000000)
        self.rows["alice"]["entity"]["country"] = "country02"
        self.close()
        self.settlement.run()
        self.assertTrue(all(r["countryId"] == "country01" for r in self.receipts().values()))
        self.assertEqual(self.call(self.raids.event_result)["country"], "country01")

    def test_lucky_repeated_chain_keeps_cross_phase_records(self):
        self.score("alice", 100, 10)
        self.current()["countries"]["country01"]["lucky"] = [
            dict(count=2, username="alice", phase=1), dict(count=2, username="bob", phase=2)]
        self.close()
        result = self.call(self.raids.event_result)
        self.assertEqual(result["luckyCountList"], {"2": "phase 1: alice / phase 2: bob"})
        self.assertEqual(len(result["luckyRecords"]), 2)

    def test_unranked_enrollee_gets_no_fake_gain_and_status_does_not_create_ledger(self):
        before = deepcopy(self.rows["alice"])
        self.raids.statuses(self.rows["alice"], {}, store={"events": {}}, now=self.now)
        with self.assertRaisesRegex(ValueError, "committed gigantic battle required"):
            self.raids.battle_result(self.rows["alice"], {"operationId": "f"*32}, store={"events": {}}, now=self.now)
        self.assertEqual(self.rows["alice"], before)
        self.enter()
        self.close()
        self.settlement.run()
        result = self.call(self.raids.event_result)
        self.assertEqual((result["gainRatio"], result["nationalPowerGain"]["status"]), (0, "noRank"))
        self.assertEqual(country_gains(self.records[KEY], "country01", self.now), [])

    def test_explicit_unknown_event_rejected_even_without_shared_state(self):
        with self.assertRaisesRegex(ValueError, "unknown gigantic settlement event"):
            self.settlement.run("missing")

    def controller(self):
        env = patch.dict(os.environ, ONI_ENVIRONMENT="local-test", ONI_INSTANCE_ID="settlement-test")
        env.start()
        self.addCleanup(env.stop)
        return LocalGiganticSchedule(self.raids, instance="settlement-test", atomic=self.atomic, clock=lambda: self.now)

    def test_local_end_immediate_award_switch_history_and_retry_isolation(self):
        c = self.controller()
        self.now = 500
        cmd = dict(action="start", boss="giant", expectedEventId=None, operationId="1"*32)
        old = c.execute(cmd, operator="admin")["eventId"]
        self.score("alice", 100, 10, points=1000000000)
        cmd = dict(action="end", expectedEventId=old, operationId="2"*32)
        c.execute(cmd, operator="admin")
        self.assertEqual(len(self.receipts(eid=old)), 11)
        before = deepcopy((self.rows, self.records))
        c.execute(cmd, operator="admin")
        self.assertEqual((self.rows, self.records), before)
        new = c.execute(dict(action="switch", boss="giant", expectedEventId=old, operationId="3"*32), operator="admin")["eventId"]
        self.enter()
        self.assertEqual(self.rows["alice"][LEDGER]["events"][new]["points"], 0)
        self.assertEqual(self.receipts(eid=new), {})
        self.assertEqual(self.call(self.raids.event_result, params={"term": "last"})["punishPoint"], 1000000000)
        self.assertEqual(len(self.receipts(eid=old)), 11)

    def test_switch_without_end_settles_old_and_joins_no_new_scores(self):
        c = self.controller()
        self.score("alice", 100, 10)
        result = c.execute(dict(action="switch", boss="giant", expectedEventId="1000", operationId="4"*32), operator="admin")
        self.assertEqual(len(self.receipts()), 2)
        self.assertEqual(self.records[KEY]["events"][result["eventId"]]["countries"], {})

    def test_local_end_delivery_failure_retry_same_control_receipt(self):
        c = self.controller()
        self.score("alice", 100, 10)
        cmd = dict(action="end", expectedEventId="1000", operationId="5"*32)
        with patch("app.business.gigantic_settlement.grant_or_parcel", side_effect=ValueError("retry me")):
            with self.assertRaisesRegex(ValueError, "retry me"):
                c.execute(cmd, operator="admin")
        self.assertTrue(self.records[KEY]["events"]["1000"].get("sealed"))
        self.assertEqual(self.receipts(), {})
        c.execute(cmd, operator="admin")
        self.assertEqual(len(self.receipts()), 2)

    def test_basic_three_original_rows_safe_group_and_missing_random_pending(self):
        from app.business.gigantic_battle_rewards import grant_basic
        self.enter()
        event = self.current()
        row = dict(reward=["reward15_01_00003", "reward15_01_00002", "reward15_01_00001"])
        for difficulty, expected in ((0, {1000}), (1, {200, 300}), (2, {100})):
            amounts, _ = grant_basic(self.raids, self.rows["alice"], event, row, difficulty, str(difficulty), self.now)
            self.assertIn(amounts["item11_0001601"], expected)
            receipt = self.rows["alice"][LEDGER]["events"]["1000"]["basicRewards"][str(difficulty)]
            self.assertEqual(receipt["status"], "pending")
            self.assertEqual({s["reference"] for s in receipt["unresolvedSlots"]},
                {"country_00290_random", "country_00291_random", "item16_0001500"})
        self.close()
        self.settlement.run()
        self.assertEqual(self.records[KEY]["events"]["1000"]["settlement"]["users"]["alice"], "pending")

    def test_basic_real_attack_replay_does_not_pay_twice(self):
        self.f.trophy_tables["giganticRaidBoss"]["giant"]["reward"] = ["reward15_01_00003", "reward15_01_00002", "reward15_01_00001"]
        self.enter()
        args = dict(operationId="e"*32, battleInformation=dict(battleType=combat.TYPE,
            eventId="1000", requestPhase=1, buildingId="none", difficulty=2))
        first = self.call(self.raids.attack, params=args, api=EXECUTE)
        self.assertTrue(first["succeeded"], first)
        self.assertEqual(first["result"]["payment"]["item11_0001601"], 100)
        before = deepcopy((self.rows, self.records))
        self.call(self.raids.attack, params=args, api=EXECUTE)
        self.assertEqual((self.rows, self.records), before)

    def test_reject_open_event_and_validate_even_unawarded_bad_slot(self):
        self.enter()
        with self.assertRaisesRegex(ValueError, "closed event"):
            self.settlement.run("1000")
        self.current()["rewardTables"]["rewards"]["reward08_36_00011"]["itemId2"] = "item01_9999999"
        self.close()
        before = deepcopy((self.rows, self.records))
        with self.assertRaises(ValueError):
            self.settlement.run()
        self.assertEqual((self.rows, self.records), before)

    def test_original_manifest_hashes_and_dependency_validation_offline(self):
        manifest = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
        for record in manifest["files"]:
            self.assertEqual(hashlib.sha256((DATA / record["file"]).read_bytes()).hexdigest(), record["sha256"])
        self.assertEqual(len(original_table("reward08_ranking_current")), 123)
        self.assertEqual(len(original_table("reward08_ranking_next")), 123)
        # No installed table directory is needed to validate all 16 awards.
        service = SimpleNamespace(catalog=SimpleNamespace(load=lambda _: {}))
        for row in freeze_tables()["rewards"].values():
            RewardDelivery(service).validate(fixed_reward(row))


class SnapshotTests(TestCase):
    def test_snapshot_uses_consistent_read_only_selects_never_reserves_or_writes(self):
        from app import state
        from app.state import transactions
        from tests.test_state_concurrency import FakeConnection
        connection = FakeConnection(None)
        rows = iter([dict(player_id="alice", state_json=json.dumps({"entity": {"playerId": "alice"}, "_revision": 2})), None])
        connection.cursor_obj.fetchone = lambda: next(rows)
        with patch.object(transactions.db, "connection", return_value=connection):
            with state.snapshot(player_ids=("alice",), shared_keys=(KEY,)) as unit:
                self.assertIsNone(unit.records[KEY])
                unit.players["alice"]["wouldBeWrite"] = True
                unit.records[KEY] = {"wouldBeInsert": True}
        queries = [q[0] for q in connection.cursor_obj.queries]
        self.assertIn("READ ONLY", queries[1])
        self.assertIn("CONSISTENT SNAPSHOT", queries[1])
        self.assertTrue(all(q.startswith(("SET ", "START ", "SELECT ")) for q in queries))
        self.assertFalse(any("FOR UPDATE" in q for q in queries))

    def test_snapshot_rejects_corrupt_shared_revision_without_repair_write(self):
        from app import state
        from app.state import transactions
        from tests.test_state_concurrency import FakeConnection
        connection = FakeConnection(dict(state_json='{"_revision": 2}', revision=3))
        with patch.object(transactions.db, "connection", return_value=connection):
            with self.assertRaisesRegex(ValueError, "invalid shared record"):
                with state.snapshot(shared_keys=(KEY,)):
                    pass
        self.assertFalse(any(q[0].startswith(("UPDATE ", "INSERT ")) for q in connection.cursor_obj.queries))
