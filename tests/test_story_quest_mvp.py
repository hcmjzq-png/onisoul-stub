"""Stage 1 RPC integration on original rows and transactional in-memory storage.

No service, client, database or local runtime is opened by these tests.
"""
from tests.test_audit_batch1_errors_missions import assert_failure, failure_message
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.business.gameplay import GameplayService
from app.business.local_compat.local_quest_debug import DEBUG_FRONT, advance_patrol_step
from app.business.local_compat.local_state_debug import LocalStateDebug
from app.business.patrol_story import PatrolStory
from app.business.registry import Registry
from app.business.story_combat import StoryCombat
from app.business.story_quest import KEY, QUEST, StoryQuest
from app.business.card_issuance import CARD_ISSUANCE, CardChannel, CardIssuance
from app.business.story_rewards import FIXED, StoryRewards, digest
from app.main import build_registry
from app.tables import TableCatalog, TableError
from tools.gameplay_smoke import MemorySessions, MemoryState

FIXTURES = Path(__file__).parent / "fixtures"
PARAMS = dict(questType="story", questId=1, chapterId=1, areaId=1)
REWARDS = {item: amount for item, amount in FIXED.values()}


class StoryCatalog:
    def __init__(self):
        self.base = TableCatalog(FIXTURES / "gameplay/tables", FIXTURES / "gameplay/tables/table_list.tsv")
        self.rows = {p.stem: json.loads(p.read_text(encoding="utf-8"))[p.stem]
                     for p in (FIXTURES / "story_mvp").glob("*.json") if p.stem != "source-proof"}
        for path in (FIXTURES / "story_stage21").glob("*.json"):
            if path.stem != "source-proof":
                self.rows[path.stem] = {**json.loads(path.read_text(encoding="utf-8"))[path.stem],
                                       **self.rows.get(path.stem, {})}
        self.rows["politicMission"] = json.loads((FIXTURES / "progression/politicMission.json").read_text(
            encoding="utf-8"))["politicMission"]
        # New-card issuance now needs combat-safe presets in every game mode.
        # Keep the story fixtures self-contained with original-row excerpts.
        generation = json.loads((FIXTURES / "character_skill_generation.json").read_text(encoding="utf8"))
        for name in ("skill", "skillMessage.json", "skillRefreshG2", "skillRefreshG4", "skillRefreshG6"):
            self.rows[name.removesuffix(".json")] = generation[name]

    def load(self, name):
        name = name.removesuffix(".json")
        try:
            base = self.base.load(name)
        except TableError:
            base = {}
        return deepcopy({**base, **self.rows.get(name, {})})


class StoryHarness(unittest.TestCase):
    catalog_type = StoryCatalog
    stage1 = True
    def setUp(self):
        self.states, self.sessions, self.lock = MemoryState(), MemorySessions(), threading.RLock()
        self.catalog, self.now, self.fail_commit = self.catalog_type(), 1_800_000_000, False
        self.service = GameplayService(catalog=self.catalog, load_state=self.states.load,
                                       save_state=self.states.save, session_store=self.sessions)
        self.session, _ = self.service._issue_login("story-mvp")
        self.assertTrue(self.service.create_player(dict(username="story", countryId="country01",
            navigatorId="navi8000101", colorIndex="color1"), self.session)["succeeded"])
        self.pid = self.session["playerId"]
        player = self.saved()
        player["missions"]["12"] = "A"  # original acceptUnlocks: unlockQuest
        player["actionPoints"]["missionPoint"].update(point=50, maxPoint=50, confirmTime=0)
        # The previous patrol handler loads normalized production saves. Keep
        # excess owned MP, but normalize caps/unlocks and its empty read ledger.
        player = self.service._prepare_state(player, self.pid)
        PatrolStory(self.service).encounters(player, {})
        self.states.save(player, self.pid)
        self.story = StoryQuest(self.service, atomic=self.atomic, clock=lambda: self.now)
        if self.stage1:
            self.story.config = json.loads((Path(__file__).parents[1] / "config/story-quest-mvp.json").read_text(encoding="utf-8"))
        self.registry = self.service.register(Registry())
        self.story.register(self.registry)
        self.registry.register_contract_defaults()

    @contextmanager
    def atomic(self, *, player_ids):
        with self.lock:
            before = {pid: self.states.load(pid) for pid in player_ids}
            unit = SimpleNamespace(players=deepcopy(before))
            yield unit
            if self.fail_commit:
                raise state.StateConflictError("injected CAS failure")
            for pid, player in unit.players.items():
                if before[pid] != player:
                    player["_revision"] = before[pid].get("_revision", 0) + 1
                    self.states.save(player, pid)

    def saved(self):
        return self.states.load(self.session["playerId"])

    def update(self, change):
        player = self.saved()
        change(player)
        self.states.save(player, self.pid)

    def query(self, name, params=None, session=True):
        api = name if "/" in name else "quest/" + name
        status, body = self.registry.dispatch(api, PARAMS if params is None else params,
                                              self.session if session is True else session)
        self.assertEqual(status, 200, body)
        return body

    def okay(self, body):
        self.assertNotIn("errorReason", body, body)
        self.assertIsNot(body.get("succeeded"), False, body)
        return body

    def step(self, expected, operation=None, **extra):
        return self.query("executeQuestEx", dict(PARAMS, expectedStep=expected,
                                                operationId=operation or f"{expected+1:032x}", **extra))

    def advance(self, count=15, offset=0):
        for expected in range(count):
            self.okay(self.step(expected, f"{offset+expected+1:032x}"))
        return StoryQuest.current(self.saved())

    def battle(self, encounter=None, **extra):
        run = StoryQuest.current(self.saved())
        return self.query("battle/executeBattle", {"battleInformation": dict(
            battleType="QUEST_BATTLE", questType="story", encountId=encounter or run["encounterId"],
            deckIndex={"attacker": 0, "defender": 0}, **extra)})

    def win(self):
        self.advance()
        feed = self.okay(self.battle())
        self.assertEqual(feed["log"]["winner"], "attacker")
        return feed

