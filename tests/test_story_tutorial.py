"""Tutorial RPCs use production registration and transactional, disposable saves."""
from tests.test_audit_batch1_errors_missions import assert_failure, failure_message
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.business.adventure_events import AdventureEvents, StepIntent
from app.business.adventure_battles import AdventureBattles
from app.business.gameplay import GameplayService
from app.business.local_compat.local_player_reset import LocalPlayerReset
from app.business.story_completion_facts import KEY as FACTS, episode_facts, record_tutorial
from app.business.story_quest import KEY as ORDINARY, StoryQuest
from app.business.story_rewards import LEDGER
from app.business.story_tutorial import QUEST, StoryTutorial, TutorialRewards
from app.main import build_registry
from tests.test_story_stage22 import RewardCatalog
from tools.gameplay_smoke import MemoryState, MemorySessions

PARAMS = dict(questType="story", questId=0, chapterId=1, areaId=1, assets="map0")


class TutorialCatalog(RewardCatalog):
    def __init__(self):
        super().__init__()
        for path in (Path(__file__).parent/"fixtures/story_tutorial").glob("*.json"):
            if path.stem != "source-proof":
                self.rows[path.stem] = {**self.rows.get(path.stem, {}), **json.loads(path.read_bytes())[path.stem]}


class TutorialHarness(unittest.TestCase):
    catalog_factory = TutorialCatalog

    def setUp(self):
        self.states, self.sessions, self.lock = MemoryState(), MemorySessions(), threading.RLock()
        self.now, self.fail_commit, self.operation = 1_800_000_000, False, 0
        # Gameplay and response envelopes share the tutorial fixture clock.
        game_clock = patch("app.business.gameplay._now", side_effect=lambda: float(self.now))
        game_clock.start()
        self.addCleanup(game_clock.stop)
        self.enterContext(patch("app.protocol.envelope._now", side_effect=lambda: float(self.now)))
        self.catalog = self.catalog_factory()
        self.service = GameplayService(catalog=self.catalog, load_state=self.states.load,
            save_state=self.states.save, session_store=self.sessions)
        atomic = patch("app.state.atomic", self.atomic)
        atomic.start()
        self.addCleanup(atomic.stop)
        self.mount()
        self.session, _ = self.service._issue_login("tutorial-qa")
        self.pid = self.session["playerId"]
        self.okay(self.call("auth/createPlayer", dict(username="tutorial", countryId="country01",
            navigatorId="navi8000101", colorIndex="color1")))

    def mount(self):
        self.tutorial = StoryTutorial(self.service, atomic=self.atomic, clock=lambda: self.now)
        with patch("app.main.GameplayService", return_value=self.service), patch("app.main.StoryTutorial", return_value=self.tutorial):
            self.registry = build_registry()

    @contextmanager
    def atomic(self, *, player_ids, shared_keys=()):
        with self.lock:
            original = {pid:self.states.load(pid) for pid in player_ids}
            unit = SimpleNamespace(players=deepcopy(original), records={key:None for key in shared_keys})
            yield unit
            if self.fail_commit:
                raise state.StateConflictError("injected tutorial CAS failure")
            for pid, player in unit.players.items():
                if player != original[pid]:
                    self.states.save(player, pid)

    def saved(self):
        return self.states.load(self.pid)

    def update(self, change):
        player = self.saved()
        change(player)
        self.states.save(player, self.pid)

    def call(self, name, params=None, session=True):
        api = name if "/" in name else "quest/"+name
        status, body = self.registry.dispatch(api, dict(PARAMS) if params is None else params,
            self.session if session is True else session)
        self.assertEqual(status, 200, body)
        return body

    def okay(self, body):
        self.assertNotIn("errorReason", body, body)
        self.assertIsNot(body.get("succeeded"), False, body)
        return body

    def life(self):
        return StoryTutorial.life(self.saved())

    def active_run(self):
        return StoryTutorial.current(self.life()) if self.life() else None

    def execute(self, **extra):
        self.operation += 1
        return self.call("executeQuestEx", dict(PARAMS, operationId=f"{self.operation:032x}",
            expectedStep=(self.active_run() or {}).get("step", 0), **extra))

    def battle(self, **extra):
        return self.call("battle/executeBattle", dict(battleInformation=dict(battleType="QUEST_BATTLE",
            questType="story", encountId=self.active_run()["encounterId"], deckIndex=dict(attacker=0, defender=0), **extra)))

    def advance(self, until=10):
        while (self.active_run() or {}).get("step", 0) < until:
            result = self.okay(self.execute())
            if result["eventInfo"]["eventType"] in (6, 7):
                self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")

    def strong(self):
        # Battle-outcome fixtures, never used to claim natural starter balance.
        self.update(lambda p:[c.update(atk=3000, **{"def":3000, "int":3000}) for c in p["characters"].values()])

    def mission12(self):
        # Explicit prior-city prerequisite fixture. Tutorial and task12 are
        # executed normally; this test does not claim the whole city tutorial.
        def prepare(p):
            p["missions"]["11"] = "C"
            p["missionProgress"]["po_mission_00011"] = dict(state="closed", timestamp=self.now)
        self.update(prepare)
        for target in ("opened", "accepted"):
            self.okay(self.call("politic/mission/changeState", dict(missionIds=["po_mission_00012"], states=[target])))


