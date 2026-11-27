"""PR127 review: trusted locks, terminal safety, migration, storage and dry-run."""
from tests.test_audit_batch1_errors_missions import failure_message
from copy import deepcopy
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.business.story_policy import StoryPolicy
from app.business.story_quest import KEY, QUEST, POLICY_VERSION, StoryQuest
from app.tables import TableCatalog
from tests.test_story_quest_mvp import PARAMS, REWARDS, StoryHarness, FIXTURES
from tools import story_stage21_preflight as preflight
from tools.audit_story_balance import audit
from tools.verify_story_selection import evaluate_guard


class StoryReviewFixes(StoryHarness):
    stage1 = False

    def test_terminal_mixed_candidates_rejected_and_selector_forces_boss(self):
        row = self.catalog.rows[QUEST]["1_1_15"]
        row["event2"] = [1000000, 1, "script", "none", "none", "none", "none"]
        with self.assertRaisesRegex(ValueError, "only one original terminal Boss"):
            self.story.policy.layout(1, 1)
        for seed in range(20):
            self.assertEqual(self.story.policy.choose(row, str(seed), 15, terminal=True)["source"][1], 7)
        row["event1"] = [0]
        with self.assertRaisesRegex(ValueError, "requires a Boss"):
            self.story.policy.choose(row, "seed", 15, terminal=True)

    def test_v1_pending_save_resumes_battles_and_claims_after_ledger_version_upgrade(self):
        self.story.config = json.loads((Path(__file__).parents[1]/"config/story-quest-mvp.json").read_text(encoding="utf-8"))
        self.advance()
        def legacy(p):
            saved = p[KEY]
            saved.update(schemaVersion=1, policyVersion="story-quest-mvp-stage1-v1")
            saved.pop("encounterRecords")
            saved.pop("completions")
        self.update(legacy)
        original = StoryQuest.current(self.saved())
        self.okay(self.step(15, "f"*32))
        self.assertEqual(StoryQuest.current(self.saved())["encounterId"], original["encounterId"])
        self.assertEqual(self.saved()[KEY]["schemaVersion"], 2)
        self.assertEqual(self.saved()[KEY]["policyVersion"], POLICY_VERSION)
        self.assertEqual(StoryQuest.current(self.saved())["schemaVersion"], 1)
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        self.assertEqual(self.okay(self.query("checkCompleteQuestEx"))["reward"]["area"], REWARDS)
        self.assertEqual(self.query("checkCompleteQuestEx")["reward"], dict(area={}, chapter={}, quest={}))

    def test_tutorial_pending_and_real_story_encounter_are_selected_independently(self):
        # Existing real story history cannot hide the tutorial's owned pending event.
        self.okay(self.step(0))
        self.update(lambda p: p.update(adventureV1=dict(progress=dict(story=dict(
            last=dict(quest=0, chapter=1, area=1, step=5), current=dict(quest=0, chapter=1, area=1, step=5))),
            storyLifecycle=dict(events={"5": dict(status="pending", step=5, encounter=dict(encountId=5))}))))
        for status in ("in_progress", "completed", "pending_battle"):
            self.update(lambda p: StoryQuest.current(p).update(status=status))
            before = self.saved()
            self.assertEqual(self.query("getQuestEncount", {})["story"]["questId"], "quest_1_0000")
            self.assertEqual(self.query("getQuestEncount", dict(questType="story", questId=0))["story"]["step"], 5)
            if status == "pending_battle":
                self.assertEqual(self.query("getQuestEncount", dict(questType="story", questId=1))["story"]["questId"], QUEST)
                self.assertTrue(self.query("getQuestBossPunish")["script"].endswith("_pending"))
            else:
                self.assertNotIn("story", self.query("getQuestEncount", dict(questType="story", questId=1)))
            self.assertEqual(self.query("getQuestProgress", {})["story"]["current"]["quest"], 0)
            self.assertEqual(self.saved(), before)

    def test_single_battle_authority_reduces_large_feed_storage_and_migrates_duplicates(self):
        # A real bounded 100-turn solver feed is a stronger storage regression
        # than a repeated string pretending to be a serialized battle.
        self.story.config = json.loads((Path(__file__).parents[1]/"config/story-quest-mvp.json").read_text(encoding="utf-8"))
        self.update(lambda p: [c.update(atk=1, **{"def": 20000, "int": 20000}, skills={}) for c in p["characters"].values()])
        self.advance()
        feed = self.okay(self.battle())
        saved = self.saved()
        run = StoryQuest.current(saved)
        self.assertNotIn("battle", run)
        receipt = self.story.battle_receipt(saved, run)
        self.assertEqual(receipt["feed"]["log"]["winner"], "defender")
        duplicate = deepcopy(saved)
        StoryQuest.current(duplicate)["battle"] = deepcopy(receipt)
        compact_bytes = len(json.dumps(saved).encode())
        duplicate_bytes = len(json.dumps(duplicate).encode())
        self.assertLess(compact_bytes, duplicate_bytes * .65)
        self.assertEqual(StoryQuest.ledger(duplicate)["encounterRecords"], saved[KEY]["encounterRecords"])
        self.assertNotIn("battle", StoryQuest.current(duplicate))
        self.assertEqual(self.battle(), feed)
        self.assertEqual(self.saved(), saved)

    def test_tutorial_recovery_does_not_require_later_story_unlock(self):
        self.okay(self.step(0))
        def tutorial(player):
            player["missions"].pop("12")
            position = dict(quest=0, chapter=1, area=1, step=5)
            player["adventureV1"] = dict(progress=dict(story=dict(last=position, current=dict(position))),
                storyLifecycle=dict(events={"5": dict(status="pending", step=5, encounter=dict(encountId=5))}))
        self.update(tutorial)
        before = self.saved()
        self.assertEqual(self.okay(self.query("getQuestEncount", {}))["story"]["questId"], "quest_1_0000")
        self.assertEqual(self.okay(self.query("getQuestProgress", {}))["story"]["current"]["quest"], 0)
        self.assertIn("unlock", failure_message(self, self.query("getQuestEncount", dict(questType="story", questId=1))))
        self.assertIn("unlock", failure_message(self, self.step(1, "b"*32)))
        self.assertEqual(self.saved(), before)


