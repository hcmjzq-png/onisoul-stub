"""Independent quest_2 exploration; no story flags, runs or issuance writes.

Original tables supply layout/cost/events/HP/rewards. Sampling, PvE fallback
statistics, UTC weekly scores and receipt retention are versioned local policy.
"""
from __future__ import annotations

from collections import Counter
from contextlib import nullcontext
from copy import deepcopy
from functools import partial
from random import Random
from secrets import token_hex
from time import time
from typing import Any, Callable

from app import state
from app.business import response_shapes
from app.business.action_points import recover_action_points, sync_action_point_timers
from app.business.mission_chain import UNLOCK_BITS
from app.business.placeholders import make_handler
from app.business.player_services import integer
from app.business.random_quest_data import RandomServiceView, original_data
from app.business.random_quest_ranking import RandomQuestRanking, period_at, ranking_key
from app.business.rpc_identity import operation_id
from app.business.story_combat import StoryCombat
from app.business.story_rewards import digest
from app.business.treasure_box import KEY, POLICY, TreasureBox, box_key

READS = frozenset({"openQuest", "getChapterData", "getQuestCompleteFlags", "getQuestRewardOpenFlags",
                   "getQuestBossPunish", "getQuestEncountWorks"})
MERGED = frozenset({"getQuestProgress", "getQuestEncount"})
WRITES = frozenset({"executeQuestEx", "executeQuestEx2", "checkCompleteQuestEx", "openTreasureBox", "battle"})
RECENT_LIMIT = 32
# Original random monster rows have HP/presentation only. These are deliberately
# explicit fallback combat statistics, not inferred original monster parameters.
COMBAT = dict(maxTurns=100, overkillMultiplier=2, enemy={
    key: dict(value=value, source="待验证：本服 PvE 兼容配置") for key, value in
    dict(atk=240, **{"def": 180}, int=120, attribute="evil", category="class1").items()})


def step_key(actor: str, operation: str) -> tuple[str, str]:
    return "random-quest-step-v1", f"{actor}:{operation}"


def battle_key(actor: str, encounter: int) -> tuple[str, str]:
    return "random-quest-battle-v1", f"{actor}:{encounter}"