class StoryTutorialTests(TutorialHarness):
    def api_battle(self, encounter):
        # Recovery tests accept only the ID delivered by an API response.
        return self.call("battle/executeBattle",dict(battleInformation=dict(battleType="QUEST_BATTLE",
            questType="story",encountId=encounter,deckIndex=dict(attacker=0,defender=0))))

    def test_native_default_requests_complete_ten_steps_and_task12(self):
        self.mission12()
        before=self.saved()
        self.assertEqual(self.okay(self.call("getQuestProgress",{}))["story"]["current"]["step"],0)
        self.assertEqual(self.call("getQuestCompleteFlags",dict(questType="story"))[QUEST]["chapter1"],0)
        self.assertEqual(self.saved(),before)
        self.okay(self.call("openQuest",dict(questType="story")))
        self.assertEqual(self.okay(self.call("getQuestProgress",{}))["story"]["current"]["step"],0)
        params=dict(questType="story",chapterId=1,areaId=1,assets="map0")
        initial=self.saved()["actionPoints"]["missionPoint"]["point"]
        for step in range(1,11):
            self.now+=2  # Native click/animation interval; no wall-clock sleep.
            result=self.okay(self.call("executeQuestEx",params))
            self.assertEqual(result["executeInfo"]["step"],step)
            if step in (5,10):
                encounter=result["eventInfo"]["encountInfo"]["encountId"]
                self.assertEqual(self.okay(self.api_battle(encounter))["log"]["winner"],"attacker")
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"],initial-10)
        self.okay(self.call("checkCompleteQuestEx",dict(questType="story",chapterId=1,areaId=1)))
        self.assertEqual(self.call("getQuestCompleteFlags",dict(questType="story"))[QUEST]["chapter1"],1)
        for target in ("finished","closed"):
            self.okay(self.call("politic/mission/changeState",dict(missionIds=["po_mission_00012"],states=[target])))
        sentinel=lambda p,s:dict(delegated=True)
        self.assertEqual(self.tutorial.route("quest/getQuestProgress","getQuestProgress",sentinel,{},self.session),dict(delegated=True))
        self.mount()
        self.session, _ = self.service._issue_login("tutorial-qa")
        frozen = self.saved()
        self.assertEqual(frozen["adventureV1"]["progress"]["story"]["current"]["quest"], 0)
        position = dict(quest=1, chapter=1, area=1, step=0)
        self.assertEqual(self.okay(self.call("getQuestProgress", {}))["story"], dict(current=position, last=position))
        self.assertEqual(self.saved(), frozen)
        ordinary = dict(PARAMS, questId=1, expectedStep=0, operationId="f" * 32)
        self.okay(self.call("executeQuestEx", ordinary))
        self.assertEqual(self.okay(self.call("getQuestProgress", {}))["story"]["current"], dict(position, step=1))

    def test_native_pending_relogin_restores_encounter_from_apis_only(self):
        self.mission12()
        self.okay(self.call("openQuest",dict(questType="story")))
        params=dict(questType="story",chapterId=1,areaId=1,assets="map0")
        for step in range(1,11):
            self.now+=2
            result=self.okay(self.call("executeQuestEx",params))
            self.assertEqual(result["executeInfo"]["step"],step)
            if step not in (5,10):
                continue
            self.mount()
            self.session,_=self.service._issue_login("tutorial-qa")
            before=self.saved()
            self.assertEqual(self.okay(self.call("getQuestProgress", {}))["story"]["current"],
                             dict(quest=0, chapter=1, area=1, step=step))
            with patch("app.business.story_tutorial.randbelow",side_effect=AssertionError("recovery rerolled encounter")):
                found=self.okay(self.call("getQuestEncount",{}))["story"]
                recovered=self.okay(self.call("executeQuestEx",params))
            self.assertEqual(recovered["eventInfo"],result["eventInfo"])
            encounter=recovered["eventInfo"]["encountInfo"]["encountId"]
            self.assertEqual(encounter,found["encountId"])
            self.assertEqual(self.saved(),before)
            strict=self.okay(self.call("executeQuestEx",dict(params,operationId=f"{step:032x}",expectedStep=step)))
            self.assertEqual(strict["eventInfo"]["encountInfo"]["encountId"],encounter)
            self.assertIn("stale",failure_message(self, self.call("executeQuestEx",dict(params,operationId=f"{1000+step:032x}",expectedStep=step-1))))
            self.assertEqual(self.okay(self.api_battle(encounter))["log"]["winner"],"attacker")
        self.okay(self.call("checkCompleteQuestEx",dict(questType="story",chapterId=1,areaId=1)))

    def test_native_duplicate_road_requests_replay_inside_window_and_partial_intents_fail(self):
        self.mission12()
        self.okay(self.call("openQuest",dict(questType="story")))
        params=dict(questType="story",chapterId=1,areaId=1,assets="map0")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.okay(self.call("executeQuestEx",params)),range(2)))
        self.assertEqual(results[0],results[1])
        before=self.saved()
        self.assertEqual(self.call("executeQuestEx",params),results[0])
        self.assertEqual(self.saved(),before)
        for partial in (dict(operationId="a"*32),dict(expectedStep=1),dict(operationId=None,expectedStep=1)):
            assert_failure(self, self.call("executeQuestEx",dict(params,**partial)))
            self.assertEqual(self.saved(),before)
        self.now+=2
        self.assertEqual(self.okay(self.call("executeQuestEx",params))["executeInfo"]["step"],2)

    def test_legacy_default_reads_and_pending_bridge_restore_without_saved_id_lookup(self):
        p=self.saved()
        events=AdventureEvents(self.service)
        events.open_story(p,dict(questType="story"))
        for expected in range(5): events.step(p,PARAMS,StepIntent(self.pid,f"native-legacy-{expected}",expected))
        self.states.save(p,self.pid)
        before=self.saved()
        for omitted in ({},{"questId":None},{"questId":""}):
            self.assertEqual(self.okay(self.call("getQuestProgress",omitted))["story"]["current"]["step"],5)
            self.assertEqual(self.okay(self.call("getQuestEncount",omitted))["story"]["encountId"],5)
        self.assertEqual(self.saved(),before)
        params=dict(questType="story",chapterId=1,areaId=1,assets="map0")
        recovered=self.okay(self.call("executeQuestEx",params))
        self.assertEqual(self.okay(self.api_battle(recovered["eventInfo"]["encountInfo"]["encountId"]))["log"]["winner"],"attacker")
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"],before["actionPoints"]["missionPoint"])
        sentinel=lambda p,s:dict(delegated=True)
        for name in ("getQuestProgress","getQuestEncount","openQuest","executeQuestEx"):
            self.assertEqual(self.tutorial.route("quest/"+name,name,sentinel,dict(PARAMS,questId=1),self.session),dict(delegated=True))

    def test_zero_mp_rejects_both_intents_and_read_shapes_are_stable(self):
        self.mission12()
        self.okay(self.call("openQuest",dict(questType="story")))
        self.update(lambda p:p["actionPoints"]["missionPoint"].update(point=0,confirmTime=float(self.now)))
        before=self.saved()
        for params in (dict(PARAMS),dict(PARAMS,operationId="a"*32,expectedStep=0)):
            self.assertIn("insufficient mission points",failure_message(self, self.call("executeQuestEx",params)))
            self.assertEqual(self.saved(),before)
        flags=self.call("getQuestCompleteFlags",dict(questType="story"))
        self.assertEqual(flags,{QUEST:{f"chapter{i}":0.0 for i in range(1,6)}})
        self.assertTrue(all(type(value) is float for value in flags[QUEST].values()))
        reward=self.call("getQuestRewardOpenFlags",dict(questType="story",questId=None))
        self.assertEqual({k:v for k,v in reward.items() if k not in ("now","succeeded")},
                         {f"chapter{i}":False for i in range(1,6)})
        auto=self.okay(self.call("getAutoStep",{}))
        self.assertEqual({k:v for k,v in auto.items() if k not in ("now","succeeded")},
                         dict(autoEnabled=False,modes=[],step=0.0,mutationApi="quest/executeQuestEx"))
        self.assertEqual(self.saved(),before)

    def test_policy_drift_and_malformed_table_events_fail_cleanly(self):
        before=self.saved()
        with patch.object(self.tutorial,"config",dict(self.tutorial.config,policyVersion="unknown")):
            self.assertIn("policyVersion",failure_message(self, self.call("openQuest")))
        self.assertEqual(self.saved(),before)
        rows=self.catalog.load(QUEST)
        variants=[]
        for value in (None,[],{},"",["bad"],[100],[100,1,None,"none","none","none","none"]):
            changed=deepcopy(rows)
            changed["1_1_1"]["event1"]=value
            variants.append(changed)
        changed=deepcopy(rows)
        changed["1_1_1"]=None
        variants.append(changed)
        for changed in variants:
            with self.subTest(event=changed["1_1_1"]),patch.object(self.tutorial,"table",side_effect=lambda name:changed if name==QUEST else self.catalog.load(name)):
                with self.assertRaises(ValueError): self.tutorial.layout()
                assert_failure(self, self.call("openQuest"))
                self.assertEqual(self.saved(),before)

    def test_reset_keeps_legacy_prefixes_zero_through_five(self):
        for count in range(6):
            p=self.saved()
            events=AdventureEvents(self.service)
            events.open_story(p,dict(questType="story"))
            for expected in range(count): events.step(p,PARAMS,StepIntent(self.pid,f"reset-{count}-{expected}",expected))
            fresh=LocalPlayerReset(self.service).fresh(self.pid,p)
            self.assertEqual(fresh["adventureV1"],p["adventureV1"])

    def test_ten_paid_events_collection_first_clear_and_natural_task12_reward(self):
        self.mission12()
        initial = self.saved()
        events, collections = [], []
        for step in range(1, 11):
            result = self.okay(self.execute())
            events.append(result["eventInfo"]["eventType"])
            chapter = self.okay(self.call("getChapterData"))["area1"]
            collections.append(sum(chapter[f"item{i}"]["open"] for i in range(1, 5)))
            self.assertEqual(bool(result["bonusInfo"]), step == 8)
            if step in (5, 10):
                recovery = self.okay(self.execute())
                self.assertEqual(recovery["eventInfo"],result["eventInfo"])
                self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        self.assertEqual(events, [1,1,3,2,6,3,1,3,1,7])
        self.assertEqual(collections, [0,0,1,2,2,3,3,4,4,4])
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], initial["actionPoints"]["missionPoint"]["point"]-10)
        self.assertFalse(episode_facts(self.saved(), 0, 1))
        result = self.okay(self.call("checkCompleteQuestEx"))
        area = result["reward"]["area"]
        for item, count in dict(item01_0091901=1, item01_0080201=1, item11_0000101=5000, item07_0010005=3, item07_0010003=3).items():
            self.assertEqual(area[item], count)
        receipt = self.saved()[LEDGER]["tutorial:q0:first"]
        self.assertEqual(receipt["components"]["D"]["countrySource"], "country_00101_random")
        self.assertEqual(receipt["sourceTable"], QUEST+"_reward")
        self.assertEqual((result["reward"]["chapter"], result["reward"]["quest"]), ({}, {}))
        self.assertEqual(len(episode_facts(self.saved(), 0, 1)), 1)
        self.assertFalse(episode_facts(self.saved(), 1, 1))
        for target in ("finished", "closed"):
            self.okay(self.call("politic/mission/changeState", dict(missionIds=["po_mission_00012"], states=[target])))
        final = self.saved()
        self.assertEqual(final["missions"]["12"], "C")
        self.assertEqual(final["missionRewards"]["po_mission_00012"]["items"]["item11_0000101"], 5000)
        self.assertEqual(self.call("checkCompleteQuestEx")["reward"], dict(area={}, chapter={}, quest={}))
        self.assertEqual(self.call("politic/mission/changeState", dict(missionIds=["po_mission_00012"], states=["closed"]))["reward"], {})
        self.assertEqual(self.saved(), final)

    def test_legacy_each_prebattle_prefix_continues_with_no_duplicate_reward(self):
        for count in range(5):
            with self.subTest(prefix=count):
                self.session,_=self.service._issue_login("prefix-count-"+str(count))
                self.pid=self.session["playerId"]
                self.okay(self.call("auth/createPlayer",dict(username="prefixcount"+str(count),countryId="country01",
                    navigatorId="navi8000101",colorIndex="color1")))
                p=self.saved()
                events=AdventureEvents(self.service)
                events.open_story(p,dict(questType="story"))
                for expected in range(count): events.step(p,PARAMS,StepIntent(self.pid,f"prefix-{count}-{expected}",expected))
                self.states.save(p,self.pid)
                before=self.saved()
                self.okay(self.call("openQuest"))
                self.assertEqual(self.saved()["characters"],before["characters"])
                self.assertEqual(self.saved()["items"],before["items"])
                self.assertEqual(self.saved()["actionPoints"],before["actionPoints"])
                self.advance()
                self.okay(self.call("checkCompleteQuestEx"))
                self.assertEqual(len(episode_facts(self.saved(),0,1)),1)

    def test_all_five_reconnect_states_are_read_only_and_battles_replay(self):
        self.strong()
        for step in range(1,11):
            self.okay(self.execute())
            if step in (2,5,10):
                before = self.saved()
                self.mount()
                self.session, _ = self.service._issue_login("tutorial-qa")
                self.assertEqual(self.call("getQuestProgress")["story"]["current"]["step"], step)
                self.assertEqual("story" in self.call("getQuestEncount"), step in (5,10))
                self.assertEqual(self.saved(), before)
            if step in (5,10):
                feed = self.okay(self.battle())
                frozen = self.saved()
                self.assertEqual(self.battle(), feed)
                self.assertEqual(self.saved(), frozen)
        for claimed in (False,True):
            if claimed: self.okay(self.call("checkCompleteQuestEx"))
            before = self.saved()
            self.mount()
            self.assertEqual(self.call("getQuestProgress")["story"]["current"]["step"],10)
            self.assertEqual(self.call("getChapterData")["complete"], int(claimed))
            self.assertEqual(self.call("getQuestEncount").get("story"), None)
            self.assertEqual(self.saved(), before)

    def test_loss_at_each_battle_resets_run_and_never_reissues_permanent_drops(self):
        for terminal in (5,10):
            with self.subTest(terminal=terminal):
                self.scenario_loss(terminal)

    def scenario_loss(self, terminal):
        self.strong()
        if self.life():
            # Each subcase has its own disposable account, no live database.
            self.session,_ = self.service._issue_login("tutorial-loss-10")
            self.pid=self.session["playerId"]
            self.okay(self.call("auth/createPlayer", dict(username="loss10",countryId="country01", navigatorId="navi8000101", colorIndex="color1")))
            self.strong()
        self.advance(terminal-1)
        self.okay(self.execute())
        self.update(lambda p:[c.update(atk=0,**{"def":0,"int":0}) for c in p["characters"].values()])
        before = self.saved()
        feed = self.okay(self.battle())
        self.assertEqual(feed["log"]["winner"],"defender")
        self.assertEqual(feed["result"]["payment"],{})
        self.assertEqual(self.active_run()["step"],0)
        self.assertNotIn(FACTS,self.saved())
        self.assertIn("terminal victory",failure_message(self, self.call("checkCompleteQuestEx")))
        self.strong()
        old_issuances={k:v for k,v in before.get(LEDGER,{}).items() if k.startswith("tutorial:q0:")}
        self.advance()
        for key,receipt in old_issuances.items(): self.assertEqual(self.saved()[LEDGER][key],receipt)
        self.okay(self.call("checkCompleteQuestEx"))
        self.assertEqual(len(self.saved()[FACTS]["events"]),1)
        self.assertEqual(len(self.life()["runs"]),2)

    def test_old_prefix_pending_and_settled_battle_migrate_without_regrant(self):
        for settled in (False,True):
            with self.subTest(settled=settled):
                self.session,_=self.service._issue_login("prefix-"+str(settled))
                self.pid=self.session["playerId"]
                self.okay(self.call("auth/createPlayer",dict(username="prefix"+str(settled),countryId="country01", navigatorId="navi8000101", colorIndex="color1")))
                events=AdventureEvents(self.service)
                p=self.saved()
                events.open_story(p,dict(questType="story"))
                for expected in range(5): events.step(p,PARAMS,StepIntent(self.pid,f"legacy-{expected}",expected))
                if settled:
                    # Original legacy first-turn solver, not a fabricated receipt.
                    # Its validated owned formation must have enough original ATK.
                    base=self.catalog.load("character")
                    candidates=[(k,v) for k,v in base.items() if v.get("atk",0)>=1000]
                    if not candidates:
                        # fixture has a genuine high-ATK ordinary card
                        self.fail("legacy compatibility fixture lacks a high-ATK original card")
                    k,c=candidates[0]
                    template=deepcopy(next(iter(p["characters"].values())))
                    template.update(baseId=k,grade=1,level=1,skills={},**{s:c[s] for s in ("atk","def","int")})
                    p["characters"]["900"]=template
                    p["decks"]["quest"]["0"]["ids"]={str(i):900.0 if i==4 else "empty" for i in range(5)}
                    AdventureBattles(self.service).settle_tutorial_win(p,dict(battleInformation=dict(battleType="QUEST_BATTLE",questType="story",encountId=5,deckIndex=dict(attacker=0,defender=0))))
                self.states.save(p,self.pid)
                before=self.saved()
                self.call("getChapterData")
                self.assertEqual(self.saved(),before)
                self.okay(self.call("openQuest"))
                self.assertEqual(self.saved()["characters"],before["characters"])
                self.assertEqual(self.saved()["items"],before["items"])
                self.assertEqual(self.saved()["actionPoints"],before["actionPoints"])
                self.strong()
                if not settled: self.okay(self.battle())
                self.advance()
                self.okay(self.call("checkCompleteQuestEx"))
                self.assertTrue(self.saved()[LEDGER]["tutorial:q0:step:3"]["legacy"])

    def test_full_inventory_atomic_first_reward_concurrent_retry_and_reset(self):
        self.strong()
        self.advance()
        limit=int(self.service._possession_limits(self.saved())["character"]["result"])
        self.update(lambda p:p["characters"].update({str(1000+i):deepcopy(p["characters"]["1"]) for i in range(limit-len(p["characters"]))}))
        before=self.saved()
        self.fail_commit=True
        self.assertIn("CAS failure",failure_message(self, self.call("checkCompleteQuestEx")))
        self.assertEqual(self.saved(),before)
        self.fail_commit=False
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda _:self.call("checkCompleteQuestEx"),range(2)))
        self.assertEqual(sum(bool(r["reward"]["area"]) for r in results),1)
        receipt=self.saved()[LEDGER]["tutorial:q0:first"]
        self.assertEqual(receipt["reward"],receipt["toInbox"])
        self.assertEqual(len(self.saved()[FACTS]["events"]),1)
        old=self.saved()
        fresh=LocalPlayerReset(self.service).fresh(self.pid,old)
        self.assertEqual(fresh[FACTS],old[FACTS])
        self.assertEqual(StoryTutorial.life(fresh),self.life())
        self.assertEqual(fresh[LEDGER],old[LEDGER])

    def test_full_inventory_road_and_collection_reward_parcels_replay_once(self):
        limit=int(self.service._possession_limits(self.saved())["character"]["result"])
        self.update(lambda p:p["characters"].update({str(1000+i):deepcopy(p["characters"]["1"]) for i in range(limit-len(p["characters"]))}))
        for step in range(1,9):
            result=self.okay(self.execute())
            if step in (3,6,8):
                self.assertEqual(result["toInbox"]["reward"],result["rewardInfo"])
            if step == 8:
                self.assertEqual(result["toInbox"]["bonus"],result["bonusInfo"])
                frozen=self.saved()
                retry=dict(PARAMS,operationId=f"{self.operation:032x}",expectedStep=7)
                self.assertEqual(self.call("executeQuestEx",retry),result)
                self.assertEqual(self.saved(),frozen)
            if step == 5: self.okay(self.battle())

    def test_forged_flags_or_cached_mission_group_never_complete_task12(self):
        self.mission12()
        self.update(lambda p:p["missionChecks"].update(po_mission_00012=[1]))
        self.assertIn("not satisfied",failure_message(self, self.call("politic/mission/changeState",dict(missionIds=["po_mission_00012"],states=["finished"]))))
        self.assertNotIn(FACTS,self.saved())
        self.strong()
        self.advance()
        p=self.saved()
        run=StoryTutorial.current(StoryTutorial.life(p))
        for change in (lambda r:r["paidSteps"][0].update(cost=0), lambda r:r["paidSteps"].pop(),lambda r:r.update(status="completed")):
            copy=deepcopy(p)
            life=StoryTutorial.life(copy)
            damaged=StoryTutorial.current(life)
            change(damaged)
            receipt=dict(issued=True,issuedId="tutorial:q0:first",sourceTable=QUEST+"_reward",sourceId="quest_1_0001_09_001")
            with self.assertRaises(ValueError): record_tutorial(copy,life,damaged,receipt,self.now)
            self.assertNotIn(FACTS,copy)

    def test_intent_authentication_and_narrow_delegation(self):
        initial=self.saved()
        self.assertIn("authentication",self.call("executeQuestEx",session=None)["errorReason"])
        self.assertIn("operationId",failure_message(self, self.call("executeQuestEx",dict(PARAMS,operationId="invalid",expectedStep=0))))
        self.assertEqual(self.saved(),initial)
        first=self.okay(self.execute())
        frozen=self.saved()
        intent=dict(PARAMS,operationId=f"{1:032x}",expectedStep=0)
        self.assertEqual(self.call("executeQuestEx",intent),first)
        self.assertEqual(self.saved(),frozen)
        self.assertIn("stale",failure_message(self, self.call("executeQuestEx",dict(intent,expectedStep=1))))
        sentinel=lambda p,s:dict(delegated=True)
        for name,params in (("executeQuestEx",dict(PARAMS,questId=1)),("executeQuestEx",dict(PARAMS,questType="random")),
                ("getQuestProgress",dict(questId=1)),("battle",dict(battleInformation=dict(battleType="RAID_BATTLE",questType="story",encountId=5))),
                ("battle",dict(battleInformation=dict(battleType="QUEST_BATTLE",questType="story",encountId=123)))):
            self.assertEqual(self.tutorial.route("quest/"+name,name,sentinel,params,self.session),dict(delegated=True))

    def test_registry_twenty_ordinary_areas_do_not_shadow_tutorial_or_add_tutorial_facts(self):
        self.strong()
        self.mission12()
        self.advance()
        self.okay(self.call("checkCompleteQuestEx"))
        tutorial, facts = deepcopy(self.life()), deepcopy(self.saved()[FACTS])
        self.update(lambda p:p["actionPoints"]["missionPoint"].update(point=5000,maxPoint=5000))
        for chapter in (1,2):
            for area in range(1,11):
                location=dict(questType="story",questId=1,chapterId=chapter,areaId=area)
                for expected in range(15):
                    self.operation+=1
                    result=self.okay(self.call("executeQuestEx",dict(location,expectedStep=expected,operationId=f"{self.operation:032x}")))
                    if result["eventInfo"]["eventType"] in (6,7):
                        run=StoryQuest.current(self.saved())
                        result=self.okay(self.call("battle/executeBattle",dict(battleInformation=dict(battleType="QUEST_BATTLE",questType="story",
                            encountId=run["encounterId"],deckIndex=dict(attacker=0,defender=0)))))
                        self.assertEqual(result["log"]["winner"],"attacker")
                self.okay(self.call("checkCompleteQuestEx",location))
                self.assertEqual(self.call("getQuestProgress",location)["story"]["current"]["quest"],1)
        self.assertEqual(len(self.saved()[ORDINARY]["completions"]),20)
        self.assertEqual(self.life(),tutorial)
        self.assertEqual(episode_facts(self.saved(),0,1),list(facts["events"].values()))
        for chapter in (1,2):
            self.assertEqual(len(episode_facts(self.saved(),1,chapter)),1)
        ordinary_areas = [f for f in self.saved()[FACTS]["events"].values()
                          if f.get("source") == "ordinary_story" and f.get("unit") == "area"]
        self.assertEqual(len(ordinary_areas),20)
        self.assertTrue(all(f["quest"] == 1 for f in ordinary_areas))
        self.assertEqual(len(self.saved()[FACTS]["events"]),len(facts["events"])+22)
        self.assertEqual(self.call("getChapterData")["area1"]["step"],10)
