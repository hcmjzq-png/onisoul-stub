"""Episode mission regressions: original rows, real RPCs, MemoryState only.

No client, listener, runtime server or database is opened or changed. Optional
ONISOUL_REAL_TABLE_DIR verifies the complete audit against existing PC tables.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.business.mission_validation import _measure
from app.business.story_completion_facts import (
    KEY as FACTS, PROOF_VERSION, episode_complete, episode_facts,
    record_ordinary_episode, story_quest_clear_times,
)
from app.business.story_quest import KEY, QUEST, StoryQuest
from app.business.story_rewards import LEDGER
from app.main import build_registry
from app.tables import TableCatalog
from tests.test_audit_batch1_errors_missions import failure_message
from tests.test_story_quest_mvp import PARAMS, StoryHarness
from tests import test_story_stage21 as stage21
from tests.test_story_stage22 import RewardCatalog

FIXTURE = Path(__file__).parent / "fixtures/story_episode_missions"
ORIGINAL = json.loads((FIXTURE / "original-rows.json").read_bytes())
AUDIT = json.loads((FIXTURE / "source-proof.json").read_bytes())["audit"]


def historical_areas(player, chapter=1, areas=range(1, 11)):
    """Actual historical settlement format; no flags or invented legacy IDs."""
    saved = StoryQuest.ledger(player)
    for area in areas:
        run_id = f"historical-{chapter}-{area}"
        receipt = dict(runId=run_id, issuedId="story-complete:" + run_id,
                       reward={}, toInbox={}, originalFullRewardIssued=False)
        saved["completions"][f"{chapter}_{area}"] = receipt
        if (chapter, area) == (1, 1):
            saved["firstClear"] = deepcopy(receipt)


def explicit_area(quest, chapter, area):
    run_id = f"q{quest}-c{chapter}-a{area}"
    return dict(eventId=run_id, proofVersion=PROOF_VERSION, source="ordinary_story", unit="area",
                quest=quest, chapter=chapter, area=area, runId=run_id, receiptId="clear:" + run_id)


def measure(player, quest=1, chapter=1, target="10"):
    return _measure(player, {}, {}, "storyQuestClear", str(quest), str(chapter), target, "episode-test")


class EpisodeProofTests(unittest.TestCase):
    def test_all_five_episodes_and_historical_schemas_share_flags_and_measurement(self):
        story = StoryQuest(SimpleNamespace(load_state=lambda _: {}))
        for schema in (1, 2):
            player = {}
            for chapter in range(1, 6):
                historical_areas(player, chapter)
            player[KEY]["schemaVersion"] = schema
            before = deepcopy(player)
            flags = story.read("getQuestCompleteFlags", player, PARAMS, lambda: {})[QUEST]
            self.assertEqual(player, before)  # No fact stamping on reads.
            for chapter in range(1, 6):
                self.assertEqual(flags[f"chapter{chapter}"], 1.)
                self.assertEqual(measure(player, 1, chapter), 1)
                first = record_ordinary_episode(player, 1, chapter, 1234)
                self.assertEqual(set(first["areaRunIds"]), {str(a) for a in range(1, 11)})
                self.assertEqual(record_ordinary_episode(player, 1, chapter, 9999), first)
                self.assertEqual(len(episode_facts(player, 1, chapter)), 1)
            self.assertEqual(story_quest_clear_times(player), 50)
            self.assertNotIn(LEDGER, player)

    def test_tutorial_proof_never_becomes_an_ordinary_episode(self):
        fact = dict(eventId="tutorial", proofVersion=PROOF_VERSION, source="tutorial_q0", unit="episode",
                    quest=0, chapter=1, runId="tutorial", receiptId="tutorial:q0:first")
        player = {FACTS: dict(schemaVersion=1, events={"tutorial": fact})}
        before = deepcopy(player)
        self.assertEqual(measure(player, 0), 1)
        self.assertEqual(measure(player), 0)
        self.assertIsNone(record_ordinary_episode(player, 1, 1, 1234))
        self.assertIsNone(record_ordinary_episode(player, 0, 1, 1234))
        self.assertEqual(story_quest_clear_times(player), 0)
        self.assertEqual(player, before)

    def test_wrong_location_conflicting_runs_and_unsettled_victories_cannot_fill_missing_area(self):
        for fault in ("wrong-episode", "wrong-quest", "conflicting-run", "unsettled", "no-witness", "bad-receipt"):
            with self.subTest(fault=fault):
                player = {}
                historical_areas(player, areas=range(1, 10))
                if fault == "wrong-episode":
                    historical_areas(player, chapter=2, areas=(10,))
                elif fault == "wrong-quest":
                    fact = explicit_area(2, 1, 10)
                    player[FACTS] = dict(schemaVersion=1, events={fact["eventId"]: fact})
                elif fault == "conflicting-run":
                    player[KEY]["completions"]["1_10"] = deepcopy(player[KEY]["completions"]["1_9"])
                else:
                    historical_areas(player, areas=(10,))
                    if fault == "unsettled":
                        player[KEY]["runs"]["historical-1-10"] = dict(runId="historical-1-10", quest=1,
                            chapter=1, area=10, status="won_unclaimed", winner="attacker")
                    elif fault == "no-witness":
                        player[KEY]["completions"].pop("1_10")
                        player[KEY]["runs"]["victory"] = dict(runId="victory", quest=1,
                            chapter=1, area=10, status="completed", winner="attacker")
                    else:
                        player[KEY]["completions"]["1_10"]["issuedId"] = "legacy:10"
                before = deepcopy(player)
                self.assertFalse(episode_complete(player, 1, 1))
                self.assertEqual(measure(player), 0)
                self.assertIsNone(record_ordinary_episode(player, 1, 1, 1234))
                self.assertEqual(player, before)

    def test_permanent_fact_survives_compaction_and_preserves_original_provenance(self):
        player = {}
        historical_areas(player)
        fact = record_ordinary_episode(player, 1, 1, 1234)
        player.pop(KEY)
        before = deepcopy(player)
        self.assertTrue(episode_complete(player, 1, 1))
        self.assertEqual(record_ordinary_episode(player, 1, 1, 9999), fact)
        self.assertEqual(player, before)
        self.assertEqual(story_quest_clear_times(player), 0)

    def test_fact_identity_conflict_does_not_overwrite_existing_event(self):
        player = {}
        historical_areas(player)
        identity = "ordinary_story:episode:1:1"
        player[FACTS] = dict(schemaVersion=1, events={identity: {"unrelated": True}})
        before = deepcopy(player)
        with self.assertRaisesRegex(ValueError, "identity conflict"):
            record_ordinary_episode(player, 1, 1, 1234)
        self.assertEqual(player, before)

    def test_all_original_story_mission_locations_use_the_same_generic_predicate(self):
        self.assertEqual(len(AUDIT), 43)
        patrol = [(code, int(level)) for code, _, grade, level, _, _ in AUDIT if grade == "1"]
        self.assertEqual(patrol, [("po_mission_00304", 1), ("po_mission_00305", 5)])
        for code, _, grade, level, target, _ in AUDIT:
            if grade == "any":
                continue  # Original tutorial quest0 is tested separately.
            quest, chapter = int(grade), int(level)
            with self.subTest(code=code):
                facts = [explicit_area(quest, chapter, area) for area in range(1, 11)]
                player = {FACTS: dict(schemaVersion=1, events={f["eventId"]: f for f in facts[:-1]})}
                self.assertEqual(measure(player, quest, chapter, target), 0)
                player[FACTS]["events"][facts[-1]["eventId"]] = facts[-1]
                self.assertEqual(measure(player, quest, chapter, target), 1)
                self.assertTrue(record_ordinary_episode(player, quest, chapter, 1234))
                self.assertEqual(story_quest_clear_times(player), 10)

    @unittest.skipUnless(os.environ.get("ONISOUL_REAL_TABLE_DIR"), "set ONISOUL_REAL_TABLE_DIR for read-only original audit")
    def test_audit_and_regression_rows_match_all_original_table_conditions(self):
        rows = TableCatalog(os.environ["ONISOUL_REAL_TABLE_DIR"]).load("politicMission")
        actual = [[code, group, grade, level, target, row["bootCheckFunc"]]
            for code, row in rows.items() for group in range(1, 4)
            for kind, grade, level, target in zip(*(row.get(f"{field}{group}") or [] for field in
                ("conditionTypes", "conditionGrades", "conditionLevels", "conditionTargets")))
            if kind == "storyQuestClear"]
        self.assertEqual(actual, AUDIT)
        for code, row in ORIGINAL["politicMission"].items():
            self.assertEqual(rows[code], row)


class EpisodeCatalog(RewardCatalog):
    def __init__(self):
        super().__init__()
        for table, rows in ORIGINAL.items():
            self.rows[table] = {**self.rows.get(table, {}), **deepcopy(rows)}


class StoryEpisodeMissionTests(StoryHarness):
    stage1 = False
    catalog_type = staticmethod(lambda: TableCatalog(os.environ["ONISOUL_REAL_TABLE_DIR"])
        if os.environ.get("ONISOUL_REAL_TABLE_DIR") else EpisodeCatalog())
    execute = stage21.StoryStage21Tests.execute
    play_area = stage21.StoryStage21Tests.play_area
    settle = stage21.StoryStage21Tests.settle

    def setUp(self):
        super().setUp()
        self.operation = 1000
        self.update(lambda p: (p["actionPoints"]["missionPoint"].update(point=5000, maxPoint=5000),
            [c.update(atk=1_000_000, **{"def": 1_000_000, "int": 1_000_000}, skills={})
             for c in p["characters"].values()]))
        with patch("app.main.GameplayService", return_value=self.service), patch("app.main.StoryQuest", return_value=self.story):
            self.registry = build_registry()

    def prepare_mission(self, code="po_mission_00304", status="accepted"):
        rows = self.service.missions.rows()
        def prepare(player):
            for prerequisite in rows[code]["bootCheckData"]:
                player["missions"][str(rows[prerequisite]["index"])] = "C"
                player["missionProgress"][prerequisite] = dict(state="closed", timestamp=self.now)
            player["missions"][str(rows[code]["index"])] = {"accepted": "A", "opened": "O", "locked": "L"}[status]
            player["missionProgress"][code] = dict(state=status, timestamp=self.now)
            player.setdefault("missionChecks", {})[code] = [1]  # Must recheck old sticky caches.
        self.update(prepare)

    def change(self, status, code="po_mission_00304", **extra):
        return self.query("politic/mission/changeState", dict(missionIds=[code], states=[status], **extra))

    def play_episode(self, chapter):
        for area in range(1, 11):
            self.play_area(chapter, area)
            result = self.okay(self.settle(chapter, area))
            self.assertEqual(bool(result["reward"]["chapter"]), area == 10)
            self.assertEqual(bool(episode_facts(self.saved(), 1, chapter)), area == 10)

    def claim_once(self, code="po_mission_00304"):
        before = self.saved()
        self.okay(self.change("finished", code))
        self.assertEqual(self.saved()["resources"], before["resources"])
        self.assertEqual(self.saved().get(LEDGER), before.get(LEDGER))
        result = self.okay(self.change("closed", code))
        expected = self.service._mission_reward_items(code, "country01")
        self.assertEqual(result["reward"], expected)
        self.assertEqual(self.saved()["missionRewards"][code]["items"], expected)
        self.assertEqual(result["mission"][code]["state"], "closed")
        after = self.saved()
        retry = self.okay(self.change("closed", code))
        self.assertEqual(retry["reward"], {})
        self.assertEqual(retry["mission"][code]["reward"], {})
        for key in ("resources", "entity", "characters", "missionRewards", "socialInbox", FACTS, LEDGER):
            self.assertEqual(self.saved().get(key), after.get(key))

    def test_normal_first_episode_stamps_fact_and_mission_finishes_and_pays_once(self):
        self.prepare_mission()
        self.play_episode(1)
        self.assertEqual(self.query("getQuestCompleteFlags")[QUEST]["chapter1"], 1.)
        self.assertEqual(story_quest_clear_times(self.saved()), 10)
        fact = deepcopy(episode_facts(self.saved(), 1, 1))
        self.claim_once()
        self.okay(self.settle(1, 10))
        self.assertEqual(episode_facts(self.saved(), 1, 1), fact)
        self.assertEqual(story_quest_clear_times(self.saved()), 10)

    @unittest.skipUnless(os.environ.get("ONISOUL_REAL_TABLE_DIR"), "set ONISOUL_REAL_TABLE_DIR for original fifth episode")
    def test_normal_fifth_episode_uses_original_mission305_without_special_cases(self):
        for chapter in range(1, 5):
            self.update(lambda p, c=chapter: historical_areas(p, c))
        self.prepare_mission("po_mission_00305")
        self.play_episode(5)
        self.assertEqual(self.query("getQuestCompleteFlags")[QUEST]["chapter5"], 1.)
        self.claim_once("po_mission_00305")
        self.assertEqual(story_quest_clear_times(self.saved()), 50)

    def test_exact_old_save_with_paid_episode_award_recovers_on_first_automatic_finish(self):
        self.play_episode(1)
        self.prepare_mission()
        self.update(lambda p: p.pop(FACTS))  # Reproduce the pre-fix production save.
        before = self.saved()
        self.assertTrue(before[LEDGER]["chapter:1:1"]["issued"])
        self.assertEqual(self.query("getQuestCompleteFlags")[QUEST]["chapter1"], 1.)
        self.assertEqual(self.saved(), before)
        with patch("app.business.story_rewards.StoryRewards.issue", side_effect=AssertionError("must not reissue story rewards")):
            self.claim_once()
        self.assertEqual(len(episode_facts(self.saved(), 1, 1)), 1)
        self.assertEqual(self.saved()[LEDGER], before[LEDGER])
        self.assertEqual(story_quest_clear_times(self.saved()), 10)

    def test_incomplete_tutorial_repeated_area_and_forged_flags_remain_rejected(self):
        baseline = self.saved()
        for fault in ("tutorial", "nine-areas", "ten-replays", "forged-flags", "fake-receipts"):
            with self.subTest(fault=fault):
                self.states.save(baseline, self.pid)
                self.prepare_mission()
                def contaminate(player):
                    player["adventureV1"] = {"quests": {QUEST: {"completeFlags": {"chapter1": 1.}}}}
                    if fault == "tutorial":
                        fact = dict(eventId="tutorial", proofVersion=PROOF_VERSION, source="tutorial_q0",
                                    unit="episode", quest=0, chapter=1, runId="tutorial")
                        player[FACTS] = dict(schemaVersion=1, events={"tutorial": fact})
                    elif fault == "nine-areas":
                        historical_areas(player, areas=range(1, 10))
                    elif fault == "ten-replays":
                        StoryQuest.ledger(player)["events"] = [dict(type="areaRepeatClear", quest=1,
                            chapter=1, area=1, runId=f"repeat-{n}") for n in range(10)]
                    elif fault == "fake-receipts":
                        saved = StoryQuest.ledger(player)
                        saved["firstClear"] = {"issuedId": "fake"}
                        saved["completions"] = {f"1_{a}": {"issuedId": "fake"} for a in range(1, 11)}
                self.update(contaminate)
                before = self.saved()
                self.assertEqual(self.query("getQuestCompleteFlags")[QUEST]["chapter1"], 0.)
                self.assertEqual(self.query("getChapterData")["complete"], 0.)
                for target in ("finished", "closed"):
                    result = self.change(target, completeFlags={"chapter1": 1}, work1=10, finished=True)
                    self.assertIn("not satisfied", failure_message(self, result))
                    self.assertEqual(self.saved(), before)
                self.assertFalse(episode_facts(self.saved(), 1, 1))

    def test_failed_batch_reward_or_cas_cannot_leave_a_recovered_fact_or_pay_reward(self):
        self.update(historical_areas)
        self.prepare_mission()
        before = self.saved()
        result = self.query("politic/mission/changeState", dict(
            missionIds=["po_mission_00304", "unknown"], states=["finished", "finished"]))
        self.assertIn("unknown", failure_message(self, result))
        self.assertEqual(self.saved(), before)
        with patch.object(self.service, "_mission_reward", side_effect=ValueError("injected reward failure")):
            self.assertIn("reward failure", failure_message(self, self.change("closed")))
        self.assertEqual(self.saved(), before)
        with patch.object(self.service, "_save", side_effect=state.StateConflictError("injected CAS")):
            self.assertIn("concurrently", failure_message(self, self.change("finished")))
        self.assertEqual(self.saved(), before)
        self.claim_once()

    def test_locked_or_unmet_prerequisite_cannot_stamp_fact_even_with_ten_trusted_areas(self):
        self.update(historical_areas)
        self.prepare_mission(status="locked")
        before = self.saved()
        self.assertIn("not satisfied", failure_message(self, self.change("finished")))
        self.assertEqual(self.saved(), before)
        self.prepare_mission()
        self.update(lambda p: p["missions"].update({"13": "A"}))
        before = self.saved()
        self.assertIn("prerequisites", failure_message(self, self.change("finished")))
        self.assertEqual(self.saved(), before)

    def test_opened_auto_finish_and_concurrent_close_preserve_one_fact_and_one_reward(self):
        self.update(historical_areas)
        self.prepare_mission(status="opened")
        self.okay(self.change("finished"))
        fact = deepcopy(self.saved()[FACTS])
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.change("closed"), range(8)))
        self.assertTrue(all(result["succeeded"] for result in results))
        self.assertEqual(sum(bool(result["reward"]) for result in results), 1)
        self.assertEqual(self.saved()[FACTS], fact)
        self.assertEqual(story_quest_clear_times(self.saved()), 10)

    def test_final_settlement_cas_failure_rolls_back_episode_fact_and_award_together(self):
        self.update(lambda p: historical_areas(p, areas=range(1, 10)))
        self.play_area(1, 10)
        before = self.saved()
        self.fail_commit = True
        self.assertIn("CAS", failure_message(self, self.settle(1, 10)))
        self.assertEqual(self.saved(), before)
        self.fail_commit = False
        self.okay(self.settle(1, 10))
        self.assertEqual(len(episode_facts(self.saved(), 1, 1)), 1)
        self.assertTrue(self.saved()[LEDGER]["chapter:1:1"]["issued"])


if __name__ == "__main__":
    unittest.main()
