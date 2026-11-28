"""Neutral story projection and real-table/build_registry trophy acceptance.

Set ONI_STORY_S24B_TABLE_DIR to an existing PC table directory for the read-only
production-table suite. All player writes stay in MemoryState, never MySQL.
"""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
import os
from pathlib import Path
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.business.account_progress_trophies import AccountProgressTrophies
from app.business.gameplay import GameplayService
from app.business.mission_validation import _measure, completed as mission_completed
from app.business.social_inbox_services import SocialInboxServices
from app.business.story_completion_facts import (
    KEY, PROOF_VERSION, STORY_LEDGER, area_clear_facts, episode_facts, story_quest_clear_times,
)
from app.business.story_quest import StoryQuest
from app.main import build_registry
from app.tables import TableCatalog
from tests.test_story_playtest_a_fixes import PlaytestAHarness
from tests.test_audit_batch1_errors_missions import assert_failure
from tools.gameplay_smoke import MemorySessions, MemoryState

CATEGORY = "storyQuestClearTimes"
THRESHOLDS = (1, 5, 10, 15, 20, 30)
ITEMS = ("item01_0162601", "item01_0163101", "item01_0162701",
         "item01_0162801", "item01_0162901", "item01_0163001")


def committed_event(run_id, area=1, kind="areaFirstClear", chapter=1):
    return dict(type=kind, quest=1, chapter=chapter, area=area, runId=run_id, createdAt=1234)


def area_fact(run_id, **changes):
    return dict(eventId="ordinary:" + run_id, proofVersion=PROOF_VERSION, source="ordinary_story",
                unit="area", quest=1, chapter=1, area=1, runId=run_id, receiptId="clear:" + run_id,
                **changes)