class StoryMvpTests(StoryHarness):
    """Historical Stage 1 policy and issuance migration regression."""

    def test_normal_menu_reads_are_side_effect_free_and_narrow(self):
        before = self.saved()
        self.okay(self.query("openQuest", {"questType": "story"}))
        self.assertEqual(self.query("getQuestProgress", {})["story"]["current"],
                         dict(quest=1, chapter=1, area=1, step=0))
        chapter = self.okay(self.query("getChapterData"))
        self.assertEqual((chapter["area1"]["step"], chapter["area1"]["maxStep"]), (0, 15))
        self.assertEqual(len([k for k in chapter if k.startswith("area")]), 10)
        self.assertFalse(any(self.query("getQuestCompleteFlags")[QUEST].values()))
        self.assertFalse(any(self.query("getQuestRewardOpenFlags")[f"chapter{i}"] for i in range(1, 6)))
        encounter = self.okay(self.query("getQuestEncount", {}))
        self.assertEqual(encounter, {"succeeded": True, "now": encounter["now"], "entry": {}})
        self.assertEqual(self.query("getQuestBossPunish")["script"], "none")
        self.assertEqual(self.saved(), before)
        self.assertNotIn(KEY, self.saved())

    def test_unlock_prerequisites_use_missions_instead_of_cached_bits(self):
        self.update(lambda p: (p["missions"].pop("12"), p.update(unlockBits=0xFFFFFFFF)))
        before = self.saved()
        for name in ("openQuest", "getChapterData", "getQuestProgress", "getQuestCompleteFlags", "getQuestRewardOpenFlags"):
            with self.subTest(name=name):
                self.assertIn("unlock", failure_message(self, self.query(name)))
        self.assertIn("unlock", failure_message(self, self.step(0)))
        self.assertEqual(self.saved(), before)

    def test_all_ten_paths_require_login(self):
        for name in ("openQuest", "getChapterData", "getQuestProgress", "getQuestCompleteFlags",
                     "getQuestRewardOpenFlags", "executeQuestEx", "getQuestEncount", "getQuestBossPunish",
                     "checkCompleteQuestEx", "battle/executeBattle"):
            with self.subTest(name=name):
                body = self.query(name, {"battleInformation": dict(battleType="QUEST_BATTLE", questType="story")}
                                  if name.startswith("battle/") else PARAMS, session=None)
                self.assertIn("authentication", body["errorReason"])

    def test_fifteen_steps_debit_and_preserve_source_costs_and_run_receipts(self):
        initial = self.saved()
        run = self.advance()
        saved = self.saved()
        self.assertEqual(saved["actionPoints"]["missionPoint"]["point"], 35)
        self.assertEqual([r["cost"] for r in run["paidSteps"]], [1] * 15)
        self.assertEqual([r["step"] for r in run["paidSteps"]], list(range(1, 16)))
        self.assertTrue(all(r["sourceDigest"] and r["eventEnded"] for r in run["paidSteps"]))
        self.assertEqual(run["status"], "pending")
        self.assertEqual(run["monster"]["maxHp"], 2700)
        self.assertEqual(saved["resources"], initial["resources"])
        self.assertEqual(saved["characters"], initial["characters"])
        self.assertNotIn("adventureV1", saved)
        self.assertEqual(self.query("getQuestProgress", {})["story"]["current"]["step"], 15)
        self.assertEqual(self.query("getQuestEncount", {})["story"]["step"], 15)
        self.assertEqual(self.query("getQuestBossPunish")["script"], "none")

    def test_natural_recovery_is_synchronized_before_debit(self):
        self.update(lambda p: p["actionPoints"]["missionPoint"].update(point=0, confirmTime=self.now - 245))
        self.okay(self.step(0))
        box = self.saved()["actionPoints"]["missionPoint"]
        self.assertEqual((box["point"], box["confirmTime"]), (1, self.now - 5))

    def test_insufficient_points_roll_back_run_creation_and_discovery(self):
        self.update(lambda p: p["actionPoints"]["missionPoint"].update(point=0, confirmTime=self.now))
        before = self.saved()
        with patch.object(self.story.raids, "advance") as advance:
            self.assertIn("insufficient", failure_message(self, self.step(0)))
            advance.assert_not_called()
        self.assertEqual(self.saved(), before)

    def test_operation_replay_and_stale_step_do_not_debit_or_rediscover(self):
        event = dict(eventType=8.0, eventScript="fixture-discovery")
        with patch.object(self.story.raids, "advance", return_value=event) as advance:
            first = self.okay(self.step(0))
            before = self.saved()
            self.now += 60
            replay = self.okay(self.step(0))
            receipt = before[KEY]["operations"][f"{1:032x}"]["response"]
            for key, value in receipt.items():
                self.assertEqual(first[key], value)
                self.assertEqual(replay[key], value)
            replay["eventInfo"]["eventType"] = -1
            self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], 49)
            self.assertIn("stale", failure_message(self, self.step(0, "f" * 32)))
            self.assertEqual(self.saved(), before)
            self.assertEqual(advance.call_count, 1)

    def test_actual_raid_discovery_commits_once_with_original_pool(self):
        self.story.raids.rng = SimpleNamespace(randrange=lambda n: 0)
        self.advance(10)
        saved = self.saved()
        raid = saved["localRaidV1"]
        self.assertTrue(raid["activeBoss"])
        event = StoryQuest.current(saved)["paidSteps"][-1]["raidEvent"]
        self.assertEqual(event["eventType"], 8)
        replay = self.okay(self.step(9))
        self.assertEqual(replay["eventInfo"], event)
        self.assertEqual(self.saved(), saved)

    def test_last_step_also_advances_raid_search_without_hiding_story_boss(self):
        self.advance(14)
        with patch.object(self.story.raids, "advance", return_value={"eventType": 8.0}) as discover:
            payload = self.okay(self.step(14))
        self.assertEqual(discover.call_count, 1)
        self.assertEqual(payload["eventInfo"]["eventType"], 7)
        self.assertEqual(StoryQuest.current(self.saved())["paidSteps"][-1]["raidEvent"], {"eventType": 8.0})

    def test_atomic_failure_rolls_back_points_step_encounter_and_receipt(self):
        self.advance(14)
        before = self.saved()
        self.fail_commit = True
        self.assertIn("CAS", failure_message(self, self.step(14)))
        self.assertEqual(self.saved(), before)

    def test_terminal_pending_relogin_restores_same_encounter_without_charge_or_discovery(self):
        original = self.advance()
        # Match a deployed pending save: exactly the original 15 paid receipts,
        # no recovery operation or battle result and no extra MP available.
        self.update(lambda p: p["actionPoints"]["missionPoint"].update(point=0, confirmTime=self.now))
        self.session, _ = self.service._issue_login("story-mvp")
        before = self.saved()
        with patch.object(self.story.raids, "advance") as discover, patch(
            "app.business.story_quest.token_hex", side_effect=AssertionError("new encounter seed")):
            restored = self.okay(self.step(15, "a" * 32, runId=original["runId"]))
            after = self.saved()
            self.now += 60
            replay = self.okay(self.step(15, "a" * 32))
            again = self.okay(self.step(15, "b" * 32))
            discover.assert_not_called()
        self.assertEqual(restored["executeInfo"]["step"], 15.0)
        self.assertEqual(restored["executeInfo"]["missionPoint"], 0.0)
        self.assertEqual(restored["eventInfo"], dict(eventType=7.0, eventScript=self.story.config["script"],
            encountInfo=dict(monsterId=self.story.config["monsterId"], encountId=float(original["encounterId"]))))
        for field in ("executeInfo", "eventInfo", "rewardInfo", "bonusInfo"):
            self.assertEqual(replay[field], restored[field])
        self.assertEqual(again["eventInfo"], restored["eventInfo"])
        self.assertEqual(StoryQuest.current(after), StoryQuest.current(before))
        self.assertEqual(after[KEY]["encounters"], before[KEY]["encounters"])
        self.assertEqual(after["actionPoints"], before["actionPoints"])
        self.assertEqual(len(self.saved()[KEY]["operations"]), 17)
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")

    def test_terminal_pending_recovery_receipt_syncs_natural_points_without_spending(self):
        original = self.advance()
        self.update(lambda p: p["actionPoints"]["missionPoint"].update(point=0, confirmTime=self.now))
        self.now += 245
        before = self.saved()
        with patch.object(self.story.raids, "advance") as discover, patch(
            "app.business.story_quest.token_hex", side_effect=AssertionError("new encounter seed")):
            restored = self.okay(self.step(15, "a" * 32))
            after = self.saved()
            self.assertEqual(restored["executeInfo"]["missionPoint"], 2.0)
            self.assertEqual(after["actionPoints"]["missionPoint"]["confirmTime"], self.now - 5)
            self.now += 240
            replay = self.okay(self.step(15, "a" * 32))
            for field in ("executeInfo", "eventInfo", "rewardInfo", "bonusInfo"):
                self.assertEqual(replay[field], restored[field])
            self.assertEqual(self.saved(), after)
            latest = self.okay(self.step(15, "b" * 32))
            discover.assert_not_called()
        self.assertEqual(latest["executeInfo"]["missionPoint"], 4.0)
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], 4)
        self.assertEqual(latest["eventInfo"], restored["eventInfo"])
        self.assertEqual(latest["eventInfo"]["encountInfo"]["encountId"], float(original["encounterId"]))
        self.assertEqual(StoryQuest.current(self.saved()), StoryQuest.current(before))
        self.assertEqual(self.saved()[KEY]["encounters"], before[KEY]["encounters"])

    def test_terminal_recovery_rejects_stale_run_step_and_unowned_encounter(self):
        self.advance()
        before = self.saved()
        # Even a recorded operation cannot bypass explicit run ownership.
        self.assertIn("stale", failure_message(self, self.step(14, runId="old-run")))
        self.assertIn("stale", failure_message(self, self.step(14, "a" * 32)))
        self.assertEqual(self.saved(), before)
        outsider = deepcopy(before)
        outsider.pop(KEY)
        outsider["entity"]["playerId"] = "p_outsider"
        self.states.save(outsider, "p_outsider")
        self.assertIn("stale", failure_message(self, self.query("executeQuestEx", dict(PARAMS, expectedStep=15,
            operationId="b" * 32, runId=StoryQuest.current(before)["runId"]),
            session={"playerId": "p_outsider"})))
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.states.load("p_outsider"), outsider)
        self.update(lambda p: p[KEY]["encounters"].clear())
        before = self.saved()
        self.assertIn("owned", failure_message(self, self.step(15, "b" * 32)))
        self.assertEqual(self.saved(), before)

    def test_boss_recovery_projection_separates_pending_won_and_claimed(self):
        # Only the MVP's own older patrol position is suppressed after victory.
        self.update(lambda p: p.update(patrolStoryV1=dict(version=1, current=dict(chapter=1, area=1),
            areas={"1_1": dict(step=15, complete=False, receipts={}, battle=None)})))
        self.advance()
        self.assertEqual(self.query("getQuestEncount")["story"],
                         dict(questId=QUEST, chapter=1.0, area=1.0, step=15.0))
        self.assertEqual(self.query("getQuestBossPunish")["script"], "none")
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        before = self.saved()
        self.assertNotIn("story", self.query("getQuestEncount"))
        self.assertEqual(self.query("getQuestBossPunish")["script"], self.story.config["script"])
        self.assertEqual(self.saved(), before)
        self.assertIn("resolved", failure_message(self, self.step(15, "c" * 32)))
        self.assertEqual(self.okay(self.query("checkCompleteQuestEx"))["reward"]["area"], REWARDS)
        self.assertNotIn("story", self.query("getQuestEncount"))
        self.assertTrue(self.query("getQuestBossPunish")["script"].endswith("_completed"))

    def test_all_nineteen_legacy_pending_bosses_are_isolated(self):
        self.update(lambda p: p.update(patrolStoryV1=dict(version=1, areas={
            f"{c}_{a}": dict(step=15, complete=True, receipts={}, battle=None)
            for c in (1, 2) for a in range(1, 11)})))
        self.advance()
        for status in ("exploring", "lost", "won", "claimed"):
            for chapter in (1, 2):
                for area in range(1, 11):
                    self.update(lambda p: (p[PatrolStory.KEY].update(current=dict(quest=1, chapter=chapter, area=area, step=15)),
                        StoryQuest.current(p).update(status=status)))
                    before = self.saved()
                    self.assertNotIn("story", self.query("getQuestEncount"))
                    self.assertEqual(self.saved(), before)

    def test_legacy_encounter_fallback_cannot_project_or_write(self):
        self.okay(self.step(0))
        self.registry = Registry()
        def previous(params, session):
            raise AssertionError("legacy read path must be isolated")
        self.registry.register("quest/getQuestEncount", previous)
        self.story.register(self.registry)
        self.assertNotIn("story", self.query("getQuestEncount"))

    def test_default_table_catalog_explores_recovers_battles_and_claims_first_clear(self):
        # Assemble original-row fixtures on disk but keep the production class
        # and ALL default manifests, including their real message root keys.
        with TemporaryDirectory() as directory:
            catalog = TableCatalog(directory)
            documents = {}
            sources = [*(FIXTURES / "gameplay/tables").glob("*.json"),
                       *(FIXTURES / "story_stage21").glob("*.json"),
                       *(FIXTURES / "story_mvp").glob("*.json"),
                       FIXTURES / "progression/politicMission.json"]
            for path in sources:
                if path.name == "source-proof.json":
                    continue
                entry = catalog.resolve(path.name)  # never bypass missing registration
                document = json.loads(path.read_text(encoding="utf-8"))
                rows = document.get(path.stem, document.get(entry.root_key))
                documents.setdefault(entry.file, {}).update(rows)
            for filename, rows in documents.items():
                root = catalog.resolve(filename).root_key
                (Path(directory) / filename).write_text(json.dumps({root: rows}), encoding="utf-8")
            self.assertIs(type(catalog), TableCatalog)
            self.assertEqual(catalog.resolve("monsterMessage.json").root_key, "message")
            # Optional equipped skills/books use the same production manifest.
            for name in ("skill", "skillMessage.json", "tactics"):
                self.assertTrue(catalog.resolve(name).file.endswith(".json"))
            self.service.catalog = catalog
            self.story.raids.rng = SimpleNamespace(randrange=lambda n: 0)
            self.advance()
            self.okay(self.step(15, "a" * 32))
            feed = self.okay(self.battle())
            self.assertEqual(feed["log"]["winner"], "attacker")
            self.assertEqual(feed["information"]["defender"]["name"], "刀足轻‧改")
            self.assertIn("monsterAction", {row["event"] for row in feed["process"].values()})
            self.assertNotIn("story", self.query("getQuestEncount"))
            before = self.saved()
            reward = self.okay(self.query("checkCompleteQuestEx"))
            self.assertEqual(reward["reward"], dict(area=REWARDS, chapter={}, quest={}))
            self.assertEqual(len(self.saved()["characters"]) - len(before["characters"]), 2)
            self.assertEqual(self.saved()["resources"]["gold"]["amount"] - before["resources"]["gold"]["amount"], 5000)
            self.assertEqual(self.query("checkCompleteQuestEx")["reward"], dict(area={}, chapter={}, quest={}))
            self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], 35)
            self.assertIn("monsterMessage.json", catalog._cache)

    def test_real_win_has_both_actions_health_and_complete_replay_receipt(self):
        feed = self.win()
        events = [entry["event"] for entry in feed["process"].values()]
        self.assertIn("playerAttack", events)
        self.assertIn("monsterAction", events)
        self.assertEqual(feed["information"]["defender"]["hp"], 0)
        self.assertLess(feed["information"]["attacker"]["hp"], feed["information"]["attacker"]["maxHp"])
        run = StoryQuest.current(self.saved())
        receipt = self.story.battle_receipt(self.saved(), run)
        self.assertTrue(receipt["seed"])
        self.assertTrue(receipt["formation"]["characters"])
        before = self.saved()
        self.assertEqual(self.battle(), feed)
        self.assertEqual(self.saved(), before)

    def test_extremely_weak_team_loses_resets_and_new_run_survives_old_replay(self):
        self.update(lambda p: [c.update(atk=1, **{"def": 1, "int": 1}, skills={}) for c in p["characters"].values()])
        old = self.advance()
        feed = self.okay(self.battle())
        self.assertEqual(feed["log"]["winner"], "defender")
        self.assertEqual(feed["information"]["attacker"]["hp"], 0)
        lost = StoryQuest.current(self.saved())
        self.assertEqual((lost["step"], lost["status"]), (0, "lost"))
        self.assertIn("persisted victory", failure_message(self, self.query("checkCompleteQuestEx")))
        self.assertIsNone(self.saved()[KEY]["firstClear"])
        new = self.advance(offset=100)
        self.assertNotEqual(old["runId"], new["runId"])
        self.assertNotEqual(old["encounterId"], new["encounterId"])
        before = self.saved()
        self.assertEqual(self.battle(old["encounterId"]), feed)
        self.assertEqual(self.saved(), before)
        self.assertIn("stale", failure_message(self, self.query("checkCompleteQuestEx", dict(PARAMS, runId=old["runId"]))))
        self.assertIn("stale", failure_message(self, self.step(15, "d" * 32, runId=old["runId"])))
        self.assertIn("stale story operation", failure_message(self, self.step(0)))
        self.assertEqual(self.saved(), before)

    def test_completion_requires_paid_steps_battle_and_actual_victory(self):
        self.assertIn("trusted", failure_message(self, self.query("checkCompleteQuestEx")))
        self.advance()
        before = self.saved()
        self.assertIn("persisted victory", failure_message(self, self.query("checkCompleteQuestEx")))
        self.assertEqual(self.saved(), before)
        self.okay(self.battle())
        self.update(lambda p: StoryQuest.current(p)["paidSteps"].pop())
        self.assertIn("persisted victory", failure_message(self, self.query("checkCompleteQuestEx")))

    def test_first_clear_grants_exact_two_characters_and_gold_with_component_ledger(self):
        self.win()
        before = self.saved()
        result = self.okay(self.query("checkCompleteQuestEx"))
        saved = self.saved()
        self.assertEqual(result["reward"], dict(area=REWARDS, chapter={}, quest={}))
        self.assertEqual(result["toInbox"], {})
        self.assertEqual(saved["resources"]["gold"]["amount"] - before["resources"]["gold"]["amount"], 5000)
        ids = set(saved["characters"]) - set(before["characters"])
        self.assertEqual({saved["characters"][k]["baseId"] for k in ids}, {"chara1_00330_01", "chara1_00540_01"})
        receipt = saved[KEY]["firstClear"]
        for key in ids:
            self.assertEqual(saved["characters"][key][CARD_ISSUANCE],
                             CardIssuance(CardChannel.STORY, receipt["sourceId"]).record())
        self.assertEqual(set(receipt["characterIds"]), ids)
        self.assertEqual({k for k, v in receipt["components"].items() if v["issued"]}, {"A", "B", "C"})
        self.assertFalse(receipt["originalFullRewardIssued"])
        self.assertEqual(len(saved[KEY]["events"]), 1)
        self.assertEqual(saved[KEY]["events"][0]["type"], "areaFirstClear")
        self.assertEqual(self.query("getChapterData")["area1"]["complete"], 1)
        self.assertEqual(self.query("getChapterData")["complete"], 0)
        self.assertEqual(self.query("getQuestCompleteFlags")[QUEST]["chapter1"], 0)

    def test_full_character_capacity_defers_whole_reward_to_durable_parcel(self):
        self.win()
        before = self.saved()
        with patch.object(self.service, "_possession_limits", return_value={"character": {"result": len(before["characters"])}}):
            result = self.okay(self.query("checkCompleteQuestEx"))
        saved = self.saved()
        self.assertEqual(result["toInbox"]["area"], {key: float(value) for key, value in REWARDS.items()})
        self.assertEqual(set(result["toInbox"]), {"area"})
        self.assertTrue(all(type(value) is float for value in result["toInbox"]["area"].values()))
        self.assertEqual(saved["characters"], before["characters"])
        self.assertEqual(saved["resources"], before["resources"])
        receipt = saved[KEY]["firstClear"]
        parcel = saved["socialInboxIssuances"]["grants"][receipt["issuedId"]]
        self.assertEqual(parcel[CARD_ISSUANCE], CardIssuance(CardChannel.STORY, receipt["sourceId"]).record())
        self.assertEqual(receipt["toInbox"], REWARDS)
        replay = self.query("checkCompleteQuestEx")
        self.assertEqual(replay["reward"], dict(area={}, chapter={}, quest={}))
        self.assertEqual(replay["toInbox"], {})

    def test_first_clear_reads_section_reward_reference_and_digests_both_rows(self):
        self.win()
        section = self.catalog.rows[QUEST]["1_1_1"]
        rows = self.catalog.rows["quest_1_0001_reward"]
        original_digest = StoryRewards(self.service).components()[3]
        reward_id = "fixture_first_clear"
        rows[reward_id] = rows.pop(section["firstClearReward"])
        section["firstClearReward"] = reward_id
        self.assertEqual(self.okay(self.query("checkCompleteQuestEx"))["reward"]["area"], REWARDS)
        receipt = self.saved()[KEY]["firstClear"]
        self.assertEqual(receipt["sourceId"], reward_id)
        self.assertEqual(receipt["sourceDigest"], digest(dict(section=section, reward=rows[reward_id])))
        self.assertNotEqual(receipt["sourceDigest"], original_digest)

    def test_missing_first_clear_reference_rolls_back_entire_award(self):
        self.win()
        self.catalog.rows[QUEST]["1_1_1"]["firstClearReward"] = "missing"
        before = self.saved()
        self.assertIn("source not found", failure_message(self, self.query("checkCompleteQuestEx")))
        self.assertEqual(self.saved(), before)

    def test_relogin_preserves_assets_receipt_and_authoritative_completion(self):
        self.win()
        self.okay(self.query("checkCompleteQuestEx"))
        before = self.saved()
        service = GameplayService(catalog=self.catalog, load_state=self.states.load,
                                  save_state=self.states.save, session_store=self.sessions)
        self.session, _ = service._issue_login("story-mvp")
        registry = Registry()
        StoryQuest(service, atomic=self.atomic).register(registry)
        self.assertEqual(registry.dispatch("quest/getChapterData", PARAMS, self.session)[1]["area1"]["complete"], 1)
        self.assertEqual(self.saved()[KEY], before[KEY])
        self.assertEqual(self.saved()["characters"], before["characters"])
        self.assertEqual(self.saved()["resources"], before["resources"])

    def test_parallel_completion_grants_once_and_retries_return_no_increment(self):
        self.win()
        before = self.saved()
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.query("checkCompleteQuestEx"), range(16)))
        self.assertEqual(sum(bool(r["reward"]["area"]) for r in results), 1)
        self.assertEqual(len(self.saved()["characters"]) - len(before["characters"]), 2)
        self.assertEqual(self.saved()["resources"]["gold"]["amount"] - before["resources"]["gold"]["amount"], 5000)
        self.assertEqual(len(self.saved()[KEY]["events"]), 1)

    def test_reward_failure_and_commit_conflict_leave_entire_award_unissued(self):
        self.win()
        before = self.saved()
        self.fail_commit = True
        self.assertIn("CAS", failure_message(self, self.query("checkCompleteQuestEx")))
        self.assertEqual(self.saved(), before)
        self.fail_commit = False
        with patch("app.business.story_rewards.grant_or_parcel", side_effect=ValueError("delivery failed")):
            self.assertIn("delivery failed", failure_message(self, self.query("checkCompleteQuestEx")))
        self.assertEqual(self.saved(), before)

    def test_reentering_cleared_area_does_not_debit_or_repeat_rewards(self):
        self.win()
        self.assertEqual(self.query("getQuestBossPunish")["script"], self.story.config["script"])
        self.okay(self.query("checkCompleteQuestEx"))
        before = self.saved()
        self.okay(self.step(0, "e" * 32))
        self.assertTrue(self.query("getQuestBossPunish")["script"].endswith("_completed"))
        result = self.query("checkCompleteQuestEx")
        self.assertEqual(result["reward"], dict(area={}, chapter={}, quest={}))
        self.assertEqual(result["toInbox"], {})
        self.assertEqual(self.saved(), before)

    def test_debug_skip_complete_and_reset_cannot_authorize_or_erase_reward_ledger(self):
        self.update(lambda p: p.update(patrolStoryV1={"version": 1, "areas": {"1_1": {
            "step": 0, "complete": False, "receipts": {}, "battle": None}}}))
        self.update(lambda p: advance_patrol_step(p, dict(PARAMS, step=14)))
        self.update(lambda p: LocalStateDebug.complete_quest(p, {}))
        self.assertIn("trusted", failure_message(self, self.query("checkCompleteQuestEx")))
        self.assertEqual(self.query("getChapterData")["area1"]["step"], 0)
        self.win()
        self.okay(self.query("checkCompleteQuestEx"))
        ledger = self.saved()[KEY]
        self.update(lambda p: LocalStateDebug.reset_quest(p, {}))
        self.assertEqual(self.saved()[KEY], ledger)
        self.assertEqual(self.query("checkCompleteQuestEx")["reward"]["area"], {})

    def test_other_player_encounter_and_stale_run_cannot_mutate_owned_run(self):
        run = self.advance()
        before = self.saved()
        self.assertIn("stale", failure_message(self, self.battle(runId="not-the-run")))
        other = {"playerId": "p_outsider"}
        status, response = self.registry.dispatch("battle/executeBattle", {"battleInformation": dict(
            battleType="QUEST_BATTLE", questType="story", encountId=run["encounterId"],
            deckIndex={"attacker": 0, "defender": 0})}, other)
        self.assertEqual(status, 200)
        self.assertIn("errorReason", response)
        self.assertEqual(self.saved(), before)

    def test_second_area_rejects_legacy_unlock_and_does_not_spend(self):
        self.update(lambda p: LocalStateDebug.complete_quest(p, {}))
        before = self.saved()
        result = self.query("executeQuestEx", dict(PARAMS, areaId=2, expectedStep=0, operationId="a"*32))
        self.assertIn("trusted completion", failure_message(self, result))
        self.assertEqual(self.saved(), before)

    def test_legacy_current_never_overrides_trusted_progress(self):
        self.okay(self.step(0))
        self.update(lambda p: p[PatrolStory.KEY].update(current=dict(quest=1, chapter=2, area=10, step=15)))
        self.assertEqual(self.query("getQuestProgress", {})["story"]["current"], dict(quest=1, chapter=1, area=1, step=1))

    def test_two_parallel_step_requests_commit_one_charge_and_discovery(self):
        with patch.object(self.story.raids, "advance", return_value=None) as discover:
            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda op: self.step(0, op), ("a" * 32, "b" * 32)))
        self.assertEqual(sum(r.get('succeeded') is not False for r in results), 1)
        self.assertEqual(discover.call_count, 1)
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], 49)

    def test_parallel_same_operation_replays_one_receipt_and_discovery(self):
        event = dict(eventType=8.0, eventScript="fixture-discovery")
        with patch.object(self.story.raids, "advance", return_value=event) as discover:
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda _: self.okay(self.step(0)), range(16)))
        saved = self.saved()
        receipt = saved[KEY]["operations"][f"{1:032x}"]["response"]
        for result in results:
            self.assertEqual({key: result[key] for key in receipt}, receipt)
        self.assertEqual(discover.call_count, 1)
        self.assertEqual(saved["actionPoints"]["missionPoint"]["point"], 49)
        self.assertEqual(StoryQuest.current(saved)["step"], 1)
        self.assertEqual(len(StoryQuest.current(saved)["paidSteps"]), 1)
        self.assertEqual(len(saved[KEY]["operations"]), 1)

    def test_configured_steps_control_boss_battle_and_completion(self):
        self.story.config["steps"] = 10
        rows = self.catalog.rows[QUEST]
        for section in range(11, 16):
            del rows[f"1_1_{section}"]
        rows["1_1_10"]["stepCount"] = -1
        rows["1_1_10"]["event1"] = rows["1_1_15"]["event1"] if "1_1_15" in rows else [100, 7, "script", "q_boss_0001_01", "none", "none", "none"]
        self.catalog.rows["quest_1_index"]["1_1"]["areaStep1"] = 10
        self.assertEqual(self.query("getChapterData")["area1"]["maxStep"], 10)
        run = self.advance(9)
        self.assertEqual(run["status"], "exploring")
        self.assertNotIn("encounterId", run)
        with patch.object(self.story.raids, "advance", return_value={"eventType": 8.0}):
            self.assertEqual(self.okay(self.step(9))["eventInfo"]["eventType"], 7)
        self.assertEqual(self.query("getQuestEncount", {})["story"]["step"], 10)
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        self.assertEqual(self.okay(self.query("checkCompleteQuestEx"))["reward"]["area"], REWARDS)
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], 40)

    def test_configured_step_mismatch_rolls_back_without_charge_or_discovery(self):
        self.story.config["steps"] = 14
        before = self.saved()
        with patch.object(self.story.raids, "advance") as discover:
            self.assertIn("do not match original sections", failure_message(self, self.step(0)))
            discover.assert_not_called()
        self.assertEqual(self.saved(), before)

    def test_exhausted_quest_tactic_allows_story_battle_without_consumption_or_deck_write(self):
        code = "card_fixture_exhausted_story"
        self.catalog.rows["tactics"] = {code: dict(id=code, timing="battle", ratio=100,
            conditionType="normal", sign="none", multiple=True, battleType=[4],
            effect1Target="self", effect1Action="paramUpRatio", effect1ValueA="attack", effect1ValueB=10)}
        def equip(player):
            deck = player["decks"]["quest"]["0"]
            slot = next(slot for slot, card in deck["ids"].items() if card != "empty")
            deck["tactics"] = {slot: code}
            player.setdefault("tactics", {})[code] = dict(amount=0)
        self.update(equip)
        self.advance()
        before = self.saved()
        feed = self.okay(self.battle())
        self.assertNotIn(code, feed["information"]["battle"]["usedTactics"]["attacker"].values())
        self.assertEqual(self.saved()["tactics"][code]["amount"], 0)
        self.assertEqual(self.saved()["decks"], before["decks"])

    def test_single_tactic_in_two_slots_rolls_back_entire_battle(self):
        code = "card_fixture_story"
        self.catalog.rows["tactics"] = {code: dict(id=code, timing="battle", ratio=100,
            conditionType="normal", sign="none", multiple=True, battleType=[4],
            effect1Target="self", effect1Action="paramUpRatio", effect1ValueA="attack", effect1ValueB=10)}
        def equip(player):
            deck = player["decks"]["quest"]["0"]
            second = str(max(map(int, player["characters"])) + 1)
            player["characters"][second] = deepcopy(next(iter(player["characters"].values())))
            deck["ids"]["1"] = second
            slots = [slot for slot, card in deck["ids"].items() if card != "empty"][:2]
            self.assertEqual(len(slots), 2)
            deck["tactics"] = dict.fromkeys(slots, code)
            player.setdefault("tactics", {})[code] = dict(amount=1)
        self.update(equip)
        self.advance()
        before = self.saved()
        run = StoryQuest.current(before)
        feed = StoryCombat(self.service).resolve(before, run["monster"], run["config"], run["battleSeed"], self.now)
        self.assertEqual(list(feed["information"]["battle"]["usedTactics"]["attacker"].values()), [code, code])
        self.assertIn("not enough copies", failure_message(self, self.battle()))
        self.assertEqual(self.saved(), before)
        self.update(lambda p: p["tactics"][code].update(amount=2))
        self.okay(self.battle())
        self.assertEqual(self.saved()["tactics"][code]["amount"], 0)

    def test_all_reads_after_victory_remain_side_effect_free(self):
        self.win()
        before = self.saved()
        for name in ("openQuest", "getChapterData", "getQuestProgress", "getQuestCompleteFlags",
                     "getQuestRewardOpenFlags", "getQuestBossPunish", "getQuestEncount"):
            self.okay(self.query(name))
        self.assertEqual(self.saved(), before)

    def test_battle_commit_failure_does_not_mark_won_or_reset_run(self):
        self.advance()
        before = self.saved()
        self.fail_commit = True
        self.assertIn("CAS", failure_message(self, self.battle()))
        self.assertEqual(self.saved(), before)

    def test_unowned_formation_is_a_business_failure_without_progress_mutation(self):
        self.advance()
        self.update(lambda p: p["decks"]["quest"]["0"]["ids"].update({"0": 99999}))
        before = self.saved()
        self.assertIn("ownership", failure_message(self, self.battle()))
        self.assertEqual(self.saved(), before)

    def test_solver_replays_same_seed_and_uses_story_skill_mode(self):
        self.advance()
        player = self.saved()
        run = StoryQuest.current(player)
        # A mode-4 skill must fire; an otherwise identical raid-only skill must not.
        row = dict(type="battle", timing="round", ratio=100, conditionType="normal", sign="none",
                   multiple=False, group="story-fixture", desc="fixture-skill")
        self.catalog.rows["skill"] = {"skill_story": dict(row, id="skill_story", battleType=[4]),
                                       "skill_raid": dict(row, id="skill_raid", battleType=[7])}
        self.catalog.rows["skillMessage"] = {"fixture-skill": {"tw": "自身的攻击上升10%。"}}
        for card in player["characters"].values():
            card["skills"] = {str(i): dict(id=code, level=1, learning=1)
                               for i, code in enumerate(("skill_story", "skill_raid"))}
        before = deepcopy(player)
        solver = StoryCombat(self.service)
        first = solver.resolve(player, run["monster"], run["config"], "fixed-seed", self.now)
        second = solver.resolve(player, run["monster"], run["config"], "fixed-seed", self.now)
        self.assertEqual(first, second)
        self.assertEqual(player, before)
        skills = [r["value"]["id"] for r in first["process"].values() if r["event"] == "execSkill"]
        self.assertIn("skill_story", skills)
        self.assertNotIn("skill_raid", skills)

    def test_wrapper_delegates_other_modes_and_all_unowned_encounters(self):
        registry, calls = Registry(), []
        def previous(params, session):
            calls.append((params, session))
            return {"previous": len(calls)}
        registry.register("battle/executeBattle", previous)
        self.story.register(registry)
        for kind in ("RAIDBOSS_BATTLE", "VS_BATTLE", "GIGANTIC_RAID_BOSS_BATTLE"):
            params = {"battleInformation": dict(battleType=kind, questType="story", encountId=2_000_001)}
            registry.dispatch("battle/executeBattle", params, self.session)
            self.assertIs(calls[-1][0], params)
        params = {"battleInformation": dict(battleType="QUEST_BATTLE", questType="random", encountId=99)}
        registry.dispatch("battle/executeBattle", params, self.session)
        self.assertEqual(len(calls), 4)
        params["battleInformation"].update(questType="story", encountId=2_000_001)
        self.assertEqual(registry.dispatch("battle/executeBattle", params, self.session)[1], {"previous": 5})
        self.assertEqual(len(calls), 5)

    def test_main_registry_preserves_all_ten_story_paths(self):
        with patch("app.main.GameplayService", return_value=self.service), patch(
                "app.main.StoryQuest", return_value=self.story):
            self.registry = build_registry()
        before = self.saved()
        opened = self.okay(self.query("openQuest", {"questType": "story"}))
        self.assertEqual(opened["questIds"], {QUEST: {}})
        self.assertIs(opened["addWork"], False)
        self.assertEqual(self.query("getQuestProgress", {})["story"]["current"], self.story.position())
        flags = self.query("getQuestCompleteFlags")
        self.assertNotIn("succeeded", flags)
        self.assertIs(type(flags[QUEST]["chapter1"]), float)
        self.assertIs(self.query("getQuestRewardOpenFlags")["chapter1"], False)
        chapter = self.okay(self.query("getChapterData"))
        for field, expected in (("complete", 0.0), ("step", 0.0), ("maxStep", 15.0)):
            self.assertIs(type(chapter["area1"][field]), float)
            self.assertEqual(chapter["area1"][field], expected)
        self.assertEqual(self.saved(), before)
        self.advance()
        self.assertEqual(self.query("getQuestEncount")["story"]["step"], 15.0)
        self.assertEqual(self.query("getQuestBossPunish")["script"], "none")
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        self.assertEqual(self.okay(self.query("checkCompleteQuestEx"))["reward"]["area"], REWARDS)
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], 35)

    def test_main_registry_isolates_all_legacy_areas_and_debug_front(self):
        self.update(lambda p: (LocalStateDebug.complete_quest(p, {}), p.update({DEBUG_FRONT: dict(chapter=2, area=10)})))
        with patch("app.main.GameplayService", return_value=self.service), patch("app.main.StoryQuest", return_value=self.story), patch(
                "app.business.local_compat.local_quest_debug.enabled", return_value=True), patch("app.state.load", side_effect=self.states.load):
            self.registry = build_registry()
            before = self.saved()
            self.assertFalse(any(self.query("getQuestCompleteFlags")[QUEST].values()))
            self.assertFalse(any(self.query("debug/debugGetQuestCompleteFlags")[QUEST].values()))
            for chapter in (1, 2):
                view = self.okay(self.query("getChapterData", dict(PARAMS, chapterId=chapter)))
                for area in range(1, 11):
                    self.assertEqual((view[f"area{area}"]["step"], view[f"area{area}"]["complete"]), (0, 0))
            self.assertEqual(self.saved(), before)

    def test_market_tutorial_and_achievements_are_not_written_by_story(self):
        self.update(lambda p: p.update(adventureV1={"version": 1, "storyLifecycle": {"producer": "fixture", "events": {}}},
                                       resourceAuctionV1={"escrow": 123}, localVsV1={"won": 7},
                                       localGiganticV1={"fixture": True}))
        before = self.saved()
        self.win()
        self.okay(self.query("checkCompleteQuestEx"))
        after = self.saved()
        for key in ("adventureV1", "resourceAuctionV1", "localVsV1", "localGiganticV1", "missions"):
            self.assertEqual(after[key], before[key])
        response = self.query("trophy/completeTrophy", dict(category="storyQuestClearTimes"))
        assert_failure(self, response)


