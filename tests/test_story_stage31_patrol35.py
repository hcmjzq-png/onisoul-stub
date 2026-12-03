"""Stage 3.1 RPC acceptance on existing read-only tables, MemoryState only.

Set ONI_STORY_STAGE31_TABLES to existing PC tables. No listener, database,
client, runtime file or cloud service is started or changed.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from fractions import Fraction
import json
import os
from pathlib import Path
from statistics import median
from types import SimpleNamespace
import unittest
from unittest import skipUnless
from unittest.mock import patch

from app.business.combat_rules import Fighter
from app.business.story_combat import StoryCombat
from app.business.story_completion_facts import story_quest_clear_times
from app.business.story_quest import KEY, QUEST, StoryQuest
from app.business.story_policy import StoryPolicy
from app.business.story_rewards import LEDGER, StoryRewards, digest
from app.main import build_registry
from app.tables import TableCatalog
from tests.test_audit_batch1_errors_missions import failure_message
from tests.test_story_quest_mvp import PARAMS, StoryHarness


TABLES = os.environ.get("ONI_STORY_STAGE31_TABLES")


class StoryStage31OfflineTests(unittest.TestCase):
    def test_release_scope_and_historical_policy_have_explicit_bounds(self):
        story = StoryQuest(SimpleNamespace(load_state=lambda _: {}))
        for chapter in range(1, 6):
            self.assertEqual(story.location(dict(chapterId=chapter, areaId=10)), (chapter, 10))
        for chapter in (0, 6, True, "3"):
            with self.assertRaises(ValueError):
                story.location(dict(chapterId=chapter, areaId=1))
        story.config = json.loads((Path(__file__).parents[1]/"config/story-quest-mvp.json").read_bytes())
        with self.assertRaisesRegex(ValueError, "enabled scope"):
            story.location(dict(chapterId=3, areaId=1))

    def test_all_thirty_merged_original_layouts_are_accepted_without_mutation(self):
        pack = json.loads((Path(__file__).parents[1]/"config/story-patrol-ch3-5-dialogue.json").read_bytes())["audit"]
        frozen = deepcopy(pack)
        indexes = {f"1_{c}": row["index_row"] for c, row in pack["episodes"].items()}
        policy = StoryPolicy(SimpleNamespace())
        for chapter in (3, 4, 5):
            for area in range(1, 11):
                layout = policy.parse_layout(indexes, pack["sections"], chapter, area)
                self.assertEqual((layout["steps"], len(layout["sections"])), (15, 15))
                self.assertEqual(policy.candidates(layout["sections"][-1])[0][1][1], 7)
        self.assertEqual(pack, frozen)


@skipUnless(TABLES, "set ONI_STORY_STAGE31_TABLES to existing read-only PC tables")
class StoryStage31Patrol35Tests(StoryHarness):
    stage1 = False
    catalog_type = staticmethod(lambda: TableCatalog(TABLES))

    def setUp(self):
        super().setUp()
        self.operation = 1000
        self.update(lambda p: (p["actionPoints"]["missionPoint"].update(point=5000, maxPoint=5000),
            [c.update(atk=1_000_000, **{"def": 1_000_000, "int": 1_000_000}, skills={})
             for c in p["characters"].values()]))
        with patch("app.main.GameplayService", return_value=self.service), patch("app.main.StoryQuest", return_value=self.story):
            self.registry = build_registry()

    def execute(self, chapter, area, **extra):
        run = self.story.area_run(self.saved(), chapter, area)
        step = 0 if self.story.status(run) == "completed" else (run or {}).get("step", 0)
        self.operation += 1
        return self.query("executeQuestEx", dict(PARAMS, chapterId=chapter, areaId=area,
            expectedStep=step, operationId=f"{self.operation:032x}", **extra))

    def settle(self, chapter, area):
        return self.query("checkCompleteQuestEx", dict(PARAMS, chapterId=chapter, areaId=area))

    def predecessors(self, chapter, area=1):
        # Boundary fixtures only. The end-to-end chain below earns every clear.
        def grant(p):
            saved = self.story.ledger(p)
            for c in range(1, chapter + 1):
                for a in range(1, 11):
                    if (c, a) >= (chapter, area):
                        continue
                    run_id = f"legacy:{c}:{a}"
                    saved["completions"][f"{c}_{a}"] = dict(runId=run_id, issuedId="story-complete:" + run_id)
            saved["firstClear"] = deepcopy(saved["completions"]["1_1"])
        self.update(grant)

    def play(self, chapter, area, mode="full"):
        feeds = []
        for step in range(15):
            response = self.okay(self.execute(chapter, area, autoMode=mode))
            self.assertEqual(response["executeInfo"]["step"], step + 1)
            if response["eventInfo"]["eventType"] in (6, 7):
                feed = self.okay(self.battle())
                self.assertEqual(feed["log"]["winner"], "attacker")
                self.assertTrue(feed["process"])
                self.assertGreater(feed["result"]["payment"].get("item11_0000501", 0), 0)
                record = self.saved()[KEY]["encounterRecords"][str(StoryQuest.current(self.saved())["encounterId"])]
                expected = StoryRewards(self.service).select(record["event"]["source"][4], record["seed"], "country01")["reward"]
                self.assertEqual(feed["result"]["payment"], expected)
                feeds.append(feed)
        return feeds

    def collection_plan(self, chapter, area):
        """Choose actual positive table events/seeds, never invented drops."""
        rows = self.story.policy.layout(chapter, area)["sections"]
        targets = [rows[0][f"item{i}"] for i in range(1, 5)]
        engine = StoryRewards(self.service)
        for attempt in range(10000):
            seed = f"{chapter * 1000000 + area * 10000 + attempt:032x}"
            plan = {}
            remaining = set(targets)
            # Dialogue-only grids differ between areas. Search only actual
            # reward-capable grids, keeping every scripted grid unchanged.
            for step, row in enumerate(rows[:-1], 1):
                for slot, raw in self.story.policy.candidates(row):
                    reward = (engine.select(raw[3], f"{seed}:{step}", "country01")["reward"]
                              if raw[1] in (2, 3) else {})
                    if remaining.intersection(reward):
                        plan[step] = dict(slot=slot, source=deepcopy(raw), sourceDigest=digest(rows[step-1]))
                        remaining.difference_update(reward)
                        break
                if not remaining:
                    break
            if not remaining:
                return seed, plan
        self.fail(f"four original collection items unreachable: {chapter}_{area}")

    def test_fifty_real_areas_thirty_collections_five_episode_awards_and_arc_once(self):
        battles, later_battles, point_cost = 0, 0, 0
        claims = []
        thresholds = (1, 5, 10, 15, 20, 30)
        for chapter in range(1, 6):
            for area in range(1, 11):
                with self.subTest(chapter=chapter, area=area):
                    before = self.saved()["actionPoints"]["missionPoint"]["point"]
                    original_choose = self.story.policy.choose
                    if chapter >= 3:
                        seed, plan = self.collection_plan(chapter, area)
                        rows = self.story.policy.layout(chapter, area)["sections"]
                        road_step = next(step for step in range(1, 15) if step not in plan
                            and any(e[1] == 6 for _, e in self.story.policy.candidates(rows[step-1])))
                        def choose(source, event_seed, step, **kwargs):
                            if step in plan:
                                return deepcopy(plan[step])
                            # One real road battle in addition to the Boss.
                            if step == road_step:
                                slot, raw = next((s, e) for s, e in self.story.policy.candidates(source) if e[1] == 6)
                                return dict(slot=slot, source=deepcopy(raw), sourceDigest=digest(source))
                            return original_choose(source, event_seed, step, **kwargs)
                        with patch.object(self.story.policy, "choose", side_effect=choose), patch("app.business.story_quest.token_hex", return_value=seed):
                            feeds = self.play(chapter, area, "simple" if area % 2 else "full")
                        view = self.query("getChapterData", dict(PARAMS, chapterId=chapter))[f"area{area}"]
                        self.assertTrue(all(view[f"item{i}"]["open"] == 1 for i in range(1, 5)))
                        self.assertTrue(self.saved()[LEDGER][f"collection:1:{chapter}:{area}"]["issued"])
                        later_battles += len(feeds)
                    else:
                        feeds = self.play(chapter, area)
                    battles += len(feeds)
                    point_cost += before - self.saved()["actionPoints"]["missionPoint"]["point"]
                    self.assertEqual(story_quest_clear_times(self.saved()), (chapter-1)*10 + area-1)
                    result = self.okay(self.settle(chapter, area))
                    self.assertTrue(result["reward"]["area"])
                    self.assertEqual(bool(result["reward"]["chapter"]), area == 10)
                    self.assertEqual(bool(result["reward"]["quest"]), (chapter, area) == (5, 10))
                    score = (chapter-1)*10 + area
                    self.assertEqual(story_quest_clear_times(self.saved()), score)
                    frozen = self.saved()
                    self.assertEqual(self.settle(chapter, area)["reward"], dict(area={}, chapter={}, quest={}))
                    self.assertEqual(self.saved(), frozen)
                    if score in thresholds:
                        tier = thresholds.index(score) + 1
                        claim = self.okay(self.query("trophy/completeTrophy", dict(access="mypage",
                            category="storyQuestClearTimes", tierId=f"storyQuestClearTimes_{tier:03}", operationId=f"{tier:032x}")))
                        self.assertTrue(claim["rewards"])
                        claims.append(tier)
            self.assertTrue(self.query("getQuestCompleteFlags")[QUEST][f"chapter{chapter}"])
            self.assertTrue(self.query("getQuestRewardOpenFlags")[f"chapter{chapter}"])
        saved = self.saved()
        self.assertEqual(point_cost, 750)
        self.assertEqual(sum(k.startswith("first:") for k in saved[LEDGER]), 50)
        self.assertEqual(sum(k.startswith("chapter:") for k in saved[LEDGER]), 5)
        self.assertEqual(saved[LEDGER]["quest:1"]["sourceId"], "reward03_01_0001")
        self.assertEqual(claims, list(range(1, 7)))
        # Replaying the terminal area gives only its repeat reward and adds one
        # trophy fact, with the five episode/arc receipts remaining unchanged.
        protected = {k: deepcopy(v) for k, v in saved[LEDGER].items() if k.startswith(("first:", "chapter:", "quest:"))}
        self.play(5, 10)
        repeat = self.okay(self.settle(5, 10))
        self.assertTrue(repeat["reward"]["area"])
        self.assertFalse(repeat["reward"]["chapter"] or repeat["reward"]["quest"])
        self.assertEqual(story_quest_clear_times(self.saved()), 51)
        self.assertEqual({k: self.saved()[LEDGER][k] for k in protected}, protected)
        print(json.dumps(dict(stage31=dict(areas=50, newAreas=30, steps=750, newSteps=450,
            battles=battles, newBattles=later_battles, collections=30, episodes=5, arcs=1, trophyClaims=6, repeatScore=51))))

    def test_locked_later_areas_fail_without_mutation_and_menu_flags_are_grey(self):
        frozen = self.saved()
        for chapter in (3, 4, 5):
            view = self.okay(self.query("getChapterData", dict(PARAMS, chapterId=chapter)))
            self.assertFalse(view["complete"])
            for area in range(1, 11):
                self.assertFalse(view[f"area{area}"]["complete"])
                self.assertIn("trusted completion", failure_message(self, self.execute(chapter, area)))
        self.assertFalse(any(self.query("getQuestCompleteFlags")[QUEST].values()))
        self.assertEqual(self.saved(), frozen)
        self.predecessors(3)
        for missing in ("1_2", "2_10"):
            saved = self.saved()
            self.update(lambda p: p[KEY]["completions"].pop(missing))
            self.assertIn("trusted completion", failure_message(self, self.execute(3, 1)))
            self.states.save(saved, self.pid)
        self.okay(self.execute(3, 1))
        self.assertIn("trusted completion", failure_message(self, self.execute(4, 1)))

    def test_all_thirty_late_completions_without_first_twenty_never_grant_arc(self):
        self.predecessors(5, 10)
        self.play(5, 10)
        self.update(lambda p: p[KEY]["completions"].pop("2_10"))
        frozen = self.saved()
        self.assertIn("persisted victory", failure_message(self, self.settle(5, 10)))
        self.assertNotIn("quest:1", self.saved().get(LEDGER, {}))
        self.assertEqual(self.saved(), frozen)
        # An imported trusted completed late run can backfill its own rewards,
        # but all thirty late completion witnesses still cannot replace 1–2.
        def late_only(p):
            saved = p[KEY]
            saved["firstClear"] = None
            saved["completions"] = {k: v for k, v in saved["completions"].items() if int(k.split("_")[0]) >= 3}
            saved["completions"]["5_10"] = dict(issuedId="legacy:5:10")
            StoryQuest.current(p)["status"] = "completed"
        self.update(late_only)
        self.assertEqual(len(self.saved()[KEY]["completions"]), 30)
        self.assertEqual(self.okay(self.settle(5, 10))["reward"]["quest"], {})
        self.assertNotIn("quest:1", self.saved().get(LEDGER, {}))

    def test_each_late_episode_reconnect_pending_victory_and_completed_replay(self):
        for chapter in (3, 4, 5):
            self.predecessors(chapter)
            def road(source, seed, step, **kwargs):
                slot, raw = next((s, e) for s, e in self.story.policy.candidates(source) if e[1] == 6)
                return dict(slot=slot, source=deepcopy(raw), sourceDigest=digest(source))
            with patch.object(self.story.policy, "choose", side_effect=road):
                response = self.okay(self.execute(chapter, 1))
            pending = StoryQuest.current(self.saved())
            self.story = StoryQuest(self.service, atomic=self.atomic, clock=lambda: self.now)
            with patch("app.main.GameplayService", return_value=self.service), patch("app.main.StoryQuest", return_value=self.story):
                self.registry = build_registry()
            self.assertEqual(self.query("getQuestEncount")["story"]["chapter"], chapter)
            self.assertTrue(self.query("getQuestBossPunish", dict(PARAMS, chapterId=chapter))["script"].endswith("_pending"))
            points = deepcopy(self.saved()["actionPoints"])
            restored = self.okay(self.execute(chapter, 1))
            self.assertEqual(restored["eventInfo"], response["eventInfo"])
            self.assertEqual(self.saved()["actionPoints"], points)
            self.assertEqual(StoryQuest.current(self.saved())["encounterId"], pending["encounterId"])
            self.okay(self.battle())
            self.assertTrue(self.query("getQuestBossPunish", dict(PARAMS, chapterId=chapter))["script"].endswith("_explore"))
            for _ in range(14):
                response = self.okay(self.execute(chapter, 1))
                if response["eventInfo"]["eventType"] in (6, 7):
                    self.okay(self.battle())
            encounter = StoryQuest.current(self.saved())["encounterId"]
            self.story = StoryQuest(self.service, atomic=self.atomic, clock=lambda: self.now)
            with patch("app.main.GameplayService", return_value=self.service), patch("app.main.StoryQuest", return_value=self.story):
                self.registry = build_registry()
            self.assertTrue(self.query("getQuestBossPunish", dict(PARAMS, chapterId=chapter))["script"].endswith("_01"))
            frozen = self.saved()
            self.okay(self.battle(encounter))
            self.assertEqual(self.saved(), frozen)
            self.okay(self.settle(chapter, 1))
            self.assertEqual(self.query("getChapterData", dict(PARAMS, chapterId=chapter))["area1"]["step"], 0)

    def test_late_boss_failure_resets_run_and_old_feed_replays_read_only(self):
        self.predecessors(5)
        for _ in range(14):
            response = self.okay(self.execute(5, 1))
            if response["eventInfo"]["eventType"] in (6, 7):
                self.okay(self.battle())
        self.update(lambda p: [c.update(atk=1, **{"def": 1, "int": 1}, skills={}) for c in p["characters"].values()])
        self.okay(self.execute(5, 1))
        old = StoryQuest.current(self.saved())
        feed = self.okay(self.battle())
        self.assertEqual(feed["log"]["winner"], "defender")
        self.assertEqual(StoryQuest.current(self.saved())["step"], 0)
        self.assertIn("persisted victory", failure_message(self, self.settle(5, 1)))
        self.okay(self.execute(5, 1))
        self.assertNotEqual(StoryQuest.current(self.saved())["runId"], old["runId"])
        frozen = self.saved()
        self.assertEqual(self.battle(old["encounterId"]), feed)
        self.assertEqual(self.saved(), frozen)

    def test_final_awards_overflow_atomic_failure_and_parallel_retry(self):
        self.predecessors(5, 10)
        self.play(5, 10)
        before = self.saved()
        self.fail_commit = True
        self.assertIn("CAS", failure_message(self, self.settle(5, 10)))
        self.assertEqual(self.saved(), before)
        self.fail_commit = False
        with patch.object(self.service, "_possession_limits", return_value={"character": {"result": len(before["characters"])}}):
            with ThreadPoolExecutor(max_workers=4) as pool:
                results = list(pool.map(lambda _: self.okay(self.settle(5, 10)), range(8)))
        self.assertEqual(sum(bool(r["reward"]["quest"]) for r in results), 1)
        self.assertEqual(sum(bool(r["reward"]["chapter"]) for r in results), 1)
        self.assertTrue(next(r for r in results if r["reward"]["quest"])["toInbox"]["quest"])
        self.assertEqual(self.saved()["characters"], before["characters"])
        # The 49 historical settlement fixtures are now valid area proofs too.
        self.assertEqual(story_quest_clear_times(self.saved()), 50)

    def test_original_thirty_area_rows_rewards_and_monsters_match_merged_pack(self):
        pack = json.loads((Path(__file__).parents[1]/"config/story-patrol-ch3-5-dialogue.json").read_bytes())["audit"]
        self.assertEqual({k: v for k, v in self.catalog.load(QUEST).items() if v["chapterNo"] in (3, 4, 5)}, pack["sections"])
        for chapter in (3, 4, 5):
            for area in range(1, 11):
                layout = self.story.policy.layout(chapter, area)
                self.assertEqual(layout["steps"], 15)
                self.assertTrue(all(e[1] not in (9, 10) for row in layout["sections"] for _, e in self.story.policy.candidates(row)))
                for field in ("firstClearReward", "clearReward", "itemComplete"):
                    self.assertTrue(StoryRewards(self.service).source(layout["sections"][0][field]))
        for mid, proof in pack["monsters"].items():
            self.assertEqual(self.catalog.load("monster_story_1")[mid], proof["row"])

    def test_late_enemies_resolve_with_calibrated_stats_and_original_presentation(self):
        stats = ("atk", "def", "int")
        recommended = ("preAtk", "preDef", "preInt")
        anchor = self.catalog.load(QUEST)["2_10_1"]
        original = self.catalog.load("monster_story_1")
        profiles, points = {}, {}
        for chapter in (3, 4, 5):
            for area in range(1, 11):
                layout = self.story.policy.layout(chapter, area)
                run = {"config": self.story.run_config(1, chapter, layout)}
                events = {event[3]: event for row in layout["sections"]
                          for _, event in self.story.policy.candidates(row) if event[1] in (6, 7)}
                self.assertEqual(set(events), set(run["config"]["calibratedEnemyStats"]))
                for mid in events:
                    points.setdefault(mid, []).append(layout["sections"][0])
                    profiles[mid] = self.story.encounter_config(run, mid, original[mid])

        self.assertEqual(set(profiles), set(self.story.patrol_calibration["enemies"]))
        self.assertEqual((sum(mid.startswith("q_boss_") for mid in profiles), len(profiles)), (30, 48))
        combat = StoryCombat(self.service)
        player = self.saved()
        for mid, config in profiles.items():
            with self.subTest(monster=mid):
                expected = {stat: int(Fraction(base, anchor[key]) * Fraction(median(row[key] for row in points[mid]))
                                      + Fraction(1, 2))
                            for stat, key, base in zip(stats, recommended, (240, 180, 120))}
                monster = deepcopy(original[mid])
                feed = combat.resolve(player, monster, config, mid, self.now)
                defender = feed["information"]["defender"]
                card = defender["characters"]["monster"]
                self.assertEqual(defender["defaultTotal"], expected)
                self.assertEqual((card["maxHp"], card["name"], card["images"], card["voice"]),
                                 (monster["maxHp"], combat.message("monsterMessage", monster["name"]),
                                  monster["images"], monster["voice"]))
                self.assertEqual(monster, original[mid])
        self.assertEqual(self.story.run_config(1, 2, {}), self.story.config)
        self.assertEqual(self.story.run_config(2, 3, {}), self.story.config)

    def test_late_step_rejects_bad_calibration_and_replays_legacy_pending_encounter(self):
        self.predecessors(3)
        before = self.saved()
        calibration = self.story.patrol_calibration
        for key, update in (("missing", lambda row: row["enemies"].pop("q_boss_0001_21")),
                            ("invalid stats", lambda row: row["enemies"]["q_boss_0001_21"].update(atk=True)),
                            ("invalid multiplier", lambda row: row.update(overkillMultiplier=1))):
            with self.subTest(key=key):
                invalid = deepcopy(calibration)
                update(invalid)
                with patch.object(self.story, "patrol_calibration", invalid):
                    failure_message(self, self.execute(3, 1))
                self.assertEqual(self.saved(), before)

        with patch.object(self.story, "run_config", return_value=deepcopy(self.story.config)), \
                patch.object(self.story.policy, "choose", return_value=self.original_road_event(3, 1)):
            self.okay(self.execute(3, 1))
        feed = self.okay(self.battle())
        self.assertEqual(feed["information"]["defender"]["defaultTotal"], {"atk": 240, "def": 180, "int": 120})
        self.assertEqual(self.battle(), feed)

    def original_road_event(self, chapter: int, area: int) -> dict:
        row = self.story.policy.layout(chapter, area)["sections"][0]
        slot, raw = next((slot, raw) for slot, raw in self.story.policy.candidates(row) if raw[1] == 6)
        return dict(slot=slot, source=deepcopy(raw), sourceDigest=digest(row))

    def test_late_road_and_boss_overkill_is_inclusive_and_issues_once(self):
        start = self.saved()
        for chapter, area, kind in ((3, 1, 6), (5, 10, 7)):
            self.states.save(start, self.pid)
            self.predecessors(chapter, area)
            if kind == 6:
                with patch.object(self.story.policy, "choose", return_value=self.original_road_event(chapter, area)):
                    self.okay(self.execute(chapter, area))
            else:
                for _ in range(14):
                    response = self.okay(self.execute(chapter, area))
                    if response["eventInfo"]["eventType"] == 6:
                        self.okay(self.battle())
                self.okay(self.execute(chapter, area))
            pending = self.saved()
            enc = StoryQuest.current(pending)["encounterId"]
            event = pending[KEY]["encounterRecords"][str(enc)]
            hp, source = event["monster"]["maxHp"], event["event"]["source"]
            self.assertEqual(source[1], kind)
            self.assertEqual(event["config"]["overkillMultiplier"], 2)
            rewards = StoryRewards(self.service)
            for damage in (hp-1, hp, 2*hp-1, 2*hp, 2*hp+1):
                with self.subTest(chapter=chapter, damage=damage):
                    self.states.save(pending, self.pid)
                    landed = iter((hp - 1, damage - (hp - 1)))

                    def hit(fighter, _rival, _rng):
                        if fighter.side == "attacker":
                            return next(landed, 0), False
                        return (10**8 if damage < hp else 0), False

                    with patch.object(Fighter, "hit", hit):
                        feed = self.okay(self.battle(totalDamage=10**9))
                    won = damage >= hp
                    bonus_id = f"battle:{enc}:bonus"
                    self.assertEqual(feed["log"]["winner"], "attacker" if won else "defender")
                    self.assertEqual(feed["information"]["attacker"]["totalDamage"], damage)
                    payment_id = source[4 if won else 5]
                    expected_payment = {} if payment_id == "none" else rewards.select(payment_id, event["seed"], "country01")["reward"]
                    self.assertEqual(feed["result"]["payment"], expected_payment)
                    expected_bonus = rewards.select(source[6], event["seed"], "country01")["reward"] if damage >= hp*2 else {}
                    self.assertEqual(feed["result"]["bonus"], expected_bonus)
                    after = self.saved()
                    self.assertEqual(bonus_id in after.get(LEDGER, {}), bool(expected_bonus))
                    self.assertEqual(self.battle(enc), feed)
                    self.assertEqual(self.saved(), after)

    def test_thirty_road_battles_credit_real_purple_and_experience_once(self):
        for chapter in (3, 4, 5):
            for area in range(1, 11):
                self.predecessors(chapter, area)
                source = self.story.policy.layout(chapter, area)["sections"][0]
                slot, raw = next((s, e) for s, e in self.story.policy.candidates(source) if e[1] == 6)
                engine = StoryRewards(self.service)
                seed = next(str(n) for n in range(1000)
                    if engine.select(raw[4], str(n), "country01")["reward"].get("item11_0001101", 0))
                event = dict(slot=slot, source=deepcopy(raw), sourceDigest=digest(source))
                run_seed = f"{chapter:02}{area:02}" + "a"*28
                with patch.object(self.story.policy, "choose", return_value=event), patch("app.business.story_quest.token_hex", side_effect=[run_seed]*4 + [seed]):
                    self.okay(self.execute(chapter, area))
                before = self.saved()
                feed = self.okay(self.battle())
                payment = feed["result"]["payment"]
                bonus = feed["result"]["bonus"]
                self.assertGreater(payment["item11_0001101"], 0)
                after = self.saved()
                self.assertEqual(after["souls"]["purple"] - before.get("souls", {}).get("purple", 0),
                    payment["item11_0001101"] + bonus.get("item11_0001101", 0))
                self.assertEqual(after["entity"]["exp"] - before["entity"]["exp"],
                    payment["item11_0000501"] + bonus.get("item11_0000501", 0))
                self.assertEqual(self.battle(), feed)
                self.assertEqual(self.saved(), after)