class StoryCompletionProjectionTest(unittest.TestCase):
    def test_polluted_patrol_flags_and_unsettled_runs_have_no_authority(self):
        player = dict(patrolStoryV1={"complete": True, "clearCount": 999, "completions": {"1_1": True}},
            storyQuestClearTimes=999, counters={CATEGORY: 999},
            adventureV1={"quests": {"quest_1_0001": {"completeFlags": {"chapter1": 1}}}},
            **{STORY_LEDGER: dict(schemaVersion=2, runs={"x": dict(runId="x", quest=1, chapter=1,
                area=1, status="won_unclaimed", winner="attacker", step=15)})})
        before = deepcopy(player)
        self.assertEqual(story_quest_clear_times(player), 0)
        self.assertEqual(player, before)

    def test_first_receipt_backfill_events_and_explicit_fact_deduplicate_by_run(self):
        fact = area_fact("first")
        player = {KEY: dict(schemaVersion=1, events={fact["eventId"]: fact}), STORY_LEDGER: dict(
            schemaVersion=2, firstClear=dict(runId="first", issuedId="story-mvp:first"),
            completions={"1_1": dict(runId="first", issuedId="first:1:1:1", issued=True, sourceDigest="d")},
            events=[committed_event("first"), committed_event("first")])}
        before = deepcopy(player)
        self.assertEqual(area_clear_facts(player), [dict(quest=1, chapter=1, area=1, runId="first")])
        self.assertEqual(player, before)
        player[STORY_LEDGER]["events"].extend(committed_event(str(n), kind="areaRepeatClear") for n in range(29))
        self.assertEqual(story_quest_clear_times(player), 30)

    def test_stage21_deferred_receipts_survive_without_rewards_or_reissuing(self):
        for schema in (1, 2):
            player = {STORY_LEDGER: dict(schemaVersion=schema, firstClear=dict(runId="a", issuedId="story-mvp:a"),
                completions={"1_1": dict(runId="a", issuedId="story-mvp:a"), "1_2": dict(
                    runId="b", issuedId="story-complete:b", reward={}, originalFullRewardIssued=False)})}
            before = deepcopy(player)
            self.assertEqual(story_quest_clear_times(player), 2)
            self.assertEqual(player, before)

    def test_tutorial_and_episode_facts_keep_their_units_and_original_mission_meaning(self):
        events = {}
        for source, quest, run in (("tutorial_q0", 0, "t"), ("ordinary_story", 1, "o")):
            fact = dict(eventId=run, proofVersion=PROOF_VERSION, source=source, unit="episode",
                        quest=quest, chapter=1, area=1, runId=run, receiptId="settled:" + run)
            events[run] = fact
        player = {KEY: dict(schemaVersion=1, events=events)}
        before = deepcopy(player)
        self.assertEqual(len(episode_facts(player, 0, 1)), 1)
        self.assertEqual(len(episode_facts(player, 1, 1)), 1)
        self.assertEqual(story_quest_clear_times(player), 0)
        self.assertEqual(_measure(player, {}, {}, "storyQuestClear", "1", "1", "1", "mission"), 1)
        self.assertEqual(player, before)

    def test_thirty_area_runs_do_not_create_an_episode_or_finish_its_mission(self):
        player = {STORY_LEDGER: dict(schemaVersion=2, events=[committed_event(str(i),
            area=i % 9 + 1, kind="areaRepeatClear") for i in range(30)])}
        before = deepcopy(player)
        self.assertEqual(story_quest_clear_times(player), 30)
        self.assertEqual(episode_facts(player, 1, 1), [])
        self.assertEqual(_measure(player, {}, {}, "storyQuestClear", "1", "1", "1", "po_mission_00304"), 0)
        self.assertEqual(player, before)

    def test_malformed_or_contradictory_witnesses_are_ignored_without_crashing(self):
        for bad in (None, [], 1, "bad", dict(schemaVersion=True), dict(schemaVersion=999)):
            with self.subTest(bad=bad):
                self.assertEqual(story_quest_clear_times({KEY: bad, STORY_LEDGER: bad}), 0)
        player = {STORY_LEDGER: dict(schemaVersion=2, events=[None, 1,
            committed_event("conflict", area=1), committed_event("conflict", area=2),
            committed_event("pending"), committed_event("bool", area=True),
            committed_event("valid", area=2), dict(type="chapterClear", runId="episode")],
            runs={"pending": dict(runId="pending", quest=1, chapter=1, area=1, status="won_unclaimed")}),
            KEY: dict(schemaVersion=1, events={"wrong": area_fact("mismatch")})}
        self.assertEqual(story_quest_clear_times(player), 1)
        fact = area_fact("independent")
        self.assertEqual(story_quest_clear_times({KEY: dict(schemaVersion=1, events={fact["eventId"]: fact}),
            STORY_LEDGER: dict(schemaVersion=999, runs={"independent": None})}), 1)


class StoryS24BReplayProgressTest(PlaytestAHarness):
    def test_consecutive_replays_count_each_settled_run_once_after_step_reset(self):
        # Minimal progress-only fixture; production tier/reward evidence is
        # checked separately by the explicitly enabled original-table suite.
        self.catalog.rows["trophy_setting"] = {
            CATEGORY: dict(id=CATEGORY, maxLevel=6, access="mypage"),
            "randomQuestClearTimes": dict(id="randomQuestClearTimes", maxLevel=0, access="mypage"),
        }
        self.catalog.rows["mypage_trophy"] = {
            f"{CATEGORY}_{index:03}": dict(id=f"{CATEGORY}_{index:03}", category=CATEGORY, clearAmount=amount)
            for index, amount in enumerate(THRESHOLDS, 1)
        }
        self.update(self.service._apply_limits)
        run_ids, first_clear = set(), None
        for count in range(1, 6):
            for _ in range(14):
                self.paid()
            self.paid(7)
            self.assertEqual(story_quest_clear_times(self.saved()), count - 1)
            self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
            self.assertEqual(story_quest_clear_times(self.saved()), count - 1)
            run_id = self.story.current(self.saved())["runId"]
            self.assertNotIn(run_id, run_ids)
            run_ids.add(run_id)
            self.okay(self.query("checkCompleteQuestEx"))
            settled = self.saved()
            self.assertEqual(story_quest_clear_times(settled), count)
            self.assertEqual(AccountProgressTrophies(self.service).score(settled, CATEGORY), count)
            first_clear = first_clear or deepcopy(settled[STORY_LEDGER]["firstClear"])
            self.assertEqual(settled[STORY_LEDGER]["firstClear"], first_clear)
            self.okay(self.query("checkCompleteQuestEx"))
            self.relogin()
            self.assertEqual(self.okay(self.query("getChapterData"))["area1"]["step"], 0)
            self.assertEqual(self.okay(self.query("getQuestProgress"))["story"]["current"]["step"], 0)
            progress = self.okay(self.query("trophy/getTrophyProgress", dict(access="mypage")))
            self.assertEqual(progress[CATEGORY]["status"], "complete")
            self.assertNotIn("randomQuestClearTimes", progress)
            self.assertEqual({fact["runId"] for fact in area_clear_facts(self.saved())}, run_ids)
            self.assertEqual(episode_facts(self.saved(), 1, 1), [])
            self.assertEqual(_measure(self.saved(), {}, {}, "storyQuestClear", "1", "1", "1", "po_mission_00304"), 0)
            self.assertEqual(self.saved(), settled)


