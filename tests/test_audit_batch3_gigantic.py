"""Batch 3-C only: immutable giant receipts, original data and admission edges."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from threading import Barrier, Lock
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app import state
from app.business.gigantic_raids import BATTLE_RESULT, ENTRY, KEY, LEDGER
from app.business.mission_chain import MissionChain, UNLOCK_BITS
from app.business.reward_delivery import grant_or_parcel
from app.tables import InvalidTableError, TableCatalog
from tests import test_gigantic_raids as fixture


def fixed_reward(code, amount):
    return dict(group1="none", ratio1min=100, ratio1max=100,
                itemId1=code, count1min=amount, count1max=amount)


class AuditGiganticTests(TestCase):
    def setUp(self):
        self.f = fixture.GiantTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.service._failure = lambda api, msg: {"succeeded": False, "message": msg}
        self.f.service._resolve_country_rewards = lambda rewards, country: rewards
        self.f.giant.damage = 10
        self.f.tables.update(
            giganticLuckyCount={"count_2": dict(id="count_2", count=2, contributePoint=50,
                                               reward="reward15_03_00001", isRecord=1)},
            giganticParticipationReward={
                "range_001": dict(id="range_001", range=[-1, 11], rewardId="reward15_02_00001"),
                "range_002": dict(id="range_002", range=[11, 21], rewardId="reward15_02_00002"),
                "range_065": dict(id="range_065", range=[3001, -1], rewardId="reward15_02_00065")},
            reward15_gigantic={"reward15_03_00001": fixed_reward("item11_0001101", 7),
                               "reward15_02_00001": fixed_reward("item11_0001101", 3)})

    def rejected(self, result):
        self.assertIs(result.get("succeeded"), False)
        self.assertTrue(result.get("message") or result.get("errorMessage") or result.get("errorReason"))

    def receipts(self):
        return self.f.rows["alice"][LEDGER]["events"]["1000"]["extraRewards"]

    def test_locked_dictionary_and_bit_accounts_cannot_enroll_or_attack(self):
        f = self.f
        f.enter()
        for permission in ({"unlocks": {}}, {"unlocks": {"unlockGiganticRaidBoss": False}},
                           {"unlockBits": 0}, {"unlockBits": True}):
            with self.subTest(permission=permission):
                f.rows["alice"].pop("unlocks", None)
                f.rows["alice"].pop("unlockBits", None)
                f.rows["alice"].update(permission)
                before = deepcopy((f.rows, f.records))
                self.rejected(f.call(f.giant.enter, api=ENTRY))
                self.rejected(f.attack())
                self.assertEqual((f.rows, f.records), before)

    def test_real_mission_permission_overrules_stale_cache_and_request_forgery(self):
        f = self.f
        f.rows["alice"].update(missions={"0": "C"}, unlockBits=UNLOCK_BITS["unlockGiganticRaidBoss"])
        f.tables["politicMission"] = {"unlock": dict(index=1, clearUnlocks=["unlockGiganticRaidBoss"])}
        missions = MissionChain(f.service.catalog)
        f.service._unlock_bits = lambda player: missions.unlock_bits(player["missions"])
        self.rejected(f.call(f.giant.enter, {"unlockGiganticRaidBoss": True}, api=ENTRY))
        f.rows["alice"]["missions"]["1"] = "C"
        f.enter()
        self.assertIsNot(f.attack().get("succeeded"), False)

    def test_minimal_fixture_and_explicit_unlocked_accounts_still_enter(self):
        f = self.f
        for permission in ({}, {"unlocks": {"unlockGiganticRaidBoss": True}},
                           {"unlockBits": UNLOCK_BITS["unlockGiganticRaidBoss"]}):
            f.rows["alice"].pop("unlocks", None)
            f.rows["alice"].pop("unlockBits", None)
            f.rows["alice"].update(permission)
            f.enter()
        self.assertIsNot(f.attack().get("succeeded"), False)

    def test_hard_level_boundary_and_no_overkill_spill_into_next_phase(self):
        f = self.f
        f.enter()
        f.rows["alice"]["entity"]["level"] = 19
        args = f.args()
        args["battleInformation"]["difficulty"] = 0
        before = deepcopy((f.rows, f.records))
        self.rejected(f.attack(params=args))
        self.assertEqual((f.rows, f.records), before)
        f.rows["alice"]["entity"]["level"] = 20
        f.giant.damage = 1000
        result = f.attack(params=args)
        self.assertIsNot(result.get("succeeded"), False)
        self.assertEqual(result["giganticResult"]["damage"], 100)
        self.assertEqual((f.boss()["phase"], f.boss()["hp"]), (2, 200))

    def test_lucky_indexed_projection_and_separate_normal_payment_survive_reload(self):
        f = self.f
        f.enter()
        first, second = f.attack(), f.attack(2)
        self.assertEqual(first["additionalResult"]["reward"], {"item11_0001101": 3})
        extra = second["additionalResult"]
        self.assertEqual(extra["chainId"], {"0": "count_2"})
        self.assertEqual(extra["chainBonus"], {"0": 2})
        self.assertEqual(extra["bonusContributePoint"], {"0": 50})
        self.assertEqual((extra["contributePoint"], extra["punishPoint"]), (150, 100))
        self.assertEqual(extra["reward"], {"item11_0001101": 7})
        self.assertEqual(second["result"]["payment"], {"item11_0001101": 1})
        self.assertEqual(self.receipts()["lucky:" + f.args(2)["operationId"]]["tierId"], "count_2")
        f.rows = json.loads(json.dumps(f.rows))
        f.records[KEY] = json.loads(json.dumps(f.records[KEY]))
        f.giant = fixture.Giants(f.service, clock=lambda: f.now, atomic=f.atomic, schedule=f.giant.schedule)
        before = deepcopy((f.rows, f.records))
        replay = f.attack(2)
        self.assertEqual({k: v for k, v in replay.items() if k != "inventoryStatus"},
                         {k: v for k, v in second.items() if k != "inventoryStatus"})
        read = f.call(f.giant.battle_result, {"operationId": f.args(2)["operationId"]}, api=BATTLE_RESULT)
        self.assertEqual({k: v for k, v in read.items() if k not in ("now", "succeeded")}, extra)
        self.assertEqual((f.rows, f.records), before)

    def test_participation_range_edges_and_once_per_actor_event_phase(self):
        f = self.f
        self.assertEqual([f.giant.participation_tier(n)["id"] for n in (1, 10, 11, 20, 3001, 9000)],
                         ["range_001", "range_001", "range_002", "range_002", "range_065", "range_065"])
        f.enter()
        f.attack()
        f.attack(2)
        self.assertEqual(len([r for r in self.receipts().values() if r["kind"] == "participation"]), 1)
        f.giant.damage = 1000
        f.attack(3)
        result = f.attack(4, phase=2)
        self.assertEqual(result["additionalResult"]["reward"], {"item11_0001101": 3})
        self.assertEqual(self.receipts()["participation:2"]["tierId"], "range_001")
        self.assertEqual(self.receipts()["participation:2"]["phase"], 2)

    def test_zero_damage_does_not_create_participation_entitlement(self):
        f = self.f
        f.giant.damage = 0
        f.enter()
        self.assertEqual(f.attack()["additionalResult"]["reward"], {})
        self.assertEqual(self.receipts(), {})

    def test_record_flag_controls_lucky_history_but_not_bonus_or_grant(self):
        f = self.f
        f.tables["giganticLuckyCount"]["count_2"]["isRecord"] = 0
        f.enter()
        f.attack()
        result = f.attack(2)
        self.assertEqual(result["additionalResult"]["reward"], {"item11_0001101": 7})
        self.assertEqual(f.boss()["lucky"], [])

    def test_missing_pool_retains_reference_then_auto_settles_without_changing_old_result(self):
        f = self.f
        pool = f.tables.pop("reward15_gigantic")
        # Explicit empty overlay simulates a missing pool now that originals
        # are bundled as the offline fallback.
        f.tables["reward15_gigantic"] = {}
        f.enter()
        original = f.attack()
        self.assertEqual(original["additionalResult"]["reward"], {})
        self.assertEqual(self.receipts()["participation:1"]["status"], "pending")
        self.assertEqual(self.receipts()["participation:1"]["rewardId"], "reward15_02_00001")
        f.tables["reward15_gigantic"] = pool
        second = f.attack(2)
        self.assertEqual(second["additionalResult"]["reward"], {"item11_0001101": 10})
        before = deepcopy((f.rows, f.records))
        self.assertEqual(f.attack()["additionalResult"], original["additionalResult"])
        self.assertEqual(f.attack(2)["additionalResult"], second["additionalResult"])
        self.assertEqual((f.rows, f.records), before)

    def test_one_hundred_retries_never_duplicate_extra_rewards_or_spending(self):
        f = self.f
        f.enter()
        f.attack()
        original = f.attack(2)
        before = deepcopy((f.rows, f.records))
        for _ in range(100):
            replay = f.attack(2)
            self.assertEqual(replay["additionalResult"], original["additionalResult"])
            self.assertEqual(replay["giganticResult"], original["giganticResult"])
        self.assertEqual((f.rows, f.records), before)

    def test_invalid_installed_pool_and_delivery_failure_roll_back_all_state(self):
        f = self.f
        f.enter()
        f.tables["reward15_gigantic"]["reward15_02_00001"]["ratio1max"] = 20
        before = deepcopy((f.rows, f.records))
        self.rejected(f.attack())
        self.assertEqual((f.rows, f.records), before)
        f.tables["reward15_gigantic"]["reward15_02_00001"]["ratio1max"] = 100
        f.grant.side_effect = ValueError("delivery invalid")
        self.rejected(f.attack())
        self.assertEqual((f.rows, f.records), before)

    def test_invalid_catalog_data_is_an_rpc_failure_without_mutation(self):
        f = self.f
        f.enter()
        before = deepcopy((f.rows, f.records))
        original = f.service.catalog.load

        def load(name):
            if name == "giganticParticipationReward":
                raise InvalidTableError("malformed original data")
            return original(name)

        f.service.catalog.load = load
        self.rejected(f.attack())
        self.assertEqual((f.rows, f.records), before)

    def test_real_delivery_full_soul_capacity_parcels_whole_extra_once(self):
        f = self.f
        f.tables["defines"]["soul_limit"] = {"value": 10}
        f.rows["alice"]["souls"]["purple"] = 9
        f.enter()
        with patch("app.business.gigantic_raids.grant_or_parcel", wraps=grant_or_parcel):
            result = f.attack()
            self.assertEqual(result["additionalResult"]["toInbox"], {"item11_0001101": 3})
            self.assertEqual(f.rows["alice"]["souls"]["purple"], 10)
            self.assertEqual(len(f.rows["alice"]["socialInbox"]["pending"]), 1)
            before = deepcopy((f.rows, f.records))
            self.assertEqual(f.attack(), result)
            self.assertEqual((f.rows, f.records), before)

    def test_concurrent_same_operation_and_different_operations_use_shared_cas(self):
        f = self.f
        f.enter()
        for same_operation in (True, False):
            with self.subTest(same_operation=same_operation):
                baseline = deepcopy((f.rows, f.records))
                gate, lock = Barrier(2), Lock()
                revision = [0]

                @contextmanager
                def atomic(*, player_ids=(), shared_keys=()):
                    self.assertEqual(shared_keys, (KEY,))
                    with lock:
                        expected = revision[0]
                        unit = SimpleNamespace(players={p: deepcopy(f.rows[p]) for p in player_ids},
                                               records={k: deepcopy(f.records[k]) for k in shared_keys})
                    if expected == 0:
                        gate.wait(timeout=5)
                    yield unit
                    with lock:
                        if expected != revision[0]:
                            raise state.StateConflictError("shared CAS changed")
                        f.rows.update(unit.players)
                        f.records.update(unit.records)
                        revision[0] += 1

                f.giant.atomic = atomic
                with ThreadPoolExecutor(max_workers=2) as pool:
                    results = list(pool.map(f.attack, (1, 1 if same_operation else 2)))
                self.assertEqual(sum(r.get("succeeded") is not False for r in results), 1)
                self.rejected(next(r for r in results if r.get("succeeded") is False))
                self.assertEqual(f.boss()["members"]["alice"]["attacks"], 1)
                self.assertEqual(len(self.receipts()), 1)
                f.giant.atomic = f.atomic
                for n in (1, 1 if same_operation else 2):
                    self.assertIsNot(f.attack(n).get("succeeded"), False)
                self.assertEqual(f.boss()["members"]["alice"]["attacks"], 1 if same_operation else 2)
                f.rows, f.records = baseline

    def test_catalog_directory_fallback_loads_unmanifested_original_pool(self):
        f = self.f
        f.tables.pop("reward15_gigantic")
        fake_path = Path("original-tables") / "reward15_gigantic.json"
        f.service.catalog.table_dir = fake_path.parent
        raw = json.dumps({"reward15_gigantic": {"original": fixed_reward("item11_0001101", 1)}}).encode()
        with patch.object(Path, "is_file", return_value=True), patch.object(Path, "read_bytes", return_value=raw):
            self.assertIn("original", f.giant.extra_table("reward15_gigantic"))
        with patch.dict(os.environ, {"ONISOUL_GIGANTIC_REWARD_TABLE": "absent-original.json"}), \
                patch.object(Path, "is_file", return_value=False):
            with self.assertRaisesRegex(ValueError, "configured.*missing"):
                f.giant.extra_table("reward15_gigantic")


class OriginalGiganticTablesTests(TestCase):
    def setUp(self):
        root = os.environ.get("ONISOUL_AUDIT_PC_TABLES")
        pool = os.environ.get("ONISOUL_AUDIT_GIGANTIC_REWARD_TABLE")
        if not root or not pool:
            self.skipTest("set ONISOUL_AUDIT_PC_TABLES and ONISOUL_AUDIT_GIGANTIC_REWARD_TABLE for read-only original data")
        self.catalog = TableCatalog(root)
        self.pool_path = Path(pool)
        self.pool = json.loads(self.pool_path.read_text(encoding="utf-8-sig"))["reward15_gigantic"]

    def test_original_65_4000_and_114_rows_all_references_and_fixed_slots(self):
        participation = self.catalog.load("giganticParticipationReward")
        lucky = self.catalog.load("giganticLuckyCount")
        self.assertEqual((len(participation), len(lucky), len(self.pool)), (65, 4000, 114))
        self.assertEqual(hashlib.sha256(self.pool_path.read_bytes()).hexdigest(),
                         "b9de2dcb9f8829629a81366a356f0d11106df58615d8a05bed865bc9390779f7")
        self.assertEqual(sorted(r["count"] for r in lucky.values()), list(range(50, 200001, 50)))
        references = {r["rewardId"] for r in participation.values()} | {r["reward"] for r in lucky.values()}
        self.assertEqual(references - self.pool.keys(), set())
        for code in references:
            row = self.pool[code]
            for n in range(1, 11):
                if row.get(f"itemId{n}"):
                    self.assertEqual((row[f"group{n}"], row[f"ratio{n}min"], row[f"ratio{n}max"]), ("none", 100, 100))
                    self.assertEqual(row[f"count{n}min"], row[f"count{n}max"])

    def test_original_data_enters_production_sampler_and_durable_parcel_path(self):
        f = fixture.GiantTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.service._failure = lambda api, msg: {"succeeded": False, "message": msg}
        f.service.catalog = self.catalog
        f.service._resolve_country_rewards = lambda rewards, country: rewards
        # No runtime, player save, database or asset file is modified.
        f.service.catalog = SimpleNamespace(load=lambda name: f.tables[name] if name in
            ("giganticRaidBoss", "giganticRaidBoss_trophy") else self.catalog.load(name))
        f.rows["alice"]["souls"].update(black=int(self.catalog.load("defines")["soul_limit"]["value"]))
        with patch.dict(os.environ, {"ONISOUL_GIGANTIC_REWARD_TABLE": str(self.pool_path)}), \
                patch("app.business.gigantic_raids.grant_or_parcel", wraps=grant_or_parcel):
            f.enter()
            f.boss().update(chain=49, chainUntil=f.now + 30)
            first = f.attack()
            self.assertIsNot(first.get("succeeded"), False, first)
            extra = first["additionalResult"]
            self.assertEqual(extra["chainId"], {"0": "count_50"})
            self.assertEqual(extra["bonusContributePoint"], {"0": 50})
            self.assertEqual(extra["reward"], {"item11_0001601": 4000, "item07_0080001": 20,
                                             "item04_0200674": 1, "item07_0070001": 500})
            self.assertEqual(extra["toInbox"], extra["reward"])
            self.assertEqual(len(f.rows["alice"]["socialInbox"]["pending"]), 2)
            before = deepcopy((f.rows, f.records))
            self.assertEqual(f.attack(), first)
            self.assertEqual((f.rows, f.records), before)
