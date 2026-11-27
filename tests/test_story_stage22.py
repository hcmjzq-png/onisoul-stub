"""Patrol reward transactions, upgrades, collections and native auto contracts."""
from tests.test_audit_batch1_errors_missions import failure_message
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import patch

from app.business.story_rewards import StoryRewards, LEDGER, FIXED, SKILL_EXP
from app.business.story_quest import KEY, StoryQuest
from tests.test_story_quest_mvp import StoryHarness, StoryCatalog, PARAMS
from tests import test_story_stage21 as stage21
from tools.story_stage22_preflight import reward_sources


class RewardCatalog(StoryCatalog):
    def __init__(self):
        super().__init__()
        for p in (Path(__file__).parent/"fixtures/story_stage22").glob("*.json"):
            if p.stem != "source-proof":
                self.rows[p.stem] = {**self.rows.get(p.stem, {}), **json.loads(p.read_bytes())[p.stem]}


class StoryStage22Tests(StoryHarness):
    stage1 = False
    catalog_type = RewardCatalog
    execute = stage21.StoryStage21Tests.execute
    play_area = stage21.StoryStage21Tests.play_area
    settle = stage21.StoryStage21Tests.settle
    choose = stage21.StoryStage21Tests.choose

    def setUp(self):
        super().setUp()
        self.operation = 1000
        self.engine = StoryRewards(self.service)
        self.update(lambda p: (p["actionPoints"]["missionPoint"].update(point=5000, maxPoint=5000),
            [c.update(atk=3000, **{"def": 3000, "int": 3000}, skills={}) for c in p["characters"].values()]))

    def test_twenty_first_clear_awards_two_episode_awards_never_quest_award(self):
        for chapter in (1, 2):
            for area in range(1, 11):
                self.play_area(chapter, area)
                result = self.okay(self.settle(chapter, area))
                self.assertTrue(result["reward"]["area"])
                self.assertEqual(bool(result["reward"]["chapter"]), area == 10)
                self.assertEqual(result["reward"]["quest"], {})
                self.assertEqual(self.settle(chapter, area)["reward"], dict(area={}, chapter={}, quest={}))
        ledger = self.saved()[LEDGER]
        self.assertEqual(sum(k.startswith("first:") for k in ledger), 20)
        self.assertEqual(sum(k.startswith("chapter:") for k in ledger), 2)
        self.assertFalse(any(k.startswith("quest:") for k in ledger))
        self.assertEqual({k:v for k,v in self.query("getQuestRewardOpenFlags").items() if k.startswith("chapter")}, dict(chapter1=True, chapter2=True,
            chapter3=False, chapter4=False, chapter5=False))

    def test_fourth_collection_item_grants_bonus_once_and_replay_keeps_original_response(self):
        source = self.story.policy.layout(1, 1)["sections"][0]
        seed = "c"*32
        event = next(e for _,e in self.story.policy.candidates(source) if e[1] == 3)
        target = next(iter(self.engine.select(event[3], seed+":1", "country01")["reward"]))
        targets = [source[f"item{i}"] for i in range(1, 5)]
        self.assertIn(target, targets)
        self.update(lambda p: self.story.ledger(p).setdefault("collections", {}).update({"1_1": [item for item in targets if item != target]}))
        with self.choose(3), patch("app.business.story_quest.token_hex", return_value=seed):
            result = self.okay(self.execute())
        self.assertIn(target, result["rewardInfo"])
        self.assertTrue(result["bonusInfo"])
        self.assertTrue(self.saved()[LEDGER]["collection:1:1:1"]["issued"])
        frozen = self.saved()
        run = StoryQuest.current(frozen)
        replay = self.query("executeQuestEx", dict(PARAMS, expectedStep=run["step"]-1, operationId=f"{self.operation:032x}"))
        self.assertEqual(replay["bonusInfo"], result["bonusInfo"])
        self.assertEqual(self.saved(), frozen)
        with self.choose(3):
            again = self.okay(self.execute())
            again = self.okay(self.execute())
        self.assertFalse(again["bonusInfo"])

    def test_stage1_upgrade_preserves_abc_and_once_only_backfills_deferred_components(self):
        config = deepcopy(self.story.config)
        self.story.config = json.loads((Path(__file__).parents[1]/"config/story-quest-mvp.json").read_bytes())
        self.play_area(1, 1)
        legacy = self.okay(self.settle())
        self.assertEqual(legacy["reward"]["area"], {v[0]:v[1] for v in FIXED.values()})
        before = self.saved()
        self.story.config = config
        result = self.okay(self.settle())
        self.assertFalse(set(result["reward"]["area"]) & {v[0] for v in FIXED.values()})
        self.assertEqual(self.saved()["resources"]["gold"], before["resources"]["gold"])
        for group in FIXED:
            self.assertEqual(self.saved()[KEY]["firstClear"]["components"][group], before[KEY]["firstClear"]["components"][group])
        upgraded = self.saved()
        self.assertEqual(upgraded[LEDGER]["first:1:1:1"], upgraded[KEY]["firstClear"])
        self.assertEqual(upgraded[KEY]["completions"]["1_1"], upgraded[KEY]["firstClear"])
        # Heal an earlier stage22 canonical receipt on replay, without issuing
        # the historical A/B/C again or returning them in the reward dialog.
        def old_canonical(p):
            receipt = p[LEDGER]["first:1:1:1"]
            receipt.pop("runId")
            receipt["originalFullRewardIssued"] = False
            for group in FIXED:
                receipt["components"].pop(group)
        self.update(old_canonical)
        self.assertEqual(self.settle()["reward"]["area"], {})
        healed = self.saved()
        self.assertEqual(healed[LEDGER]["first:1:1:1"], upgraded[KEY]["firstClear"])
        self.assertEqual(healed["resources"], upgraded["resources"])
        self.assertEqual(healed["characters"], upgraded["characters"])
        frozen = self.saved()
        self.assertEqual(self.settle()["reward"]["area"], {})
        self.assertEqual(self.saved(), frozen)
        self.assertTrue(self.saved()[KEY]["firstClear"]["originalFullRewardIssued"])

    def test_country_random_preserves_actual_columns_and_self_uses_saved_country(self):
        source = "quest_1_0001_04_001"
        picks = [self.engine.select(source, str(i), "country01") for i in range(150)]
        randoms = [p["components"]["B"]["country"] for p in picks]
        self.assertGreater(len(set(randoms)), 20)
        self.assertIn("country47", randoms)
        self.assertTrue(all(p["components"]["D"]["country"] == "country01" for p in picks))
        self.assertEqual(self.engine.select(source, "frozen", "country01"), self.engine.select(source, "frozen", "country01"))

    def test_none_slots_are_independent_percent_rolls_and_persist_misses(self):
        row = dict(group1="none", itemId1="item11_0000101", ratio1min=0, ratio1max=0, count1min=1, count1max=1,
                   group2="none", itemId2="item11_0000201", ratio2min=100, ratio2max=100, count2min=3, count2max=9)
        with patch.object(self.engine, "source", return_value=row):
            chosen = self.engine.select("test", "seed", "country01")
            self.assertEqual(set(chosen["reward"]), {"item11_0000201"})
            self.assertIn(chosen["reward"]["item11_0000201"], range(3, 10))

    def test_battle_payment_skill_growth_and_parallel_replay_are_one_transaction(self):
        self.update(lambda p: p["characters"]["1"].update(skills={"0":dict(id="skill1_10010_01", level=1, exp=0, learning=1, visible=True)}))
        with self.choose(6):
            self.okay(self.execute())
        before = self.saved()
        with ThreadPoolExecutor(max_workers=4) as pool:
            feeds = list(pool.map(lambda _: self.battle(), range(8)))
        self.assertTrue(all(f == feeds[0] for f in feeds))
        payment, bonus = feeds[0]["result"]["payment"], feeds[0]["result"]["bonus"]
        self.assertGreater(payment[SKILL_EXP], 0)
        self.assertEqual(self.saved()["entity"]["exp"] - before["entity"]["exp"], payment["item11_0000501"]+bonus.get("item11_0000501", 0))
        self.assertNotIn(SKILL_EXP, self.saved()["items"])
        self.assertGreater(self.saved()["characters"]["1"]["skills"]["0"]["exp"], 0)
        self.assertTrue(feeds[0]["result"]["skill"])
        self.assertTrue(all(r["skillOverflow"] == 0 for r in self.saved()[LEDGER].values()))

    def test_skill_exp_without_learned_skills_has_frozen_auditable_overflow(self):
        player = self.saved()
        receipt = self.engine.issue(player, "quest_1_0001_06_1001", "overflow-test", "seed", self.now)
        self.assertGreater(receipt["reward"][SKILL_EXP], 0)
        self.assertEqual(receipt["skillOverflow"], receipt["reward"][SKILL_EXP])
        self.assertEqual(receipt["skillGrowth"], {})
        self.assertNotIn(SKILL_EXP, player["items"])
        self.assertEqual(player[LEDGER]["overflow-test"], receipt)
        frozen = deepcopy(player)
        replay = self.engine.issue(player, receipt["sourceId"], "overflow-test", "different", self.now+1)
        self.assertEqual(replay["skillOverflow"], receipt["skillOverflow"])
        self.assertEqual(player, frozen)

    def test_skill_wire_skips_unknown_historical_ids_missing_growth_and_stale_slots(self):
        player = self.saved()
        skill = dict(id="historical-unknown", level=1, exp=0, learning=1)
        for fault in ("unknown", "missing-growth", "stale-slot", "invalid-slot"):
            with self.subTest(fault=fault):
                player["characters"]["1"]["skills"] = {"0": deepcopy(skill)}
                if fault != "unknown":
                    player["characters"]["1"]["skills"]["0"]["id"] = "skill1_10010_01"
                if fault == "missing-growth":
                    # Freeze a valid known ID but unavailable growth row.
                    with patch.object(self.engine, "table", side_effect=lambda n: {} if n == "skillLevel" else self.service.catalog.load(n)):
                        formation = dict(deck=deepcopy(player["decks"]["quest"]["0"]), characters=deepcopy(player["characters"]))
                        self.assertEqual(self.engine.skill_wire(player, formation), {})
                    continue
                if fault == "invalid-slot":
                    player["characters"]["1"]["skills"]["old"] = player["characters"]["1"]["skills"].pop("0")
                formation = dict(deck=deepcopy(player["decks"]["quest"]["0"]), characters=deepcopy(player["characters"]))
                if fault == "stale-slot":
                    player["characters"]["1"]["skills"] = {}
                self.assertEqual(self.engine.skill_wire(player, formation), {})

    def test_legacy_short_encounter_source_can_finish_and_replay_without_invented_drops(self):
        with self.choose(6):
            self.okay(self.execute())
        def shorten(p):
            encounter = str(StoryQuest.current(p)["encounterId"])
            p[KEY]["encounterRecords"][encounter]["event"]["source"] = [100, 6]
        self.update(shorten)
        feed = self.okay(self.battle())
        self.assertEqual(feed["log"]["winner"], "attacker")
        frozen = self.saved()
        record = frozen[KEY]["encounterRecords"][str(StoryQuest.current(frozen)["encounterId"])]
        self.assertEqual(record["battle"]["rewardStatus"], "legacy-source-unavailable")
        self.assertEqual(record["battle"]["rewardReceipts"], [])
        self.assertEqual(StoryQuest.status(StoryQuest.current(frozen)), "in_progress")
        self.assertEqual(self.battle(), feed)
        self.assertEqual(self.saved(), frozen)

    def test_reward_open_flags_project_issued_receipt_not_unclaimed_eligibility(self):
        # Complete an episode in the trusted legacy index but leave its award
        # unissued: native UI shows finish, not the stronger complite marker.
        self.update(lambda p: self.story.ledger(p)["completions"].update({f"1_{a}":
            dict(runId=f"legacy:{a}", issuedId=f"story-complete:legacy:{a}") for a in range(1, 11)}))
        self.update(lambda p: p[KEY].update(firstClear=deepcopy(p[KEY]["completions"]["1_1"])))
        before = self.saved()
        self.assertTrue(self.query("getQuestCompleteFlags")["quest_1_0001"]["chapter1"])
        self.assertFalse(self.query("getQuestRewardOpenFlags")["chapter1"])
        self.assertEqual(self.saved(), before)
        self.update(lambda p: p.setdefault(LEDGER, {}).update({"chapter:1:1": dict(issued=True)}))
        before = self.saved()
        self.assertTrue(self.query("getQuestRewardOpenFlags")["chapter1"])
        self.assertFalse(self.query("getQuestRewardOpenFlags")["chapter2"])
        self.assertEqual(self.saved(), before)

    def test_preflight_rejects_each_missing_or_unresolvable_required_area_reward(self):
        for chapter in (1, 2):
            for area in range(1, 11):
                for field in ("firstClearReward", "clearReward", "itemComplete"):
                    row = self.service.catalog.rows["quest_1_0001"][f"{chapter}_{area}_1"]
                    original = row[field]
                    for code in (None, "", "none", "quest_missing"):
                        with self.subTest(chapter=chapter, area=area, field=field, code=code):
                            row[field] = code
                            with self.assertRaisesRegex(ValueError, f"{chapter}_{area}: {field}"):
                                reward_sources(self.service.catalog)
                    row[field] = original
        self.assertTrue(reward_sources(self.service.catalog))

    def test_event_overflow_replay_and_failed_commit_never_partially_issue(self):
        before = self.saved()
        self.fail_commit = True
        with self.choose(3):
            self.assertIn("CAS", failure_message(self, self.execute()))
        self.assertEqual(self.saved(), before)
        self.fail_commit = False
        with self.choose(3), patch.object(self.service, "_possession_limits", return_value={"character":dict(result=len(before["characters"]))}):
            result = self.okay(self.execute())
        self.assertEqual(result["rewardInfo"], result["toInbox"]["reward"])
        saved = self.saved()
        self.assertEqual(self.query("executeQuestEx",dict(PARAMS,expectedStep=0,operationId=f"{self.operation:032x}"))["rewardInfo"], result["rewardInfo"])
        self.assertEqual(self.saved(), saved)

    def test_completed_area_starts_new_paid_run_and_repeat_ledger_is_separate(self):
        self.play_area(1, 1)
        self.okay(self.settle())
        first = deepcopy(self.saved()[KEY]["firstClear"])
        before = self.saved()
        self.operation += 1
        params = dict(PARAMS, expectedStep=0, operationId=f"{self.operation:032x}", autoMode="full")
        self.okay(self.query("executeQuestEx", params))
        self.assertNotEqual(StoryQuest.current(before)["runId"], StoryQuest.current(self.saved())["runId"])
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], before["actionPoints"]["missionPoint"]["point"]-1)
        for _ in range(14):
            if StoryQuest.status(StoryQuest.current(self.saved())) == "pending_battle":
                self.okay(self.battle())
            self.okay(self.execute())
        self.okay(self.battle())
        reward = self.okay(self.settle())
        self.assertTrue(reward["reward"]["area"])
        self.assertEqual(self.saved()[KEY]["firstClear"], first)
        self.assertEqual(sum(k.startswith("clear:") for k in self.saved()[LEDGER]), 1)
        self.assertEqual(self.settle()["reward"]["area"], {})

    def test_auto_modes_charge_same_step_and_stop_on_insufficient_points(self):
        self.assertTrue(self.query("getAutoStep", {})["autoEnabled"])
        for mode in ("simple", "full"):
            self.update(lambda p: p["actionPoints"]["missionPoint"].update(point=0, confirmTime=self.now))
            before = self.saved()
            self.assertIn("insufficient", failure_message(self, self.execute(autoMode=mode)))
            self.assertEqual(self.saved(), before)
        self.story.config["autoEnabled"] = False
        self.assertIn("disabled", failure_message(self, self.execute(autoMode="full")))
        self.story.config["rewardPolicy"] = "unknown-version"
        before = self.saved()
        self.assertIn("policy version", failure_message(self, self.execute()))
        self.assertEqual(self.saved(), before)