class StoryS24BProductionTrophiesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = os.environ.get("ONI_STORY_S24B_TABLE_DIR")
        if not root or not Path(root).is_dir():
            raise unittest.SkipTest("set ONI_STORY_S24B_TABLE_DIR for existing read-only PC tables")
        cls.catalog = TableCatalog(Path(root))

    def setUp(self):
        self.states, self.sessions, self.lock = MemoryState(), MemorySessions(), threading.RLock()
        self.service = GameplayService(catalog=self.catalog, load_state=self.states.load,
            save_state=self.states.save, session_store=self.sessions)
        self.story = StoryQuest(self.service, atomic=self.atomic, clock=lambda: 1_800_000_000)
        self.registry = self.mount(self.service)
        self.session, _ = self.service._issue_login("story-s24b-memory")
        self.pid = self.session["playerId"]
        self.okay(self.call("auth/createPlayer", username="story-s24b", countryId="country01",
            navigatorId="navi8000101", colorIndex="color1"))
        self.operation = 0

    def mount(self, service):
        with patch("app.main.GameplayService", return_value=service), patch("app.main.StoryQuest", return_value=self.story):
            return build_registry()

    @contextmanager
    def atomic(self, *, player_ids):
        with self.lock:
            before = {pid: self.states.load(pid) for pid in player_ids}
            unit = SimpleNamespace(players=deepcopy(before))
            yield unit
            for pid, player in unit.players.items():
                if before[pid] != player:
                    self.states.save(player, pid)

    def call(self, api, **params):
        status, result = self.registry.dispatch(api, params, self.session)
        self.assertEqual(status, 200, result)
        return result

    def okay(self, result):
        self.assertNotIn("errorReason", result, result)
        self.assertIsNot(result.get("succeeded"), False, result)
        return result

    def refused(self, result, code="business_rejected"):
        assert_failure(self, result)
        self.assertIs(result.get("recoverable"), True, result)
        self.assertEqual(result["errorCode"], code, result)
        return result["message"]

    def saved(self):
        return self.states.load(self.pid)

    def score_fixture(self, count):
        player = self.saved()
        player[STORY_LEDGER] = dict(schemaVersion=2, events=[committed_event(str(n), kind="areaRepeatClear")
            for n in range(count)])
        self.states.save(player, self.pid)

    def progress(self):
        return self.okay(self.call("trophy/getTrophyProgress", access="mypage"))

    def claim(self, tier=1, operation=None, **extra):
        return self.call("trophy/completeTrophy", **dict(access="mypage", category=CATEGORY,
            tierId=f"{CATEGORY}_{tier:03}", operationId=operation or f"{tier:032x}", **extra))

    def test_production_catalog_exact_six_tiers_and_disabled_dream(self):
        settings = self.catalog.load("trophy_setting")
        self.assertEqual(settings[CATEGORY]["maxLevel"], 6)
        self.assertEqual(settings["randomQuestClearTimes"]["maxLevel"], 0)
        self.assertNotIn("randomQuestClearTimes", self.progress())
        names = {entry.root_key for entry in self.catalog.entries}
        self.assertNotIn("trophyDetail", names)
        trophies = AccountProgressTrophies(self.service)
        rows = trophies.rules(CATEGORY)
        self.assertEqual(tuple(row["clearAmount"] for row in rows), THRESHOLDS)
        self.assertEqual([trophies.reward(row) for row in rows], [{item: 1} for item in ITEMS])
        before = self.saved()
        self.refused(self.call("trophy/completeTrophy", access="mypage",
            category="randomQuestClearTimes", tierId="randomQuestClearTimes_001", operationId="a"*32))
        self.assertEqual(self.saved(), before)

    def test_actual_thirty_settled_runs_unlock_all_six_awards_without_episode_mission(self):
        self.assertEqual(self.progress()[CATEGORY], dict(level=1., status="accept", window=0.))
        self.refused(self.claim(count=30, status="complete"))
        player = self.saved()
        player["missions"]["12"] = "A"
        player["actionPoints"]["missionPoint"].update(point=5000, maxPoint=5000, confirmTime=0)
        for card in player["characters"].values():
            card.update(atk=1_000_000, **{"def": 1_000_000, "int": 1_000_000}, skills={})
        self.states.save(player, self.pid)
        params = dict(questType="story", questId=1, chapterId=1, areaId=1)
        claims = []
        for count in range(1, 31):
            for step in range(self.story.policy.layout(1, 1)["steps"]):
                self.operation += 1
                result = self.okay(self.call("quest/executeQuestEx", **params, expectedStep=step,
                    operationId=f"{self.operation + 1000:032x}"))
                if result["eventInfo"]["eventType"] in (6, 7):
                    run = StoryQuest.current(self.saved())
                    self.okay(self.call("battle/executeBattle", battleInformation=dict(battleType="QUEST_BATTLE",
                        questType="story", encountId=run["encounterId"], deckIndex=dict(attacker=0, defender=0))))
            # Victory before settlement cannot qualify; reads cannot stamp facts.
            self.assertEqual(story_quest_clear_times(self.saved()), count - 1)
            self.okay(self.call("quest/checkCompleteQuestEx", **params))
            self.assertEqual(story_quest_clear_times(self.saved()), count)
            self.okay(self.call("quest/checkCompleteQuestEx", **params))
            self.assertEqual(story_quest_clear_times(self.saved()), count)
            row = self.progress()[CATEGORY]
            if count in THRESHOLDS:
                tier = THRESHOLDS.index(count) + 1
                self.assertEqual(row["status"], "complete")
                before = self.saved()
                result = self.okay(self.claim(tier))
                self.assertEqual(result["rewards"], {ITEMS[tier-1]: 1.})
                self.assertEqual(len(self.saved()["characters"]) - len(before["characters"]), 1)
                claims.append(result)
                after = self.saved()
                self.okay(self.claim(tier))
                self.refused(self.claim(tier, operation="f"*31+str(tier)))
                self.assertEqual(self.saved(), after)
            else:
                self.assertEqual(row["status"], "accept")
        self.assertEqual(self.progress()[CATEGORY]["status"], "lock")
        player = self.saved()
        self.assertEqual(len(player["accountProgress"]["trophyClaims"]), 6)
        self.assertEqual(episode_facts(player, 1, 1), [])
        row = self.catalog.load("politicMission")["po_mission_00304"]
        self.assertFalse(mission_completed(player, {"po_mission_00304": row}, {}, "po_mission_00304"))
        area_facts = area_clear_facts(player)
        self.assertEqual(len({fact["runId"] for fact in area_facts}), 30)
        self.assertEqual({(fact["quest"], fact["chapter"], fact["area"]) for fact in area_facts}, {(1, 1, 1)})
        # Delayed receipt uses current lock/absolute inventory, never old progress.
        self.assertEqual(self.claim(1)["progress"][CATEGORY]["status"], "lock")
        self.assertEqual(len(claims), 6)

    def test_capacity_overflow_is_one_claimable_parcel_and_replay_never_duplicates(self):
        self.score_fixture(1)
        before = self.saved()
        with patch.object(self.service, "_possession_limits", return_value={"character": {"result": len(before["characters"])}}):
            result = self.okay(self.claim())
        self.assertEqual(result["toInBox"], {ITEMS[0]: 1.})
        self.assertEqual(self.saved()["characters"], before["characters"])
        after = self.saved()
        self.okay(self.claim())
        self.assertEqual(self.saved(), after)
        pending = SocialInboxServices.ledger(after)["pending"]
        self.assertEqual(len(pending), 1)
        reply = self.okay(self.call("inbox/resolveParcels", responses={next(iter(pending)): "accept"}))
        self.assertFalse(reply["failed"])
        self.assertEqual(len(self.saved()["characters"]) - len(before["characters"]), 1)

    def test_polluted_old_save_has_no_award_and_read_projection_is_lossless(self):
        player = self.saved()
        player["patrolStoryV1"] = dict(complete=True, clearCount=999, completions={"1_1": True})
        player["adventureV1"] = {"quests": {"quest_1_0001": {"completeFlags": {"chapter1": 1}}}}
        self.states.save(player, self.pid)
        self.progress()  # Allow existing generic player normalization before snapshot.
        before = self.saved()
        self.assertEqual(self.progress()[CATEGORY]["status"], "accept")
        self.refused(self.claim(count=999, status="complete"))
        self.assertEqual(self.saved(), before)

    def test_real_episode_mission_rpc_rechecks_cached_flags_after_thirty_area_clears(self):
        self.score_fixture(30)
        rows = self.catalog.load("politicMission")
        player = self.saved()
        for code, letter, status in (("po_mission_00013", "C", "closed"), ("po_mission_00304", "A", "accepted")):
            player["missions"][str(rows[code]["index"])] = letter
            player["missionProgress"][code] = dict(state=status, timestamp=1_800_000_000)
        player.setdefault("missionChecks", {})["po_mission_00304"] = [1]
        self.states.save(player, self.pid)
        self.progress()
        before = self.saved()
        result = self.call("politic/mission/changeState", missionIds=["po_mission_00304"], states=["finished"])
        self.assertIn("not satisfied", self.refused(result))
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.progress()[CATEGORY]["status"], "complete")

    def test_concurrent_intents_reward_one_tier_once_and_bind_receipt_identity(self):
        self.score_fixture(30)
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda i: self.claim(operation=f"{i + 100:032x}"), range(18)))
        self.assertEqual(sum(bool(r.get("succeeded")) for r in results), 1)
        player = self.saved()
        self.assertEqual(len(player["accountProgress"]["trophyClaims"]), 1)
        op = next(iter(player["accountProgress"]["trophyOperationsV1"]))
        before = self.saved()
        self.okay(self.claim(operation=op))
        self.refused(self.claim(2, operation=op))
        self.assertEqual(self.saved(), before)

    def test_cas_failure_rolls_back_and_two_services_have_only_one_commit(self):
        self.score_fixture(1)
        self.progress()
        before = self.saved()
        with patch.object(self.service, "_save", side_effect=state.StateConflictError("injected conflict")):
            self.refused(self.claim(), code="state_conflict")
        self.assertEqual(self.saved(), before)
        rows = {self.pid: dict(deepcopy(before), _revision=0)}
        lock, gate = threading.Lock(), threading.Barrier(2)

        def load(pid):
            with lock:
                result = deepcopy(rows[pid])
            gate.wait(timeout=10)
            return result

        def save(player, pid):
            with lock:
                if player.get("_revision", 0) != rows[pid]["_revision"]:
                    raise state.StateConflictError("CAS conflict")
                rows[pid] = dict(deepcopy(player), _revision=rows[pid]["_revision"] + 1)

        registries = [self.mount(GameplayService(catalog=self.catalog, load_state=load,
            save_state=save, session_store=self.sessions)) for _ in range(2)]
        params = dict(access="mypage", category=CATEGORY, tierId=CATEGORY + "_001", operationId="1"*32)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda registry: registry.dispatch("trophy/completeTrophy", params, self.session)[1], registries))
        self.assertEqual(sum(bool(r.get("succeeded")) for r in results), 1)
        self.assertEqual(rows[self.pid]["_revision"], 1)
        self.assertEqual(len(rows[self.pid]["accountProgress"]["trophyClaims"]), 1)
        self.assertEqual(len(rows[self.pid]["characters"]) - len(before["characters"]), 1)
