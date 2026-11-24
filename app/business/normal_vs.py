"""Ordinary VS_BATTLE. Original wire shapes, explicit local rules in normal-vs.md.

An issued opponent ticket and per-click operation ID bind a settlement. Costs,
tactics, points, trophies and both players' replay records commit atomically.
"""
from __future__ import annotations

from copy import deepcopy
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from random import Random
import re
from secrets import randbits, token_hex
from time import time
from typing import Any, Callable

from app import state
from app.business import response_shapes
from app.business.collection_rewards import CollectionServices
from app.business.combat_rules import Combat, POSITIONS, SkillBattleMode
from app.business.decks import character_id
from app.business.item_delivery import ItemDelivery
from app.business.placeholders import make_handler
from app.business.player_services import integer
from app.business.quest_battle_formation import QuestBattleFormation

EXECUTE = "battle/executeBattle"
TZ = timezone(timedelta(hours=8))
RESOURCES = ("gold", "food", "wood", "iron")
SEQUENCE = ("normal_vs_v1", "sequence")
UNDONE = "normalVsUndoneV1"


class NormalVs(QuestBattleFormation):
    def __init__(self, service: Any, *, atomic: Callable | None = None,
                 discover: Callable | None = None, clock: Callable = time) -> None:
        super().__init__(service)
        self.atomic, self.discover, self.clock = atomic or state.atomic, discover or state.player_ids, clock

    def register(self, registry: Any) -> None:
        endpoints = {
            EXECUTE: (self.execute, lambda p: isinstance(p.get("battleInformation"), dict)
                      and p["battleInformation"].get("battleType") == "VS_BATTLE"
                      and p["battleInformation"].get("isTurfWar") is False),
            "battle/getRivals2": (self.rivals, lambda p: p.get("matchingType") == "vs"),
            "battle/getSelfRecord": (self.self_record, lambda p: p.get("matchingType") == "vs"),
            "ranking/getRecordOfCountryInBattle": (self.country_record, lambda p: True),
            "battle/getVsBattleLogs": (self.logs, lambda p: p.get("type") == "vs"),
            "battle/getVsReplayData": (self.replay, lambda p: p.get("type") == "vs"),
            "trophy/getTrophyProgress": (self.progress, lambda p: p.get("access") == "vsBattle"),
            "trophy/completeTrophy": (self.claim, lambda p: p.get("access") == "vsBattle"),
        }
        for api, (action, selector) in endpoints.items():
            previous = registry._handlers.get(api, make_handler(api))
            registry.register(api, self.delegate(api, action, selector, previous))

    def delegate(self, api: str, action: Callable, selector: Callable, previous: Callable) -> Callable:
        def handler(params: dict, session: dict | None) -> dict:
            return self.call(api, action, params, session) if selector(params) else previous(params, session)
        return handler

    def call(self, api: str, action: Callable, params: dict, session: dict | None) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(api, "authentication required")
        try:
            info = params.get("battleInformation", {})
            rival = info.get("rivalId", actor) if isinstance(info, dict) else actor
            if not isinstance(rival, str) or not rival:
                raise ValueError("invalid rivalId")
            # Reads that discover opponents also acquire ordered row locks. No
            # nested actor lock or stale defense-deck snapshot during settlement.
            ids = self.discover() if action in (self.rivals, self.country_records, self.country_record) else ()
            selected = tuple(sorted({actor, rival, *ids}))
            # The legacy deck/character APIs use service locks plus CAS saves.
            # Coordinate with them before taking ordered database locks, or a
            # parallel panel read can fail after VS's lazy initialization.
            with ExitStack() as locks:
                lock_for = getattr(self.service, "_lock_for", None)
                if lock_for is not None:
                    for pid in selected:
                        locks.enter_context(lock_for(pid))
                with self.atomic(player_ids=selected, shared_keys=(SEQUENCE,)) as unit:
                    player = unit.players[actor]
                    player.update(self.service._prepare_state(player, actor))
                    self.ledger(player)
                    payload = action(player, params, rows=unit.players, records=unit.records)
            return response_shapes.success(api, deepcopy(payload))
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))

    def ledger(self, player: dict) -> dict:
        if not player.get("entity", {}).get("created"):
            raise ValueError("created player required")
        data = player.setdefault("localVsV1", {"receipts": {}, "battles": {}, "days": {}, "claims": {}})
        today = datetime.fromtimestamp(self.clock(), TZ).date()
        week = str(today - timedelta(days=today.weekday()))
        if data.setdefault("week", week) != week:
            data.update(week=week, claims={})
        return data

    def record(self, player: dict) -> dict:
        data = player.get("localVsV1", {})
        day = datetime.fromtimestamp(self.clock(), TZ).date()
        today, week = str(day), str(day - timedelta(days=day.weekday()))
        days = data.get("days", {})
        return dict(won=data.get("won", 0), lost=data.get("lost", 0),
                    dailyPoint=days.get(today, 0),
                    weeklyPoint=sum(v for d, v in days.items() if week <= d <= today))

    def costs(self, player: dict, index: int) -> dict:
        deck = player["decks"].get("attack", {}).get(str(index))
        if deck is None:
            raise ValueError("invalid attack deck index")
        result, seen = dict.fromkeys(RESOURCES, 0), set()
        for value in deck["ids"].values():
            if value == "empty":
                continue
            cid = character_id(value)
            if cid in seen or cid not in player["characters"]:
                raise ValueError("invalid attack formation ownership")
            seen.add(cid)
            card = player["characters"][cid]
            rows = [r for r in self.table("battleCost").values() if r["category"] == 1
                    and r["index"] == card["grade"] and r["range"][0] <= card["level"]
                    and (r["range"][1] < 0 or card["level"] < r["range"][1])]
            if len(rows) != 1:
                raise ValueError("stub has no assets: missing or ambiguous battleCost")
            for key in RESOURCES:
                result[key] = integer(result[key] + integer(rows[0][key]))
        return result

    def self_record(self, player: dict, params: dict, **_: Any) -> dict:
        return dict(open=True, verificationCode="", record=self.record(player),
                    costs={k: self.costs(player, int(k)) for k in player["decks"]["attack"]},
                    **self.progress(player, {}))

    def rivals(self, player: dict, params: dict, *, rows: dict, **_: Any) -> dict:
        candidates = {}
        for pid, other in sorted(rows.items()):
            if pid == player["entity"]["playerId"] or not other.get("entity", {}).get("created"):
                continue
            if not any(v != "empty" for v in other.get("decks", {}).get("defense", {}).get("0", {}).get("ids", {}).values()):
                continue
            e, cards = other["entity"], other["characters"]
            candidates[pid] = dict(username=e["username"], country=e["country"], level=e["level"],
                countryRank="none", record=self.record(other), gainPoint=dict(base=5, countryRankBonus=0, hierarchy="near"),
                deck={str(slot): ({k: cards[character_id(cid)][k] for k in ("baseId", "grade")}
                                if (cid := other["decks"]["defense"]["0"]["ids"].get(str(slot), "empty")) != "empty"
                                else dict(baseId="empty", grade=1)) for slot in range(5)})
            if len(candidates) == 8:
                break
        self.ledger(player)["matching"] = {pid: dict(ticket=token_hex(16), expires=int(self.clock()) + 600)
                                            for pid in candidates}
        return dict(rivals=candidates, bots={}, updateTime=int(self.clock()) + 600)

    def country_records(self, player: dict, params: dict, *, rows: dict, **_: Any) -> dict:
        totals = {}
        for other in rows.values():
            if other.get("entity", {}).get("created"):
                country = other["entity"]["country"]
                row = totals.setdefault(country, dict(countryId=country, won=0, lost=0))
                record = self.record(other)
                row["won"] += record["won"]
                row["lost"] += record["lost"]
        for rank, row in enumerate(sorted(totals.values(), key=lambda r: (-r["won"], r["countryId"])), 1):
            row["rank"] = rank
        return totals

    def country_record(self, player: dict, params: dict, *, rows: dict, **_: Any) -> dict:
        totals = self.country_records(player, params, rows=rows)
        country = player["entity"]["country"]
        mine = totals.get(country, dict(countryId=country, won=0, lost=0, rank=-1))
        neighbors = self.definition("country_setting", country).get("neighboringCountries", [])
        return dict(mine, timestamp=str(int(self.clock())), neighboring={str(i): totals.get(code,
                    dict(countryId=code, won=0, lost=0, rank=-1)) for i, code in enumerate(neighbors)})

    @staticmethod
    def operation(params: dict) -> str:
        value = params.get("operationId")
        if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", value):
            raise ValueError("stable operationId required; update the local client compatibility bundle")
        return value

    def execute(self, player: dict, params: dict, *, rows: dict, records: dict) -> dict:
        info = params["battleInformation"]
        operation = self.operation(info)
        if operation in player.get(UNDONE, {}):
            raise ValueError("battle test operation was undone")
        actor, rival = player["entity"]["playerId"], info.get("rivalId")
        if rival == actor or info.get("isBot") is not False or info.get("itemId") != "none":
            raise ValueError("ordinary battle requires another player and itemId=none")
        deck = info.get("deckIndex")
        if not isinstance(deck, dict) or set(deck) != {"attacker", "defender"}:
            raise ValueError("invalid deckIndex")
        index = integer(deck["attacker"], 0)
        if integer(deck["defender"], 0) != 0:
            raise ValueError("ordinary battle uses defense deck 0")
        signature = [rival, index]
        data = self.ledger(player)
        previous = data["receipts"].get(operation)
        if previous:
            if previous["request"] != signature:
                raise ValueError("operationId was reused for a different battle")
            return deepcopy(previous["feed"])
        matching = data.get("matching", {}).get(rival)
        if not matching or matching["expires"] <= self.clock() or matching.get("consumed"):
            raise ValueError("opponent expired or already challenged; refresh opponents")
        other = rows[rival]
        self.ledger(other)
        costs = self.costs(player, index)
        for key, count in costs.items():
            if player["resources"][key]["amount"] < count:
                raise ValueError("insufficient battle resource: " + key)
        feed = self.resolve(player, other, index, Random(randbits(128)))
        for key, count in costs.items():
            player["resources"][key]["amount"] -= count
        feed["information"]["attacker"]["resources"] = {
            key: {field: player["resources"][key][field] for field in ("amount", "maxAmount")}
            for key in RESOURCES}
        won = feed["log"]["winner"] == "attacker"
        today = str(datetime.fromtimestamp(self.clock(), TZ).date())
        for target, win in ((player, won), (other, not won)):
            ledger = self.ledger(target)
            key = "won" if win else "lost"
            ledger[key] = integer(ledger.get(key, 0) + 1)
            ledger["consecutiveWin"] = ledger.get("consecutiveWin", 0) + 1 if win else 0
            if win:
                ledger["days"][today] = integer(ledger["days"].get(today, 0) + 5)
        for side, target in (("attacker", player), ("defender", other)):
            used = Counter(feed["information"]["battle"]["usedTactics"][side].values())
            for tactic, count in used.items():
                if integer(target["tactics"][tactic]["amount"]) < count:
                    raise ValueError("insufficient tactics for the deployed formation")
                target["tactics"][tactic]["amount"] -= count
        points = {"attacker": 5 if won else 0, "defender": 0 if won else 5}
        feed["result"]["points"] = points
        # Rewards are the original table's point trophies, not invented drops.
        feed["result"]["record"]["totalWin"] = dict(value=data.get("won", 0), update=won)
        feed["result"]["record"]["consecutiveWin"] = dict(value=data["consecutiveWin"], update=won)
        sequence = records[SEQUENCE] or {"nextId": 1}
        battle_id = str(integer(sequence["nextId"], 1, 2147483646))
        sequence["nextId"] += 1
        records[SEQUENCE] = sequence
        feed["log"]["battleId"] = battle_id
        matching["consumed"] = operation
        data["receipts"][operation] = dict(request=signature, feed=deepcopy(feed))
        for target in (player, other):
            battles = self.ledger(target)["battles"]
            battles[battle_id] = deepcopy(feed)
            while len(battles) > 50:
                del battles[next(iter(battles))]
        return feed

    def resolve(self, player: dict, other: dict, index: int, rng: Random) -> dict:
        attackers, acards = self.formation(player, "attack", index)
        defenders, dcards = self.formation(other, "defense", 0, "defender")
        combat = Combat(attackers, defenders, rng, mode=SkillBattleMode.VS)
        initial = {side: combat.total(side) for side in combat.teams}
        combat.add("beginBattle")
        combat.phase("battle", attackers, defenders)
        decisions, win_counts = {}, dict(attacker=0, defender=0)
        for order in POSITIONS:
            a = next((f for f in attackers if f.position == order), None)
            d = next((f for f in defenders if f.position == order), None)
            if not a and not d:
                decisions[order] = ""
                continue
            combat.add("beginRound", roundNumber=order)
            if a and d:
                combat.phase("round", [a], [d])
            ap, dp = dict(a.stats) if a else dict.fromkeys(("atk", "def", "int"), 0), dict(d.stats) if d else dict.fromkeys(("atk", "def", "int"), 0)
            # Local compatibility rule: higher total ADI wins each position;
            # ties defend, best of five determines the battle. No PvE HP loop.
            winner = "attacker" if sum(ap.values()) > sum(dp.values()) else "defender"
            win_counts[winner] += 1
            decisions[order] = winner
            combat.add("endRound", roundNumber=order, winner=winner,
                       attackerParam=dict(ap, critical=False), defenderParam=dict(dp, critical=False))
        winner = "attacker" if win_counts["attacker"] > win_counts["defender"] else "defender"
        combat.add("endBattle", winner=winner)
        info = {}
        for side, owner, cards, fighters in (("attacker", player, acards, attackers), ("defender", other, dcards, defenders)):
            for f in fighters:
                cards[f.position]["work"] = dict(f.stats, tactics=f.tactics["id"] if f.tactics else "empty")
            e = owner["entity"]
            info[side] = dict(category="troops", name=e["username"], level=e["level"], country=e["country"],
                attribute=self.definition("country_setting", e["country"])["attribute"],
                leaderPosition=fighters[-1].position, winCount=win_counts[side], characters=cards,
                defaultTotal=initial[side], totalParameter=combat.total(side), positions={o: o for o in POSITIONS})
        info["battle"] = dict(isSettled=True, prevWinner="none", roundDecision=decisions, effects={}, usedTactics=combat.used_tactics)
        a, d = player["entity"], other["entity"]
        return dict(log=dict(time=str(int(self.clock())), isBot=False, attackerId=a["playerId"], attackerName=a["username"],
            attackerCountryId=a["country"], defenderId=d["playerId"], defenderName=d["username"], defenderCountryId=d["country"],
            winner=winner, decision=decisions), information=info, process=combat.process,
            result=dict(payment={}, bonus={}, record={"skillCount": dict(value=combat.skill_count, update=False)}, skill={}))

    def logs(self, player: dict, params: dict, **_: Any) -> dict:
        force = params.get("force")
        if force not in ("attacker", "defender"):
            raise ValueError("force must be attacker or defender")
        actor, logs = player["entity"]["playerId"], {}
        for bid, feed in reversed(self.ledger(player)["battles"].items()):
            row = feed["log"]
            if (row["attackerId"] == actor) != (force == "attacker"):
                continue
            rival_side = "defender" if force == "attacker" else "attacker"
            logs[bid] = dict(battleType="Vs", type=force, date=row["time"], winner=row["winner"],
                rival=row[rival_side + "Name"], rivalId=row[rival_side + "Id"],
                country=row[rival_side + "CountryId"], isBot=False, decision=deepcopy(row["decision"]))
        return dict(logs=logs, details={str(i): int(bid) for i, bid in enumerate(logs)})

    def replay(self, player: dict, params: dict, **_: Any) -> dict:
        feed = self.ledger(player)["battles"].get(str(integer(params.get("battleId"), 1)))
        if not feed:
            raise ValueError("battle replay unavailable or not owned")
        return deepcopy(feed)

    def trophy_rules(self) -> list[dict]:
        return sorted(self.table("vsBattle_trophy").values(), key=lambda r: r["clearAmount"])

    def progress(self, player: dict, params: dict, **_: Any) -> dict:
        rows, claims = self.trophy_rules(), self.ledger(player)["claims"]
        for level, row in enumerate(rows, 1):
            if self.ledger(player)["week"] + ":" + row["id"] not in claims:
                return {"vsBattlePoint": dict(level=level, status="complete" if self.record(player)["weeklyPoint"] >= row["clearAmount"] else "accept")}
        return {"vsBattlePoint": dict(level=len(rows), status="lock")}

    def claim(self, player: dict, params: dict, **_: Any) -> dict:
        data = self.ledger(player)
        operation = params.get("operationId")
        if isinstance(operation, str) and operation in player.get(UNDONE, {}):
            raise ValueError("trophy test operation was undone")
        operations = data.setdefault("trophyOperations", {})
        if operation is not None:
            self.operation(params)
            if operation in operations:
                return deepcopy(operations[operation])
            progress = self.progress(player, {})["vsBattlePoint"]
            if progress["status"] != "complete":
                raise ValueError("no completed battle trophy")
            params = dict(params, id=self.trophy_rules()[progress["level"] - 1]["id"], week=data["week"])
        # Explicit target/week also supports local debugging without ambiguous
        # category-only retries advancing to the next award.
        target = params.get("id")
        if params.get("category") != "vsBattlePoint" or not isinstance(target, str):
            raise ValueError("explicit vs trophy id required")
        if params.get("week") != data["week"]:
            raise ValueError("trophy week changed; refresh the reward page")
        key = data["week"] + ":" + target
        if key in data["claims"]:
            return deepcopy(data["claims"][key])
        rows = self.trophy_rules()
        row = next((r for r in rows if r["id"] == target), None)
        if not row or any(data["week"] + ":" + r["id"] not in data["claims"] for r in rows if r["clearAmount"] < row["clearAmount"]):
            raise ValueError("claim trophies in order")
        if self.record(player)["weeklyPoint"] < row["clearAmount"]:
            raise ValueError("insufficient weekly battle points")
        rewards = CollectionServices(self.service).reward(row["clearReward"], player["entity"]["country"], table="reward06_trophy")
        ItemDelivery(self.service).grant(player, rewards)
        payload = dict(rewards=rewards, toInbox={}, characters={}, equips={})
        self.ledger(player)["claims"][key] = deepcopy(payload)
        payload["progress"] = self.progress(player, {})
        self.ledger(player)["claims"][key] = deepcopy(payload)
        if operation is not None:
            self.ledger(player).setdefault("trophyOperations", {})[operation] = deepcopy(payload)
        return payload