class StoryCombatPolicyTests(unittest.TestCase):
    def test_configuration_marks_missing_stats_and_preserves_original_monster(self):
        policy = StoryQuest(SimpleNamespace(load_state=lambda pid: {})).config
        self.assertEqual(policy["scope"]["chapters"], [1, 2, 3, 4, 5])
        self.assertTrue(all(v["source"].startswith("待验证") for v in policy["enemy"].values()))
        monster = StoryCatalog().load("monster_story_1")["q_boss_0001_01"]
        self.assertEqual(monster["maxHp"], 2700)
        self.assertEqual(set(monster), {"name", "maxHp", "voice", "images"})
        self.assertNotIn("preAtk", policy["enemy"])

    def test_reward_source_change_fails_closed_without_rewriting_source(self):
        service = SimpleNamespace(catalog=StoryCatalog())
        original = deepcopy(service.catalog.rows["quest_1_0001_reward"])
        reward = StoryRewards(service)
        self.assertEqual(reward.components()[0], REWARDS)
        for change in (dict(count1min=2), dict(itemId1="unexpected"), dict(group2="A")):
            with self.subTest(change=change):
                service.catalog.rows["quest_1_0001_reward"] = deepcopy(original)
                service.catalog.rows["quest_1_0001_reward"]["quest_1_0001_09_001"].update(change)
                with self.assertRaisesRegex(ValueError, "changed"):
                    reward.components()
        self.assertEqual(original["quest_1_0001_09_001"]["count1min"], 1)
