"""Playtest A backend regressions; RPCs use build_registry and memory transactions.

ONI_PLAYTEST_A_TABLES optionally runs the same RPC path against read-only original
tables. No service, client, GUI or database is opened or changed by this suite.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from itertools import count
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import patch

from app.business.raid_battles import RaidBattles
from app.business.raid_encounters import RaidEncounters
from app.business.story_quest import KEY, StoryQuest
from app.business.story_rewards import LEDGER, StoryRewards, digest
from app.main import build_registry
from app.tables import TableCatalog
from tests.test_audit_batch1_errors_missions import failure_message
from tests.test_story_quest_mvp import PARAMS, StoryHarness
from tests.test_story_stage22 import RewardCatalog


class PlaytestAHarness(StoryHarness):
    stage1 = False
    catalog_type = RewardCatalog

    def setUp(self):
        super().setUp()
        self.operation = 1000
        self.update(lambda p: (p["actionPoints"]["missionPoint"].update(point=5000, maxPoint=5000),
            [c.update(atk=3000, **{"def": 3000, "int": 3000}, skills={}) for c in p["characters"].values()]))
        self.mount()

    def mount(self):
        self.story.raids = RaidEncounters(RaidBattles(self.service, clock=lambda: self.now),
            rng=SimpleNamespace(randrange=lambda maximum: 0))
        with patch("app.main.GameplayService", return_value=self.service), patch("app.main.StoryQuest", return_value=self.story):
            self.registry = build_registry()

    def relogin(self):
        config = deepcopy(self.story.config)
        self.story = StoryQuest(self.service, atomic=self.atomic, clock=lambda: self.now)
        self.story.config = config
        self.mount()

    def choose(self, kind, chapter=1, area=1):
        def select(source, seed, step, **kwargs):
            if kind == 1:
                return dict(slot=0, source=[100, 1, "none", "none", "none", "none", "none"], sourceDigest=digest(source))
            rows = self.story.policy.layout(chapter, area)["sections"]
            candidates = (self.story.policy.candidates(rows[-1]) if kind == 7 else
                [candidate for row in [source, *rows] for candidate in self.story.policy.candidates(row)])
            slot, event = next((slot, event) for slot, event in candidates if event[1] == kind)
            return dict(slot=slot, source=deepcopy(event), sourceDigest=digest(source))
        return patch.object(self.story.policy, "choose", side_effect=select)

    def paid(self, kind=4, chapter=1, area=1):
        run = self.story.area_run(self.saved(), chapter, area)
        expected = 0 if self.story.status(run) == "completed" else (run or {}).get("step", 0)
        self.operation += 1
        with self.choose(kind, chapter, area):
            return self.okay(self.query("executeQuestEx", dict(PARAMS, chapterId=chapter, areaId=area,
                expectedStep=expected, operationId=f"{self.operation:032x}")))

    def arm_spawn(self, chapter=1):
        raid = self.story.raids.raids
        pool = raid.definition("quest_1_index", f"1_{chapter}")["raidBossEncountId"]
        maximum = raid.definition("raidBossEncount", pool)["stepMax"]
        self.update(lambda p: raid.ledger(p).setdefault("search", {}).update({pool: maximum - 1}))

    def target(self, player=None):
        return self.story.raids.raids.active(player or self.saved())[1]

    def complete_area(self):
        for _ in range(14):
            self.paid()
        self.paid(7)
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        self.okay(self.query("checkCompleteQuestEx"))

    def assert_notice(self, response, index=None):
        current = self.target()
        self.assertEqual(response["eventInfo"], dict(eventType=8.0, eventScript="stq0_800000_01",
            encountInfo=dict(monsterId=self.story.raids.raids.active(self.saved())[0],
                monsterLevel=current["level"], entry=dict(owner=self.pid, index=index or current["index"]))))


class StoryReplayProjectionTests(PlaytestAHarness):
    def test_first_clear_replay_road_battle_reconnect_and_chapter_step_continue(self):
        self.complete_area()
        first = deepcopy(self.saved()[KEY]["firstClear"])
        for _ in range(3):
            self.paid()
        self.assertEqual(self.paid(6)["eventInfo"]["eventType"], 6)
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        self.relogin()
        before = self.saved()
        progress = self.okay(self.query("getQuestProgress"))["story"]["current"]
        chapter = self.okay(self.query("getChapterData"))["area1"]
        self.assertEqual((progress["step"], chapter["step"], chapter["complete"]), (4, 4, 1))
        self.assertEqual(self.saved(), before)
        self.assertIn("stale story step", failure_message(self, self.step(15, "f" * 32)))
        with self.choose(4):
            continued = self.okay(self.step(chapter["step"], "e" * 32))
        self.assertEqual(continued["executeInfo"]["step"], 5)
        self.assertEqual(self.saved()[KEY]["firstClear"], first)
        self.assertEqual(sum(k.startswith("first:") for k in self.saved()[LEDGER]), 1)

    def test_pending_boss_won_unclaimed_completed_and_old_clear_without_run(self):
        self.complete_area()
        for _ in range(14):
            self.paid()
        self.paid(7)
        for status in ("pending_battle", "won_unclaimed", "completed"):
            if status == "won_unclaimed":
                self.okay(self.battle())
            elif status == "completed":
                self.okay(self.query("checkCompleteQuestEx"))
            before = self.saved()
            self.assertEqual(self.story.status(self.story.current(before)), status)
            expected = 0 if status == "completed" else 15
            self.assertEqual(self.query("getChapterData")["area1"]["step"], expected)
            self.assertEqual(self.query("getQuestProgress")["story"]["current"]["step"], expected)
            self.assertEqual(self.saved(), before)
        self.update(lambda p: (p[KEY]["runs"].clear(), p[KEY].pop("areaRunIds")))
        before = self.saved()
        self.assertEqual(self.query("getChapterData")["area1"]["step"], 0)
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.paid()["executeInfo"]["step"], 1)

    def test_schema1_historical_complete_projection_stays_fifteen(self):
        self.story.config = json.loads((Path(__file__).parents[1] / "config/story-quest-mvp.json").read_bytes())
        self.update(lambda p: self.story.ledger(p).update(firstClear=dict(issuedId="historical")))
        before = self.saved()
        self.assertEqual(self.query("getChapterData")["area1"]["step"], 15)
        self.assertEqual(self.saved(), before)
        self.update(lambda p: p[KEY].update(runs={"old": dict(quest=1, chapter=1, area=1, step=4, status="exploring")}))
        self.assertEqual(self.query("getChapterData")["area1"]["step"], 15)


class StoryRaidNoticeTests(PlaytestAHarness):
    def test_safe_item_publishes_and_character_defers_preserving_all_rewards(self):
        initial = self.saved()
        for kind in (1, 2, 3):
            with self.subTest(kind=kind):
                self.states.save(deepcopy(initial), self.pid)
                self.arm_spawn()
                targets = self.story.policy.layout(1, 1)["sections"][0]
                self.update(lambda p: self.story.ledger(p).setdefault("collections", {}).update(
                    {"1_1": [targets[f"item{i}"] for i in range(1, 5)]}))
                replaced = []
                original = StoryRewards.issue
                def issue(engine, player, *args, **kwargs):
                    old = player[KEY]
                    result = original(engine, player, *args, **kwargs)
                    # Exercise replacement even when full inventory parcels the
                    # whole reward instead of taking direct delivery's path.
                    replacement = deepcopy(player)
                    player.clear()
                    player.update(replacement)
                    raid = self.story.raids.raids
                    self.target(player)["index"] = raid.advance_index(raid.ledger(player))
                    replaced.append(player[KEY] is not old)
                    return result
                count = len(self.saved()["characters"])
                with patch.object(StoryRewards, "issue", new=issue), patch.object(self.service, "_possession_limits",
                        return_value={"character": dict(result=count)}):
                    response = self.paid(kind)
                if kind == 3:
                    self.assertEqual(response["eventInfo"]["eventType"], 3)
                    self.assertEqual(response["eventInfo"]["eventScript"], self.story.current(self.saved())["event"]["source"][2])
                else:
                    self.assert_notice(response)
                saved = self.saved()
                run = self.story.current(saved)
                if kind in (2, 3):
                    receipt = saved[LEDGER][f"story-event:{run['runId']}:1"]
                    bonus = saved[LEDGER]["collection:1:1:1"]
                    self.assertEqual(response["rewardInfo"], receipt["reward"])
                    self.assertEqual(response["bonusInfo"], bonus["reward"])
                    for layer, result in (("reward", receipt), ("bonus", bonus)):
                        if result["toInbox"]:
                            self.assertEqual(response["toInbox"][layer], result["toInbox"])
                    self.assertTrue(replaced and all(replaced))
                    if kind == 3:
                        self.assertEqual(response["toInbox"]["reward"], response["rewardInfo"])
                self.assertEqual(self.target()["storyNotice"]["status"], "pending" if kind == 3 else "published")
                replay = self.okay(self.step(0, f"{self.operation:032x}"))
                # The outer envelope reports this response's wall clock; only
                # the persisted business payload (including executeInfo.now)
                # must replay exactly across a second boundary.
                self.assertEqual({key: value for key, value in replay.items() if key != "now"},
                                 {key: value for key, value in response.items() if key != "now"})
                self.assertEqual(self.saved(), saved)
                if kind == 3:
                    self.assert_notice(self.paid())
                self.assertNotEqual(self.paid()["eventInfo"]["eventType"], 8)

    def test_character_presentation_and_pending_notice_survive_repeated_characters_and_relogin(self):
        self.arm_spawn()
        first = self.paid(3)
        self.assertEqual(first["eventInfo"]["eventType"], 3)
        self.assertTrue(first["rewardInfo"])
        self.relogin()
        before = deepcopy(self.target())
        second = self.paid(3)
        self.assertEqual(second["eventInfo"]["eventType"], 3)
        self.assertTrue(second["rewardInfo"])
        self.assertEqual(self.target(), before)
        saved = self.saved()
        self.assertEqual(self.step(1, f"{self.operation:032x}"), second)
        self.assertEqual(self.saved(), saved)
        raid = self.story.raids.raids
        self.update(lambda p: self.target(p).update(index=raid.advance_index(raid.ledger(p))))
        target = deepcopy(self.target())
        response = self.paid(2)
        self.assert_notice(response, target["index"])
        self.assertTrue(response["rewardInfo"])
        self.assertEqual(self.target()["hp"], target["hp"])
        self.assertEqual(self.target()["storyNotice"]["status"], "published")
        saved = self.saved()
        self.assertEqual(self.step(2, f"{self.operation:032x}"), response)
        self.assertEqual(self.saved(), saved)
        self.assertNotEqual(self.paid()["eventInfo"]["eventType"], 8)

    def test_road_priority_pending_retry_battle_and_latest_index_on_next_paid_step(self):
        self.arm_spawn()
        response = self.paid(6)
        self.assertEqual(response["eventInfo"]["eventType"], 6)
        self.assertEqual(self.target()["storyNotice"]["status"], "pending")
        before = self.saved()
        self.assertEqual(self.step(0, f"{self.operation:032x}"), response)
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.paid()["eventInfo"]["eventType"], 6)
        self.assertEqual(self.saved()["actionPoints"], before["actionPoints"])
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        raid = self.story.raids.raids
        self.update(lambda p: self.target(p).update(index=raid.advance_index(raid.ledger(p)), hp=self.target(p)["hp"] - 1))
        target = deepcopy(self.target())
        self.assert_notice(self.paid(), target["index"])
        self.assertEqual((self.target()["hp"], self.target()["index"]), (target["hp"], target["index"]))
        self.assertNotEqual(self.paid()["eventInfo"]["eventType"], 8)

    def test_terminal_boss_notice_survives_settlement_relogin_and_next_chapter(self):
        for _ in range(14):
            self.paid()
        # An earlier random encounter would freeze the search; end it explicitly
        # in the memory fixture before arranging the terminal collision.
        self.update(lambda p: p.pop("localRaidV1", None))
        self.arm_spawn()
        response = self.paid(7)
        self.assertEqual(response["eventInfo"]["eventType"], 7)
        self.assertEqual(self.target()["storyNotice"]["status"], "pending")
        self.assertEqual(self.paid()["eventInfo"]["eventType"], 7)
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        self.okay(self.query("checkCompleteQuestEx"))
        self.update(lambda p: p[KEY]["completions"].update({f"1_{a}": dict(
            runId=f"fixture:1:{a}", issuedId=f"story-complete:fixture:1:{a}") for a in range(2, 11)}))
        self.relogin()
        before = self.saved()
        self.okay(self.query("getChapterData", dict(PARAMS, chapterId=2)))
        self.assertEqual(self.saved(), before)
        self.assert_notice(self.paid(chapter=2))

    def test_deferred_notice_waits_through_another_road_battle_then_keeps_reward(self):
        self.arm_spawn()
        self.paid(6)
        self.okay(self.battle())
        before = deepcopy(self.target())
        self.assertEqual(self.paid(6)["eventInfo"]["eventType"], 6)
        self.assertEqual(self.target(), before)
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        response = self.paid(2)
        self.assert_notice(response)
        run = self.story.current(self.saved())
        self.assertEqual(response["rewardInfo"], self.saved()[LEDGER][f"story-event:{run['runId']}:3"]["reward"])

    def test_consumption_and_spawn_rollback_with_commit_and_parallel_operation_replay(self):
        self.arm_spawn()
        initial = self.saved()
        self.fail_commit = True
        with self.choose(6):
            self.assertIn("CAS", failure_message(self, self.step(0, "a" * 32)))
        self.assertEqual(self.saved(), initial)
        self.fail_commit = False
        self.paid(6)
        self.okay(self.battle())
        before = self.saved()
        self.fail_commit = True
        with self.choose(4):
            self.assertIn("CAS", failure_message(self, self.step(1, "b" * 32)))
        self.assertEqual(self.saved(), before)
        self.fail_commit = False
        stamps = map(float, count(1000))
        with (self.choose(4), patch("app.protocol.envelope._now", side_effect=lambda: next(stamps)),
              ThreadPoolExecutor(max_workers=4) as pool):
            responses = list(pool.map(lambda _: self.step(1, "b" * 32), range(8)))
        self.assertEqual(len({response["now"] for response in responses}), len(responses))
        receipts = [{key: value for key, value in response.items() if key != "now"} for response in responses]
        self.assertEqual(receipts, [receipts[0]] * len(receipts))
        self.assert_notice(self.okay(responses[0]))
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], before["actionPoints"]["missionPoint"]["point"] - 1)

    def legacy_hidden(self):
        self.arm_spawn()
        self.paid(6)
        self.okay(self.battle())
        self.update(lambda p: self.target(p).pop("storyNotice"))

    def test_legacy_hidden_notice_projects_read_only_and_publishes_current_index_once(self):
        self.legacy_hidden()
        raid = self.story.raids.raids
        self.update(lambda p: self.target(p).update(index=raid.advance_index(raid.ledger(p))))
        self.relogin()
        before = self.saved()
        for name in ("getQuestProgress", "getChapterData", "getQuestEncount"):
            self.okay(self.query(name))
        self.assertEqual(self.saved(), before)
        self.assert_notice(self.paid(2))
        self.assertEqual(self.story.current(self.saved())["paidSteps"][0], self.story.current(before)["paidSteps"][0])
        self.assertEqual(self.saved()[KEY]["operations"][f"{1001:032x}"], before[KEY]["operations"][f"{1001:032x}"])
        self.assertNotEqual(self.paid()["eventInfo"]["eventType"], 8)

    def test_dead_expired_deleted_targets_discard_pending_and_legacy_notices(self):
        self.legacy_hidden()
        initial = self.saved()
        for pending in (False, True):
            for ended in ("dead", "expired", "deleted"):
                with self.subTest(pending=pending, ended=ended):
                    self.states.save(deepcopy(initial), self.pid)
                    def finish(player):
                        current = self.target(player)
                        if pending:
                            boss = self.story.raids.raids.active(player)[0]
                            current["storyNotice"] = dict(owner=self.pid, boss=boss, status="pending")
                        if ended == "dead":
                            current["hp"] = 0
                        elif ended == "expired":
                            current["limitDate"] = self.now - 1
                        else:
                            player["localRaidV1"]["encounters"].clear()
                    self.update(finish)
                    self.assertNotEqual(self.paid()["eventInfo"]["eventType"], 8)
                    active = self.story.raids.raids.active(self.saved())
                    self.assertTrue(active is None or "storyNotice" not in active[1])

    def test_legacy_notice_validates_limit_time_and_invalid_values_return_business_failure(self):
        self.legacy_hidden()
        initial = self.saved()
        raid = self.story.raids.raids
        original = raid.definition
        for limit in ("7200", "invalid", None, 0, -1, True, {}, float("nan")):
            with self.subTest(limit=limit):
                self.states.save(deepcopy(initial), self.pid)
                def definition(table, key):
                    row = original(table, key)
                    return dict(row, limitTime=limit) if table == "raidBoss" else row
                with patch.object(raid, "definition", side_effect=definition), self.choose(4):
                    response = self.step(1, "a" * 32)
                self.assertIn("integer parameter", failure_message(self, response))
                self.assertEqual(self.saved(), initial)
        self.assert_notice(self.paid())

    def test_legacy_notice_allows_one_second_clock_skew_and_defers_on_character_steps(self):
        self.legacy_hidden()
        initial = self.saved()
        for offset in (-2, -1, 0, 1, 2):
            with self.subTest(offset=offset):
                self.states.save(deepcopy(initial), self.pid)
                self.update(lambda p: self.story.current(p)["paidSteps"][0].update(createdAt=self.now + offset))
                response = self.paid(3)
                self.assertEqual(response["eventInfo"]["eventType"], 3)
                notice = self.target().get("storyNotice")
                if abs(offset) <= 1:
                    self.assertEqual(notice["status"], "pending")
                    self.assert_notice(self.paid(2))
                    self.assertNotEqual(self.paid()["eventInfo"]["eventType"], 8)
                else:
                    self.assertIsNone(notice)
                    self.assertNotEqual(self.paid(2)["eventInfo"]["eventType"], 8)

    def test_legacy_owner_boss_spawn_identity_and_already_published_are_checked(self):
        self.legacy_hidden()
        initial = self.saved()
        for fault in ("owner", "boss", "new-spawn", "published", "future-index"):
            with self.subTest(fault=fault):
                self.states.save(deepcopy(initial), self.pid)
                def corrupt(player):
                    run = self.story.current(player)
                    info = run["paidSteps"][0]["raidEvent"]["encountInfo"]
                    if fault == "owner":
                        info["entry"]["owner"] = "other-player"
                    elif fault == "boss":
                        info["monsterId"] = "other-boss"
                    elif fault == "new-spawn":
                        self.target(player)["limitDate"] += 2
                    elif fault == "published":
                        player[KEY]["operations"][run["paidSteps"][0]["operationId"]]["response"]["eventInfo"]["eventType"] = 8
                    else:
                        info["entry"]["index"] += 100
                self.update(corrupt)
                self.assertNotEqual(self.paid()["eventInfo"]["eventType"], 8)


class StoryOriginalCatalogPreflight(PlaytestAHarness):
    @skipUnless(os.environ.get("ONI_PLAYTEST_A_TABLES"), "set ONI_PLAYTEST_A_TABLES for read-only original table preflight")
    def test_original_table_catalog_and_full_registry_replay_and_raid_reward_protocol(self):
        self.service.catalog = TableCatalog(os.environ["ONI_PLAYTEST_A_TABLES"])
        self.assertIs(type(self.service.catalog), TableCatalog)
        self.complete_area()
        self.paid(6)
        self.okay(self.battle())
        self.assertEqual(self.query("getChapterData")["area1"]["step"], 1)
        self.assertEqual(self.query("getQuestProgress")["story"]["current"]["step"], 1)
        # Arrange an original weighted raid spawn on a reward-bearing RPC step.
        self.update(lambda p: p.pop("localRaidV1", None))
        self.arm_spawn()
        response = self.paid(3)
        self.assertEqual(response["eventInfo"]["eventType"], 3)
        self.assertTrue(response["rewardInfo"])
        saved = self.saved()
        self.assertEqual(self.step(1, f"{self.operation:032x}"), response)
        self.assertEqual(self.saved(), saved)
        self.assert_notice(self.paid(2))
