"""Owned quest/0 ten-step tutorial; ordinary story and other battles pass through."""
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
from app.business.adventure_events import AdventureEvents
from app.business.adventure_obstacle_services import displayed_cost
from app.business.decks import character_id
from app.business.mission_chain import UNLOCK_BITS
from app.business.placeholders import make_handler
from app.business.player_services import PlayerServices, integer
from app.business.story_combat import StoryCombat
from app.business.story_completion_facts import EVENT_TYPES, TUTORIAL_POLICY, episode_facts, record_tutorial
from app.business.story_rewards import LEDGER, StoryRewards, digest

QUEST = "quest_1_0000"
READS = frozenset({"getQuestProgress", "getChapterData", "getQuestCompleteFlags",
                   "getQuestRewardOpenFlags", "getQuestEncount", "getQuestBossPunish", "getAutoStep"})
TOKEN_READS = frozenset({"getQuestProgress", "getQuestEncount", "getAutoStep"})
NATIVE_REPLAY_SECONDS = 1.0  # Local compatibility policy for requests without a nonce.


class TutorialRewards(StoryRewards):
    """Table-qualified adapter; identically named ordinary rewards are unrelated."""
    def source(self, source_id: str) -> dict:
        row = self.table(QUEST + "_reward").get(source_id)
        if not isinstance(row, dict):
            raise ValueError("tutorial reward source not found: " + source_id)
        return row

    def issue(self, player: dict, source_id: str, issuance: str, seed: str, now: int, **kwargs) -> dict:
        receipt = super().issue(player, source_id, issuance, seed, now, **kwargs)
        receipt["sourceTable"] = QUEST + "_reward"
        player[LEDGER][issuance] = deepcopy({k: v for k, v in receipt.items() if k != "replay"})
        return receipt