class RandomQuestService:
    def __init__(self, service: Any, *, atomic: Callable | None = None, load: Callable | None = None,
                 clock: Callable[[], float] = time, data: Any = None, ranking: RandomQuestRanking | None = None) -> None:
        self.service, self.atomic, self.clock = service, atomic or state.atomic, clock
        self.load = load or service.load_state
        self.data = data or original_data()
        self.view = RandomServiceView(service, self.data)
        self.boxes = TreasureBox(self.view, self.data)
        self.ranking = ranking or RandomQuestRanking()

    def register(self, registry: Any) -> None:
        for name in sorted(READS | MERGED | WRITES | {"getRandomQuestRanking", "useSoulToStep"}):
            api = "battle/executeBattle" if name == "battle" else "quest/" + name
            registry.register(api, partial(self.route, api, name, registry._handlers.get(api, make_handler(api))))

    def route(self, api: str, name: str, previous: Callable, params: dict, session: dict | None) -> dict:
        if name == "battle":
            info = params.get("battleInformation")
            if not isinstance(info, dict) or info.get("questType") != "random" or info.get("battleType") != "QUEST_BATTLE":
                return previous(params, session)
        elif name not in MERGED | {"openTreasureBox", "getRandomQuestRanking"} and params.get("questType") != "random":
            return previous(params, session)
        elif name in MERGED and params.get("questType") not in (None, "random"):
            return previous(params, session)
        elif name in {"openTreasureBox", "getRandomQuestRanking"} and params.get("questType") not in (None, "random"):
            return previous(params, session)
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(api, "authentication required")
        try:
            now = int(self.clock())
            if name == "openQuest":
                if params.keys() - {"questType", "token"}:
                    return previous(params, session)
                # Menu discovery is authenticated but needs no player load.
                payload = self.read(name, {}, params)
            elif name == "getRandomQuestRanking":
                self.access(self.load(actor))
                payload = self.ranking.query(actor, now, params.get("period"))
            elif name == "useSoulToStep":
                raise ValueError("random soul stepping has no verified original soul tariff; use ordinary exploration")
            elif name in READS | MERGED:
                player = self.load(actor)
                if name in MERGED:
                    # Native requests carry no mode. Preserve the exact previous
                    # story result and append our own namespace only.
                    body = previous(params, session)
                    if body.get("succeeded") is False or body.get("errorReason"):
                        return body
                    if name == "getQuestProgress" and not body and params.keys() <= {"token"} and KEY not in player:
                        return body  # Preserve the initial town snapshot before any quest progress exists.
                    if not player.get("entity", {}).get("created"):
                        return body
                    payload = deepcopy(body)
                    self.merge(name, player, payload)
                    return payload
                self.access(player)
                payload = self.read(name, player, params)
            else:
                keys = []
                if name in {"executeQuestEx", "executeQuestEx2"}:
                    keys = [step_key(actor, operation_id(params.get("operationId"))),
                            ranking_key(period_at(now)), ranking_key("lifetime")]
                elif name == "openTreasureBox":
                    keys = [box_key(actor, integer(params.get("treasureId"), 1))]
                elif name == "battle":
                    keys = [battle_key(actor, integer(params["battleInformation"].get("encountId"), 1))]
                lock_for = getattr(self.service, "_lock_for", None)
                with lock_for(actor) if lock_for else nullcontext():
                    if name == "checkCompleteQuestEx":
                        quest = self.location(params)
                        observed = self.load(actor).get(KEY, {}).get("runs", {}).get(str(quest), {})
                        if not observed:
                            raise ValueError("no trusted random quest run")
                        keys = [("random-quest-complete-v1", f"{actor}:{observed['runId']}")]
                    with self.atomic(player_ids=(actor,), shared_keys=tuple(keys)) as unit:
                        player = unit.players[actor]
                        self.access(player)
                        if name in {"executeQuestEx", "executeQuestEx2"}:
                            payload = self.execute(player, params, unit.records, now)
                        elif name == "openTreasureBox":
                            key = keys[0]
                            payload, receipt = self.boxes.open(player, params, unit.records[key], now)
                            unit.records[key] = receipt
                        elif name == "battle":
                            payload = self.battle(player, params["battleInformation"], unit.records, keys[0], now)
                        else:
                            if player.get(KEY, {}).get("runs", {}).get(str(quest), {}).get("runId") != observed["runId"]:
                                raise ValueError("random run changed concurrently; refresh progress")
                            payload = self.complete(player, params, now)
                            run = player[KEY]["runs"][str(quest)]
                            if run["status"] == "completed" and unit.records[keys[0]] is None:
                                unit.records[keys[0]] = dict(runId=run["runId"], quest=quest, completedAt=now,
                                    response=deepcopy(payload), sourceVersion=run["sourceVersion"])
            return response_shapes.success(api, deepcopy(payload))
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))

    def access(self, player: dict) -> None:
        if not player.get("entity", {}).get("created"):
            raise ValueError("created player required")
        if not self.service._unlock_bits(player) & UNLOCK_BITS["unlockQuest"]:
            raise ValueError("quest unlock prerequisites are not satisfied")

    @staticmethod
    def ledger(player: dict) -> dict:
        return player.setdefault(KEY, dict(schemaVersion=1, policyVersion=POLICY, runs={},
            currentQuest=1, completions={}, recent={}, recentOrder=[], totalSteps=0, nextEncounterId=1, nextTreasureId=1))

    def location(self, params: dict) -> int:
        quest = integer(params.get("questId"), 1, 5)
        integer(params.get("chapterId", 1), 1, 1)
        if "areaId" in params:
            integer(params["areaId"], 1, 1)
        return quest

    @staticmethod
    def current(player: dict) -> dict | None:
        saved = player.get(KEY, {})
        return saved.get("runs", {}).get(str(saved.get("currentQuest", 1)))

    @staticmethod
    def position(run: dict | None) -> dict:
        return dict(quest=float((run or {}).get("quest", 1)), chapter=1.0, area=1.0,
                    step=float(run["step"] if run and run["status"] not in {"completed", "defeated"} else 0))

    def merge(self, name: str, player: dict, result: dict) -> None:
        run = self.current(player)
        if name == "getQuestProgress":
            pos = self.position(run)
            result["random"] = dict(last=pos, current=deepcopy(pos))
        elif run and run["status"] in {"pending_battle", "pending_treasure"}:
            result["random"] = dict(questId=f"quest_2_{run['quest']:04}", chapter=1.0, area=1.0, step=float(run["step"]))

    def read(self, name: str, player: dict, params: dict) -> dict:
        saved = player.get(KEY, {})
        if name == "openQuest":
            return dict(questType="random", questIds={f"quest_2_{q:04}": {} for q in self.data.routes}, addWork=False)
        if name == "getQuestCompleteFlags":
            return {f"quest_2_{q:04}": {f"chapter{c}": float(c == 1 and saved.get("completions", {}).get(str(q), 0) > 0)
                    for c in range(1, 6)} for q in self.data.routes}
        quest = self.location(params)
        run = saved.get("runs", {}).get(str(quest))
        count = saved.get("completions", {}).get(str(quest), 0)
        if name == "getChapterData":
            return dict(area1=dict(step=self.position(run)["step"], maxStep=2500.0, complete=float(count > 0)),
                        complete=float(count > 0), clearCount=float(count))
        if name == "getQuestRewardOpenFlags":
            return {f"chapter{c}": bool(c == 1 and count) for c in range(1, 6)}
        if name == "getQuestEncountWorks":
            return {"entry": {}, "random": self.response(player, run)["eventInfo"]} if run and run["status"].startswith("pending_") else {"entry": {}}
        return {"script": "none"}

    def response(self, player: dict, run: dict) -> dict:
        event = run.get("event", [0, 0, "none"])
        info = dict(eventType=0.0, eventScript="none")
        if run["status"] in {"pending_battle", "pending_treasure"}:
            info = dict(eventType=float(event[1]), eventScript=event[2])
            if run["status"] == "pending_battle":
                info["encountInfo"] = dict(monsterId=event[3], encountId=float(run["encounterId"]))
            else:
                info["treasureInfo"] = self.boxes.wire(player, run["treasure"])
        return dict(executeInfo=dict(step=float(run["step"]), missionPoint=float(player["actionPoints"]["missionPoint"]["point"]),
                                    now=float(int(self.clock())), runId=run["runId"]),
                    eventInfo=info, rewardInfo={}, bonusInfo={})

    @staticmethod
    def check_run(run: dict | None, params: dict) -> None:
        if params.get("runId") is not None and params["runId"] != (run or {}).get("runId"):
            raise ValueError("stale random quest run; refresh progress")

    @staticmethod
    def choose(row: dict, seed: str, step: int) -> list:
        events = RandomQuestService.candidates(row)
        ticket = Random(f"{seed}:{step}").randrange(sum(e[0] for e in events))
        for event in events:
            ticket -= event[0]
            if ticket < 0:
                return deepcopy(event)
        raise AssertionError("random quest weighted selection")

    @staticmethod
    def candidates(row: dict) -> list[list]:
        return [row[f"event{i}"] for i in range(1, 16) if row.get(f"event{i}", [0])[0] > 0]

    def execute(self, player: dict, params: dict, records: dict, now: int) -> dict:
        quest = self.location(params)
        integer(params.get("areaId"), 1, 1)
        expected = integer(params.get("expectedStep"), 0, 2499)
        operation = operation_id(params.get("operationId"))
        key = step_key(player["entity"]["playerId"], operation)
        signature = digest(dict(quest=quest, expected=expected, runId=params.get("runId")))
        saved = self.ledger(player)
        if records[key]:
            if records[key]["signature"] != signature:
                raise ValueError("random operationId reused for a different logical step")
            recent = saved["recent"].get(operation)
            if not recent:
                raise ValueError("settled random step receipt compacted; refresh progress")
            return deepcopy(recent)
        run = saved["runs"].get(str(quest))
        self.check_run(run, params)
        current = self.current(player)
        if current and current is not run and current["status"] in {"pending_battle", "pending_treasure", "won_unclaimed"}:
            raise ValueError("resolve the current random quest encounter first")
        if run and run["sourceVersion"] != self.data.version:
            raise ValueError("random quest content changed; restore the pinned source version")
        if expected != (run["step"] if run and run["status"] not in {"completed", "defeated"} else 0):
            raise ValueError("stale random quest step; refresh progress")
        if run and run["status"] in {"pending_battle", "pending_treasure"}:
            return self.response(player, run)  # No spend and no operation receipt for an unresolved encounter.
        if run and run["status"] not in {"in_progress", "completed", "defeated"}:
            raise ValueError("random quest completion must be claimed first")
        if not run or run["status"] in {"completed", "defeated"}:
            run = dict(runId=token_hex(16), quest=quest, step=0, status="in_progress", seed=token_hex(16),
                       sourceVersion=self.data.version, policyVersion=POLICY, combatConfig=deepcopy(COMBAT), paidCost=0, createdAt=now)
            saved["runs"][str(quest)] = run
        saved["currentQuest"] = quest
        recover_action_points(player, now)
        row = self.data.section(quest, expected)
        points, cost = player["actionPoints"]["missionPoint"], row["cost"]
        if points["point"] < cost:
            raise ValueError("insufficient mission points")
        points["point"] -= cost
        run["step"] += 1
        run["paidCost"] += cost
        event = self.choose(row, run["seed"], run["step"])
        run["event"] = event
        if event[1] in {6, 7}:
            encounter = saved["nextEncounterId"]
            saved["nextEncounterId"] = integer(encounter + 1, 1)
            run.update(status="pending_battle", encounterId=encounter, battleSeed=token_hex(16))
            run.pop("battle", None)
        elif event[1] == 9:
            self.boxes.create(player, run, event)
        payload = self.response(player, run)
        if event[1] in {2, 3}:
            chosen = self.boxes.rewards.grant(player, event[3], f"random-event:{run['runId']}:{run['step']}",
                                             f"{run['seed']}:{run['step']}", now)
            payload.update(eventInfo=dict(eventType=float(event[1]), eventScript=event[2]),
                           rewardInfo={k: float(v) for k, v in chosen["reward"].items()},
                           toInbox={"reward": {k: float(v) for k, v in chosen["toInbox"].items()}} if chosen["toInbox"] else {})
        saved = player[KEY]
        run = saved["runs"][str(quest)]
        saved["totalSteps"] += 1
        RandomQuestRanking.advance(records, player, now)
        sync_action_point_timers(player, now)
        records[key] = dict(signature=signature, runId=run["runId"], step=run["step"], cost=cost)
        if event[1] in {2, 3}:
            records[key].update(source=event[3], sourceDigest=chosen["sourceDigest"],
                                reward=chosen["reward"], toInbox=chosen["toInbox"])
        saved["recent"][operation] = deepcopy(payload)
        order = saved.setdefault("recentOrder", list(saved["recent"]))
        order.append(operation)
        while len(order) > RECENT_LIMIT:
            saved["recent"].pop(order.pop(0), None)
        return payload

    def battle(self, player: dict, info: dict, records: dict, key: tuple, now: int) -> dict:
        if info.get("deckIndex") != {"attacker": 0, "defender": 0}:
            raise ValueError("random quest requires owned quest deck zero")
        run = self.current(player)
        self.check_run(run, info)
        if records[key]:
            if run and run.get("battle", {}).get("encounterId") == info["encountId"]:
                return deepcopy(run["battle"]["feed"])
            raise ValueError("settled random battle receipt compacted; refresh progress")
        if not run or run["status"] != "pending_battle" or run.get("encounterId") != info["encountId"]:
            raise ValueError("no owned pending random battle")
        if run["sourceVersion"] != self.data.version:
            raise ValueError("random battle content changed; restore the pinned original source")
        event, run_quest = run["event"], str(run["quest"])
        source = self.data.tables["monster_random_1"][event[3]]
        config = dict(deepcopy(run["combatConfig"]), monsterId=event[3])
        feed = StoryCombat(self.view).resolve(player, source, config, run["battleSeed"], now)
        used = Counter(feed["information"]["battle"]["usedTactics"]["attacker"].values())
        if any(player.get("tactics", {}).get(k, {}).get("amount", 0) < n for k, n in used.items()):
            raise ValueError("not enough copies of a used tactic")
        for code, count in used.items():
            player["tactics"][code]["amount"] -= count
        winner = feed["log"]["winner"] == "attacker"
        layers = [("payment", event[4] if winner else event[5])]
        if winner and feed["information"]["attacker"]["totalDamage"] >= 2 * source["maxHp"]:
            layers.append(("bonus", event[6]))
        for layer, reward in layers:
            if reward in (None, "", "none"):
                continue
            chosen = self.boxes.rewards.grant(player, reward, f"random-battle:{key[1]}:{layer}", run["battleSeed"], now)
            feed["result"][layer] = {k: float(v) for k, v in chosen["reward"].items()}
            if chosen["toInbox"]:
                feed["result"][layer + "ToInbox"] = {k: float(v) for k, v in chosen["toInbox"].items()}
        run = player[KEY]["runs"][run_quest]
        feed["now"] = float(now)
        # A defeat settles once as well. The next paid step starts a fresh run,
        # retaining lifetime/weekly score. Never reroll a settled battle on retry.
        run["status"] = ("won_unclaimed" if run["step"] == 2500 else "in_progress") if winner else "defeated"
        run["battle"] = dict(encounterId=info["encountId"], feed=deepcopy(feed))
        records[key] = dict(runId=run["runId"], step=run["step"], winner=feed["log"]["winner"],
                           sourceVersion=run["sourceVersion"], result=deepcopy(feed["result"]))
        return feed

    def complete(self, player: dict, params: dict, now: int) -> dict:
        quest = self.location(params)
        integer(params.get("areaId"), 1, 1)
        saved = self.ledger(player)
        run = saved["runs"].get(str(quest))
        self.check_run(run, params)
        if not run:
            raise ValueError("no trusted random quest run")
        if run["status"] == "completed":
            return deepcopy(run["completion"])
        if run["step"] < 2500 and run["status"] == "in_progress":
            return dict(reward=dict(area={}, chapter={}, quest={}), toInbox={})
        if (run["step"] != 2500 or run["status"] != "won_unclaimed"
                or run["paidCost"] != self.data.routes[quest]["paidTotal"] or run["sourceVersion"] != self.data.version
                or run.get("battle", {}).get("feed", {}).get("log", {}).get("winner") != "attacker"):
            raise ValueError("random completion requires all 2500 paid steps and persisted final Boss victory")
        first = not saved["completions"].get(str(quest), 0)
        row = self.data.routes[quest]["sections"][0]
        reward = row["firstClearReward" if first else "clearReward"]
        chosen = self.boxes.rewards.grant(player, reward, f"random-complete:{run['runId']}", run["seed"], now)
        saved = player[KEY]
        run = saved["runs"][str(quest)]
        payload = dict(reward=dict(area={k: float(v) for k, v in chosen["reward"].items()}, chapter={}, quest={}),
                       toInbox={"area": {k: float(v) for k, v in chosen["toInbox"].items()}} if chosen["toInbox"] else {})
        saved["completions"][str(quest)] = saved["completions"].get(str(quest), 0) + 1
        run.update(status="completed", completion=deepcopy(payload), completedAt=now)
        run.pop("battle", None)
        return payload
