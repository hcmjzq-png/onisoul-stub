"""Twenty original areas, trusted reconnects, event sampling and issuance boundaries."""
from tests.test_audit_batch1_errors_missions import failure_message
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import patch

from app.business.local_compat.local_quest_debug import DEBUG_FRONT
from app.business.local_compat.local_state_debug import LocalStateDebug
from app.business.story_quest import KEY, QUEST, StoryQuest
from app.business.story_rewards import digest
from app.main import build_registry
from tests.test_story_quest_mvp import PARAMS, REWARDS, StoryHarness


class StoryStage21Tests(StoryHarness):
    stage1 = False

    def setUp(self):
        super().setUp()
        # Preserve the Stage 2.1 historical contract. Stage 2.2 is covered by
        # its own reward-enabled harness and production-table preflight.
        legacy_rewards = patch.object(StoryQuest, "full_rewards", new=property(lambda _: False))
        legacy_rewards.start()
        self.addCleanup(legacy_rewards.stop)
        self.operation = 1000
        self.update(lambda p: (p["actionPoints"]["missionPoint"].update(point=5000, maxPoint=5000),
            [c.update(atk=3000, **{"def": 3000, "int": 3000}, skills={}) for c in p["characters"].values()]))

    def execute(self, chapter=1, area=1, **extra):
        self.operation += 1
        run = self.story.area_run(self.saved(), chapter, area)
        return self.query("executeQuestEx", dict(PARAMS, chapterId=chapter, areaId=area,
            expectedStep=run["step"] if run else 0, operationId=f"{self.operation:032x}", **extra))

    def settle(self, chapter=1, area=1):
        return self.query("checkCompleteQuestEx", dict(PARAMS, chapterId=chapter, areaId=area))

    def play_area(self, chapter, area):
        events, battles = [], []
        for step in range(self.story.policy.layout(chapter, area)["steps"]):
            result = self.okay(self.execute(chapter, area))
            self.assertEqual(result["executeInfo"]["step"], step+1)
            events.append(StoryQuest.current(self.saved())["event"]["source"][1])
            if result["eventInfo"]["eventType"] in (6, 7):
                feed = self.okay(self.battle())
                self.assertEqual(feed["log"]["winner"], "attacker")
                battles.append(feed)
        self.assertEqual(self.story.status(StoryQuest.current(self.saved())), "won_unclaimed")
        return events, battles

    def choose(self, kind):
        def choose(source, seed, step, **kwargs):
            candidates = self.story.policy.candidates(source)
            slot, raw = next(((s, e) for s, e in candidates if e[1] == kind), candidates[0])
            return dict(slot=slot, source=deepcopy(raw), sourceDigest=digest(source))
        return patch.object(self.story.policy, "choose", side_effect=choose)

    def test_real_twenty_area_chain_events_and_episode_unlock(self):
        with patch("app.main.GameplayService", return_value=self.service), patch("app.main.StoryQuest", return_value=self.story):
            self.registry = build_registry()
        self.assertIn("trusted completion", failure_message(self, self.execute(2, 1)))
        all_events, battle_count = [], 0
        for chapter in (1, 2):
            for area in range(1, 11):
                with self.subTest(chapter=chapter, area=area):
                    events, feeds = self.play_area(chapter, area)
                    all_events.extend(events)
                    battle_count += len(feeds)
                    result = self.okay(self.settle(chapter, area))
                    self.assertEqual(result["reward"]["area"], REWARDS if (chapter, area) == (1, 1) else {})
                    self.assertEqual(self.settle(chapter, area)["reward"], dict(area={}, chapter={}, quest={}))
                    self.assertTrue(self.query("getQuestBossPunish", dict(PARAMS, chapterId=chapter, areaId=area))["script"].endswith("_completed"))
            flags = self.query("getQuestCompleteFlags")[QUEST]
            self.assertEqual(flags[f"chapter{chapter}"], 1)
            self.assertEqual(self.query("getChapterData", dict(PARAMS, chapterId=chapter))["clearCount"], 1)
        saved = self.saved()[KEY]
        self.assertEqual(len(saved["completions"]), 20)
        self.assertEqual(len(saved["events"]), 20)
        self.assertTrue({1, 2, 3, 4, 6, 7} <= set(all_events))
        self.assertGreater(battle_count, 20)
        self.assertTrue(all(not v["issued"] for v in saved["episodeRewards"].values()))
        self.assertTrue(all(not v["issued"] for k, r in saved["completions"].items() if k != "1_1" for v in r["components"].values()))
        self.assertFalse(any(self.query("getQuestRewardOpenFlags")[f"chapter{c}"] for c in range(1, 6)))
        self.assertEqual(self.query("getQuestCompleteFlags")[QUEST]["chapter3"], 0)
        self.assertEqual(sum(r["goldDelta"] for r in [saved["firstClear"]]), 5000)
        compact = self.saved()
        legacy = deepcopy(compact)
        for run in legacy[KEY]["runs"].values():
            run["battle"] = deepcopy(self.story.battle_receipt(legacy, run))
        compact_bytes = len(json.dumps(compact).encode())
        duplicate_bytes = len(json.dumps(legacy).encode())
        self.assertLess(compact_bytes, duplicate_bytes)
        self.assertTrue(all("battle" not in run for run in saved["runs"].values()))
        print(json.dumps(dict(storySaveBytes=dict(single=compact_bytes, previousDuplicate=duplicate_bytes,
            removed=duplicate_bytes-compact_bytes, encounters=len(saved["encounterRecords"]), runs=len(saved["runs"])))))

    def test_all_legacy_step_complete_front_flags_are_isolated_without_asset_changes(self):
        self.update(lambda p: (LocalStateDebug.complete_quest(p, {}), p.update({DEBUG_FRONT: dict(chapter=2, area=10)})))
        self.update(lambda p: [r.update(step=15) for r in p["patrolStoryV1"]["areas"].values()])
        before = self.saved()
        for chapter in (1, 2):
            view = self.query("getChapterData", dict(PARAMS, chapterId=chapter))
            self.assertEqual((view["complete"], view["clearCount"]), (0, 0))
            for area in range(1, 11):
                self.assertEqual((view[f"area{area}"]["step"], view[f"area{area}"]["complete"]), (0, 0))
        self.assertFalse(any(self.query("getQuestCompleteFlags")[QUEST].values()))
        self.assertNotIn("story", self.query("getQuestEncount"))
        self.assertEqual(self.saved(), before)
        self.assertIn("trusted completion", failure_message(self, self.execute(1, 2)))

    def test_road_pending_relogin_restores_same_encounter_and_mob_win_resumes_exploration(self):
        with self.choose(6):
            first = self.okay(self.execute())
        original = StoryQuest.current(self.saved())
        self.assertEqual(original["configDigest"], digest(original["config"]))
        encounter = self.saved()[KEY]["encounterRecords"][str(original["encounterId"])]
        self.assertEqual(encounter["configDigest"], digest(encounter["config"]))
        self.assertEqual(first["eventInfo"]["eventType"], 6)
        self.session, _ = self.service._issue_login("story-mvp")
        self.assertEqual(self.query("getQuestEncount")["story"]["step"], 1)
        self.assertTrue(self.query("getQuestBossPunish")["script"].endswith("_pending"))
        before = self.saved()
        with patch.object(self.story.raids, "advance") as raids:
            restored = self.okay(self.execute())
            raids.assert_not_called()
        self.assertEqual(restored["eventInfo"], first["eventInfo"])
        self.assertEqual(self.saved()["actionPoints"], before["actionPoints"])
        self.okay(self.battle())
        self.assertEqual(self.story.status(StoryQuest.current(self.saved())), "in_progress")
        self.assertTrue(self.query("getQuestBossPunish")["script"].endswith("_explore"))
        self.assertNotIn("story", self.query("getQuestEncount"))
        self.assertIn("persisted victory", failure_message(self, self.settle()))
        before = self.saved()
        self.okay(self.battle(original["encounterId"]))
        self.assertEqual(self.saved(), before)

    def test_road_and_boss_defeat_reset_and_old_encounter_is_read_only(self):
        for kind in (6, 7):
            with self.subTest(kind=kind):
                self.setUp()
                with self.choose(1):
                    if kind == 7:
                        for _ in range(14):
                            self.okay(self.execute())
                self.update(lambda p: [c.update(atk=1, **{"def": 1, "int": 1}, skills={}) for c in p["characters"].values()])
                with self.choose(kind):
                    self.okay(self.execute())
                old = StoryQuest.current(self.saved())
                feed = self.okay(self.battle())
                self.assertEqual(feed["log"]["winner"], "defender")
                self.assertEqual(self.query("getQuestProgress", {})["story"]["current"]["step"], 0)
                self.assertNotIn("story", self.query("getQuestEncount"))
                self.assertIn("persisted victory", failure_message(self, self.settle()))
                with self.choose(6):
                    self.okay(self.execute())
                new = StoryQuest.current(self.saved())
                self.assertNotEqual(new["runId"], old["runId"])
                self.assertNotEqual(new["encounterId"], old["encounterId"])
                before = self.saved()
                self.assertEqual(self.battle(old["encounterId"]), feed)
                self.assertEqual(self.saved(), before)

    def test_event_and_reward_weighting_is_deterministic_and_does_not_treat_120_as_percent(self):
        row = self.catalog.rows[QUEST]["1_1_1"]
        selections = [self.story.policy.choose(row, str(seed), 1) for seed in range(100)]
        self.assertGreater(len({e["slot"] for e in selections}), 4)
        self.assertEqual(self.story.policy.choose(row, "same", 1), self.story.policy.choose(row, "same", 1))
        self.assertTrue(any(e["source"][0] > 100 for e in selections))
        event = next(e for e in selections if e["source"][1] == 2)
        self.assertEqual(self.story.policy.rewards(event, "same", 1), self.story.policy.rewards(event, "same", 1))

    def test_chest_and_obstacle_safe_transition_consumes_once_and_records_original(self):
        for kind in (9, 10):
            run = StoryQuest.current(self.saved())
            source = self.catalog.rows[QUEST][f"1_1_{run['step']+1 if run else 1}"]
            source.update({f"event{i}": [0] for i in range(1, 16)})
            source["event1"] = [100, kind, "original", "none", "none", "none", "none"]
            self.okay(self.execute())
            run = StoryQuest.current(self.saved())
            receipt = run["paidSteps"][-1]
            self.assertIn("第 3 阶段", receipt["compatibility"])
            self.assertEqual(receipt["event"]["source"][1], kind)
            self.assertEqual(self.story.status(run), "in_progress")

    def test_direct_reward_replay_and_full_inventory_receipt_are_atomic(self):
        with self.choose(3), patch.object(self.service, "_possession_limits", return_value={"character": {"result": len(self.saved()["characters"])}}):
            result = self.okay(self.execute())
        self.assertTrue(result["rewardInfo"])
        self.assertEqual(result["rewardInfo"], result["toInbox"]["reward"])
        before = self.saved()
        self.assertEqual(self.okay(self.query("executeQuestEx", dict(PARAMS, expectedStep=0, operationId=f"{self.operation:032x}")))["rewardInfo"], result["rewardInfo"])
        self.assertEqual(self.saved(), before)

    def test_parallel_road_recovery_and_paid_click_are_single_issuances(self):
        with self.choose(6), patch.object(self.story.raids, "advance", return_value=None) as raids:
            params = dict(PARAMS, expectedStep=0, operationId="f"*32)
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda _: self.query("executeQuestEx", params), range(12)))
            self.assertTrue(all("errorReason" not in r for r in results))
            self.assertEqual(raids.call_count, 1)
            self.assertEqual(len(StoryQuest.current(self.saved())["paidSteps"]), 1)
            before = self.saved()["actionPoints"]
            with ThreadPoolExecutor(max_workers=8) as pool:
                feeds = list(pool.map(lambda _: self.battle(), range(12)))
            self.assertTrue(all(f == feeds[0] for f in feeds))
            self.assertEqual(self.saved()["actionPoints"], before)
