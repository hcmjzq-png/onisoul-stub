"""Narrow story/1/1/1 MVP, independent of tutorial and legacy/debug patrol saves."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from functools import cached_property, partial
import json
from pathlib import Path
import re
from secrets import randbelow, token_hex
from time import time
from typing import Any, Callable

from app import state
from app.business import response_shapes
from app.business.action_points import recover_action_points, sync_action_point_timers
from app.business.adventure_obstacle_services import displayed_cost, section_at
from app.business.decks import character_id
from app.business.mission_chain import UNLOCK_BITS
from app.business.patrol_story import PatrolStory
from app.business.placeholders import make_handler
from app.business.player_services import PlayerServices, integer
from app.business.raid_battles import RaidBattles
from app.business.raid_encounters import RaidEncounters
from app.business.story_combat import StoryCombat
from app.business.story_rewards import StoryRewards, digest

KEY = "storyQuestMvpV1"
QUEST = "quest_1_0001"
SCOPE = dict(type="story", quest=1, chapter=1, area=1)
READS = frozenset({"openQuest", "getQuestProgress", "getChapterData", "getQuestCompleteFlags",
                   "getQuestRewardOpenFlags", "getQuestEncount", "getQuestBossPunish"})


class StoryQuest(PlayerServices):
    def __init__(self, service: Any, *, atomic: Callable | None = None,
                 clock: Callable[[], float] = time, load: Callable | None = None) -> None:
        super().__init__(service)
        self.atomic, self.clock = atomic or state.atomic, clock
        self.load = load or service.load_state

    @cached_property
    def config(self) -> dict:
        return json.loads((Path(__file__).resolve().parents[2] / "config/story-quest-mvp.json").read_text(encoding="utf-8"))

    @property
    def steps(self) -> int:
        steps = integer(self.config.get("steps"), 1)
        counts = [integer(row.get("stepCount"), -1) for key, row in self.table(QUEST).items()
                  if key.startswith("1_1_")]
        # The original terminal -1 section is one Boss step in this MVP policy.
        if steps != sum(1 if count == -1 else count for count in counts):
            raise ValueError("story steps do not match original sections")
        return steps

    @cached_property
    def raids(self) -> RaidEncounters:
        return RaidEncounters(RaidBattles(self.service))

    def register(self, registry: Any) -> None:
        for name in (*sorted(READS), "executeQuestEx", "checkCompleteQuestEx"):
            api = "quest/" + name
            previous = registry._handlers.get(api, make_handler(api))
            registry.register(api, partial(self.route, api, name, previous))
        api = "battle/executeBattle"
        previous = registry._handlers.get(api, make_handler(api))
        registry.register(api, partial(self.route, api, "battle", previous))

    @staticmethod
    def selected(name: str, params: dict) -> bool:
        if name in {"getQuestProgress", "getQuestEncount"}:
            return params.get("questType", "story") == "story" and params.get("questId", 1) == 1
        if params.get("questType") != "story":
            return False
        if name in {"openQuest", "getQuestCompleteFlags"}:
            return params.get("questId", 1) == 1
        if params.get("questId") != 1:
            return False
        if name == "getQuestRewardOpenFlags":
            return True
        if name == "getChapterData":
            return params.get("chapterId") == 1
        return params.get("chapterId") == 1 and params.get("areaId") == 1

    def route(self, api: str, name: str, previous: Callable, params: dict, session: dict | None) -> dict:
        if name == "battle":
            info = params.get("battleInformation")
            if (not isinstance(info, dict) or info.get("battleType") != "QUEST_BATTLE"
                    or info.get("questType") != "story"):
                return previous(params, session)
            actor = self.service._player_id(session)
            if not actor:
                return self.service._failure(api, "authentication required")
            # Ownership lookup, never a numeric range selector. Other modes and
            # encounters retain the entire prior dispatch chain unchanged.
            saved = self.load(actor).get(KEY, {})
            if str(info.get("encountId")) not in saved.get("encounters", {}):
                # JSON encountId is often a double; normalize without accepting
                # booleans, fractions, or arbitrarily large client values.
                try:
                    encounter = str(integer(info.get("encountId"), 1))
                except ValueError:
                    return previous(params, session)
                if encounter not in saved.get("encounters", {}):
                    return previous(params, session)
        elif not self.selected(name, params):
            return previous(params, session)
        return self.call(api, name, params, session, previous)

    def require_access(self, player: dict) -> None:
        if not player.get("entity", {}).get("created"):
            raise ValueError("created player required")
        if not self.service._unlock_bits(player) & UNLOCK_BITS["unlockQuest"]:
            raise ValueError("quest unlock prerequisites are not satisfied")

    def call(self, api: str, name: str, params: dict, session: dict | None, previous: Callable) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(api, "authentication required")
        try:
            if name in READS:
                player = deepcopy(self.load(actor))
                self.require_access(player)
                payload = self.read(name, player, params, partial(previous, params, session))
            else:
                with self.atomic(player_ids=(actor,)) as unit:
                    player = unit.players[actor]
                    self.require_access(player)
                    payload = getattr(self, name)(player, params)
            return response_shapes.success(api, deepcopy(payload))
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))

    @staticmethod
    def ledger(player: dict) -> dict:
        return player.setdefault(KEY, dict(schemaVersion=1, policyVersion="story-quest-mvp-stage1-v1",
                                          runs={}, encounters={}, operations={}, firstClear=None, events=[]))

    @staticmethod
    def current(player: dict) -> dict | None:
        saved = player.get(KEY, {})
        return saved.get("runs", {}).get(saved.get("currentRunId"))

    @staticmethod
    def position(step: int) -> dict:
        return dict(quest=1, chapter=1, area=1, step=step)

    def read(self, name: str, player: dict, params: dict, previous: Callable[[], dict]) -> dict:
        saved = player.get(KEY, {})
        run = self.current(player)
        step = run["step"] if run else 0
        cleared = bool(saved.get("firstClear"))
        # Legacy projections run only against this detached read copy. Their
        # setdefault calls never create real participation or reward records.
        patrol = PatrolStory(self.service)
        legacy_current = player.get(patrol.KEY, {}).get("current")
        legacy_selected = bool(legacy_current and (not run or legacy_current != run.get("legacyCurrent")))
        if name == "openQuest":
            return dict(addWork=False, questType="story", questIds={QUEST: {}})
        if name == "getQuestProgress":
            result = deepcopy(player.get("adventureV1", {}).get("progress", {}))
            if not run and not legacy_selected and result.get("story", {}).get("current", {}).get("quest") == 0:
                return result
            if not legacy_selected:
                position = self.position(step)
                result["story"] = dict(last=position, current=dict(position))
            else:
                result.update(patrol.progress(player, {}))
            return result
        if name == "getChapterData":
            result = patrol.chapter(player, params)
            result["area1"].update(step=float(step), maxStep=float(self.steps), complete=float(cleared))
            # Stage 1 cannot prove completion of an entire ten-area episode.
            result.update(complete=0.0, clearCount=0.0)
            return result
        if name == "getQuestCompleteFlags":
            result = {key: deepcopy(value["completeFlags"]) for key, value in
                      player.get("adventureV1", {}).get("quests", {}).items() if "completeFlags" in value}
            result.update(patrol.flags(player, params))
            result[QUEST]["chapter1"] = 0.0
            return result
        if name == "getQuestRewardOpenFlags":
            return patrol.reward_flags(player, params)
        if name == "getQuestEncount":
            if run and run["status"] == "pending":
                return {"story": dict(questId=QUEST, chapter=1.0, area=1.0, step=float(self.steps))}
            result = previous()
            story = result.get("story", {})
            if (run and run["status"] in {"won", "claimed"} and story.get("questId") == QUEST
                    and story.get("chapter") == 1 and story.get("area") == 1):
                result = {key: value for key, value in result.items() if key != "story"}
            return result
        # Pending resumes through getQuestEncount. Only a persisted win needs
        # the post-Boss script, which settles via checkCompleteQuestEx.
        return {"script": self.config["script"] if run and run["status"] == "won" else "none"}

    def response(self, player: dict, run: dict) -> dict:
        event = dict(eventType=0.0, eventScript="none")
        if run["status"] == "pending":
            event = dict(eventType=7.0, eventScript=self.config["script"],
                         encountInfo=dict(monsterId=self.config["monsterId"], encountId=float(run["encounterId"])))
        return dict(executeInfo=dict(step=float(run["step"]), missionPoint=float(
                    player["actionPoints"]["missionPoint"]["point"]), now=float(int(self.clock())), runId=run["runId"]),
                    eventInfo=event, rewardInfo={}, bonusInfo={})

    @staticmethod
    def check_run(params: dict, run: dict) -> None:
        if params.get("runId") is not None and params["runId"] != run["runId"]:
            raise ValueError("stale story run")

    def executeQuestEx(self, player: dict, params: dict) -> dict:
        operation = params.get("operationId")
        if not isinstance(operation, str) or not re.fullmatch(r"[0-9a-f]{32}", operation):
            raise ValueError("stable operationId required")
        saved = self.ledger(player)
        run = self.current(player)
        if run:
            self.check_run(params, run)
        if operation in saved["operations"]:
            if not run or saved["operations"][operation]["runId"] != run["runId"]:
                raise ValueError("stale story operation")
            # Replays never repeat a raid discovery event or other increment.
            return deepcopy(saved["operations"][operation]["response"])
        expected = integer(params.get("expectedStep"), 0, self.steps)
        if saved["firstClear"]:
            return self.response(player, run)
        if expected != (run["step"] if run else 0):
            raise ValueError("stale story step")
        if run and run["status"] == "pending" and run["step"] == self.steps:
            if saved["encounters"].get(str(run.get("encounterId"))) != run["runId"]:
                raise ValueError("no owned pending story encounter")
            # A fresh client transitionBattle first calls stepNext again. This
            # receipt syncs natural recovery and restores the same encounter;
            # it never charges, advances raids or allocates IDs.
            recover_action_points(player, int(self.clock()))
            payload = self.response(player, run)
            saved["operations"][operation] = dict(runId=run["runId"], step=run["step"],
                                                  response=deepcopy(payload))
            return payload
        if run and run["status"] not in {"exploring", "lost"}:
            raise ValueError("story encounter must be resolved")
        now = int(self.clock())
        recover_action_points(player, now)
        rows = self.table(QUEST)
        section, _ = section_at(rows, 1, 1, expected)
        cost = displayed_cost(rows, 1, 1, section)
        if cost < 0:
            raise ValueError("unknown mission-point cost")
        points = player["actionPoints"]["missionPoint"]
        if points["point"] < cost:
            raise ValueError("insufficient mission points")
        if not run or run["status"] == "lost":
            run_id = token_hex(16)
            run = dict(schemaVersion=1, policyVersion=self.config["policyVersion"], **SCOPE,
                       runId=run_id, step=0, paidSteps=[], status="exploring", winner=None,
                       battleSeed=token_hex(16), rewardSeed=token_hex(16), config=deepcopy(self.config),
                       configDigest=digest(self.config), legacy=dict(patrol=bool(player.get("patrolStoryV1"))),
                       sourceDigest=digest({k: v for k, v in rows.items() if k.startswith("1_1_")}),
                       createdAt=now)
            saved["runs"][run_id] = run
            saved["currentRunId"] = run_id
        points["point"] -= cost
        run["legacyCurrent"] = deepcopy(player.get("patrolStoryV1", {}).get("current"))
        run["step"] += 1
        run["paidSteps"].append(dict(operationId=operation, expectedStep=expected, step=run["step"],
                                     cost=cost, section=section, sourceDigest=digest(rows[f"1_1_{section}"]),
                                     balanceAfter=points["point"], createdAt=now, eventEnded=True))
        # Preserve discovery in the SAME transaction including the last step. The
        # owned story Boss takes display priority; a raid remains in its list.
        raid_event = self.raids.advance(player, 1, 1)
        if run["step"] == self.steps:
            encounter = randbelow(2_000_000_000) + 3_000_000
            while str(encounter) in saved["encounters"]:
                encounter = randbelow(2_000_000_000) + 3_000_000
            run.update(encounterId=encounter, status="pending",
                       monster=deepcopy(self.table("monster_story_1")[self.config["monsterId"]]))
            saved["encounters"][str(encounter)] = run["runId"]
        sync_action_point_timers(player, now)
        payload = self.response(player, run)
        if raid_event and run["step"] < self.steps:
            payload["eventInfo"] = raid_event
        run["paidSteps"][-1]["raidEvent"] = deepcopy(raid_event)
        saved["operations"][operation] = dict(runId=run["runId"], step=run["step"], response=deepcopy(payload))
        return payload

    def battle(self, player: dict, params: dict) -> dict:
        info = params["battleInformation"]
        if info.get("deckIndex") != {"attacker": 0, "defender": 0}:
            raise ValueError("story requires quest deck zero")
        saved = self.ledger(player)
        encounter = integer(info.get("encountId"), 1)
        run_id = saved["encounters"].get(str(encounter))
        if not run_id:
            raise ValueError("no owned story encounter")
        run = saved["runs"][run_id]
        self.check_run(info, run)
        if run.get("battle"):
            return deepcopy(run["battle"]["feed"])
        if saved.get("currentRunId") != run_id or run["status"] != "pending" or run["step"] != self.steps:
            raise ValueError("no owned pending story encounter")
        combat = StoryCombat(self.service)
        feed = combat.resolve(player, run["monster"], run["config"], run["battleSeed"], int(self.clock()))
        formation = deepcopy({"deck": player["decks"]["quest"]["0"], "characters": {
            character_id(value): player["characters"][character_id(value)]
            for value in player["decks"]["quest"]["0"]["ids"].values() if value != "empty"}})
        used = Counter(feed["information"]["battle"]["usedTactics"]["attacker"].values())
        if any(player.get("tactics", {}).get(code, {}).get("amount", 0) < amount for code, amount in used.items()):
            raise ValueError("not enough copies of a used tactic")
        for code, amount in used.items():
            player["tactics"][code]["amount"] -= amount
        run["battle"] = dict(seed=run["battleSeed"], formation=formation, configVersion=run["policyVersion"],
                             receiptId="battle:" + run_id, feed=deepcopy(feed))
        run["winner"] = feed["log"]["winner"]
        run["status"] = "won" if run["winner"] == "attacker" else "lost"
        run["eventEnded"] = True
        if run["status"] == "lost":
            run["step"] = 0
        return feed

    def checkCompleteQuestEx(self, player: dict, params: dict) -> dict:
        saved = self.ledger(player)
        run = self.current(player)
        if not run:
            raise ValueError("no trusted story run")
        self.check_run(params, run)
        empty = dict(reward=dict(area={}, chapter={}, quest={}), toInbox={})
        if saved["firstClear"]:
            return empty
        steps = run["paidSteps"]
        total = self.steps
        if (run["status"] != "won" or run["winner"] != "attacker" or run["step"] != total
                or not run.get("eventEnded") or not run.get("battle")
                or run["battle"]["feed"]["log"]["winner"] != "attacker"
                or run["battle"]["feed"]["information"]["defender"]["hp"] != 0
                or len(steps) != total or {s["step"] for s in steps} != set(range(1, total + 1))
                or any(s["expectedStep"] != s["step"] - 1 or s["cost"] <= 0 or not s["eventEnded"]
                       or saved["operations"].get(s["operationId"], {}).get("runId") != run["runId"] for s in steps)):
            raise ValueError("story requires all configured paid steps and a persisted victory")
        run_id = run["runId"]
        receipt = StoryRewards(self.service).grant(player, run, int(self.clock()))
        saved = player[KEY]
        run = saved["runs"][run_id]
        saved["firstClear"] = receipt
        run.update(status="claimed", rewards=deepcopy(receipt))
        saved["events"].append(dict(type="areaFirstClear", **{k: v for k, v in SCOPE.items() if k != "type"},
                                    runId=run_id, issuedId=receipt["issuedId"], createdAt=receipt["createdAt"]))
        return dict(reward=dict(area={key: float(value) for key, value in receipt["reward"].items()},
                                chapter={}, quest={}), toInbox={"area": {
                                    key: float(value) for key, value in receipt["toInbox"].items()
                                }} if receipt["toInbox"] else {})
