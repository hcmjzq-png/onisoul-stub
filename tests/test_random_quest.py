"""Original quest_2 integration, in-memory atomic storage; no local runtime writes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
import json
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from app import state
from app.business.random_quest import KEY, RECENT_LIMIT, RandomQuestService, step_key
from app.business.random_quest_data import original_data
from app.business.random_quest_ranking import RandomQuestRanking, period_at, ranking_key, read_record
from app.business.registry import Registry
from app.business.reward_delivery import RewardDelivery
from app.business.story_combat import StoryCombat
from app.business.story_quest import KEY as STORY_KEY
from app.business.treasure_box import SKILL_EXP
from tests.test_audit_batch1_errors_missions import assert_failure, failure_message
from tests.test_story_quest_mvp import StoryHarness

PARAMS = dict(questType="random", questId=1, chapterId=1, areaId=1)


class RandomHarness(unittest.TestCase):
    def setUp(self):
        self.fixture = StoryHarness()
        self.fixture.setUp()
        self.service, self.states, self.session = self.fixture.service, self.fixture.states, self.fixture.session
        self.lock, self.pid, self.now = self.fixture.lock, self.fixture.pid, self.fixture.now
        self.records, self.commits, self.fail_commit, self.counter = {}, 0, False, 0
        self.data = original_data()
        self.random = self.make_service()
        self.registry = self.fixture.registry
        self.random.register(self.registry)
        self.update(lambda p: p["actionPoints"]["missionPoint"].update(point=100000, maxPoint=100000, confirmTime=0))

    def make_service(self):
        return RandomQuestService(self.service, atomic=self.atomic, clock=lambda: self.now,
            ranking=RandomQuestRanking(read=lambda key: deepcopy(self.records.get(key))))

    @contextmanager
    def atomic(self, *, player_ids=(), shared_keys=()):
        with self.lock:
            before = {pid: self.states.load(pid) for pid in player_ids}
            records = {k: deepcopy(self.records.get(k)) for k in shared_keys}
            unit = SimpleNamespace(players=deepcopy(before), records=records)
            yield unit
            if self.fail_commit:
                raise state.StateConflictError("injected rollback")
            for pid, player in unit.players.items():
                self.assertEqual(json.loads(json.dumps(player)), player)
                if player != before[pid]:
                    player["_revision"] = before[pid].get("_revision", 0) + 1
                    self.states.save(player, pid)
            for key, value in unit.records.items():
                if value is not None:
                    self.assertEqual(json.loads(json.dumps(value)), value)
                    self.records[key] = deepcopy(value)
            self.commits += 1

    def update(self, change):
        player = self.saved()
        change(player)
        self.states.save(player, self.pid)

    def saved(self):
        return self.states.load(self.pid)

    def query(self, name, params=None, session=True):
        api = name if "/" in name else "quest/" + name
        status, body = self.registry.dispatch(api, params if params is not None else PARAMS,
            self.session if session is True else session)
        self.assertEqual(status, 200, body)
        return body

    def okay(self, body):
        self.assertIsNot(body.get("succeeded"), False, body)
        self.assertNotIn("errorReason", body, body)
        return body

    def step(self, expected=0, operation=None, **extra):
        self.counter += 1
        return self.query("executeQuestEx", dict(PARAMS, expectedStep=expected,
            operationId=operation or f"{self.counter:032x}", **extra))

    def battle(self, **extra):
        run = self.random.current(self.saved())
        return self.query("battle/executeBattle", {"battleInformation": dict(battleType="QUEST_BATTLE", questType="random",
            encountId=run["encounterId"], deckIndex={"attacker": 0, "defender": 0}, **extra)})

    @staticmethod
    def fake_feed(player, source, config, seed, now, winner="attacker"):
        return dict(log=dict(winner=winner, time=str(now)),
            information=dict(battle=dict(usedTactics=dict(attacker={})),
                             attacker=dict(totalDamage=source["maxHp"]), defender=dict(hp=0 if winner == "attacker" else source["maxHp"])),
            result=dict(payment={}, bonus={}, skill={}), process={})

    @staticmethod
    def ordinary(row, seed, step):
        events = RandomQuestService.candidates(row)
        return deepcopy(next((e for e in events if e[1] == 2), events[0]))


class RandomDataTests(unittest.TestCase):
    def test_all_five_full_routes_original_costs_and_sentinels(self):
        data = original_data()
        self.assertEqual(set(data.routes), {1, 2, 3, 4, 5})
        for quest, cost in enumerate((3, 3, 4, 4, 5), 1):
            route = data.routes[quest]
            self.assertEqual(len(route["sections"]), 501)
            self.assertEqual([r["stepCount"] for r in route["sections"]], [9, 1] * 250 + [-1])
            self.assertEqual([data.section(quest, s)["sectionNo"] for s in (0, 8, 9, 10, 2499, 2500)], [1, 1, 2, 3, 500, 501])
            self.assertEqual(sum(data.section(quest, s)["cost"] for s in range(2500)), cost * 2500)
        data.validate_references()  # Includes all positive event reward references, not just sampled slots.

    def test_manifest_full_coverage_and_no_dangling_country_or_item_rewards(self):
        data = original_data()
        for table, rows in data.tables.items():
            if not table.endswith("_reward") and table != "reward11_treasurebox":
                continue
            for row in rows.values():
                for slot in range(1, 11):
                    code = row[f"itemId{slot}"]
                    if not code or code == "none":
                        continue
                    if code.startswith("country_"):
                        country = data.tables["reward99_country"][code.rsplit("_", 1)[0]]
                        codes = [v for k, v in country.items() if k.startswith("country") and v not in (None, "", "none")]
                    else:
                        codes = [code]
                    for item in codes:
                        self.assertIn(item, data.tables[item[:6]])


class RandomExplorationTests(RandomHarness):
    def test_all_original_reward_inventory_dependencies_validate(self):
        delivery = RewardDelivery(self.random.view)
        codes = {code for table, rows in self.data.tables.items() if table.startswith("item") for code in rows}
        for code in sorted(codes - {SKILL_EXP}):
            with self.subTest(code=code):
                self.assertEqual(delivery.validate({code: 1}), {code: 1})

    def test_menu_and_reads_are_read_only_and_open_only_random(self):
        before, shared, commits = self.saved(), deepcopy(self.records), self.commits
        opened = self.okay(self.query("openQuest", {"questType": "random"}))
        self.assertEqual(set(opened["questIds"]), {f"quest_2_{q:04}" for q in range(1, 6)})
        for name in ("getChapterData", "getQuestCompleteFlags", "getQuestRewardOpenFlags", "getQuestEncountWorks", "getQuestBossPunish"):
            self.okay(self.query(name))
        progress = self.okay(self.query("getQuestProgress", {}))
        self.assertEqual(progress["random"]["last"]["step"], 0)
        for kind in ("random2", "event", "event2", "event3"):
            self.assertNotIn(KEY, self.saved())
            body = self.query("openQuest", {"questType": kind})
            # This harness only installs the gameplay registry, so retain its
            # previous response verbatim; build_registry coverage is below.
            self.assertNotIn("quest_2_0001", body.get("questIds", {}))
        self.assertEqual((self.saved(), self.records, self.commits), (before, shared, commits))

    def test_story_routes_and_other_modes_delegate_same_request_and_response(self):
        registry = Registry()
        previous = Mock(return_value={"original": True})
        for api in ("quest/openQuest", "quest/executeQuestEx", "quest/executeQuestEx2", "quest/getChapterData",
                    "quest/getQuestProgress", "quest/getQuestCompleteFlags", "quest/checkCompleteQuestEx", "battle/executeBattle",
                    "quest/openTreasureBox", "quest/getRandomQuestRanking"):
            registry.register(api, previous)
        delegated = list(registry._handlers)
        self.random.register(registry)
        for api in delegated:
            params = {"questType": "story"} if api != "battle/executeBattle" else {"battleInformation": {"questType": "story"}}
            body = registry.dispatch(api, params, self.session)[1]
            self.assertIs(body, previous.return_value)
            self.assertIs(previous.call_args.args[0], params)
            self.assertIs(previous.call_args.args[1], self.session)

    def test_costs_all_difficulties_resume_and_source_section_boundary(self):
        with patch.object(self.random, "choose", side_effect=self.ordinary), patch.object(StoryCombat, "resolve", side_effect=self.fake_feed):
            for quest, cost in enumerate((3, 3, 4, 4, 5), 1):
                before = self.saved()["actionPoints"]["missionPoint"]["point"]
                for step in range(10):
                    self.okay(self.step(step, questId=quest))
                self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], before - cost * 10)
                run = self.random.current(self.saved())
                self.assertEqual((run["step"], run["event"][1]), (10, 7))
                self.okay(self.battle())
                # A new service instance resumes exactly the stored route.
                fresh = self.make_service()
                self.assertEqual(fresh.read("getChapterData", self.saved(), dict(PARAMS, questId=quest))["area1"]["step"], 10)
        self.assertNotIn(STORY_KEY, self.saved())

    def test_paid_step_replays_and_100_concurrent_distinct_operations_cannot_double_debit(self):
        with patch.object(self.random, "choose", side_effect=self.ordinary):
            with ThreadPoolExecutor(max_workers=12) as pool:
                bodies = list(pool.map(lambda i: self.step(0, operation=f"{1000+i:032x}"), range(100)))
        self.assertEqual(sum(b.get("succeeded") is True for b in bodies), 1)
        self.assertEqual(self.saved()[KEY]["totalSteps"], 1)
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], 99997)
        key = next(k for k in self.records if k[0] == "random-quest-step-v1")
        body = self.okay(self.step(0, operation=key[1].split(":")[-1]))
        self.assertEqual(body["executeInfo"]["step"], 1)
        self.assertEqual(self.saved()[KEY]["totalSteps"], 1)

    def test_100_same_operation_replays_and_intent_binding(self):
        with patch.object(self.random, "choose", side_effect=self.ordinary):
            with ThreadPoolExecutor(max_workers=12) as pool:
                bodies = list(pool.map(lambda _: self.step(0, operation="a" * 32), range(100)))
        self.assertTrue(all(b["executeInfo"] == bodies[0]["executeInfo"] for b in bodies))
        before = self.saved()
        assert_failure(self, self.step(1, operation="a" * 32))
        assert_failure(self, self.step(0, operation="a" * 32, questId=2))
        self.assertEqual(self.saved(), before)

    def test_missing_identity_stale_run_invalid_scope_and_insufficient_points_are_recoverable(self):
        before = self.saved()
        for params in (PARAMS, dict(PARAMS, expectedStep=0, operationId="b" * 32, areaId=2),
                       dict(PARAMS, expectedStep=0, operationId="b" * 32, runId="forged"),
                       dict(PARAMS, expectedStep=1, operationId="b" * 32)):
            assert_failure(self, self.query("executeQuestEx", params))
        self.assertEqual(self.saved(), before)
        self.update(lambda p: p["actionPoints"]["missionPoint"].update(point=0, confirmTime=self.now))
        before = self.saved()
        self.assertIn("insufficient", failure_message(self, self.step()))
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.records, {})

    def test_natural_recovery_precedes_original_three_point_cost(self):
        self.update(lambda p: p["actionPoints"]["missionPoint"].update(point=0, confirmTime=self.now-365))
        with patch.object(self.random, "choose", side_effect=self.ordinary):
            self.okay(self.step())
        point = self.saved()["actionPoints"]["missionPoint"]
        self.assertEqual((point["point"], point["confirmTime"]), (0, self.now-5))

    def test_transaction_failure_rolls_back_step_reward_and_ranking(self):
        self.fail_commit = True
        before = self.saved()
        with patch.object(self.random, "choose", side_effect=self.ordinary):
            assert_failure(self, self.step())
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.records, {})

    def test_actual_original_monster_combat_retry_and_no_story_writes(self):
        enemy = next(e for e in self.data.events(self.data.section(1, 0)) if e[1] == 6)
        with patch.object(self.random, "choose", return_value=enemy):
            self.okay(self.step())
        before = self.saved()
        run = self.random.current(before)
        self.assertEqual(run["status"], "pending_battle")
        self.okay(self.step(1))
        self.assertEqual(self.saved(), before)
        feed = self.okay(self.battle())
        self.assertIn(feed["log"]["winner"], ("attacker", "defender"))
        settled = self.saved()
        self.assertEqual(self.okay(self.battle()), feed)
        self.assertEqual(self.saved(), settled)
        self.assertNotIn(STORY_KEY, self.saved())
        self.assertNotIn("storyRewardIssuancesV1", self.saved())

    def test_defeat_settles_once_and_new_run_cannot_skip_original_boss(self):
        boss = self.data.events(self.data.section(1, 9))[0]
        with patch.object(self.random, "choose", return_value=boss):
            self.okay(self.step())
        losing = lambda *args: self.fake_feed(*args, winner="defender")
        with patch.object(StoryCombat, "resolve", side_effect=losing) as resolve:
            self.okay(self.battle())
            settled = self.saved()
            self.okay(self.battle())
            self.assertEqual(resolve.call_count, 1)
            self.assertEqual(self.saved(), settled)
        old = self.random.current(self.saved())["runId"]
        with patch.object(self.random, "choose", side_effect=self.ordinary):
            self.okay(self.step())
        run = self.random.current(self.saved())
        self.assertNotEqual(old, run["runId"])
        self.assertEqual(run["step"], 1)

    def test_full_2500_steps_claim_and_second_cycle_are_isolated_and_bounded(self):
        before_story = deepcopy(self.saved().get(STORY_KEY))
        sizes = []
        with patch.object(self.random, "choose", side_effect=self.ordinary), patch.object(StoryCombat, "resolve", side_effect=self.fake_feed):
            for step in range(2500):
                self.okay(self.step(step))
                if self.random.current(self.saved())["status"] == "pending_battle":
                    self.okay(self.battle())
                if step % 500 == 499:
                    sizes.append(len(json.dumps(self.saved()[KEY], ensure_ascii=False).encode("utf-8")))
        run = self.random.current(self.saved())
        self.assertEqual((run["step"], run["paidCost"], run["status"]), (2500, 7500, "won_unclaimed"))
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], 92500)
        self.assertEqual(len(self.saved()[KEY]["recent"]), RECENT_LIMIT)
        self.assertNotIn("paidSteps", run)
        claim = self.okay(self.query("checkCompleteQuestEx"))
        self.assertTrue(claim["reward"]["area"])
        saved = self.saved()
        self.assertEqual(self.okay(self.query("checkCompleteQuestEx"))["reward"], claim["reward"])
        self.assertEqual(self.saved(), saved)
        self.assertEqual(self.query("getChapterData")["area1"]["step"], 0)
        self.assertLess(len(json.dumps(self.saved()[KEY])), 35000)
        with patch.object(self.random, "choose", side_effect=self.ordinary):
            self.okay(self.step())
        next_run = self.random.current(self.saved())
        self.assertNotEqual(next_run["runId"], run["runId"])
        self.assertEqual((next_run["step"], self.saved()[KEY]["completions"]["1"]), (1, 1))
        # An evicted old operation remains permanently spent in shared storage.
        assert_failure(self, self.step(0, operation=f"{1:032x}"))
        self.assertEqual(self.saved().get(STORY_KEY), before_story)
        self.assertEqual(self.query("getRandomQuestRanking", {})["score"], 2501)
        type(self).measurements = dict(randomQuestBytesAtSteps500to2500=sizes,
            recentReceipts=len(self.saved()[KEY]["recent"]),
            permanentStepReceipts=sum(k[0] == "random-quest-step-v1" for k in self.records),
            storedBattleFeeds=sum("battle" in run for run in self.saved()[KEY]["runs"].values()))

    def test_repeat_clear_pool_and_per_run_completion_receipt(self):
        with patch.object(self.random, "choose", side_effect=self.ordinary):
            self.okay(self.step())
        # Trusted fixture advances to the final edge; the separate full-run test
        # pays every one of the 2500 steps without this fixture shortcut.
        def final_edge(player):
            player[KEY]["completions"]["1"] = 1
            player[KEY]["runs"]["1"].update(step=2499, status="in_progress", paidCost=7497)
        self.update(final_edge)
        before = self.saved()
        self.assertEqual(self.okay(self.query("checkCompleteQuestEx"))["reward"], dict(area={}, chapter={}, quest={}))
        self.assertEqual(self.saved(), before)
        with patch.object(self.random, "choose", side_effect=self.ordinary), patch.object(StoryCombat, "resolve", side_effect=self.fake_feed):
            self.okay(self.step(2499))
            self.okay(self.battle())
        with patch.object(self.random.boxes.rewards, "grant", wraps=self.random.boxes.rewards.grant) as grant:
            result = self.okay(self.query("checkCompleteQuestEx"))
            self.assertEqual(grant.call_args.args[1], self.data.routes[1]["sections"][0]["clearReward"])
            self.okay(self.query("checkCompleteQuestEx"))
            self.assertEqual(grant.call_count, 1)
        self.assertEqual(self.saved()[KEY]["completions"]["1"], 2)
        receipt = next(v for k, v in self.records.items() if k[0] == "random-quest-complete-v1")
        self.assertEqual(receipt["response"]["reward"], result["reward"])

    def test_execute_ex2_alias_and_soul_refusal(self):
        with patch.object(self.random, "choose", side_effect=self.ordinary):
            self.okay(self.query("executeQuestEx2", dict(PARAMS, operationId="d" * 32, expectedStep=0)))
        before = self.saved()
        self.assertIn("tariff", failure_message(self, self.query("useSoulToStep", dict(questType="random", lotteryId="lottery01"))))
        self.assertEqual(self.saved(), before)

    def test_every_random_entry_requires_authentication(self):
        for name in ("openQuest", "executeQuestEx", "executeQuestEx2", "checkCompleteQuestEx", "getChapterData",
                     "getQuestCompleteFlags", "getRandomQuestRanking", "openTreasureBox", "useSoulToStep"):
            self.assertIn("authentication", failure_message(self, self.query(name, session=None)))


class RandomRankingTests(RandomHarness):
    def test_true_multi_player_weekly_lifetime_ties_and_strict_read_only_queries(self):
        with patch.object(self.random, "choose", side_effect=self.ordinary):
            self.okay(self.step())
        period = period_at(self.now)
        board = self.records[ranking_key(period)]
        board["entries"].update({"aaa": dict(playerId="aaa", name="first", score=5),
                                "bbb": dict(playerId="bbb", name="tie", score=5)})
        before, records, commits = self.saved(), deepcopy(self.records), self.commits
        result = self.okay(self.query("getRandomQuestRanking", {}))
        self.assertEqual((result["score"], result["rank"]), (1, 3))
        self.assertEqual([r["playerId"] for r in result["ranking"].values()][:2], ["aaa", "bbb"])
        self.assertEqual(self.query("getRandomQuestRanking", {"period": "lifetime"})["score"], 1)
        self.assertEqual((self.saved(), self.records, self.commits), (before, records, commits))
        self.now += 8 * 86400
        self.assertEqual(self.query("getRandomQuestRanking", {})["rank"], -1)
        self.assertEqual(self.query("getRandomQuestRanking", {"period": period})["score"], 1)

    def test_board_has_no_128_player_cap(self):
        entries = {f"p{i:04}": dict(playerId=f"p{i:04}", name="p", score=i) for i in range(180)}
        self.records[ranking_key(period_at(self.now))] = dict(entries=entries)
        self.assertEqual(len(self.query("getRandomQuestRanking", {})["ranking"]), 180)

    def test_production_reader_issues_select_only_and_does_not_reserve_absent_keys(self):
        cur = Mock()
        cur.__enter__ = Mock(return_value=cur)
        cur.__exit__ = Mock(return_value=False)
        cur.fetchone.return_value = None
        con = Mock()
        con.cursor.return_value = cur
        con.__enter__ = Mock(return_value=con)
        con.__exit__ = Mock(return_value=False)
        with patch("app.business.random_quest_ranking.db.connection", return_value=con):
            self.assertIsNone(read_record(ranking_key("lifetime")))
        self.assertEqual(cur.execute.call_count, 1)
        self.assertTrue(cur.execute.call_args.args[0].startswith("SELECT "))


if __name__ == "__main__":
    unittest.main()
