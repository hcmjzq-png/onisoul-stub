"""Normal raids under persisted local controls, without a second game instance."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from functools import partial
import json
import os
from pathlib import Path
from threading import Barrier, RLock
from unittest import TestCase
from unittest.mock import patch

from app.business.gigantic_eligibility import REQUIRED, POLICY
from app.business.gigantic_raids import ENTRY, EXECUTE, EVENT_RESULT, KEY, LEDGER
from app.business.local_compat.local_gigantic_schedule import LocalGiganticSchedule
from app.business.mission_chain import MissionChain, UNLOCK_BITS
from app.business.registry import Registry
from tests import test_gigantic_raids as fixture


class LocalScheduleTests(TestCase):
    def setUp(self):
        self.f = fixture.GiantTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.env = patch.dict(os.environ, ONI_ENVIRONMENT="local-test", ONI_INSTANCE_ID="local-test-instance")
        self.env.start()
        self.addCleanup(self.env.stop)
        self.f.now = 500  # deliberately outside either configured schedule slot
        self.controller = LocalGiganticSchedule(self.f.giant, instance="local-test-instance",
            atomic=self.f.atomic, clock=lambda: self.f.now)
        # This suite's tiny combat service has no inventory/target definitions.
        # Real end/switch + settlement is exercised in test_gigantic_settlement.
        self.addCleanup(patch.stopall)
        patch.object(self.f.giant, "settle_due", return_value={}).start()
        self.serial = 0

    def command(self, action, **kw):
        self.serial += 1
        command = dict(action=action, operationId=f"{self.serial:032x}",
            expectedEventId=self.controller.read()["eventId"],
            **(dict(boss="giant") if action in ("start", "switch") else {}))
        command.update(kw)
        return command

    def control(self, action, **kw):
        command = self.command(action, **kw)
        return self.controller.execute(command, operator="admin")

    def attack(self, event, n=100):
        args = self.f.args(n)
        args["battleInformation"].update(eventId=event, difficulty=1)
        return self.f.call(self.f.giant.attack, args, api=EXECUTE)

    def missions(self, bits=REQUIRED):
        self.f.tables["politicMission"] = {
            "town": dict(index=13, clearUnlocks=[key for key, value in UNLOCK_BITS.items()
                                               if value & bits == value and key != "unlockFull"]),
            "po_mission_00478": dict(index=503, bootCheckFunc="disable", clearUnlocks=["unlockGiganticRaidBoss"])}
        chain = MissionChain(self.f.service.catalog)
        self.f.service._unlock_bits = lambda player: chain.unlock_bits(player["missions"])
        self.f.rows["alice"].update(missions={"0": "C"}, unlockBits=UNLOCK_BITS["unlockFull"])

    def test_new_actor_rejects_forged_bits_then_awakes_from_server_town_permissions(self):
        self.missions()
        event = self.control("start")["eventId"]
        before = deepcopy((self.f.rows, self.f.records))
        registry = Registry()
        self.f.giant.register(registry)
        code, status = registry.dispatch("common/getEventStatuses",
            {"unlockBits": UNLOCK_BITS["unlockFull"]}, {"playerId": "alice"})
        self.assertEqual(code, 200)
        self.assertTrue(status["succeeded"])
        self.assertNotIn("giganticRaidBoss", status)
        refused = self.f.call(self.f.giant.enter, {"eventId": event, "unlockBits": UNLOCK_BITS["unlockFull"]}, api=ENTRY)
        self.assertFalse(refused["succeeded"])
        self.assertEqual((self.f.rows, self.f.records), before)
        self.f.rows["alice"]["missions"]["13"] = "C"
        result = self.f.call(self.f.giant.enter, {"eventId": event}, api=ENTRY)
        self.assertEqual(result["eventId"], event)
        proof = self.f.rows["alice"][LEDGER]["eligibility"][event]
        self.assertEqual((proof["policy"], proof["eventId"], proof["derivedBits"]), (POLICY, event, REQUIRED))
        self.assertNotIn("503", self.f.rows["alice"]["missions"])
        self.assertFalse(self.f.service._unlock_bits(self.f.rows["alice"]) & UNLOCK_BITS["unlockGiganticRaidBoss"])
        self.assertTrue(self.attack(event)["succeeded"])
        self.f.rows["alice"]["missions"]["13"] = "L"
        self.assertFalse(self.attack(event, 101)["succeeded"])

    def test_incomplete_town_and_no_open_event_cannot_mint_eligibility(self):
        self.missions(REQUIRED & ~UNLOCK_BITS["unlockDeck"])
        self.f.rows["alice"]["missions"]["13"] = "C"
        self.control("start")
        self.assertNotIn("giganticRaidBoss", self.f.call(self.f.giant.statuses))
        self.assertFalse(self.f.call(self.f.giant.enter, api=ENTRY)["succeeded"])
        self.assertNotIn("eligibility", self.f.rows["alice"].get(LEDGER, {}))
        self.control("end")
        self.assertFalse(self.f.call(self.f.giant.enter, api=ENTRY)["succeeded"])

    def test_native_unlock_projection_requires_an_open_event_receipt_and_real_town_permissions(self):
        from app.business.gameplay import GameplayService
        self.missions()
        self.f.service.missions = MissionChain(self.f.service.catalog)
        self.f.service._unlock_bits = lambda p: GameplayService._unlock_bits(self.f.service, p)
        player = self.f.rows["alice"]
        player["missions"]["13"] = "C"
        bit = UNLOCK_BITS["unlockGiganticRaidBoss"]
        self.assertFalse(self.f.service._unlock_bits(player) & bit)
        self.assertNotIn("giganticRaidBoss", self.f.call(self.f.giant.statuses))
        self.assertFalse(self.f.service._unlock_bits(self.f.rows["alice"]) & bit)
        event = self.control("start")["eventId"]
        before = deepcopy((self.f.rows, self.f.records))
        status = self.f.call(self.f.giant.statuses)["giganticRaidBoss"]
        self.assertEqual((status["status"], status["isEntry"], status["eventId"]), ("open", False, event))
        self.assertEqual((self.f.rows, self.f.records), before)
        self.assertFalse(self.f.service._unlock_bits(self.f.rows["alice"]) & bit)
        self.f.enter()  # eligibility is committed only by the admission command
        self.assertTrue(self.f.call(self.f.giant.statuses)["giganticRaidBoss"]["isEntry"])
        self.assertTrue(self.f.service._unlock_bits(self.f.rows["alice"]) & bit)
        self.assertEqual(self.f.rows["alice"][LEDGER]["eligibility"][event]["source"], "server-compatibility")
        self.f.rows["alice"]["missions"]["13"] = "L"
        self.assertFalse(self.f.service._unlock_bits(self.f.rows["alice"]) & bit)

    def test_original_gigantic_unlock_allows_first_entry_without_compatibility_proof(self):
        self.missions()
        self.f.rows["alice"]["missions"]["503"] = "C"
        self.control("start")
        self.assertFalse(self.f.call(self.f.giant.statuses)["giganticRaidBoss"]["isEntry"])
        self.f.enter()
        self.assertNotIn("eligibility", self.f.rows["alice"][LEDGER])

    def test_end_racing_attack_serializes_score_and_receipt_together(self):
        lock, barrier = RLock(), Barrier(2)
        original_atomic = self.f.atomic
        @contextmanager
        def atomic(**kw):
            with lock, original_atomic(**kw) as unit:
                yield unit
        self.controller.atomic = self.f.giant.atomic = atomic
        event = self.control("start")["eventId"]
        self.f.enter()
        command = self.command("end")
        def attack():
            barrier.wait()
            return self.attack(event)
        def end():
            barrier.wait()
            return self.controller.execute(command, operator="admin")
        with ThreadPoolExecutor(max_workers=2) as pool:
            battle, ending = pool.submit(attack), pool.submit(end)
            result, sealed = battle.result(), ending.result()
        self.assertEqual(sealed["status"], "close")
        member = self.f.records[KEY]["events"][event]["countries"]["30"]["members"]["alice"]
        if result["succeeded"]:
            self.assertEqual(member["damage"], 40)
            self.assertIn(f"{100:032x}", self.f.rows["alice"][LEDGER]["operations"])
        else:
            self.assertEqual(member["damage"], 0)
            self.assertNotIn(f"{100:032x}", self.f.rows["alice"][LEDGER]["operations"])

    def test_any_time_full_lifecycle_history_rewards_and_clear(self):
        event = self.control("start")["eventId"]
        self.f.enter()
        args = self.f.args(100)
        args["battleInformation"].update(eventId=event, difficulty=1)
        first = self.f.call(self.f.giant.attack, args, api=EXECUTE)
        self.assertTrue(first["succeeded"])
        self.assertEqual(self.f.call(self.f.giant.information)["personalDamage"], 40)
        ended = self.control("end")
        self.assertEqual((ended["status"], ended["close"], ended["end"]), ("close", 500, 500))
        result = self.f.call(self.f.giant.event_result, api=EVENT_RESULT)
        self.assertEqual(result["punishPoint"], 400)
        self.assertFalse(self.attack(event, 101)["succeeded"])
        before = deepcopy((self.f.rows, self.f.records))
        self.assertEqual(self.f.call(self.f.giant.attack, args, api=EXECUTE), first)
        self.assertEqual((self.f.rows, self.f.records), before)
        second = self.control("switch")["eventId"]  # same second, different sequence and ID
        self.assertNotEqual(second, event)
        self.f.enter()
        self.assertEqual(self.f.call(self.f.giant.information)["punishPoint"], 0)
        self.assertFalse(self.attack(event, 102)["succeeded"])
        previous = self.f.call(self.f.giant.event_result, {"term": "last"}, api=EVENT_RESULT)
        self.assertEqual(previous["punishPoint"], 400)
        ranking = partial(self.f.giant.ranking, api="ranking/getRankersInGiganticRaidBoss")
        self.assertEqual(self.f.call(ranking)["entries"], 0)
        self.assertEqual(self.f.call(ranking, {"term": "last"})["myRecord"]["score"], 400)
        self.f.now = 8000  # historical target rights outlive the display retention
        self.f.rows["alice"]["entity"]["country"] = "31"
        self.assertEqual(self.f.call(self.f.giant.progress, {"eventId": event})["giganticRaidBossPoint"]["status"], "complete")
        with patch("app.business.gigantic_raids.grant_trophy", return_value={"rewards": {"proof-item": 1}}) as grant:
            self.f.tables["reward06_trophy"] = {"r1": {}}
            with patch("app.business.gigantic_raids.CollectionServices.reward", return_value={"proof-item": 1}) as reward:
                claimed = self.f.call(self.f.giant.claim_target, dict(eventId=event,
                    operationId="f"*32, category="giganticRaidBossPoint"))
                self.assertEqual(reward.call_args.args[1], "30")
            self.assertTrue(claimed["succeeded"], claimed)
            grant.assert_called_once()
        self.assertIn("t1", self.f.rows["alice"][LEDGER]["events"][event]["claims"])
        self.control("clear")
        self.assertEqual(self.controller.read()["source"], "schedule")
        self.f.now = 10001
        self.assertEqual(self.controller.read()["eventId"], "10000")

    def test_start_retry_identity_conflict_stale_admin_and_table_snapshot(self):
        cmd = self.command("start")
        first = self.controller.execute(cmd, operator="admin")
        before = deepcopy(self.f.records)
        self.assertEqual(self.controller.execute(cmd, operator="admin"), first)
        self.assertEqual(self.f.records, before)
        for intent in (dict(cmd, boss="missing"), dict(cmd, action="switch")):
            with self.assertRaisesRegex(ValueError, "operation conflict"):
                self.controller.execute(intent, operator="admin")
        with self.assertRaisesRegex(ValueError, "operation conflict"):
            self.controller.execute(cmd, operator="other-admin")
        stale = dict(self.command("switch"), expectedEventId=None)
        with self.assertRaisesRegex(ValueError, "changed"):
            self.controller.execute(stale, operator="admin")
        self.assertEqual(self.f.records, before)
        snapshot = deepcopy(self.f.records[KEY]["events"][first["eventId"]])
        self.f.tables["giganticRaidBoss"]["giant"] = dict(fixture.ROW, minHp=999)
        self.f.enter()
        self.assertEqual(self.f.call(self.f.giant.information)["hp"], 100)
        self.assertEqual(self.f.records[KEY]["events"][first["eventId"]]["tableVersion"], snapshot["tableVersion"])

    def test_invalid_boss_phase_minus_one_and_live_start_cannot_mutate(self):
        self.f.tables["giganticRaidBoss"]["unsupported"] = dict(fixture.ROW, id="unsupported", phase=-1)
        for boss, reason in (("missing", "invalid gigantic boss"), ("unsupported", "phase=-1")):
            cmd = dict(self.command("start"), boss=boss)
            before = deepcopy(self.f.records)
            with self.assertRaisesRegex(ValueError, reason):
                self.controller.execute(cmd, operator="admin")
            self.assertEqual(self.f.records, before)
        self.control("start")
        self.f.enter()
        self.attack(self.controller.read()["eventId"])
        before = deepcopy(self.f.records)
        with self.assertRaisesRegex(ValueError, "already active"):
            self.control("start")
        self.assertEqual(self.f.records, before)

    def test_cloud_and_different_instance_ignore_override_and_cannot_control(self):
        self.control("start")
        for env in ({"ONI_ENVIRONMENT": "cloud"}, {"ONI_ENVIRONMENT": ""},
                    {"ONI_INSTANCE_ID": "another-instance"}):
            with patch.dict(os.environ, env):
                self.assertIsNone(self.f.giant.current_window(self.f.records[KEY], 500))
                with self.assertRaisesRegex(ValueError, "matching local-test"):
                    self.control("clear")

    def test_scheduled_end_and_clear_do_not_reopen_same_historical_id(self):
        self.f.now = 1100
        self.f.enter()
        self.f.attack()
        original = deepcopy(self.f.records[KEY]["events"]["1000"])
        self.control("end")
        self.control("clear")
        self.assertEqual(self.controller.read()["status"], "close")
        self.assertFalse(self.f.attack(2)["succeeded"])
        archived = self.f.records[KEY]["events"]["1000"]
        self.assertEqual((archived["definition"], archived["start"], archived["countries"]),
                         (original["definition"], original["start"], original["countries"]))

    def test_clear_without_override_keeps_normal_daily_activity_open(self):
        self.f.now = 1100
        self.f.enter()
        original = deepcopy(self.f.records[KEY]["events"]["1000"])
        self.control("clear")
        self.assertEqual(self.controller.read()["status"], "open")
        self.assertEqual(self.f.records[KEY]["events"]["1000"], original)
        self.assertTrue(self.f.attack()["succeeded"])

    def test_switch_uses_selected_boss_while_old_snapshot_and_pending_rights_stay(self):
        self.f.tables["giganticRaidBoss"]["second"] = dict(fixture.ROW, id="second", minHp=600, maxHp=900)
        old = self.control("start")["eventId"]
        self.f.enter()
        self.attack(old)
        ledger = self.f.rows["alice"][LEDGER]["events"][old]
        ledger["extraRewards"] = {"pending-test": {"status": "pending", "rewardId": "missing-original-pool"}}
        previous = deepcopy(self.f.records[KEY]["events"][old]["definition"])
        new = self.control("switch", boss="second")["eventId"]
        self.f.enter()
        info = self.f.call(self.f.giant.information)
        self.assertEqual((info["eventId"], info["monsterId"], info["hp"]), (new, "second", 600))
        self.assertEqual(self.f.records[KEY]["events"][old]["definition"], previous)
        self.assertEqual(self.f.rows["alice"][LEDGER]["events"][old]["extraRewards"], ledger["extraRewards"])
        self.assertEqual(self.f.call(self.f.giant.information, {"eventId": old})["personalDamage"], 40)

    def test_control_race_accepts_one_expected_event_and_keeps_original_battle(self):
        lock, barrier = RLock(), Barrier(2)
        original_atomic = self.f.atomic
        @contextmanager
        def atomic(**kw):
            with lock, original_atomic(**kw) as unit:
                yield unit
        self.controller.atomic = self.f.giant.atomic = atomic
        event = self.control("start")["eventId"]
        self.f.enter()
        self.attack(event)
        commands = [self.command("switch"), self.command("switch")]
        def execute(cmd):
            barrier.wait()
            try:
                return self.controller.execute(cmd, operator="admin")
            except ValueError as exc:
                return str(exc)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(execute, commands))
        self.assertEqual(sum(isinstance(r, dict) for r in results), 1)
        self.assertEqual(len(self.f.records[KEY]["events"]), 2)
        old = self.f.records[KEY]["events"][event]
        self.assertEqual(old["countries"]["30"]["members"]["alice"]["damage"], 40)

    def test_contract_goldens(self):
        from app.business.gameplay import GameplayService
        self.f.service._failure = lambda api, message: GameplayService._failure(self.f.service, api, message)
        golden = json.loads((Path(__file__).parent / "fixtures/local-gigantic-schedule-contract.json").read_text(encoding="utf-8"))
        event = self.control("start")["eventId"]
        self.missions()
        refused = self.f.call(self.f.giant.enter, {"eventId": event}, api=ENTRY)
        self.assertEqual({key: refused[key] for key in golden["businessRejection"]}, golden["businessRejection"])
        self.assertNotIn("errorReason", refused)
        self.f.rows["alice"]["missions"]["13"] = "C"
        entered = self.f.call(self.f.giant.enter, {"eventId": event}, api=ENTRY)
        entered = {k: v for k, v in entered.items() if k != "now"}
        entered["eventId"] = "<event-1>"
        self.assertEqual(entered, golden["entrySuccess"])
        self.assertEqual(self.f.call(self.f.giant.enter, {"eventId": event}, api=ENTRY)["eventId"], event)