class StoryTutorial(PlayerServices):
    def __init__(self, service: Any, *, atomic: Callable | None = None,
                 clock: Callable[[], float] = time, load: Callable | None = None) -> None:
        super().__init__(service)
        self.atomic, self.clock, self.load = atomic or state.atomic, clock, load or service.load_state

    @cached_property
    def config(self) -> dict:
        config = json.loads((Path(__file__).resolve().parents[2] / "config/story-tutorial.json").read_text("utf-8"))
        self.check_config(config)
        return config

    @staticmethod
    def check_config(config: dict) -> None:
        if not isinstance(config, dict) or config.get("policyVersion") != TUTORIAL_POLICY:
            raise ValueError("tutorial config policyVersion does not match tutorial producer")

    def register(self, registry: Any) -> None:
        for name in (*sorted(READS), "openQuest", "executeQuestEx", "checkCompleteQuestEx", "battle"):
            api = "battle/executeBattle" if name == "battle" else "quest/" + name
            registry.register(api, partial(self.route, api, name, registry._handlers.get(api, make_handler(api))))

    @staticmethod
    def life(player: dict) -> dict | None:
        life = player.get("adventureV1", {}).get("storyLifecycle", {})
        return life if life.get("schemaVersion") == 2 and life.get("policyVersion") == TUTORIAL_POLICY else None

    @staticmethod
    def current(life: dict) -> dict | None:
        return life["runs"].get(life.get("currentRunId"))

    @classmethod
    def unfinished(cls, player: dict) -> bool:
        life = cls.life(player)
        if life:
            return not life.get("completion") and (cls.current(life) or {}).get("status") != "completed"
        adventure = player.get("adventureV1", {})
        legacy = adventure.get("storyLifecycle", {})
        # Recognition only. ensure/read still run the unchanged strict v1 validator.
        return (legacy.get("producer") == "research331-story-prefix-v1"
                and adventure.get("progress", {}).get("story", {}).get("current", {}).get("quest") == 0
                and not episode_facts(player, 0, 1))

    def selected(self, name: str, params: dict, player: dict) -> bool:
        kind = params.get("questType")
        if kind != "story" and not (name in TOKEN_READS and kind in (None, "")):
            return False
        quest = params.get("questId")
        if quest not in (None, ""):
            return type(quest) in (int, float) and quest == 0
        if self.unfinished(player):
            return True
        # Native menu requests may lack IDs. A normally accepted city task12
        # detail is the initial tutorial bridge, not the cached unlock bit alone.
        # Existing ordinary accounts without that bridge retain their menu.
        return (bool(player.get("entity", {}).get("created"))
                and "adventureV1" not in player
                and not player.get("storyQuestMvpV1", {}).get("runs")
                and not episode_facts(player, 0, 1)
                and player.get("missionProgress", {}).get("po_mission_00012", {}).get("state") == "accepted"
                and bool(self.service._unlock_bits(player) & UNLOCK_BITS["unlockQuest"]))

    def route(self, api: str, name: str, previous: Callable, params: dict, session: dict | None) -> dict:
        if name == "battle":
            info = params.get("battleInformation")
            if (not isinstance(info, dict) or info.get("battleType") != "QUEST_BATTLE"
                    or info.get("questType") != "story"):
                return previous(params, session)
            actor = self.service._player_id(session)
            if not actor:
                return previous(params, session)
            try:
                encounter = str(integer(info.get("encountId"), 1))
            except ValueError:
                return previous(params, session)
            player = self.load(actor)
            life = self.life(player)
            legacy = player.get("adventureV1", {}).get("storyLifecycle", {}).get("events", {}).get("5", {})
            if encounter not in (life or {}).get("encounters", {}) and not (
                    not life and encounter == "5" and legacy.get("encounter")):
                return previous(params, session)
        else:
            # An explicit ordinary quest never needs a tutorial state read.
            quest = params.get("questId")
            if quest not in (None, ""):
                if not self.selected(name, params, {}):
                    return previous(params, session)
            else:
                actor = self.service._player_id(session)
                if not actor or not self.selected(name, params, self.load(actor)):
                    return previous(params, session)
            params = dict(params, questType="story", questId=0)
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(api, "authentication required")
        try:
            self.check_config(self.config)
            if name != "battle":
                integer(params["questId"], 0, 0)
                if name in {"getChapterData", "getQuestBossPunish", "executeQuestEx", "checkCompleteQuestEx"}:
                    integer(params.get("chapterId"), 1, 1)
                if name in {"getQuestBossPunish", "executeQuestEx", "checkCompleteQuestEx"}:
                    integer(params.get("areaId"), 1, 1)
            if name in READS:
                player = deepcopy(self.load(actor))
                self.require_created(player)
                payload = self.read(name, player, params)
            else:
                with self.atomic(player_ids=(actor,)) as unit:
                    player = unit.players[actor]
                    self.require_created(player)
                    self.ensure(player)
                    payload = getattr(self, name)(player, params)
            if name == "battle":
                payload["now"] = float(payload["log"]["time"])
            return response_shapes.success(api, deepcopy(payload))
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, "no stub response: " + str(exc))

    @staticmethod
    def require_created(player: dict) -> None:
        if not player.get("entity", {}).get("created"):
            raise ValueError("created player required")

    def layout(self) -> dict:
        indexes = self.table("quest_1_index")
        index = indexes.get("0_1") if isinstance(indexes, dict) else None
        rows = self.table(QUEST)
        if (not isinstance(index, dict) or not isinstance(rows, dict)
                or index.get("enable") is not True or index.get("clientEnable") is not True
                or index.get("areaCount") != 1 or index.get("areaStep1") != 10
                or len(rows) != 10):
            raise ValueError("unsupported tutorial layout")
        for step, kind in enumerate(EVENT_TYPES, 1):
            key = f"1_1_{step}"
            row = rows.get(key)
            if not isinstance(row, dict):
                raise ValueError("invalid tutorial section row: " + key)
            active = []
            for slot in range(1, 16):
                event = row.get(f"event{slot}", [0])
                if not isinstance(event, list) or not event:
                    raise ValueError(f"invalid tutorial event row: {key}.event{slot}")
                try:
                    weight = integer(event[0])
                except ValueError as exc:
                    raise ValueError(f"invalid tutorial event weight: {key}.event{slot}") from exc
                if weight > 0:
                    active.append(event)
            if (row.get("stepCount") != (-1 if step == 10 else 1) or len(active) != 1
                    or len(active[0]) != 7 or active[0][:2] != [100, kind]
                    or active[0] != row.get("event1")
                    or any(not isinstance(value, str) or not value for value in active[0][2:])
                    or displayed_cost(rows, 1, 1, step) != 1):
                raise ValueError("unsupported tutorial fixed event: " + key)
        return rows

    def ensure(self, player: dict) -> dict:
        life = self.life(player)
        if life:
            return life
        self.layout()
        legacy = None
        if "adventureV1" in player:
            AdventureEvents(self.service).lifecycle(player)  # unchanged strict v1 validator
            legacy = deepcopy(player["adventureV1"])
        else:
            AdventureEvents(self.service).open_story(player, dict(questType="story"))
        life = dict(schemaVersion=2, policyVersion=TUTORIAL_POLICY, runs={}, encounters={},
                    operations={}, collections=[], completion=None)
        player["adventureV1"]["storyLifecycle"] = life
        if legacy:
            life["legacyPrefix"] = legacy
            events = legacy["storyLifecycle"]["events"]
            if events:
                run = self.new_run(life)
                run["legacyPrefix"] = True
                for number in range(1, len(events)+1):
                    event = events[str(number)]
                    source = self.table(QUEST)[f"1_1_{number}"]["event1"]
                    operation = event["operationId"]
                    paid = dict(step=number, expectedStep=number-1, cost=event["cost"],
                                sourceDigest=event["sourceDigest"], operationId=operation,
                                event=deepcopy(source), eventEnded=event["status"] == "resolved")
                    run["paidSteps"].append(paid)
                    run["step"] = number
                    life["operations"][operation] = dict(runId=run["runId"], step=number, legacy=True)
                    if event.get("reward"):
                        issuance = "tutorial:q0:step:" + str(number)
                        player.setdefault(LEDGER, {})[issuance] = dict(issued=True, issuedId=issuance,
                            sourceTable=QUEST+"_reward", sourceId=source[3], sourceDigest=event["sourceDigest"],
                            reward=deepcopy(event["reward"]), legacyGrants=deepcopy(event["grants"]),
                            toInbox={}, legacy=True)
                        life["collections"] += list(event["reward"])
                    if number == 5:
                        record = self.encounter(life, run, paid, source, encounter_id=5)
                        if event.get("battle"):
                            record["battle"] = dict(legacyReceipt=deepcopy(event["battle"]))
                        else:
                            run["status"] = "pending_battle"
        return life

    def new_run(self, life: dict) -> dict:
        run_id = token_hex(16)
        run = dict(runId=run_id, status="in_progress", step=0, paidSteps=[], rewardSeed=token_hex(16),
                   config=deepcopy(self.config), sourceDigest=digest(self.layout()), createdAt=int(self.clock()))
        life["runs"][run_id] = run
        life["currentRunId"] = run_id
        return run

    def encounter(self, life: dict, run: dict, paid: dict, source: list, *, encounter_id: int) -> dict:
        monster = deepcopy(self.table("monster_story_1").get(source[3]))
        if not isinstance(monster, dict) or monster.get("maxHp") != (1000 if paid["step"] == 5 else 1200):
            raise ValueError("tutorial monster source changed")
        record = dict(runId=run["runId"], step=paid["step"], originOperationId=paid["operationId"],
                      source=deepcopy(source), monster=monster, config=dict(run["config"], monsterId=source[3]), seed=token_hex(16))
        life["encounters"][str(encounter_id)] = record
        paid["encounterId"] = encounter_id
        run["encounterId"] = encounter_id
        return record

    def read(self, name: str, player: dict, params: dict) -> dict:
        # Reads validate/project a legacy prefix on a copy, never migrate its save.
        life = self.life(player) or self.ensure(player)
        run = self.current(life)
        step = (run or {}).get("step", 0)
        complete = bool(life.get("completion"))
        flags = {f"chapter{i}": float(complete and i == 1) for i in range(1, 6)}
        if name == "getQuestProgress":
            position = dict(quest=0, chapter=1, area=1, step=step)
            result = deepcopy(player["adventureV1"].get("progress", {}))
            result["story"] = dict(last=position, current=dict(position))
            return result
        if name == "getChapterData":
            row = self.layout()["1_1_1"]
            area = dict(step=float(step), maxStep=10.0, complete=float(complete))
            area.update({f"item{i}": dict(open=float(row[f"item{i}"] in life["collections"])) for i in range(1, 5)})
            return dict(complete=float(complete), clearCount=float(complete), area1=area)
        if name == "getQuestCompleteFlags":
            return {QUEST: flags}
        if name == "getQuestRewardOpenFlags":
            return {key: bool(value) for key, value in flags.items()}
        if name == "getAutoStep":
            return dict(autoEnabled=False, modes=[], step=float(step), mutationApi="quest/executeQuestEx")
        if name == "getQuestEncount":
            return dict(entry={}, **({"story": dict(questId=QUEST, chapter=1.0, area=1.0, step=float(step),
                                                    encountId=float(run["encounterId"]))}
                                    if run and run["status"] == "pending_battle" else {}))
        # Original scripts are returned, without inventing unavailable asset keys.
        script = "none"
        if run and run["status"] == "pending_battle":
            script = life["encounters"][str(run["encounterId"])]["source"][2]
        elif run and run["status"] in {"won_unclaimed", "completed"}:
            script = self.layout()["1_1_1"]["endScriptId"]
        return dict(script=script)

    def openQuest(self, player: dict, params: dict) -> dict:
        return dict(addWork=False, questType="story", questIds={QUEST: {}})

    def project(self, player: dict) -> None:
        life = self.life(player)
        run = self.current(life)
        step = (run or {}).get("step", 0)
        position = dict(quest=0, chapter=1, area=1, step=step)
        player["adventureV1"]["progress"]["story"] = dict(last=position, current=dict(position))
        area = player["adventureV1"]["quests"][QUEST]["chapters"]["1"]["areas"]["1"]
        area["step"] = step
        row = self.layout()["1_1_1"]
        area["items"] = {str(i): int(row[f"item{i}"] in life["collections"]) for i in range(1, 5)}

    def executeQuestEx(self, player: dict, params: dict) -> dict:
        if params.get("assets") != "map0":
            raise ValueError("tutorial requires map0")
        explicit = "operationId" in params or "expectedStep" in params
        operation = params.get("operationId")
        if explicit:
            if not isinstance(operation, str) or not re.fullmatch(r"[0-9a-f]{32}", operation):
                raise ValueError("stable operationId required with expectedStep")
            expected = integer(params.get("expectedStep"), 0, 10)
        life, now = self.life(player), int(self.clock())
        run = self.current(life)
        if not explicit:
            expected = (run or {}).get("step", 0)
        if params.get("runId") is not None and (not run or params["runId"] != run["runId"]):
            raise ValueError("stale tutorial run")
        old = life["operations"].get(operation) if explicit else None
        if old:
            if old.get("expectedStep") != expected or old.get("runId") != (run or {}).get("runId") or not old.get("response"):
                raise ValueError("stale tutorial operation; reload authoritative state")
            return deepcopy(old["response"])
        if life.get("completion"):
            raise ValueError("tutorial already completed; reload authoritative state")
        if expected != ((run or {}).get("step", 0)):
            raise ValueError("stale tutorial step")
        if run and run["status"] == "pending_battle":
            # Reconstruct only the persisted encounter; never pay or reroll on
            # reconnect. No road reward is replayed by this recovery response.
            record = life["encounters"][str(run["encounterId"])]
            payload = dict(executeInfo=dict(step=float(run["step"]),
                missionPoint=float(player["actionPoints"]["missionPoint"]["point"]), now=float(now), runId=run["runId"]),
                eventInfo=dict(eventType=float(record["source"][1]), eventScript=record["source"][2],
                    encountInfo=dict(encountId=float(run["encounterId"]), monsterId=record["source"][3])),
                rewardInfo={}, bonusInfo={})
            if explicit:
                life["operations"][operation] = dict(runId=run["runId"], step=run["step"], expectedStep=expected, response=deepcopy(payload))
            return payload
        if run and run["status"] not in {"in_progress", "defeated"}:
            raise ValueError("tutorial encounter must be resolved")
        fingerprint = digest({key: params.get(key) for key in ("questType", "questId", "chapterId", "areaId", "assets")})
        if not explicit:
            cache = life.get("nativeReplay", {})
            if (run and cache.get("runId") == run["runId"] and cache.get("step") == run["step"]
                    and cache.get("fingerprint") == fingerprint
                    and 0 <= self.clock() - cache["issuedAt"] < NATIVE_REPLAY_SECONDS):
                return deepcopy(life["operations"][cache["operationId"]]["response"])
        recover_action_points(player, now)
        points = player["actionPoints"]["missionPoint"]
        if points["point"] < 1:
            raise ValueError("insufficient mission points")
        if not run or run["status"] == "defeated":
            run = self.new_run(life)
        if not explicit:
            # Server-owned run/step identity, not a new random nonce on arrival.
            # A nonce-less delayed retry and the next click are indistinguishable;
            # only the short replay window is guaranteed for native road steps.
            operation = digest(dict(origin="native-tutorial", runId=run["runId"], expectedStep=expected))[:32]
        rows, next_step = self.layout(), expected+1
        if run["sourceDigest"] != digest(rows):
            raise ValueError("tutorial source changed during run")
        row, kind = rows[f"1_1_{next_step}"], EVENT_TYPES[next_step-1]
        source = row["event1"]
        points["point"] -= 1
        sync_action_point_timers(player, now)
        run["step"] = next_step
        paid = dict(step=next_step, expectedStep=expected, cost=1, operationId=operation,
                    sourceDigest=digest(row), event=deepcopy(source), eventEnded=kind not in (6, 7))
        run["paidSteps"].append(paid)
        event_info = dict(eventType=float(kind), eventScript=source[2])
        reward_info, bonus, to_inbox = {}, {}, {}
        if kind in (6, 7):
            ordinary = player.get("storyQuestMvpV1", {}).get("encounters", {})
            encounter = randbelow(2_000_000_000)+3_000_000
            while str(encounter) in life["encounters"] or str(encounter) in ordinary:
                encounter = randbelow(2_000_000_000)+3_000_000
            self.encounter(life, run, paid, source, encounter_id=encounter)
            run["status"] = "pending_battle"
            event_info["encountInfo"] = dict(encountId=float(encounter), monsterId=source[3])
        elif kind in (2, 3):
            receipt = TutorialRewards(self.service).issue(player, source[3], "tutorial:q0:step:"+str(next_step), run["rewardSeed"], now)
            # Delivery can replace the complete player dict; reacquire references.
            life = self.life(player)
            run = self.current(life)
            life["collections"] = sorted(set(life["collections"]) | set(receipt["reward"]))
            if not receipt.get("replay"):
                reward_info = {k: float(v) for k, v in receipt["reward"].items()}
                if receipt["toInbox"]:
                    to_inbox["reward"] = {k: float(v) for k, v in receipt["toInbox"].items()}
            targets = {rows["1_1_1"][f"item{i}"] for i in range(1, 5)}
            if targets <= set(life["collections"]):
                receipt = TutorialRewards(self.service).issue(player, rows["1_1_1"]["itemComplete"],
                    "tutorial:q0:collection", run["rewardSeed"], now)
                if not receipt.get("replay"):
                    bonus = {k: float(v) for k, v in receipt["reward"].items()}
                    if receipt["toInbox"]:
                        to_inbox["bonus"] = {k: float(v) for k, v in receipt["toInbox"].items()}
        life = self.life(player)
        run = self.current(life)
        payload = dict(executeInfo=dict(step=float(next_step), missionPoint=float(points["point"]), now=float(now), runId=run["runId"]),
                       eventInfo=event_info, rewardInfo=reward_info, bonusInfo=bonus)
        if to_inbox:
            payload["toInbox"] = to_inbox
        life["operations"][operation] = dict(runId=run["runId"], step=next_step, expectedStep=expected, response=deepcopy(payload))
        if not explicit:
            life["nativeReplay"] = dict(runId=run["runId"], step=next_step, operationId=operation,
                fingerprint=fingerprint, issuedAt=self.clock())
        self.project(player)
        return payload

    def battle(self, player: dict, params: dict) -> dict:
        info, life = params["battleInformation"], self.life(player)
        if info.get("deckIndex") != {"attacker": 0, "defender": 0}:
            raise ValueError("tutorial requires quest deck zero")
        encounter = str(integer(info.get("encountId"), 1))
        record = life["encounters"].get(encounter)
        if not record:
            raise ValueError("no owned tutorial encounter")
        run = life["runs"][record["runId"]]
        if info.get("runId") is not None and info["runId"] != run["runId"]:
            raise ValueError("stale tutorial run")
        if record.get("battle"):
            if record["battle"].get("feed"):
                return deepcopy(record["battle"]["feed"])
            raise ValueError("legacy battle already settled; reload authoritative state")
        if self.current(life) is not run or run["status"] != "pending_battle":
            raise ValueError("no owned pending tutorial encounter")
        now = int(self.clock())
        formation = deepcopy(dict(deck=player["decks"]["quest"]["0"], characters={character_id(raw): player["characters"][character_id(raw)]
            for raw in player["decks"]["quest"]["0"]["ids"].values() if raw != "empty"}))
        feed = StoryCombat(self.service).resolve(player, record["monster"], record["config"], record["seed"], now)
        used = Counter(feed["information"]["battle"]["usedTactics"]["attacker"].values())
        for code, amount in used.items():
            if player.get("tactics", {}).get(code, {}).get("amount", 0) < amount:
                raise ValueError("not enough copies of a used tactic")
            player["tactics"][code]["amount"] -= amount
        winner = feed["log"]["winner"] == "attacker"
        receipt = None
        if winner:
            receipt = TutorialRewards(self.service).issue(player, record["source"][4], "tutorial:battle:"+encounter, record["seed"], now)
            feed["result"]["payment"] = {k: float(v) for k, v in receipt["reward"].items()}
            if receipt["toInbox"]:
                feed["result"]["paymentToInbox"] = {k: float(v) for k, v in receipt["toInbox"].items()}
            feed["result"]["skill"] = TutorialRewards(self.service).skill_wire(player, formation)
        life = self.life(player)
        life.pop("nativeReplay", None)
        run = life["runs"][run["runId"]]
        life["encounters"][encounter]["battle"] = dict(policyVersion=TUTORIAL_POLICY, feed=deepcopy(feed),
            formation=formation, rewardReceipt=deepcopy(receipt))
        run["paidSteps"][-1]["eventEnded"] = True
        run["status"] = ("won_unclaimed" if run["step"] == 10 else "in_progress") if winner else "defeated"
        if not winner:
            run["step"] = 0
        self.project(player)
        return feed

    def checkCompleteQuestEx(self, player: dict, params: dict) -> dict:
        life, now = self.life(player), int(self.clock())
        run = self.current(life)
        empty = dict(reward=dict(area={}, chapter={}, quest={}), toInbox={})
        if not run or (params.get("runId") is not None and params["runId"] != run["runId"]):
            raise ValueError("no matching tutorial run")
        if life.get("completion"):
            return empty
        if run["status"] != "won_unclaimed":
            raise ValueError("tutorial requires terminal victory")
        receipt = TutorialRewards(self.service).issue(player, self.layout()["1_1_1"]["firstClearReward"],
            "tutorial:q0:first", run["rewardSeed"], now)
        life = self.life(player)
        run = self.current(life)
        fact = record_tutorial(player, life, run, receipt, now)
        life["completion"] = deepcopy(fact)
        run["status"] = "completed"
        run["settlement"] = deepcopy(receipt)
        quest = player["adventureV1"]["quests"][QUEST]
        quest["completeFlags"]["chapter1"] = 1
        quest["rewardOpenFlags"]["chapter1"] = True
        chapter = quest["chapters"]["1"]
        chapter.update(complete=1, clearCount=1)
        chapter["areas"]["1"].update(step=10, complete=1)
        return dict(reward=dict(area={k: float(v) for k, v in receipt["reward"].items()}, chapter={}, quest={}),
                    toInbox={"area": {k: float(v) for k, v in receipt["toInbox"].items()}} if receipt["toInbox"] else {})
