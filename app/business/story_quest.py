"""Trusted patrol story ledger; legacy/debug projections confer no authority."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from functools import cached_property, partial
import json
from pathlib import Path
import re
from secrets import token_hex
from time import time
from typing import Any, Callable

from app import state
from app.business import response_shapes
from app.business.action_points import recover_action_points, sync_action_point_timers
from app.business.adventure_obstacle_services import displayed_cost, section_at
from app.business.decks import character_id
from app.business.mission_chain import UNLOCK_BITS
from app.business.placeholders import make_handler
from app.business.player_services import PlayerServices, integer
from app.business.card_issuance import CardChannel, CardIssuance
from app.business.raid_battles import RaidBattles
from app.business.raid_encounters import RaidEncounters
from app.business.reward_delivery import grant_or_parcel
from app.business.story_combat import StoryCombat
from app.business.story_archive import compact_story
from app.business.story_completion_facts import (
    episode_complete, episode_facts, record_ordinary_episode, record_ordinary_area, record_ordinary_quest,
)
from app.business.story_policy import StoryPolicy
from app.business.story_rewards import StoryRewards, digest, LEDGER

# Stage 1 permanent issuance records stay in place, including deferred components.
KEY = "storyQuestMvpV1"
QUEST = "quest_1_0001"
SCOPE = dict(type="story", quest=1, chapter=1, area=1)
READS = frozenset({"openQuest", "getQuestProgress", "getChapterData", "getQuestCompleteFlags",
                   "getQuestRewardOpenFlags", "getQuestEncount", "getQuestBossPunish"})
ALIASES = dict(exploring="in_progress", pending="pending_battle", lost="defeated", won="won_unclaimed", claimed="completed")
POLICY_VERSION = "story-quest-stage32-v1"


def area_key(quest: int, chapter: int, area: int) -> str:
    """The historical unqualified namespace is reserved exclusively for q1."""
    return f"{chapter}_{area}" if quest == 1 else f"story:{quest}:{chapter}:{area}"


def operation_key(quest: int, chapter: int, area: int, operation: str) -> str:
    # Preserve q1's original global operation identities and saved retry payloads.
    return operation if quest == 1 else f"story:{quest}:{chapter}:{area}:{operation}"


class StoryQuest(PlayerServices):
    def __init__(self, service: Any, *, atomic: Callable | None = None,
                 clock: Callable[[], float] = time, load: Callable | None = None) -> None:
        super().__init__(service)
        self.atomic, self.clock = atomic or state.atomic, clock
        self.load = load or service.load_state
        self.read_load = (load if load is not None else lambda actor: service._read_state(actor, prepare=False)[0])

    @cached_property
    def config(self) -> dict:
        return json.loads((Path(__file__).resolve().parents[2] / "config/story-quest-stage21.json").read_text(encoding="utf-8"))

    @cached_property
    def patrol_calibration(self) -> dict:
        path = Path(__file__).resolve().parents[2] / "config/story-patrol-ch35-enemies.json"
        return json.loads(path.read_text(encoding="utf-8"))

    def run_config(self, quest: int, chapter: int, layout: dict) -> dict:
        config = deepcopy(self.config)
        if quest != 1 or chapter not in (3, 4, 5) or config["schemaVersion"] == 1:
            return config
        calibration = self.patrol_calibration
        monster_ids = {event[3] for row in layout["sections"]
                       for _, event in self.policy.candidates(row) if event[1] in (6, 7)}
        profiles = {}
        for monster_id in sorted(monster_ids):
            profile = calibration["enemies"].get(monster_id)
            if not isinstance(profile, dict):
                raise ValueError("story enemy calibration missing")
            profiles[monster_id] = {stat: integer(profile.get(stat), 1) for stat in ("atk", "def", "int")}
        config.update(policyVersion=calibration["policyVersion"], calibratedEnemyStats=profiles,
                      enemyStatsSource=calibration["enemyStatsSource"],
                      overkillMultiplier=integer(calibration["overkillMultiplier"], 2, 2),
                      overkillSource=calibration["overkillSource"])
        return config

    @staticmethod
    def encounter_config(run: dict, monster_id: str, monster: dict) -> dict:
        config = dict(deepcopy(run["config"]), monsterId=monster_id)
        profiles = config.pop("calibratedEnemyStats", None)
        if profiles is not None:
            if monster_id not in profiles:
                raise ValueError("story enemy outside frozen calibration")
            integer(monster.get("maxHp"), 1)
            source = config.pop("enemyStatsSource")
            for stat, value in profiles[monster_id].items():
                config["enemy"][stat] = dict(value=value, source=source)
        return config

    @cached_property
    def policy(self) -> StoryPolicy:
        return StoryPolicy(self.service)

    @property
    def steps(self) -> int:
        total = self.policy.layout(1, 1)["steps"]
        if self.config.get("schemaVersion") == 1 and self.config.get("steps") != total:
            raise ValueError("story steps do not match original sections")
        return total

    @cached_property
    def raids(self) -> RaidEncounters:
        return RaidEncounters(RaidBattles(self.service))

    @property
    def full_rewards(self) -> bool:
        if self.config.get("schemaVersion") == 1:
            return False  # Explicit historical Stage 1 policy, never implicit fallback.
        if self.config.get("rewardPolicy") != "patrol-rewards-v1":
            raise ValueError("unsupported story reward policy version")
        return True

    def register(self, registry: Any) -> None:
        for name in (*sorted(READS), "getAutoStep", "executeQuestEx", "checkCompleteQuestEx", "battle"):
            api = "battle/executeBattle" if name == "battle" else "quest/" + name
            previous = registry._handlers.get(api, make_handler(api))
            registry.register(api, partial(self.route, api, name, previous))

    @staticmethod
    def selected(name: str, params: dict) -> bool:
        if name == "getAutoStep":
            return params.get("questType", "story") == "story" and params.get("questId", 1) != 0
        if name == "getQuestEncount":
            return params.get("questType", "story") == "story"
        if name in {"getQuestProgress", "getQuestEncount"}:
            return params.get("questType", "story") == "story" and params.get("questId", 1) != 0
        return params.get("questType") == "story" and params.get("questId", 1) != 0

    def route(self, api: str, name: str, previous: Callable, params: dict, session: dict | None) -> dict:
        if name == "battle":
            info = params.get("battleInformation")
            if (not isinstance(info, dict) or info.get("battleType") != "QUEST_BATTLE" or info.get("questType") != "story"):
                return previous(params, session)
            actor = self.service._player_id(session)
            if not actor:
                return self.service._failure(api, "authentication required")
            try:
                encounter = str(integer(info.get("encountId"), 1))
            except ValueError:
                return previous(params, session)
            if encounter not in self.load(actor).get(KEY, {}).get("encounters", {}):
                return previous(params, session)
        elif not self.selected(name, params):
            return previous(params, session)
        return self.call(api, name, params, session, previous)

    def require_access(self, player: dict) -> None:
        if not player.get("entity", {}).get("created"):
            raise ValueError("created player required")
        if not self.service._unlock_bits(player) & UNLOCK_BITS["unlockQuest"]:
            raise ValueError("quest unlock prerequisites are not satisfied")

    def empty_city_snapshot(self, name: str, params: dict, player: dict) -> bool:
        # The PC queries these snapshots while entering town, before task 12.
        if name == "getQuestProgress":
            allowed = {"token"}
        elif name == "getQuestCompleteFlags" and params.get("questType") == "story":
            allowed = {"questType", "token"}
        else:
            return False
        return (params.keys() <= allowed and player.get("entity", {}).get("created")
                and "adventureV1" not in player and KEY not in player
                and not self.service._unlock_bits(player) & UNLOCK_BITS["unlockQuest"])

    def call(self, api: str, name: str, params: dict, session: dict | None, previous: Callable) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(api, "authentication required")
        try:
            if name != "battle" and "questId" in params:
                self.quest(params, allow_tutorial=name == "getQuestEncount")
            if name in {"executeQuestEx", "checkCompleteQuestEx"}:
                self.location(params)
            if name in READS or name == "getAutoStep":
                player = self.read_load(actor)
                if self.empty_city_snapshot(name, params, player):
                    return response_shapes.success(api)
                tutorial_read = (name in {"getQuestProgress", "getQuestEncount"}
                    and params.get("questId", 0) == 0 and self.pending_tutorial(player))
                if tutorial_read:
                    # Tutorial recovery precedes unlockQuest. Persisted story
                    # history (e.g. after a local rebuild) cannot gate that read.
                    if not player.get("entity", {}).get("created"):
                        raise ValueError("created player required")
                else:
                    self.require_access(player)
                payload = self.read(name, player, params, partial(previous, params, session))
            else:
                with self.atomic(player_ids=(actor,)) as unit:
                    player = unit.players[actor]
                    self.require_access(player)
                    payload = getattr(self, name)(player, params)
            if name == "battle":
                payload = dict(payload, now=float(payload["log"]["time"]))
            return response_shapes.success(api, deepcopy(payload))
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))

    @staticmethod
    def ledger(player: dict) -> dict:
        saved = player.setdefault(KEY, dict(schemaVersion=2, policyVersion=POLICY_VERSION,
            runs={}, encounters={}, operations={}, firstClear=None, events=[]))
        saved.setdefault("completions", {})
        saved.setdefault("encounterRecords", {})
        saved.update(schemaVersion=2, policyVersion=POLICY_VERSION)
        # Compact old Stage 2.1 duplicates on writes only. Legacy v1 receipts
        # without an encounter record remain readable in their original place.
        for run in saved["runs"].values():
            record = saved["encounterRecords"].get(str(run.get("encounterId")), {})
            if run.get("battle") and record.get("battle") == run["battle"]:
                run.pop("battle")
        return saved

    @staticmethod
    def battle_receipt(player: dict, run: dict) -> dict | None:
        record = player.get(KEY, {}).get("encounterRecords", {}).get(str(run.get("encounterId")), {})
        return record.get("battle") or run.get("battle")

    @staticmethod
    def pending_tutorial(player: dict) -> dict | None:
        return next((e for e in player.get("adventureV1", {}).get("storyLifecycle", {}).get("events", {}).values()
                     if e.get("status") == "pending" and e.get("encounter")), None)

    @staticmethod
    def current(player: dict) -> dict | None:
        saved = player.get(KEY, {})
        return saved.get("runs", {}).get(saved.get("currentRunId"))

    @staticmethod
    def status(run: dict | None) -> str:
        value = (run or {}).get("status", "")
        return ALIASES.get(value, value)

    @staticmethod
    def set_status(run: dict, status: str) -> None:
        run["status"] = ({v: k for k, v in ALIASES.items()}.get(status, status)
                         if run.get("schemaVersion") == 1 else status)

    def chapter(self, value: Any) -> int:
        chapter = integer(value, 1, 5)
        if chapter not in self.config["scope"].get("chapters", [1, 2]):
            raise ValueError("story chapter is outside enabled scope")
        return chapter

    def enabled_quests(self) -> list[int]:
        return [q for q in self.config["scope"].get("quests", [self.config["scope"].get("quest", 1)])
                if type(q) is int and 1 <= q <= 8]

    def quest(self, params: dict, *, allow_tutorial: bool = False) -> int:
        quest = integer(params.get("questId", 1), 0 if allow_tutorial else 1, 8)
        if quest != 0 and quest not in self.enabled_quests():
            raise ValueError("story quest is outside enabled scope")
        return quest

    def location(self, params: dict) -> tuple[int, int]:
        return self.chapter(params.get("chapterId")), integer(params.get("areaId"), 1, 10)

    @staticmethod
    def position(run: dict | None = None) -> dict:
        return dict(quest=(run or {}).get("quest", 1), chapter=(run or {}).get("chapter", 1), area=(run or {}).get("area", 1), step=(run or {}).get("step", 0))

    @staticmethod
    def area_run(player: dict, chapter: int, area: int, quest: int = 1) -> dict | None:
        saved = player.get(KEY, {})
        indexed = saved.get("areaRunIds", {}).get(area_key(quest, chapter, area))
        if indexed:
            return saved.get("runs", {}).get(indexed)
        matches = [run for run in player.get(KEY, {}).get("runs", {}).values()
                   if (run.get("quest"), run.get("chapter"), run.get("area")) == (quest, chapter, area)]
        return matches[-1] if matches else None

    @staticmethod
    def cleared(player: dict, chapter: int, area: int, quest: int = 1) -> bool:
        saved = player.get(KEY, {})
        return bool(saved.get("firstClear") if (quest, chapter, area) == (1, 1, 1) else saved.get("completions", {}).get(area_key(quest, chapter, area)))

    def unlocked(self, player: dict, chapter: int, area: int, quest: int = 1) -> bool:
        indexes = self.table("quest_1_index")
        chain, cursor, seen = [], (1, 1), set()
        while cursor not in seen:
            seen.add(cursor)
            q, c = cursor
            if q > 8:
                return False
            index = indexes.get(f"{q}_{c}", {})
            if not index.get("enable") or not index.get("clientEnable"):
                return False
            if cursor == (quest, chapter):
                return all(episode_complete(player, pq, pc) for pq, pc in chain) and all(
                    self.cleared(player, chapter, a, quest) for a in range(1, area))
            chain.append(cursor)
            next_id = index.get("nextId", "")
            if not re.fullmatch(r"[1-9]\d*_[1-5]", next_id):
                return False
            cursor = tuple(map(int, next_id.split("_")))
        return False

    @staticmethod
    def script(run: dict, suffix: str = "01") -> str:
        if run.get("quest", 1) == 1:
            return f"stq1_patrol{run['chapter']:02}{run['area']:02}_{suffix}"
        return f"stqcmp_q{run['quest']:02}_e{run['chapter']:02}_c{run['area']:02}_{suffix}"

    def read(self, name: str, player: dict, params: dict, previous: Callable[[], dict]) -> dict:
        run = self.current(player)
        quest = self.quest(params, allow_tutorial=name == "getQuestEncount")
        if name == "getAutoStep":
            if run and run["quest"] != quest:
                run = None
            # No direct original PC consumer exists. This is a read-only local
            # capability projection; native buttons call executeQuestEx per step.
            return dict(autoEnabled=bool(self.config.get("autoEnabled")), modes=["simple", "full"],
                        step=float((run or {}).get("step", 0)), mutationApi="quest/executeQuestEx")
        if name == "openQuest":
            return dict(addWork=False, questType="story", questIds={f"quest_1_{q:04}": {} for q in self.enabled_quests()
                        if q == 1 or self.unlocked(player, 1, 1, q)})
        if name == "getQuestProgress":
            result = deepcopy(player.get("adventureV1", {}).get("progress", {}))
            if ((not run or self.pending_tutorial(player))
                    and result.get("story", {}).get("current", {}).get("quest") == 0
                    and not episode_facts(player, 0, 1)):
                return result
            position = self.position(run)
            if self.full_rewards and self.status(run) == "completed":
                position["step"] = 0
            result["story"] = dict(last=position, current=dict(position))
            return result
        if name == "getChapterData":
            chapter = self.chapter(params.get("chapterId"))
            result = {}
            for area in range(1, 11):
                layout = self.policy.layout(chapter, area, quest)
                saved_run = self.area_run(player, chapter, area, quest)
                complete = self.cleared(player, chapter, area, quest)
                if self.full_rewards:
                    step = (saved_run or {}).get("step", 0) if self.status(saved_run) != "completed" else 0
                else:
                    step = layout["steps"] if complete else (saved_run or {}).get("step", 0)
                row = dict(step=float(step),
                           maxStep=float(layout["steps"]), complete=float(complete))
                for slot in range(1, 5):
                    item = layout["sections"][0].get(f"item{slot}")
                    if item not in (None, "", "none"):
                        row[f"item{slot}"] = dict(open=float(item in self.found_items(player, chapter, area, quest)))
                result[f"area{area}"] = row
            complete = episode_complete(player, quest, chapter)
            result.update(complete=float(complete), clearCount=float(complete))
            return result
        if name == "getQuestCompleteFlags":
            result = {key: deepcopy(value["completeFlags"]) for key, value in
                      player.get("adventureV1", {}).get("quests", {}).items() if "completeFlags" in value}
            # Never project old debug/adventure flags for locked ordinary arcs.
            result = {k: v for k, v in result.items() if k == "quest_1_0000" or not re.fullmatch(r"quest_1_\d{4}", k)}
            for q in self.enabled_quests():
                result[f"quest_1_{q:04}"] = {f"chapter{c}": float(c in self.config["scope"].get("chapters", [1, 2])
                    and episode_complete(player, q, c)) for c in range(1, 6)}
            return result
        if name == "getQuestRewardOpenFlags":
            # Native selector: false + cleared -> finish; true -> complite.
            # Local policy projects the permanent chapter-award receipt here.
            return {f"chapter{c}": bool(player.get(LEDGER, {}).get(f"chapter:{quest}:{c}", {}).get("issued")) for c in range(1, 6)}
        if name == "getQuestEncount":
            result = {"entry": {}}
            event = self.pending_tutorial(player)
            requested = params.get("questId")
            if event and requested in (None, 0):
                result["story"] = dict(questId="quest_1_0000", chapter=1.0, area=1.0, step=float(event["step"]))
            elif requested != 0 and self.status(run) == "pending_battle" and (requested is None or requested == run["quest"]):
                result["story"] = dict(questId=f"quest_1_{run['quest']:04}", **{k: float(run[k]) for k in ("chapter", "area", "step")})
            return result
        chapter, area = self.location(params)
        run = self.area_run(player, chapter, area, quest)
        status = self.status(run)
        # Original startQuest auto-recovers only a Boss. Authored script entries
        # distinguish road pending from a persisted mob victory after reconnect.
        suffix = {"in_progress": "explore", "pending_battle": "pending", "won_unclaimed": "01", "completed": "completed"}.get(status)
        if self.full_rewards and status == "completed":
            suffix = "explore"
        if status == "pending_battle" and not self.pending_tutorial(player) and (run.get("event") or {}).get("source", [0, 7])[1] == 7:
            suffix = None
        return dict(script=self.script(run, suffix) if suffix else "none")

    def response(self, player: dict, run: dict) -> dict:
        event = dict(eventType=0.0, eventScript="none")
        if self.status(run) == "pending_battle":
            source = run.get("event", {}).get("source")
            event = dict(eventType=float(source[1] if source else 7), eventScript=self.script(run),
                         encountInfo=dict(monsterId=run.get("monsterId", run["config"].get("monsterId")),
                                          encountId=float(run["encounterId"])))
        return dict(executeInfo=dict(step=float(run["step"]), missionPoint=float(player["actionPoints"]["missionPoint"]["point"]),
            now=float(int(self.clock())), runId=run["runId"]), eventInfo=event, rewardInfo={}, bonusInfo={})

    @staticmethod
    def check_run(params: dict, run: dict) -> None:
        if params.get("runId") is not None and params["runId"] != run["runId"]:
            raise ValueError("stale story run")

    @staticmethod
    def found_items(player: dict, chapter: int, area: int, quest: int = 1) -> set[str]:
        saved = player.get(KEY, {})
        result = set(saved.get("collections", {}).get(area_key(quest, chapter, area), []))
        for run in saved.get("runs", {}).values():
            if (run.get("quest", 1), run.get("chapter"), run.get("area")) == (quest, chapter, area):
                result.update(run.get("foundItems", []))
        return result

    def executeQuestEx(self, player: dict, params: dict) -> dict:
        chapter, area = self.location(params)
        quest = self.quest(params)
        mode = params.get("autoMode")
        if mode is not None and (mode not in {"simple", "full"} or not self.config.get("autoEnabled")):
            raise ValueError("story automatic exploration disabled or invalid mode")
        if not self.unlocked(player, chapter, area, quest):
            raise ValueError("story predecessor requires trusted completion")
        operation = params.get("operationId")
        if not isinstance(operation, str) or not re.fullmatch(r"[0-9a-f]{32}", operation):
            raise ValueError("stable operationId required")
        operation = operation_key(quest, chapter, area, operation)
        saved = self.ledger(player)
        if operation in saved.get("retiredOperations", {}):
            raise ValueError("archived story operation; reload authoritative progress")
        run = self.area_run(player, chapter, area, quest)
        if run:
            self.check_run(params, run)
        elif params.get("runId") is not None:
            raise ValueError("stale story run")
        if operation in saved["operations"]:
            if not run or saved["operations"][operation]["runId"] != run["runId"] or self.status(run) == "defeated":
                raise ValueError("stale story operation")
            return deepcopy(saved["operations"][operation]["response"])
        if self.cleared(player, chapter, area, quest) and not self.full_rewards:
            return self.response(player, run)
        active = self.current(player)
        if active and active is not run and self.status(active) in {"pending_battle", "won_unclaimed"}:
            raise ValueError("active story encounter must be resolved")
        layout = (run or {}).get("layout") or self.policy.layout(chapter, area, quest)
        if (quest, chapter, area) == (1, 1, 1) and not run and self.config.get("schemaVersion") == 1:
            self.steps
        replay = self.full_rewards and self.status(run) == "completed"
        expected = integer(params.get("expectedStep"), 0, layout["steps"])
        if expected != (0 if replay else (run["step"] if run else 0)):
            raise ValueError("stale story step")
        if self.status(run) == "pending_battle":
            if saved["encounters"].get(str(run.get("encounterId"))) != run["runId"]:
                raise ValueError("no owned pending story encounter")
            recover_action_points(player, int(self.clock()))
            payload = self.response(player, run)
            saved["operations"][operation] = dict(runId=run["runId"], step=run["step"], response=deepcopy(payload))
            return payload
        if run and self.status(run) not in {"in_progress", "defeated"} and not replay:
            raise ValueError("story encounter must be resolved")
        now = int(self.clock())
        recover_action_points(player, now)
        rows = {row["id"]: row for row in layout["sections"]}
        section, _ = section_at(rows, chapter, area, expected)
        source = rows[f"{chapter}_{area}_{section}"]
        cost = displayed_cost(rows, chapter, area, section)
        points = player["actionPoints"]["missionPoint"]
        if points["point"] < cost:
            raise ValueError("insufficient mission points")
        if not run or self.status(run) == "defeated" or replay:
            if replay or self.status(run) == "defeated":
                layout = self.policy.layout(chapter, area, quest)
                rows = {row["id"]: row for row in layout["sections"]}
                section, _ = section_at(rows, chapter, area, expected)
                source = rows[f"{chapter}_{area}_{section}"]
                cost = displayed_cost(rows, chapter, area, section)
                if points["point"] < cost:
                    raise ValueError("insufficient mission points")
            run_id = token_hex(16)
            sequence = saved.get("nextRunSequence", 1)
            config = self.run_config(quest, chapter, layout)
            run = dict(schemaVersion=config["schemaVersion"], policyVersion=config["policyVersion"], type="story", quest=quest,
                chapter=chapter, area=area, runId=run_id, step=0, paidSteps=[], status="in_progress", winner=None,
                battleSeed=token_hex(16), rewardSeed=token_hex(16), eventSeed=token_hex(16),
                config=config, configDigest=digest(config), sourceDigest=layout["sourceDigest"],
                maxStep=layout["steps"], foundItems=[], createdAt=now, runSequence=sequence)
            if self.full_rewards:
                run["layout"] = deepcopy(layout)
            saved["runs"][run_id] = run
            saved["nextRunSequence"] = sequence + 1
            self.set_status(run, "in_progress")
        saved["currentRunId"] = run["runId"]
        saved.setdefault("areaRunIds", {})[area_key(quest, chapter, area)] = run["runId"]
        points["point"] -= cost
        run["step"] += 1
        event = self.policy.choose(source, run.get("eventSeed", run["battleSeed"]), run["step"], terminal=run["step"] in layout["bossSteps"])
        if run["schemaVersion"] == 1:
            # An already paid Stage 1 run keeps its terminal-only execution policy.
            event = (self.policy.choose(source, "stage1", run["step"], terminal=True) if run["step"] == layout["steps"]
                else dict(slot=0, source=[0, 0, "none", "none", "none", "none", "none"], sourceDigest=digest(source)))
        run["event"] = event
        receipt = dict(operationId=operation, expectedStep=expected, step=run["step"], cost=cost, section=section,
            sourceDigest=digest(source), balanceAfter=points["point"], createdAt=now, eventEnded=True, event=deepcopy(event))
        run["paidSteps"].append(receipt)
        raid_event = self.raids.advance(player, quest, chapter)
        self.raids.defer_notice(player, raid_event)
        kind = event["source"][1]
        if kind in {6, 7}:
            encounter = max(saved.get("nextEncounterId", 3_000_000),
                            max((int(e) for e in saved["encounters"]), default=2_999_999) + 1)
            saved["nextEncounterId"] = encounter + 1
            monster_id = event["source"][3]
            monster = deepcopy(self.table("monster_story_1").get(monster_id))
            if not monster:
                raise ValueError("story monster source missing")
            combat_config = self.encounter_config(run, monster_id, monster)
            run.update(encounterId=encounter, monsterId=monster_id, status="pending_battle", monster=monster, eventEnded=False)
            self.set_status(run, "pending_battle")
            run.pop("battle", None)
            receipt["eventEnded"] = run["schemaVersion"] == 1
            saved["encounters"][str(encounter)] = run["runId"]
            saved["encounterRecords"][str(encounter)] = dict(runId=run["runId"], step=run["step"],
                event=deepcopy(event), monster=deepcopy(monster), config=combat_config,
                configDigest=digest(combat_config), seed=token_hex(16),
                historySequence=saved.get("nextHistorySequence", len(saved["encounterRecords"]) + 1))
            saved["nextHistorySequence"] = saved["encounterRecords"][str(encounter)]["historySequence"] + 1
        payload = self.response(player, run)
        if kind in {2, 3}:
            run_id = run["runId"]
            if self.full_rewards:
                issuance = StoryRewards(self.service).issue(player, event["source"][3],
                    f"story-event:{run_id}:{run['step']}", f"{run['rewardSeed']}:{run['step']}", now)
                reward, to_inbox = issuance["reward"], issuance["toInbox"]
            else:
                reward = self.policy.rewards(event, run["rewardSeed"], run["step"])
                to_inbox = grant_or_parcel(self.service, player, reward, issuance_id=f"story-event:{run_id}:{run['step']}",
                    authority="story-quest-stage21", reference=run_id, created_time=now,
                    card_issuance=CardIssuance(CardChannel.STORY, event["source"][3]))
            saved = player[KEY]  # grant_or_parcel can replace the entire dict
            run = saved["runs"][run_id]
            receipt = run["paidSteps"][-1]
            run["foundItems"] = sorted(set(run.get("foundItems", [])) | set(reward))
            for key, amount in reward.items():
                run.setdefault("harvest", {})[key] = run.get("harvest", {}).get(key, 0) + amount
            receipt.update(event=deepcopy(event), reward=deepcopy(reward), toInbox=deepcopy(to_inbox))
            payload.update(eventInfo=dict(eventType=float(kind), eventScript=event["source"][2]),
                rewardInfo={key: float(value) for key, value in reward.items()},
                toInbox={"reward": {key: float(value) for key, value in to_inbox.items()}} if to_inbox else {})
            if self.full_rewards:
                collection = sorted(self.found_items(player, chapter, area, quest))
                saved.setdefault("collections", {})[area_key(quest, chapter, area)] = collection
                target = layout["sections"][0]
                if all(target[f"item{i}"] in collection for i in range(1, 5)):
                    bonus = StoryRewards(self.service).issue(player, target["itemComplete"],
                        f"collection:{quest}:{chapter}:{area}", run["rewardSeed"], now)
                    if not bonus.get("replay"):
                        payload["bonusInfo"] = {k: float(v) for k, v in bonus["reward"].items()}
                        if bonus["toInbox"]:
                            payload.setdefault("toInbox", {})["bonus"] = {k: float(v) for k, v in bonus["toInbox"].items()}
                    saved = player[KEY]
                    run = saved["runs"][run_id]
                    receipt = run["paidSteps"][-1]
        elif kind in {1, 4, 9, 10}:
            receipt["compatibility"] = run["config"]["compatibility"][str(kind)]
        # Reacquire the raid after rewards (which can replace player entirely).
        # Character events preload their portrait/voice; keep them and battles
        # intact, then publish the notice on a later eligible paid step.
        publish_notice = kind not in {3, 6, 7}
        notice = self.raids.notice(player, saved, publish=publish_notice)
        if notice and publish_notice:
            payload["eventInfo"] = notice
        sync_action_point_timers(player, now)
        receipt["raidEvent"] = deepcopy(raid_event)
        saved["operations"][operation] = dict(runId=run["runId"], step=run["step"], response=deepcopy(payload))
        if run["step"] == layout["steps"] and self.status(run) == "in_progress":
            self.set_status(run, "won_unclaimed")
        return payload

    def battle(self, player: dict, params: dict) -> dict:
        info = params["battleInformation"]
        if info.get("deckIndex") != {"attacker": 0, "defender": 0}:
            raise ValueError("story requires quest deck zero")
        saved = self.ledger(player)
        encounter = str(integer(info.get("encountId"), 1))
        run_id = saved["encounters"].get(encounter)
        if not run_id:
            raise ValueError("no owned story encounter")
        run = saved["runs"][run_id]
        self.check_run(info, run)
        for field, expected in (("questId", run["quest"]), ("chapterId", run["chapter"]), ("areaId", run["area"])):
            if field in info and integer(info[field], 1) != expected:
                raise ValueError("story encounter scope mismatch")
        record = saved["encounterRecords"].get(encounter)
        if record and record.get("battle"):
            return deepcopy(record["battle"]["feed"])
        if not record and run.get("battle"):
            return deepcopy(run["battle"]["feed"])
        if saved.get("currentRunId") != run_id or self.status(run) != "pending_battle" or str(run["encounterId"]) != encounter:
            raise ValueError("no owned pending story encounter")
        if not record:
            layout = run.get("layout") or self.policy.layout(run["chapter"], run["area"], run["quest"])
            source = layout["sections"][layout["stepSections"][run["step"]-1]-1]
            event = run.get("event") or self.policy.choose(source, run.get("eventSeed", "legacy"), run["step"],
                                                          terminal=run["step"] in layout["bossSteps"])
            monster_id = run.get("monsterId", run["config"].get("monsterId"))
            record = dict(runId=run_id, step=run["step"], event=event,
                monster=run["monster"], config=self.encounter_config(run, monster_id, run["monster"]), seed=run["battleSeed"])
            saved["encounterRecords"][encounter] = record
        feed = StoryCombat(self.service).resolve(player, record["monster"], record["config"], record["seed"], int(self.clock()))
        formation = deepcopy({"deck": player["decks"]["quest"]["0"], "characters": {
            character_id(value): player["characters"][character_id(value)]
            for value in player["decks"]["quest"]["0"]["ids"].values() if value != "empty"}})
        used = Counter(feed["information"]["battle"]["usedTactics"]["attacker"].values())
        if any(player.get("tactics", {}).get(code, {}).get("amount", 0) < amount for code, amount in used.items()):
            raise ValueError("not enough copies of a used tactic")
        for code, amount in used.items():
            player["tactics"][code]["amount"] -= amount
        reward_receipts = []
        source = (record.get("event") or {}).get("source")
        source = source if isinstance(source, (list, tuple)) else []
        if self.full_rewards:
            winner = feed["log"]["winner"] == "attacker"
            # Older encounters may predate frozen reward columns. Finish the
            # owned battle without inventing drops from absent source data.
            reward_ids = []
            if len(source) >= 7:
                reward_ids.append(("payment", source[4] if winner else source[5]))
                # The PC completes its second HP bar at this inclusive boundary.
                # Reward eligibility uses only the frozen event and actual combat.
                if winner and source[6] not in (None, "", "none"):
                    threshold = record["config"].get("overkillMultiplier", 2) * record["monster"]["maxHp"]
                    if feed["information"]["attacker"]["totalDamage"] >= threshold:
                        reward_ids.append(("bonus", source[6]))
            for layer, reward_id in reward_ids:
                if reward_id in (None, "", "none"):
                    continue
                if isinstance(reward_id, str) and reward_id.startswith("stq"):
                    # Bundle disagreement: two original failure columns contain
                    # scripts, not reward pools. Preserve them without granting
                    # an invented item or rolling back a legitimate defeat.
                    record["failureScriptId"] = reward_id
                    continue
                reward = StoryRewards(self.service).issue(player, reward_id, f"battle:{encounter}:{layer}", record["seed"], int(self.clock()))
                reward_receipts.append(reward)
                feed["result"][layer] = {k: float(v) for k, v in reward["reward"].items()}
                if reward["toInbox"]:
                    feed["result"][layer+"ToInbox"] = {k: float(v) for k, v in reward["toInbox"].items()}
            saved = player[KEY]
            run = saved["runs"][run_id]
            record = saved["encounterRecords"][encounter]
            feed["result"]["skill"] = StoryRewards(self.service).skill_wire(player, formation)
        record["battle"] = dict(seed=record["seed"], formation=formation, configVersion=run["policyVersion"],
            receiptId="battle:" + encounter, feed=deepcopy(feed),
            rewardStatus=("issued" if len(source) >= 7 else "legacy-source-unavailable") if self.full_rewards else "deferred-stage22",
            rewardReceipts=reward_receipts)
        run.pop("battle", None)  # encounterRecords is the sole new battle authority
        run["winner"] = feed["log"]["winner"]
        run["eventEnded"] = True
        run["paidSteps"][-1]["eventEnded"] = True
        run["paidSteps"][-1]["encounterId"] = int(encounter)
        terminal = run["step"] == run.get("maxStep", 15)
        self.set_status(run, ("won_unclaimed" if terminal else "in_progress") if run["winner"] == "attacker" else "defeated")
        if self.status(run) == "defeated":
            run["step"] = 0
        return feed

    def checkCompleteQuestEx(self, player: dict, params: dict) -> dict:
        chapter, area = self.location(params)
        quest = self.quest(params)
        saved = self.ledger(player)
        run = self.area_run(player, chapter, area, quest)
        if not run:
            raise ValueError("no trusted story run")
        self.check_run(params, run)
        empty = dict(reward=dict(area={}, chapter={}, quest={}), toInbox={})
        already = self.cleared(player, chapter, area, quest)
        if already and self.status(run) == "completed":
            return self.settle_rewards(player, run, repeat=False) if self.full_rewards else empty
        layout = run.get("layout") or self.policy.layout(chapter, area, quest)
        total = run.get("maxStep", layout["steps"])
        steps = run.get("paidSteps", [])
        if (not self.unlocked(player, chapter, area, quest) or self.status(run) != "won_unclaimed"
                or run["step"] != total
                or len(steps) != total or {s["step"] for s in steps} != set(range(1, total + 1))
                or any(s["expectedStep"] != s["step"] - 1 or s["cost"] != layout["costs"][s["step"]-1] or not s["eventEnded"]
                    or saved["operations"].get(s["operationId"], {}).get("runId") != run["runId"]
                    or saved["operations"].get(s["operationId"], {}).get("step") != s["step"] for s in steps)):
            raise ValueError("story requires all configured paid steps and a persisted victory")
        records = {r["step"]: r for r in saved["encounterRecords"].values() if r.get("runId") == run["runId"]}
        for step in steps:
            number = step["step"]
            source = step.get("event", {}).get("source", [0, 0])
            required_boss = number in layout["bossSteps"]
            if required_boss and source[1] != 7 and not (run.get("schemaVersion") == 1 and source[1] == 0):
                raise ValueError("story requires every configured Boss victory")
            if required_boss or source[1] in (6, 7):
                record = records.get(number, {})
                battle = record.get("battle")
                # Stage1 kept only its terminal battle on the run itself.
                if not battle and number == total and run.get("schemaVersion") == 1:
                    battle = self.battle_receipt(player, run)
                feed = (battle or {}).get("feed", {})
                if (feed.get("log", {}).get("winner") != "attacker"
                        or feed.get("information", {}).get("defender", {}).get("hp") != 0):
                    raise ValueError("story requires all configured paid steps and a persisted victory")
            if source[1] in (2, 3) and self.full_rewards:
                issuance = player.get(LEDGER, {}).get(f"story-event:{run['runId']}:{number}", {})
                if not issuance.get("issued"):
                    raise ValueError("story requires all generated event rewards settled")
        run_id, now = run["runId"], int(self.clock())
        if self.full_rewards:
            return self.settle_rewards(player, run, repeat=already)
        if (quest, chapter, area) == (1, 1, 1):
            receipt = StoryRewards(self.service).grant(player, run, now)
            player[KEY]["firstClear"] = receipt
            result = dict(reward=dict(area={k: float(v) for k, v in receipt["reward"].items()}, chapter={}, quest={}),
                toInbox={"area": {k: float(v) for k, v in receipt["toInbox"].items()}} if receipt["toInbox"] else {})
        else:
            receipt = dict(issuedId=f"story-complete:{run_id}", runId=run_id, createdAt=now, reward={}, toInbox={},
                originalFullRewardIssued=False, components={k: dict(issued=False, reason="deferred-stage22")
                    for k in ("firstClear", "country", "repeat")})
            result = empty  # empty native reward maps have no invented item/icon
        saved = player[KEY]
        run = saved["runs"][run_id]
        saved["completions"][area_key(quest, chapter, area)] = deepcopy(receipt)
        run.update(rewards=deepcopy(receipt))
        self.set_status(run, "completed")
        saved["events"].append(dict(type="areaFirstClear", quest=quest, chapter=chapter, area=area,
            runId=run_id, issuedId=receipt["issuedId"], createdAt=now))
        if area == 10:
            saved.setdefault("episodeRewards", {})[str(chapter)] = dict(issued=False, reason="deferred-stage22")
        record_ordinary_area(player, run, receipt["issuedId"], now)
        record_ordinary_episode(player, quest, chapter, now)
        return result

    def settle_rewards(self, player: dict, run: dict, *, repeat: bool) -> dict:
        """Backfill trusted old completions by component; repeat is per new run."""
        chapter, area, run_id, now = run["chapter"], run["area"], run["runId"], int(self.clock())
        quest = run["quest"]
        old = player[KEY].get("firstClear") if (quest, chapter, area) == (1, 1, 1) else player[KEY]["completions"].get(area_key(quest, chapter, area))
        skip = {k for k, v in (old or {}).get("components", {}).items() if v.get("issued")}
        target = (run.get("layout") or self.policy.layout(chapter, area, quest))["sections"][0]
        rewards = StoryRewards(self.service)
        first = rewards.issue(player, target["firstClearReward"], f"first:{quest}:{chapter}:{area}", run["rewardSeed"], now, skip=skip)
        replayed = first.pop("replay", False)
        # Keep one canonical receipt, including historical component provenance.
        # Also heal receipts written by earlier stage22 builds without regranting.
        first["runId"] = first.get("runId") or (old or {}).get("runId") or run_id
        first["components"].update({k: deepcopy(v) for k, v in (old or {}).get("components", {}).items() if v.get("issued")})
        first["originalFullRewardIssued"] = True
        player[LEDGER][f"first:{quest}:{chapter}:{area}"] = deepcopy(first)
        player[KEY]["completions"][area_key(quest, chapter, area)] = deepcopy(first)
        if (quest, chapter, area) == (1, 1, 1):
            player[KEY]["firstClear"] = deepcopy(first)
        result = dict(reward=dict(area={}, chapter={}, quest={}), toInbox={})
        def add(receipt, layer):
            if receipt.get("replay"):
                return
            for field, source in ((result["reward"][layer], receipt["reward"]),
                                  (result["toInbox"].setdefault(layer, {}), receipt["toInbox"])):
                for key, amount in source.items():
                    field[key] = field.get(key, 0.0) + float(amount)
            if not result["toInbox"][layer]:
                result["toInbox"].pop(layer)
        add(dict(first, replay=True) if replayed else first, "area")
        if repeat:
            add(rewards.issue(player, target["clearReward"], "clear:" + run_id, run["rewardSeed"], now), "area")
        # Publish the validated area witness before evaluating the whole episode.
        # All changes remain inside the caller's settlement transaction.
        saved, run = player[KEY], player[KEY]["runs"][run_id]
        was_completed = self.status(run) == "completed"
        self.set_status(run, "completed")
        if not was_completed:
            saved["events"].append(dict(type="areaRepeatClear" if repeat else "areaFirstClear", quest=quest,
                chapter=chapter, area=area, runId=run_id, createdAt=now))
        record_ordinary_area(player, run, ("clear:" + run_id) if repeat else first["issuedId"], now)
        if episode_complete(player, quest, chapter):
            source_id = self.table("quest_1_index")[f"{quest}_{chapter}"]["chapterReward"]
            receipt = rewards.issue(player, source_id, f"chapter:{quest}:{chapter}", run["rewardSeed"], now)
            add(receipt, "chapter")
            receipt.pop("replay", None)
            player[KEY].setdefault("episodeRewards", {})[str(chapter) if quest == 1 else f"story:{quest}:{chapter}"] = deepcopy(receipt)
            record_ordinary_episode(player, quest, chapter, now)
        # The original questReward belongs to the entire five-episode patrol.
        # Require every trusted area, including the first twenty; neither a
        # terminal victory nor UI/debug flags are sufficient. The permanent
        # issuance also makes retries, old-save backfills and repeat runs safe.
        if all(c in self.config["scope"]["chapters"] and episode_complete(player, quest, c) for c in range(1, 6)):
            # questReward is populated on the arc's FIRST index row only.
            source_id = self.table("quest_1_index")[f"{quest}_1"]["questReward"]
            receipt = rewards.issue(player, source_id, f"quest:{quest}", run["rewardSeed"], now)
            add(receipt, "quest")
            receipt.pop("replay", None)
            player[KEY].setdefault("questRewards", {})[f"story:{quest}"] = deepcopy(receipt)
            if quest == 1:
                player[KEY]["questReward"] = deepcopy(receipt)
            record_ordinary_quest(player, quest, now)
        if not was_completed:
            player[KEY]["runs"][run_id]["rewards"] = deepcopy(result)
        retention = self.config.get("archive", {})
        compact_story(player, keep_runs=retention.get("keepRuns", 2), keep_reports=retention.get("keepReports", 8))
        return result
