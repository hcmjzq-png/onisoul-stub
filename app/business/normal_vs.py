"""Ordinary VS_BATTLE. Original wire shapes, explicit local rules in normal-vs.md.

An issued opponent ticket and per-click operation ID bind a settlement. Costs,
tactics, points, trophies and both players' replay records commit atomically.
"""
from __future__ import annotations

from copy import deepcopy
from collections import Counter
from contextlib import ExitStack
from datetime import datetime, timedelta, timezone
from functools import partial
from fractions import Fraction
from itertools import chain
from random import Random
import re
from secrets import randbits, token_hex
from time import time
from typing import Any, Callable

from app import environment, state
from app.business import response_shapes
from app.business.collection_rewards import CollectionServices
from app.business.combat_rules import POSITIONS
from app.business.decks import character_id
from app.business.item_delivery import ItemDelivery
from app.business.mission_chain import MissionChain, UNLOCK_BITS
from app.business.placeholders import make_handler
from app.business.player_services import integer
from app.business.quest_battle_formation import MAX_DURABLE_STAT
from app.business.vs_combat import VsCombat, VsFormation, country_rank
from app.business.trophy_rewards import grant_trophy, trophy_result

EXECUTE = "battle/executeBattle"
TZ = timezone(timedelta(hours=8))
RESOURCES = ("gold", "food", "wood", "iron")
SEQUENCE = ("normal_vs_v1", "sequence")
UNDONE = "normalVsUndoneV1"
BOT_PREFIX = "local-vs-bot-"


class MatchRefreshRequired(ValueError):
    """Local compatibility error; never sent through the native fatal filter."""