class StoryLayoutCacheTests(unittest.TestCase):
    def test_real_catalogue_cache_reuses_layout_and_invalidates_on_file_or_instance_change(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ("quest_1_index", QUEST):
                raw = json.loads((FIXTURES/"story_stage21"/(name+".json")).read_text(encoding="utf-8"))
                (root/(name+".json")).write_text(json.dumps(raw), encoding="utf-8")
            service = SimpleNamespace(catalog=TableCatalog(root))
            policy = StoryPolicy(service)
            with patch.object(policy, "parse_layout", wraps=policy.parse_layout) as parse:
                first = policy.layout(1, 1)
                first["sections"][0]["cost"] = 999
                self.assertEqual(policy.layout(1, 1)["sections"][0]["cost"], 1)
                self.assertEqual(parse.call_count, 1)
                path = root/(QUEST+".json")
                raw = json.loads(path.read_text(encoding="utf-8"))
                raw[QUEST]["1_1_1"]["cost"] = 12
                path.write_text(json.dumps(raw), encoding="utf-8")
                self.assertEqual(policy.layout(1, 1)["sections"][0]["cost"], 12)
                self.assertEqual(parse.call_count, 2)
                service.catalog = TableCatalog(root)
                policy.layout(1, 1)
                self.assertEqual(parse.call_count, 3)


class StoryPreflightSafetyTests(unittest.TestCase):
    def test_live_request_without_second_confirmation_does_not_touch_database(self):
        with TemporaryDirectory() as directory:
            output = Path(directory)/"report.json"
            argv = ["preflight", "--tables", "unused", "--client-source", "unused", "--report", str(output), "--live-local"]
            with patch("sys.argv", argv), patch.object(preflight, "TableCatalog"), patch.object(preflight, "table_check",
                return_value=dict(areas=[], sections=0, monsters=0)), patch.object(preflight, "client_check", return_value={}), patch.object(
                    preflight, "live_check", side_effect=AssertionError("database mutation")) as live, redirect_stdout(StringIO()):
                preflight.main()
                live.assert_not_called()
            self.assertTrue(json.loads(output.read_text())["dryRun"])


class StoryBalanceRegression(StoryHarness):
    stage1 = False

    def test_anonymous_equal_total_squad_without_skills_wins_and_weak_squad_loses(self):
        # Only anonymous aggregate totals are retained from the read-only audit;
        # no owner's IDs, roster, skills or private connection data enter fixtures.
        player = self.saved()
        template = deepcopy(next(iter(player["characters"].values())))
        totals = dict(atk=4301, **{"def": 4523, "int": 5176})
        player["characters"] = {str(i+1): dict(deepcopy(template), skills={}, **{
            stat: amount//5+(amount%5 if i == 0 else 0) for stat, amount in totals.items()}) for i in range(5)}
        player["decks"]["quest"]["0"].update(ids={str(i): str(i+1) for i in range(5)}, equip={}, tactics={})
        before = deepcopy(player)
        report = audit(player, self.catalog, self.story.config)
        self.assertEqual(report["teamSummary"], dict(members=5, baseTotals=totals))
        self.assertTrue(all(case["winner"] == ("attacker" if case["team"] == "real" else "defender") for case in report["cases"]))
        self.assertTrue(all(case["counters"] > 0 for case in report["cases"] if case["team"] == "weak100" or case["monsterHp"] == 40748))
        self.assertEqual(player, before)


class StorySelectionProofTests(unittest.TestCase):
    def test_compiled_client_guards_use_real_completion_and_keep_other_modes(self):
        proof = json.loads((Path(__file__).parents[1]/"docs/analysis/story-stage21-selection-review.json").read_text(encoding="utf-8"))
        for complete in (0.0, 1.0):
            chapter = {"area1": dict(complete=complete, **{f"item{i}": dict(open=1.0) for i in range(1, 5)})}
            self.assertEqual(evaluate_guard(proof["guardInstructions"], (1, 1, chapter, 1, True)), bool(complete))
            self.assertTrue(evaluate_guard(proof["guardInstructions"], (1, 1, chapter, 0, False)))
        for index in range(5):
            for enabled in (True, False):
                self.assertEqual(evaluate_guard(proof["episodeGuardInstructions"], (1, 1, index, enabled)), index < 2 and enabled)
                self.assertEqual(evaluate_guard(proof["guardInstructions"], (2, 1, {}, index, enabled)), enabled)
