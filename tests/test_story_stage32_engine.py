"""Backend-only acceptance: audited bundle rows + MemoryState, no runtime I/O.

Missing inventory stat definitions use explicitly synthetic unit-test cards;
their IDs/categories are audited, their battle balance is NOT original evidence.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import unittest

from app.business.story_archive import compact_story
from app.business.story_combat import StoryCombat
from app.business.story_battle_replay import battle_record
from app.business.story_completion_facts import KEY as FACTS, PROOF_VERSION, episode_complete, story_quest_clear_times
from app.business.story_policy import StoryPolicy
from app.business.story_quest import KEY, StoryQuest, area_key
from app.business.story_rewards import LEDGER, StoryRewards, digest
from app.state.transactions import _encode
from tests.test_story_quest_mvp import PARAMS, StoryHarness
from tests.test_story_stage22 import RewardCatalog
from tests import test_story_stage31_patrol35 as patrol31
from tests.test_audit_batch1_errors_missions import failure_message
from tools.story_stage32_preflight import ROOT, load_tables, validate


@lru_cache(maxsize=1)
def sources():
    return load_tables()


class CampaignCatalog(RewardCatalog):
    def __init__(self):
        super().__init__()
        self.rows.update(sources())
        evidence = json.loads((ROOT / "config/story-campaign-evidence-s32.json").read_text(encoding="utf-8"))
        for code, fact in evidence["itemFacts"].items():
            table = self.rows.setdefault(code[:6], {})
            if code in table:
                continue
            table[code] = dict(id=code, enable=fact["enabled"], category=fact["category"], parameterId=fact["parameterId"])
            base = fact["parameterId"]
            if fact["category"] == "character":
                # Synthetic test definition: never emitted as a bundle stat.
                self.rows["character"].setdefault(base, dict(id=base, atk=1, **{"def": 1, "int": 1}))
            elif fact["category"] == "consumable":
                self.rows["potion"].setdefault(base, dict(id=base, itemID=code))
        # Immutable catalogue semantics match production, without copying 6000
        # rows on every lookup. RewardCatalog remains unchanged for old tests.
        self.cache = {}

    def load(self, name):
        name = name.removesuffix(".json")
        if name not in self.cache:
            self.cache[name] = super().load(name)
        return self.cache[name]

    def load_versioned(self, name):
        rows = self.load(name)
        if not hasattr(self, "revisions"):
            self.revisions = {}
        if name not in self.revisions:
            self.revisions[name] = digest(rows)
        return rows, self.revisions[name]


def safe_event(source, seed, step, **kwargs):
    choices = StoryPolicy.candidates(source)
    slot, raw = next(((s, e) for s, e in choices if e[1] in (1, 4)), choices[0])
    return dict(slot=slot, source=deepcopy(raw), sourceDigest=digest(source))


class StoryStage32StaticTests(unittest.TestCase):
    def test_original_all_400_6000_and_1800_reward_sources(self):
        report = validate(sources())
        self.assertEqual((report["chapters"], report["sections"], report["bosses"], report["rewardIds"]), (400, 6000, 399, 1800))
        self.assertEqual(report["exceptions"], {"story/3/4/10": [10], "story/3/5/3": [], "story/7/5/9": [10], "story/8/1/7": [14]})
        policy = StoryPolicy(SimpleNamespace(catalog=SimpleNamespace(load=lambda n: sources()[n])))
        for q in range(1, 9):
            for c in range(1, 6):
                for a in range(1, 11):
                    layout = policy.layout(c, a, q)
                    self.assertEqual(layout["costs"], [1 if q < 6 else 2] * 15)

    def test_default_release_is_100_chapters_and_engine_ceiling_is_eight(self):
        config = StoryQuest(SimpleNamespace(load_state=lambda _: {})).config
        self.assertEqual(config["scope"]["quests"], [1, 2])
        self.assertEqual(config["scope"]["engineQuests"], list(range(1, 9)))

    def test_all_1800_original_reward_pools_sample_and_twelve_repairs_are_explicit(self):
        engine = StoryRewards(SimpleNamespace(catalog=CampaignCatalog()))
        corrections, count = [], 0
        for name,rows in sources().items():
            if not (name.endswith("_reward") or name == "reward03_questIndex"):
                continue
            for source_id,row in rows.items():
                before = deepcopy(row)
                receipt = engine.select(source_id,"offline-1800","country01")
                self.assertEqual(row,before)
                self.assertEqual(receipt["sourceDigest"],digest(row))
                if receipt.get("sourceCorrections"):
                    corrections.append(source_id)
                    self.assertEqual(receipt["sourceCorrections"]["original"],[20,10])
                count += 1
        self.assertEqual(count,1800)
        self.assertEqual(set(corrections),{f"quest_1_{q:04}_06_100{s}" for q in range(3,9) for s in (1,2)})
        bad = deepcopy(sources()["quest_1_0002_reward"]["quest_1_0002_06_1001"])
        bad.update(ratio1min=20,ratio1max=10)
        with self.assertRaisesRegex(ValueError,"invalid story reward interval"):
            engine.groups(bad)


class StoryStage32EngineTests(StoryHarness):
    stage1 = False
    catalog_type = CampaignCatalog

    def setUp(self):
        super().setUp()
        self.operation = 1000
        self.update(lambda p: (p["actionPoints"]["missionPoint"].update(point=20000, maxPoint=20000),
            [c.update(atk=1_000_000, **{"def": 1_000_000, "int": 1_000_000}, skills={}) for c in p["characters"].values()]))
        choose = patch.object(self.story.policy, "choose", side_effect=safe_event)
        choose.start()
        self.addCleanup(choose.stop)
        raids = patch.object(self.story.raids, "advance", return_value=None)
        raids.start()
        self.addCleanup(raids.stop)

    def predecessors(self, quest, chapter, area=1):
        """Historical committed witnesses fixture; target run is always paid."""
        def seed(p):
            saved = self.story.ledger(p)
            for q in range(1, quest + 1):
                for c in range(1, 6):
                    for a in range(1, 11):
                        if (q, c, a) >= (quest, chapter, area):
                            continue
                        rid = f"legacy:{q}:{c}:{a}"
                        saved["completions"][area_key(q, c, a)] = dict(runId=rid, issuedId="story-complete:" + rid)
                        if q > 1:
                            facts = p.setdefault(FACTS, dict(schemaVersion=1, events={}))
                            identity = f"fixture:{q}:{c}:{a}"
                            facts["events"][identity] = dict(eventId=identity, proofVersion=PROOF_VERSION, source="ordinary_story",
                                unit="area", quest=q, chapter=c, area=a, runId=rid, receiptId="fixture")
            if "1_1" in saved["completions"]:
                saved["firstClear"] = deepcopy(saved["completions"]["1_1"])
        self.update(seed)

    def execute(self, q, c, a, **extra):
        run = self.story.area_run(self.saved(), c, a, q)
        self.operation += 1
        step = 0 if self.story.status(run) == "completed" else (run or {}).get("step", 0)
        return self.query("executeQuestEx", dict(PARAMS, questId=q, chapterId=c, areaId=a,
            expectedStep=step, operationId=f"{self.operation:032x}", **extra))

    def settle(self, q, c, a):
        return self.query("checkCompleteQuestEx", dict(PARAMS, questId=q, chapterId=c, areaId=a))

    def play(self, q, c, a, *, verify_early=False):
        before = self.saved()["actionPoints"]["missionPoint"]["point"]
        for step in range(1, 16):
            response = self.okay(self.execute(q, c, a))
            self.assertEqual(response["executeInfo"]["step"], step)
            if response["eventInfo"]["eventType"] in (6, 7):
                self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
            if verify_early and step != 15:
                frozen = self.saved()
                self.assertIs(self.settle(q, c, a)["succeeded"], False)
                self.assertEqual(self.saved(), frozen)
        self.assertEqual(before - self.saved()["actionPoints"]["missionPoint"]["point"], 15 if q < 6 else 30)
        return self.okay(self.settle(q, c, a))

    def test_four_terminal_exceptions_and_no_premature_clear_or_double_award(self):
        self.story.config["scope"]["quests"] = list(range(1, 9))
        for q, c, a, bosses in ((3,4,10,[10]), (3,5,3,[]), (7,5,9,[10]), (8,1,7,[14])):
            with self.subTest(quest=q, chapter=c, area=a):
                self.predecessors(q, c, a)
                result = self.play(q, c, a, verify_early=True)
                self.assertTrue(result["reward"]["area"])
                run = self.story.area_run(self.saved(), c, a, q)
                actual = [r["step"] for r in self.saved()[KEY]["encounterRecords"].values()
                          if r["runId"] == run["runId"] and r["event"]["source"][1] == 7]
                self.assertEqual(actual, bosses)
                frozen = self.saved()
                self.assertEqual(self.settle(q, c, a)["reward"], dict(area={}, chapter={}, quest={}))
                self.assertEqual(self.saved(), frozen)

    def test_patrol_fiftieth_unlocks_kyoto_without_collection_or_arc_claim(self):
        self.predecessors(1, 5, 10)
        self.assertIn("trusted completion", failure_message(self, self.execute(2, 1, 1)))
        self.play(1, 5, 10)
        self.update(lambda p: (p[LEDGER].pop("quest:1"), p[KEY].pop("questReward"), p[KEY].update(collections={})))
        self.okay(self.execute(2, 1, 1))
        self.assertEqual(self.query("getQuestProgress", {})["story"]["current"]["quest"], 2)
        self.assertEqual(self.query("getChapterData", dict(PARAMS, questId=2))["area1"]["step"], 1)
        self.assertEqual(self.query("getChapterData", PARAMS)["area1"]["step"], 0)

    def test_kyoto_all_fifty_five_episodes_and_arc_to_inbox_exactly_once(self):
        self.predecessors(2, 1)
        with patch.object(self.service, "_possession_limits", return_value={"character": {"result": len(self.saved()["characters"])}}):
            for c in range(1, 6):
                for a in range(1, 11):
                    result = self.play(2, c, a)
                    self.assertEqual(bool(result["reward"]["chapter"]), a == 10)
                    self.assertEqual(bool(result["reward"]["quest"]), (c, a) == (5, 10))
                    frozen = self.saved()
                    self.assertEqual(self.settle(2, c, a)["reward"], dict(area={}, chapter={}, quest={}))
                    self.assertEqual(self.saved(), frozen)
        player = self.saved()
        self.assertTrue(all(episode_complete(player, 2, c) for c in range(1, 6)))
        self.assertEqual(story_quest_clear_times(player), 100)
        for issuance in [*(f"chapter:2:{c}" for c in range(1,6)), "quest:2"]:
            receipt = player[LEDGER][issuance]
            self.assertTrue(receipt["issued"])
            self.assertTrue(receipt["toInbox"])
            self.assertIn(issuance, player["socialInboxIssuances"]["grants"])
        self.assertTrue(all(self.query("getQuestCompleteFlags")["quest_1_0002"].values()))
        self.assertNotIn("quest_1_0003", self.query("getQuestCompleteFlags"))
        self.assertTrue(all(self.query("getQuestRewardOpenFlags", dict(PARAMS, questId=2))[f"chapter{c}"] for c in range(1,6)))

    def test_cost_two_and_q8_never_exposes_q9(self):
        self.story.config["scope"]["quests"] = list(range(1, 9))
        for q in (6, 7, 8):
            self.predecessors(q, 1)
            self.play(q, 1, 1)
        self.predecessors(8, 5, 10)
        self.play(8, 5, 10)
        self.assertEqual(set(self.query("openQuest", PARAMS)["questIds"]), {f"quest_1_{q:04}" for q in range(1,9)})
        before = self.saved()
        for name in ("getChapterData", "executeQuestEx", "checkCompleteQuestEx"):
            self.assertIs(self.query(name, dict(PARAMS, questId=9, expectedStep=0, operationId="a"*32))["succeeded"], False)
        self.assertEqual(self.saved(), before)

    def test_same_operation_id_is_isolated_between_quests_and_atomic_retries(self):
        self.predecessors(2, 1)
        params = dict(PARAMS, questId=2, expectedStep=0, operationId="a"*32)
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda _: self.query("executeQuestEx", params), range(4)))
        self.assertTrue(all(r["executeInfo"] == replies[0]["executeInfo"] for r in replies))
        self.assertEqual(self.story.current(self.saved())["step"], 1)
        self.okay(self.query("executeQuestEx", dict(params, questId=1)))
        self.assertEqual(self.story.area_run(self.saved(), 1, 1, 2)["step"], 1)
        self.assertEqual(self.story.area_run(self.saved(), 1, 1, 1)["step"], 1)

    def test_failure_rollback_includes_awards_facts_and_compression(self):
        for step in range(15):
            response = self.okay(self.execute(1,1,1))
            if response["eventInfo"]["eventType"] in (6,7):
                self.okay(self.battle())
        before = self.saved()
        self.fail_commit = True
        self.assertIn("CAS failure", failure_message(self, self.settle(1,1,1)))
        self.assertEqual(self.saved(), before)
        self.fail_commit = False
        self.assertTrue(self.okay(self.settle(1,1,1))["reward"]["area"])

    def test_all_400_chapters_execute_6000_paid_steps_and_settle_in_same_engine(self):
        self.story.config["scope"]["quests"] = list(range(1,9))
        base = self.saved()
        count = 0
        for q in range(1,9):
            for c in range(1,6):
                for a in range(1,11):
                    with self.subTest(quest=q, chapter=c, area=a):
                        player = deepcopy(base)
                        saved = self.story.ledger(player)
                        facts = player.setdefault(FACTS, dict(schemaVersion=1, events={}))
                        # Only prerequisites are fixtures; all target steps,
                        # battles, source rewards and completion are executed.
                        for pq in range(1,q+1):
                            for pc in range(1,6):
                                if (pq,pc) >= (q,c):
                                    continue
                                identity = f"fixture:episode:{pq}:{pc}"
                                facts["events"][identity] = dict(eventId=identity, proofVersion=PROOF_VERSION,
                                    source="ordinary_story", unit="episode", quest=pq, chapter=pc)
                        for pa in range(1,a):
                            rid = f"fixture:area:{q}:{c}:{pa}"
                            receipt = dict(runId=rid, issuedId="story-complete:"+rid)
                            saved["completions"][area_key(q,c,pa)] = receipt
                            if (q,c,pa) == (1,1,1):
                                saved["firstClear"] = receipt
                            if q > 1:
                                identity = f"fixture:area:{q}:{c}:{pa}"
                                facts["events"][identity] = dict(eventId=identity, proofVersion=PROOF_VERSION,
                                    source="ordinary_story", unit="area", quest=q, chapter=c, area=pa,
                                    runId=rid, receiptId=receipt["issuedId"])
                        for step in range(15):
                            params = dict(PARAMS, questId=q, chapterId=c, areaId=a, expectedStep=step, operationId=f"{step+1:032x}")
                            response = self.story.executeQuestEx(player, params)
                            count += 1
                            if response["eventInfo"]["eventType"] in (6,7):
                                feed = self.story.battle(player, dict(battleInformation=dict(battleType="QUEST_BATTLE",
                                    questType="story", encountId=self.story.current(player)["encounterId"],
                                    deckIndex={"attacker":0,"defender":0})))
                                self.assertEqual(feed["log"]["winner"], "attacker")
                        result = self.story.checkCompleteQuestEx(player, params)
                        self.assertTrue(result["reward"]["area"])
                        self.assertEqual(bool(result["reward"]["chapter"]),a == 10)
                        self.assertEqual(bool(result["reward"]["quest"]),(c,a) == (5,10))
                        self.assertTrue(self.story.cleared(player,c,a,q))
                        self.assertEqual(player["actionPoints"]["missionPoint"]["point"], base["actionPoints"]["missionPoint"]["point"]-(15 if q<6 else 30))
        self.assertEqual(count,6000)

    def test_completed_legacy_runs_compress_keep_pending_and_never_reissue_old_intents(self):
        self.play(1,1,1)
        player = self.saved()
        saved = player[KEY]
        original = deepcopy(self.story.current(player))
        old_record = deepcopy(next(iter(saved["encounterRecords"].values())))
        saved.update(runs={}, operations={}, encounters={}, encounterRecords={}, events=[], areaRunIds={})
        player[FACTS] = dict(schemaVersion=1, events={})
        from app.business.story_completion_facts import record_ordinary_area
        # Many historical completed replay runs, containing actual solver feeds
        # and legacy config copies; only identities are synthetic fixtures.
        for index in range(400):
            rid, eid = f"history-{index}", str(3_000_000 + index)
            run = deepcopy(original)
            run.update(runId=rid, encounterId=int(eid))
            for step in run["paidSteps"]:
                op = f"{index*15+step['step']:032x}"
                step["operationId"] = op
                saved["operations"][op] = dict(runId=rid, step=step["step"], response={"executeInfo":{"runId":rid}})
            saved["runs"][rid] = run
            record = deepcopy(old_record)
            record["runId"] = rid
            record["historySequence"] = index + 1
            saved["encounterRecords"][eid] = record
            saved["encounters"][eid] = rid
            record_ordinary_area(player,run,"clear:"+rid,self.now)
        saved["currentRunId"] = rid
        saved["areaRunIds"]["1_1"] = rid
        pending = deepcopy(original)
        pending.update(runId="pending", status="won_unclaimed")
        saved["runs"]["pending"] = deepcopy(pending)
        permanent = deepcopy({k:v for k,v in player[LEDGER].items() if k.startswith(("first:","collection:","chapter:","quest:"))})
        player[LEDGER]["story-event:pending:1"] = dict(issued=False, reward={"item11_0000101":500})
        before_bytes = len(json.dumps(player).encode())
        self.assertEqual(story_quest_clear_times(player),401)  # original first clear + 400 replay fixtures
        compact_story(player)
        after_bytes = len(json.dumps(player).encode())
        self.assertLess(after_bytes,before_bytes//8)
        self.assertEqual(saved["runs"]["pending"],pending)
        self.assertEqual({k:v for k,v in player[LEDGER].items() if k in permanent},permanent)
        self.assertEqual(player[LEDGER]["story-event:pending:1"],dict(issued=False,reward={"item11_0000101":500}))
        self.assertEqual(story_quest_clear_times(player),401)
        self.assertLessEqual(len(saved["encounterRecords"]),2)
        self.assertLessEqual(len(saved["archivedReports"]),8)
        self.assertLessEqual(len(saved["runSummaries"]),2)
        frozen = deepcopy(player)
        compact_story(player)
        self.assertEqual(player,frozen)
        self.states.save(player,self.pid)
        frozen = self.saved()
        self.assertIn("archived story operation",failure_message(self,self.query("executeQuestEx",dict(PARAMS,expectedStep=0,operationId=f"{1:032x}"))))
        self.assertEqual(self.saved(),frozen)
        self.assertIs(self.battle(3_000_000)["succeeded"],False)
        self.assertEqual(self.saved(),frozen)
        print(json.dumps(dict(storyArchiveBytes=dict(before=before_bytes,after=after_bytes,runs=400,
            permanentAreaFacts=story_quest_clear_times(player),retiredOperations=len(saved["retiredOperations"])))))

    def test_active_layout_and_config_stay_frozen_across_catalog_revision(self):
        self.okay(self.execute(1,1,1))
        original = self.story.current(self.saved())
        frozen_layout = deepcopy(original["layout"])
        self.story.config = dict(deepcopy(self.story.config), maxTurns=1)
        # A fresh policy view simulates hot replacement after the run started.
        with patch.object(self.story.policy,"layout",side_effect=ValueError("new table revision unavailable")):
            self.okay(self.execute(1,1,1))
        run = self.story.current(self.saved())
        self.assertEqual(run["layout"],frozen_layout)
        self.assertEqual(run["config"]["maxTurns"],original["config"]["maxTurns"])

    def test_original_failure_script_slots_commit_defeats_and_replay_without_reward(self):
        self.story.config["scope"]["quests"] = list(range(1,9))
        for q,c,a,boss_step in ((7,5,9,10),(8,1,7,14)):
            self.predecessors(q,c,a)
            for step in range(boss_step):
                self.okay(self.execute(q,c,a))
            run = self.story.current(self.saved())
            source = run["event"]["source"]
            self.assertTrue(source[5].startswith("stq"))
            feed = dict(log=dict(time=str(self.now),winner="defender"),information=dict(
                battle=dict(usedTactics=dict(attacker={})),attacker=dict(totalDamage=0),defender=dict(hp=1)),
                result=dict(payment={},bonus={},skill={}))
            with patch.object(StoryCombat,"resolve",return_value=deepcopy(feed)):
                result = self.okay(self.battle())
            self.assertEqual(result["log"]["winner"],"defender")
            self.assertEqual(result["result"]["payment"],{})
            saved = self.saved()
            record = saved[KEY]["encounterRecords"][str(run["encounterId"])]
            self.assertEqual(record["failureScriptId"],source[5])
            self.assertEqual(self.story.status(self.story.current(saved)),"defeated")
            self.assertEqual(self.battle(run["encounterId"]),result)
            self.assertEqual(self.saved(),saved)

    def test_missing_mid_boss_proof_or_unresolved_final_road_battle_cannot_complete(self):
        self.story.config["scope"]["quests"] = list(range(1,9))
        self.predecessors(3,4,10)
        for step in range(15):
            if step == 14:
                source = self.story.policy.layout(4,10,3)["sections"][-1]
                slot,raw = next((s,e) for s,e in self.story.policy.candidates(source) if e[1] == 6)
                with patch.object(self.story.policy,"choose",return_value=dict(slot=slot,source=raw,sourceDigest=digest(source))):
                    self.okay(self.execute(3,4,10))
            else:
                response = self.okay(self.execute(3,4,10))
                if response["eventInfo"]["eventType"] in (6,7):
                    self.okay(self.battle())
        before = self.saved()
        self.assertIs(self.settle(3,4,10)["succeeded"],False)
        self.assertEqual(self.saved(),before)
        self.okay(self.battle())
        def remove_boss(p):
            records = p[KEY]["encounterRecords"]
            boss = next(k for k,r in records.items() if r["event"]["source"][1] == 7)
            records.pop(boss)
        self.update(remove_boss)
        before = self.saved()
        self.assertIn("persisted victory",failure_message(self,self.settle(3,4,10)))
        self.assertEqual(self.saved(),before)

    def test_archive_keeps_battle_win_and_streak_order_across_parked_active_run(self):
        self.play(1,1,1)
        player = self.saved()
        saved = player[KEY]
        template_run = deepcopy(self.story.current(player))
        template_record = deepcopy(next(iter(saved["encounterRecords"].values())))
        saved.update(runs={},encounters={},encounterRecords={},operations={},areaRunIds={})
        for index,winner in enumerate(("attacker","defender","attacker","attacker"),1):
            rid = str(index)
            run = dict(deepcopy(template_run),runId=rid,status="in_progress" if index == 1 else "completed")
            record = dict(deepcopy(template_record),runId=rid,historySequence=index)
            record["battle"]["feed"]["log"].update(time=str(index*100),winner=winner)
            saved["runs"][rid] = run
            saved["encounterRecords"][rid] = record
            saved["encounters"][rid] = rid
        saved["currentRunId"] = "4"
        saved["areaRunIds"]["1_1"] = "4"
        current = deepcopy(template_record["battle"]["feed"])
        before = battle_record(player,current,1)
        compact_story(player,keep_runs=1)
        self.assertEqual(len(saved["archivedBattleOutcomes"]),2)
        # Apply the production commit guard before reading the retained outcomes.
        player = json.loads(_encode(player, player["_revision"] + 1))
        self.assertEqual(battle_record(player,current,1),before)
        player[KEY]["runs"]["1"]["status"] = "completed"
        compact_story(player,keep_runs=1)
        self.assertEqual(battle_record(player,current,1),before)
        self.assertEqual(player[KEY]["archivedBattleOutcomes"],{})
        self.assertEqual(before["consecutiveWin"]["value"],3)

    def test_archive_orders_legacy_and_new_runs_after_json_key_sort(self):
        self.play(1, 1, 1)
        player = self.saved()
        saved = player[KEY]
        original = deepcopy(self.story.current(player))
        saved["runs"] = {}
        for rid, fields in (
            ("a-newest", dict(runSequence=2, createdAt=100)),  # Clock moved backward.
            ("b-older", dict(runSequence=1, createdAt=200)),
            ("y-legacy", dict(paidSteps=[{"createdAt": 90}])),
            ("z-legacy", dict(createdAt=95)),
        ):
            run = dict(deepcopy(original), runId=rid, paidSteps=[])
            run.pop("runSequence")
            run.pop("createdAt")
            run.update(fields)
            saved["runs"][rid] = run
        saved["areaRunIds"] = {"1_1": "a-newest"}
        saved["currentRunId"] = "a-newest"
        player = json.loads(_encode(player, player["_revision"] + 1))
        compact_story(player, keep_runs=2)
        self.assertEqual(set(player[KEY]["runs"]), {"a-newest", "b-older"})
        self.assertEqual([summary["runId"] for summary in player[KEY]["runSummaries"]], ["y-legacy", "z-legacy"])
        compact_story(player, keep_runs=1)
        self.assertEqual(set(player[KEY]["runs"]), {"a-newest"})

    def test_saved_area_four_victory_retries_settlement_and_unlocks_area_five(self):
        @contextmanager
        def strict_atomic(*, player_ids):
            with self.atomic(player_ids=player_ids) as unit:
                yield unit
                for player in unit.players.values():
                    _encode(player, player["_revision"] + 1)

        for area in range(1, 4):
            self.play(1, 1, area)
        for _ in range(15):
            response = self.okay(self.execute(1, 1, 4))
            if response["eventInfo"]["eventType"] in (6, 7):
                self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        saved = self.saved()
        self.states.save(json.loads(_encode(saved, saved["_revision"])), self.pid)
        frozen = self.saved()
        run = self.story.current(frozen)
        self.assertEqual(run["status"], "won_unclaimed")
        self.assertIn("active story encounter", failure_message(self, self.execute(1, 1, 1)))
        self.assertIn("trusted completion", failure_message(self, self.execute(1, 1, 5)))
        self.assertEqual(self.saved(), frozen)
        with patch.object(self.story, "atomic", strict_atomic):
            first = self.okay(self.settle(1, 1, 4))
            self.assertTrue(first["reward"]["area"])
            after = self.saved()
            self.assertEqual(self.story.current(after)["status"], "completed")
            self.assertEqual(self.okay(self.settle(1, 1, 4))["reward"], dict(area={}, chapter={}, quest={}))
            self.assertEqual(self.saved(), after)
            self.assertEqual(self.okay(self.execute(1, 1, 5))["executeInfo"]["step"], 1)

    def test_each_campaign_road_battle_credits_original_payment_and_bonus(self):
        self.story.config["scope"]["quests"] = list(range(1,9))
        for q in range(1,9):
            self.predecessors(q,1)
            layout = self.story.policy.layout(1,1,q)
            road_step = next(step for step,row in enumerate(layout["sections"],1)
                             if any(e[1] == 6 for _,e in self.story.policy.candidates(row)))
            for step in range(1,road_step+1):
                if step == road_step:
                    source = layout["sections"][step-1]
                    slot,raw = next((s,e) for s,e in self.story.policy.candidates(source) if e[1] == 6)
                    with patch.object(self.story.policy,"choose",return_value=dict(slot=slot,source=raw,sourceDigest=digest(source))):
                        self.okay(self.execute(q,1,1))
                else:
                    self.okay(self.execute(q,1,1))
            run = self.story.current(self.saved())
            record = self.saved()[KEY]["encounterRecords"][str(run["encounterId"])]
            result = self.okay(self.battle())
            expected = StoryRewards(self.service).select(record["event"]["source"][4],record["seed"],"country01")["reward"]
            self.assertEqual(result["result"]["payment"],expected)
            self.assertEqual(result["log"]["winner"],"attacker")
            before = self.saved()
            self.assertEqual(self.battle(run["encounterId"]),result)
            self.assertEqual(self.saved(),before)

    def test_unclaimed_historical_components_prevent_any_run_compression(self):
        self.play(1,1,1)
        player = self.saved()
        saved = player[KEY]
        run = self.story.current(player)
        # Even an inconsistent old full flag cannot erase explicit deferred D.
        player[LEDGER]["first:1:1:1"]["components"]["D"]["issued"] = False
        for index in range(4):
            clone = dict(deepcopy(run),runId=f"old-{index}")
            saved["runs"][clone["runId"]] = clone
        before = deepcopy(player)
        compact_story(player,keep_runs=1)
        self.assertEqual(player,before)


class PatrolCompatibilityCatalog(CampaignCatalog):
    def __init__(self):
        super().__init__()
        pack = json.loads((ROOT / "config/story-patrol-ch3-5-dialogue.json").read_text(encoding="utf-8"))
        self.rows["quest_1_0001"] = {**RewardCatalog().rows["quest_1_0001"], **pack["audit"]["sections"]}
        # Documented bundle consumption fields: story-stage24b-trophies report,
        # lines 11..23. Synthetic stat definitions only support unit delivery;
        # this does not claim to recover the original six card definitions.
        category = "storyQuestClearTimes"
        self.rows.setdefault("trophy_setting", {})[category] = dict(id=category,maxLevel=6,access="mypage")
        items = ("item01_0162601","item01_0163101","item01_0162701","item01_0162801","item01_0162901","item01_0163001")
        for index,(amount,item) in enumerate(zip((1,5,10,15,20,30),items),1):
            identity, reward = f"{category}_{index:03}", f"reward06_{category}_{index:03}"
            self.rows.setdefault("mypage_trophy", {})[identity] = dict(id=identity,category=category,clearAmount=amount,clearReward=reward)
            self.rows.setdefault("reward06_trophy", {})[reward] = dict(id=reward,group1="A",ratio1min=100,ratio1max=100,
                itemId1=item,count1min=1,count1max=1)
            base = f"fixture_story_trophy_{index}"
            self.rows["item01"][item] = dict(id=item,enable=True,category="character",parameterId=base)
            self.rows["character"][base] = dict(id=base,atk=1,**{"def":1,"int":1})


class StoryStage32PatrolCompatibilityTests(patrol31.StoryStage31Patrol35Tests):
    """Run the exact PR161 eight patrol regressions from committed bundle rows."""
    __unittest_skip__ = False
    catalog_type = PatrolCompatibilityCatalog