class NormalVs(VsFormation):
    def __init__(self, service: Any, *, atomic: Callable | None = None,
                 discover: Callable | None = None, clock: Callable = time, local_bots: bool | None = None) -> None:
        super().__init__(service)
        self.atomic, self.discover, self.clock = atomic or state.atomic, discover or state.player_ids, clock
        self.local_bots = (environment.identity().get("environment") == "local-test"
                           if local_bots is None else local_bots)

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
        for api, daily, national in (("ranking/getRankersInBattle", False, False),
                                     ("ranking/getDailyRankersInBattle", True, False),
                                     ("ranking/getRankingOfCountriesInBattle", False, True)):
            registry.register(api, partial(self.call, api, partial(self.ranking, daily=daily, national=national)))
        for api, daily, national in (("ranking/getBriefOfBattle", False, False),
                                     ("ranking/getBriefOfBattleDaily", True, False),
                                     ("ranking/getBriefOfCountryBattle", False, True)):
            registry.register(api, partial(self.call, api, partial(self.brief, daily=daily, national=national)))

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
            if rival.startswith(BOT_PREFIX):
                # Virtual opponents are bound to this actor's matching snapshot;
                # never load/create a SQL player row for their IDs.
                rival = actor
            # Reads that discover opponents also acquire ordered row locks. No
            # nested actor lock or stale defense-deck snapshot during settlement.
            ids = self.discover() if (api.startswith("ranking/") or action in
                                     (self.rivals, self.country_records, self.country_record)) else ()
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
                    if action in (self.self_record, self.rivals, self.execute, self.claim):
                        self.require_unlocked(player)
                    payload = action(player, params, rows=unit.players, records=unit.records)
            return response_shapes.success(api, deepcopy(payload))
        except MatchRefreshRequired as exc:
            # Same recoverable envelope as PR #142/#159/#160. PC's patched
            # dispatcher clones a callback-local errorReason AFTER GameRestarter.
            return response_shapes.success(api, dict(succeeded=False, recoverable=True,
                errorCode="vs_match_refresh_required", message=str(exc)))
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))

    def require_unlocked(self, player: dict) -> None:
        # Real saves derive permission from mission states, never a client bit.
        # Match the existing admission policy for model-less historical fixtures.
        if "missions" in player:
            derive = getattr(self.service, "_unlock_bits", None)
            bits = derive(player) if callable(derive) else MissionChain(self.service.catalog).unlock_bits(player["missions"])
            unlocked = bool(bits & UNLOCK_BITS["unlockVsBattle"])
        elif "unlockBits" in player:
            unlocked = bool(integer(player["unlockBits"]) & UNLOCK_BITS["unlockVsBattle"])
        elif isinstance(player.get("unlocks"), dict):
            unlocked = player["unlocks"].get("unlockVsBattle") in (True, 1)
        else:
            return
        if not unlocked:
            raise ValueError("请先完成主城任务，解锁普通合战（unlockVsBattle）。")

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
        points = self.record(player)["dailyPoint"]
        # The official manual matches neighboring players with nearby record
        # points. Do not let account ID order exclude the closest opponents.
        ordered = sorted(rows.items(), key=lambda item: (
            abs(self.record(item[1])["dailyPoint"] - points), item[0]))
        for pid, other in ordered:
            if pid == player["entity"]["playerId"] or not other.get("entity", {}).get("created"):
                continue
            if not self.neighbor(player, other):
                continue
            if not any(v != "empty" for v in other.get("decks", {}).get("defense", {}).get("0", {}).get("ids", {}).values()):
                continue
            candidates[pid] = self.preview(other, player)
            if len(candidates) == 8:
                break
        matching = {pid: dict(ticket=token_hex(16), expires=int(self.clock()) + 600) for pid in candidates}
        bots = {}
        if self.local_bots and len(candidates) < 3:
            for index in range(3 - len(candidates)):
                bot, name_key = self.make_bot(player, index)
                if bot is None:
                    break
                pid = bot["entity"]["playerId"]
                bots[pid] = dict(self.preview(bot, player), username=name_key, level=-1)
                matching[pid] = dict(expires=int(self.clock()) + 600, bot=bot)
        self.ledger(player)["matching"] = matching
        return dict(rivals=candidates, bots=bots, updateTime=int(self.clock()) + 600)

    def preview(self, other: dict, player: dict) -> dict:
        e, cards = other["entity"], other["characters"]
        return dict(username=e["username"], country=e["country"], level=e["level"],
            countryRank=other.get("countryRankId") or "none", record=self.record(other),
            gainPoint=dict(base=self.base_points(other, player), countryRankBonus=integer(country_rank(self, other).get("vsBonusPoint", 0)),
                           hierarchy=self.hierarchy(player, other)),
            deck={str(slot): ({k: cards[character_id(cid)][k] for k in ("baseId", "grade")}
                            if (cid := other["decks"]["defense"]["0"]["ids"].get(str(slot), "empty")) != "empty"
                            else dict(baseId="empty", grade=1)) for slot in range(5)})

    def hierarchy(self, player: dict, other: dict) -> str:
        own, rival = (integer(self.record(p)["dailyPoint"]) for p in (player, other))
        thresholds = {key: Fraction(str(self.definition("defines", key).get("value"))) for key in (
            "high_hierarchy_threshold_rel", "low_hierarchy_threshold_rel", "low_hierarchy_threshold_abs")}
        high, low, absolute = thresholds.values()
        if not (0 < low <= 1 <= high and absolute <= 0):
            raise ValueError("invalid VS hierarchy thresholds")
        if rival > own * high:
            return "high"
        # The table supplies both weak-opponent cutoffs. Requiring both and
        # treating equality as near are explicit local boundary choices; the
        # recovered official manual does not specify their combination.
        if rival < own * low and rival - own < absolute:
            return "low"
        return "near"

    def base_points(self, other: dict, player: dict, *, side: str = "attacker") -> int:
        if str(other["entity"]["playerId"]).startswith(BOT_PREFIX):
            return integer(self.table("defines")["battle_point_bot"]["value"])
        # Official manual page34: attacker high/near/low = 4/3/1;
        # defender = 6/5/3. Past receipts keep their historical amounts.
        points = {"attacker": {"high": 4, "near": 3, "low": 1},
                  "defender": {"high": 6, "near": 5, "low": 3}}
        return points[side][self.hierarchy(player, other)]

    def make_bot(self, player: dict, index: int) -> tuple[dict | None, str]:
        neighbors = self.definition("country_setting", player["entity"]["country"])["neighboringCountries"]
        deck = deepcopy(player["decks"]["attack"].get("0", {}))
        ids = [character_id(cid) for cid in deck.get("ids", {}).values() if cid != "empty"]
        if not neighbors or not ids:
            return None, ""
        cards = {cid: deepcopy(player["characters"][cid]) for cid in ids}
        named = cards[ids[index % len(ids)]]["baseId"]
        names = sorted(r["nameId"] for r in self.table("item01").values()
                       if r.get("parameterId") == named and r.get("nameId"))
        if not names:
            raise ValueError("stub has no assets: missing local robot name")
        name_key = names[0]
        for card in cards.values():
            for key in ("atk", "def", "int", "atkAdd", "defAdd", "intAdd"):
                card[key] = min(MAX_DURABLE_STAT, integer(card.get(key, 0)) * (3, 5, 7)[index] // 5)
            card["skills"] = {}
        deck["tactics"], deck["equip"] = {}, {}
        entity = dict(player["entity"], playerId=BOT_PREFIX + str(index + 1),
                      username=self.message("item01Message", name_key) + "（本地机器人）",
                      country=neighbors[index % len(neighbors)], botNameKey=name_key)
        return dict(entity=entity, characters=cards, decks={"defense": {"0": deck}}, tactics={}), name_key

    def neighbor(self, player: dict, other: dict) -> bool:
        country = player["entity"]["country"]
        rival_country = other.get("entity", {}).get("country")
        return (rival_country != country and rival_country in
                self.definition("country_setting", country)["neighboringCountries"])

    @staticmethod
    def rank_rows(rows: list[dict], identity: str) -> list[dict]:
        rows.sort(key=lambda r: (-r["score"], r[identity]))
        previous, rank = None, 0
        for index, row in enumerate(rows, 1):
            if row["score"] != previous:
                rank = index
            row["rank"], previous = rank, row["score"]
        return rows

    def ranking(self, player: dict, params: dict, *, rows: dict, daily: bool, national: bool, **_: Any) -> dict:
        term = params.get("term")
        if term not in ("current", "last"):
            raise ValueError("term must be current or last")
        mine_id = player["entity"]["country"] if national else player["entity"]["playerId"]
        if national:
            # The original country mediator consumes a 0..1 win ratio. Personal
            # Battle rankings use VS record points, as the official manual's
            # domestic daily/weekly ranking definitions explicitly state.
            # No previous-country snapshot exists; never reuse current as last.
            ranked = [] if term == "last" else list(self.country_records(player, params, rows=rows).values())
            mine = next((r for r in ranked if r["countryId"] == mine_id), {"rank": -1})
            return dict(entries=len(ranked), myRecord=deepcopy(mine),
                        countries={str(i): r for i, r in enumerate(ranked)})
        day = datetime.fromtimestamp(self.clock(), TZ).date()
        begin = day if daily else day - timedelta(days=day.weekday())
        length = timedelta(days=1 if daily else 7)
        if term == "last":
            begin -= length
        ranked = []
        for other in rows.values():
            entity = other.get("entity", {})
            if not entity.get("created") or entity.get("country") != player["entity"]["country"]:
                continue
            data = other.get("localVsV1", {})
            score = sum(v for d, v in data.get("days", {}).items()
                        if str(begin) <= d < str(begin + length))
            if score:
                ranked.append(dict(playerId=entity["playerId"], username=entity["username"],
                                   country=entity["country"], score=score))
        self.rank_rows(ranked, "playerId")
        mine = next((r for r in ranked if r["playerId"] == mine_id), {"rank": -1})
        start = integer(params.get("startIndex"), 0)
        end = integer(params.get("endIndex"), start, start + 99)
        return dict(entries=len(ranked), myRecord=deepcopy(mine),
                    rankers={str(i): r for i, r in enumerate(ranked[start:end + 1])})

    def brief(self, player: dict, params: dict, *, rows: dict, daily: bool, national: bool, **_: Any) -> dict:
        query = dict(term="current", startIndex=0, endIndex=0)
        current = self.ranking(player, query, rows=rows, daily=daily, national=national)
        previous = self.ranking(player, dict(query, term="last"), rows=rows, daily=daily, national=national)
        mine = current["myRecord"]
        # bundle: mypageRankingWindow.makeBriefInfo / makeVsAllInfo; getDate
        # requires this exact UTC spelling (no Z, no colon in +0000).
        timestamp = datetime.fromtimestamp(self.clock(), timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")
        return dict(timestamp=timestamp, brief=dict(score=mine.get("score", 0), rank=mine["rank"],
                    lastRank=previous["myRecord"]["rank"]))

    def country_records(self, player: dict, params: dict, *, rows: dict, **_: Any) -> dict:
        totals = {code: dict(countryId=code, won=0, lost=0) for code in self.table("country_setting")}
        now = int(self.clock())
        start = int(datetime.fromtimestamp(now, TZ).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        seen = {}
        for other in rows.values():
            if not other.get("entity", {}).get("created"):
                continue
            data = other.get("localVsV1", {})
            # The visible history is capped at 50. Settlement receipts retain
            # every attack, while defense copies also cover incoming battles.
            # Count the immutable battle-time countries once per global ID;
            # account transfers and cumulative counters cannot rewrite today.
            feeds = chain(data.get("battles", {}).values(),
                          (r["feed"] for r in data.get("receipts", {}).values()))
            for feed in feeds:
                log = feed["log"]
                try:
                    timestamp = int(log["time"])
                except (KeyError, TypeError, ValueError, OverflowError):
                    raise ValueError("invalid persisted VS country-ranking timestamp") from None
                if not start <= timestamp <= now:
                    continue
                winner = log["winner"]
                if winner not in ("attacker", "defender"):
                    raise ValueError("invalid persisted VS battle winner")
                countries = (log["attackerCountryId"], log["defenderCountryId"])
                if any(code not in totals for code in countries):
                    raise ValueError("unknown persisted VS battle country")
                bot = log.get("isBot") is True or log["defenderId"].startswith(BOT_PREFIX)
                signature = (timestamp, log["attackerId"], log["defenderId"], *countries, winner, bot)
                battle_id = str(log["battleId"])
                if battle_id in seen:
                    if seen[battle_id] != signature:
                        raise ValueError("conflicting persisted VS battle copies")
                    continue
                seen[battle_id] = signature
                for side, country in zip(("attacker", "defender"), countries):
                    if bot and side == "defender":
                        continue  # Local virtual opponents have no national record.
                    totals[country]["won" if winner == side else "lost"] += 1
        for row in totals.values():
            total = row["won"] + row["lost"]
            row["score"] = row["won"] / total if total else 0.0
        return {row["countryId"]: row for row in self.rank_rows(list(totals.values()), "countryId")}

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
        is_bot = info.get("isBot")
        if (rival == actor or type(is_bot) is not bool or info.get("itemId") != "none"
                or is_bot != str(rival).startswith(BOT_PREFIX) or is_bot and not self.local_bots):
            raise ValueError("invalid opponent type; local robot requires local-test and itemId=none")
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
            if previous["request"] != signature or previous["feed"]["log"]["isBot"] != is_bot:
                raise ValueError("operationId was reused for a different battle")
            return deepcopy(previous["feed"])
        matching = data.get("matching", {}).get(rival)
        if not matching or matching["expires"] <= self.clock() or matching.get("consumed"):
            raise MatchRefreshRequired("对手匹配已过期或已挑战，请刷新对手列表后重试。")
        other = deepcopy(matching.get("bot")) if is_bot else rows.get(rival)
        if not isinstance(other, dict) or not other.get("entity", {}).get("created"):
            raise MatchRefreshRequired("对手状态已更新，请刷新对手列表后重试。")
        if not self.neighbor(player, other):
            raise MatchRefreshRequired("对手已变更国家，请刷新对手列表后重试。")
        if not any(cid != "empty" for cid in other.get("decks", {}).get("defense", {}).get("0", {}).get("ids", {}).values()):
            raise MatchRefreshRequired("对手防守编队已更新，请刷新对手列表后重试。")
        self.ledger(other)
        costs = self.costs(player, index)
        for key, count in costs.items():
            if player["resources"][key]["amount"] < count:
                raise ValueError("insufficient battle resource: " + key)
        feed = self.resolve(player, other, index, Random(randbits(128)))
        feed["log"]["isBot"] = is_bot
        if is_bot and other["entity"].get("botNameKey"):
            feed["log"]["botNameKey"] = other["entity"]["botNameKey"]
        for key, count in costs.items():
            player["resources"][key]["amount"] -= count
        feed["information"]["attacker"]["resources"] = {
            key: {field: player["resources"][key][field] for field in ("amount", "maxAmount")}
            for key in RESOURCES}
        won = feed["log"]["winner"] == "attacker"
        reward_rival = other if won else player
        winner_player = player if won else other
        victory_points = self.base_points(reward_rival, winner_player, side="attacker" if won else "defender") + integer(
            country_rank(self, reward_rival).get("vsBonusPoint", 0))
        today = str(datetime.fromtimestamp(self.clock(), TZ).date())
        for target, win in ((player, won), (other, not won)):
            ledger = self.ledger(target)
            key = "won" if win else "lost"
            ledger[key] = integer(ledger.get(key, 0) + 1)
            ledger["consecutiveWin"] = ledger.get("consecutiveWin", 0) + 1 if win else 0
            if win:
                wins_by_day = ledger.setdefault("winsByDay", {d: v // 5 for d, v in ledger["days"].items()})
                wins_by_day[today] = integer(wins_by_day.get(today, 0) + 1)
                ledger["days"][today] = integer(ledger["days"].get(today, 0) + victory_points)
        for side, target in (("attacker", player), ("defender", other)):
            activated = feed["information"]["battle"]["usedTactics"][side].values()
            # Defense shares one assigned book across its deployed members.
            used = Counter(set(activated) if side == "defender" else activated)
            for tactic, count in used.items():
                if integer(target["tactics"][tactic]["amount"]) < count:
                    raise ValueError("insufficient tactics for the deployed formation")
                target["tactics"][tactic]["amount"] -= count
        points = {"attacker": victory_points if won else 0, "defender": 0 if won else victory_points}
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
        from app.business.daily_missions import record_progress
        record_progress(player, "daily_mission_21", now=self.clock())
        return feed

    def resolve(self, player: dict, other: dict, index: int, rng: Random) -> dict:
        attackers, acards = self.formation(player, "attack", index)
        defenders, dcards = self.formation(other, "defense", 0, "defender")
        attributes = {side: self.definition("country_setting", owner["entity"]["country"])["attribute"]
                      for side, owner in (("attacker", player), ("defender", other))}
        combat = VsCombat(attackers, defenders, rng, self.table("defines"), attributes)
        initial = {side: combat.total(side) for side in combat.teams}
        combat.add("beginBattle")
        combat.apply_factions(self.table("commonEffect"))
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
            if a and d:
                winner, ap, dp = combat.compare_round(a, d)
            else:
                winner = "attacker" if a else "defender"
                ap["critical"], dp["critical"] = False, False
                for side in combat.teams:
                    won = side == winner
                    combat.decisions[side]["won" if won else "lost"] += 1
                    combat.decisions[side]["previous"] = "win" if won else "lose"
            win_counts[winner] += 1
            decisions[order] = winner
            combat.add("endRound", roundNumber=order, winner=winner,
                       attackerParam=ap, defenderParam=dp)
        winner = "attacker" if win_counts["attacker"] > win_counts["defender"] else "defender"
        combat.add("endBattle", winner=winner)
        info = {}
        for side, owner, cards, fighters in (("attacker", player, acards, attackers), ("defender", other, dcards, defenders)):
            for f in fighters:
                cards[f.position]["work"] = dict(f.stats, tactics=f.tactics["id"] if f.tactics else "empty")
            e = owner["entity"]
            info[side] = dict(category="troops", name=e["username"], level=e["level"], country=e["country"],
                honor=owner.get("countryRankId") or "none",
                attribute=self.definition("country_setting", e["country"])["attribute"],
                leaderPosition=fighters[-1].position, winCount=win_counts[side], characters=cards,
                defaultTotal=initial[side], totalParameter=combat.total(side), positions={o: o for o in POSITIONS})
        info["battle"] = dict(isSettled=True, prevWinner="none", roundDecision=decisions, effects={}, usedTactics=combat.used_tactics)
        a, d = player["entity"], other["entity"]
        return dict(log=dict(time=str(int(self.clock())), isBot=False, attackerId=a["playerId"], attackerName=a["username"],
            attackerCountryId=a["country"], defenderId=d["playerId"], defenderName=d["username"], defenderCountryId=d["country"],
            winner=winner, decision=decisions), information=info, process=combat.process,
            result=dict(payment={}, bonus={}, record={
                "skillCount": dict(value=combat.skill_counts["attacker"], update=False),
                "maxAttack": dict(value=combat.max_attack, update=False)}, skill={}))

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
            rival = row[rival_side + "Name"]
            if row.get("isBot", False):
                # The history renderer translates bot names as message keys.
                # Older receipts saved only the translated local robot label.
                rival = row.get("botNameKey") or next((key for key, value in sorted(
                    self.table("item01Message.json").items()) if (value.get("tw") or value.get("jp"))
                    == rival.removesuffix("（本地机器人）")), "")
                if not rival:
                    raise ValueError("stub has no assets: missing local robot history name")
            logs[bid] = dict(battleType="Vs", type="attack" if force == "attacker" else "defense",
                date=datetime.fromtimestamp(int(row["time"]), TZ).strftime("%Y/%m/%d %H:%M"), winner=row["winner"],
                rival=rival, rivalId=row[rival_side + "Id"], country=row[rival_side + "CountryId"],
                isBot=row.get("isBot", False), decision={order: ("win" if winner == force else "lose")
                    if winner else "" for order, winner in row["decision"].items()})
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
                return trophy_result(player, operations[operation], self.progress(player, {}))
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
            return trophy_result(player, data["claims"][key], self.progress(player, {}))
        rows = self.trophy_rules()
        row = next((r for r in rows if r["id"] == target), None)
        if not row or any(data["week"] + ":" + r["id"] not in data["claims"] for r in rows if r["clearAmount"] < row["clearAmount"]):
            raise ValueError("claim trophies in order")
        if self.record(player)["weeklyPoint"] < row["clearAmount"]:
            raise ValueError("insufficient weekly battle points")
        payload = grant_trophy(self.service, player, row, scope="vsBattle", period=data["week"], now=self.clock())
        self.ledger(player)["claims"][key] = deepcopy(payload)
        if operation is not None:
            self.ledger(player).setdefault("trophyOperations", {})[operation] = deepcopy(payload)
        return trophy_result(player, payload, self.progress(player, {}))
