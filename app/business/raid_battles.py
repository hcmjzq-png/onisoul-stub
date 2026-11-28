"""Ordinary raids. Wire evidence / explicit simulator rules: raid-gameplay.md.

An encounter index identifies an attack version. HP, balances, participants,
receipts and ranking events commit together under ordered database locks.
"""
from __future__ import annotations

from collections import Counter
from contextlib import contextmanager
from copy import deepcopy
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from functools import partial
from random import Random
import re
from secrets import randbits
from time import time
from typing import Any, Callable, Iterator

from app import state
from app.business import response_shapes
from app.business.action_points import sync_action_point_timers
from app.business.adventure_battles import FACTION_BONUS
from app.business.adventure_services import mapping
from app.business.collection_rewards import CollectionServices
from app.business.combat_rules import Combat, Fighter, POSITIONS, SkillBattleMode
from app.business.decks import character_id
from app.business.raid_settlement import (archive_key, archive_receipts, operation_digest,
                                         read_rankings)
from app.business.card_issuance import CardChannel, CardIssuance
from app.business.reward_delivery import grant_or_parcel
from app.business.placeholders import make_handler
from app.business.player_services import integer
from app.business.quest_battle_formation import QuestBattleFormation
from app.business.trophy_rewards import grant_trophy, trophy_result
from app.business.vs_skill_effects import compile_vs_effects, prepare_equipment_condition

EXECUTE = "battle/executeBattle"
TROPHY_PROGRESS = "trophy/getTrophyProgress"
RAID = "RAIDBOSS_BATTLE"
STARTER = "raidBoss1_00002_01"
LEGACY_STARTER = "raidBoss1_00001_01"
PURPLE_SOUL = "item11_0001101"
RANK_KEY = ("raid_rankings_v1", "scores")
TZ = timezone(timedelta(hours=8))
LOG_LIMIT = 100  # Server retention policy; the PC paginates ten rows at a time.


class RaidPermissionError(ValueError):
    """Stop at the native fatal filter, before any unsafe raid callback."""


class RaidStateChanged(ValueError):
    """An authorized target changed since the client selected its entry."""

    def __init__(self, message: str, **payload: Any) -> None:
        super().__init__(message)
        self.payload = payload


class _RaidLockExpansion(Exception):
    """Rollback the preflight transaction and acquire the full participant set."""


class RaidCombat(Combat):
    """PvE rules with verified equipment text; unsupported effects stay inactive."""
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        # VsFormation (used by giant raids) attaches equipment descriptions;
        # VsCombat normally prepares their conditions, but PvE uses this engine.
        for team in self.teams.values():
            for fighter in team:
                for index, (row, level) in enumerate(fighter.skills):
                    if row.get("_equipment") and "_conditionPrepared" not in row:
                        fighter.skills[index] = (prepare_equipment_condition(row), level)

    def effects(self, row: dict) -> tuple:
        if not row.get("_equipment"):
            return super().effects(row)
        if not row.get("_conditionPrepared") or row.get("_activationName"):
            # Activation-name dependencies need the VS activation ledger;
            # never turn a dependent equipment effect into an unconditional one.
            return ()
        effects, status = compile_vs_effects(row)
        return effects if status == "ready" and all(self.supports(e) for e in effects) else ()

    @staticmethod
    def supports(effect: tuple) -> bool:
        target, action, a, b = effect
        if action == "randomParamRatio":
            return Combat.supports_target(target)
        return Combat.supports(effect)

    def apply_effect(self, card: Fighter, owner: Fighter, rival: Fighter, action: str, a: Any, b: Any) -> None:
        if action == "randomParamRatio":
            low, high, sign = b
            action, b = ("paramUpRatio" if sign > 0 else "paramDownRatio"), self.rng.randint(low, high)
        super().apply_effect(card, owner, rival, action, a, b)


class RaidBattles(QuestBattleFormation):
    combat_mode = SkillBattleMode.RAID_BOSS
    def __init__(self, service: Any, *, clock: Callable[[], float] = time, atomic: Callable[..., Any] | None = None) -> None:
        super().__init__(service)
        self.clock, self.atomic = clock, atomic or state.atomic
        self.ranking_reader = read_rankings

    def formation(self, player: dict, kind: str = "quest", index: int = 0,
                  side: str = "attacker") -> tuple[list[Fighter], dict]:
        fighters, cards = super().formation(player, kind, index, side)
        # GiganticRaids' MRO already passes through VsFormation, including
        # equipment and country rank. Never attach its equipment twice.
        if self.combat_mode == SkillBattleMode.RAID_BOSS:
            self.equip_formation(player, player["decks"][kind][str(index)], fighters, cards)
        return fighters, cards

    def register(self, registry: Any) -> None:
        for api, action, selector in (
            (EXECUTE, self.execute, lambda p: isinstance(p.get("battleInformation"), dict)
             and p["battleInformation"].get("battleType") == RAID),
            (TROPHY_PROGRESS, self.trophy_progress, lambda p: p.get("access") == "raidBoss"),
            ("trophy/completeTrophy", self.claim, lambda p: p.get("access") == "raidBoss"),
        ):
            previous = registry._handlers.get(api, make_handler(api))
            registry.register(api, self.delegate(api, action, selector, previous))
        for api, action in {
            "battle/getRaidBossEntries": self.entries, "battle/getRaidBossDetail": self.detail,
            "battle/getRaidBossLogs": self.logs, "battle/removeRaidBossWork": self.remove,
            "battle/sendRescueRequest": self.rescue,
        }.items():
            registry.register(api, partial(self.call, api, action))
        for suffix, daily, national in (("RaidBoss", False, False),
                                       ("RaidBossDaily", True, False),
                                       ("RaidBossNational", False, True)):
            api = "ranking/getBriefOf" + suffix
            registry.register(api, partial(self.rank_request, api, daily, national, True))
        for name, daily, national in (("getRankersInRaidBoss", False, False),
                                     ("getDailyRankersInRaidBoss", True, False),
                                     ("getRankersInRaidBossNational", False, True)):
            api = "ranking/" + name
            registry.register(api, partial(self.rank_request, api, daily, national, False))

    def delegate(self, api: str, action: Callable, selector: Callable, previous: Callable) -> Callable:
        def handler(params: dict, session: dict | None) -> dict:
            return self.call(api, action, params, session) if selector(params) else previous(params, session)
        return handler

    def call(self, api: str, action: Callable, params: dict, session: dict | None) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(api, "authentication required")
        try:
            info = mapping(params.get("battleInformation", {}))
            entry = mapping(info.get("entry", params.get("entry", {})))
            owner = entry.get("owner", params.get("ownerId", actor))
            if not isinstance(owner, str) or not owner:
                raise ValueError("raid owner required")
            reads_friends = action in (self.entries, self.rescue, self.logs)
            friends = set(state.load(actor).get("friends", {})) if reads_friends else set()
            ids = tuple(sorted({actor, owner} | friends))
            with self.available_rows(actor, owner, friends, participants=action == self.execute,
                                     participant_index=entry.get("index")) as unit:
                player = unit.players[actor]
                prepared = self.service._prepare_state(player, actor)
                player.clear()
                player.update(prepared)
                self.ledger(player)
                self.rollover(player)
                if reads_friends and not set(player.get("friends", {})) <= set(ids):
                    raise ValueError("friends changed concurrently; retry")
                if owner != actor:
                    self.require_friend(player, unit.players[owner])
                payload = action(player, params, rows=unit.players, ranks=unit.records)
                sync_action_point_timers(player, int(self.clock()))
            return response_shapes.success(api, deepcopy(payload))
        except RaidPermissionError as exc:
            return self.service._failure(api, str(exc), fatal=True)
        except RaidStateChanged as exc:
            payload = dict(exc.payload)
            if action == self.execute:
                # BattleLogManager checks key presence before parsing a feed or
                # subtracting local BP. Keep #142's recoverable envelope too.
                payload["warning"] = str(exc)
            return self.service._failure(api, str(exc), payload=payload)
        except state.StateConflictError as exc:
            if action == self.execute and self.combat_mode == SkillBattleMode.RAID_BOSS:
                message = "raid state changed concurrently; refresh the boss list"
                return self.service._failure(api, message, payload={"warning": message})
            return self.service._failure(api, str(exc))
        except ValueError as exc:
            return self.service._failure(api, str(exc))

    @contextmanager
    def available_rows(self, actor: str, owner: str, friends: set[str], *, participants: bool = False,
                       participant_index: int | None = None) -> Iterator[Any]:
        """Skip vanished optional friends; required identities still fail closed.

        The storage adapter refuses missing rows before yielding. Retry only
        that precise pre-yield condition after its transaction has rolled back;
        never swallow action errors, corrupt saves or a COMMIT failure.
        """
        optional = set(friends) - {actor, owner}
        required = {actor, owner}
        while True:
            entered = False
            try:
                keys = (RANK_KEY, archive_key(actor)) if participants else (RANK_KEY,)
                with self.atomic(player_ids=tuple(sorted(required | optional)), shared_keys=keys) as unit:
                    if participants:
                        ledger = unit.players[owner].get("localRaidV1", {})
                        encounters = list(ledger.get("encounters", {}).values())
                        if isinstance(ledger.get("current"), dict):
                            encounters.append(ledger["current"])
                        needed = {pid for current in encounters if current.get("index") == participant_index
                                  for pid, p in current.get("participants", {}).items()
                                  if p.get("attackCount", 0) > 0 and p.get("totalDamage", 0) > 0}
                        if not needed <= unit.players.keys():
                            required |= needed
                            raise _RaidLockExpansion()
                    entered = True
                    yield unit
                return
            except _RaidLockExpansion:
                continue
            except ValueError as exc:
                prefix = "no stub response: missing player "
                if entered or not str(exc).startswith(prefix):
                    raise
                missing = str(exc)[len(prefix):]
                if missing in optional and missing not in required:
                    optional.remove(missing)
                    continue
                if missing in (actor, owner):
                    raise RaidPermissionError("authentication required" if missing == actor
                                              else "raid owner is unavailable") from exc
                raise

    @staticmethod
    def ledger(player: dict) -> dict:
        if not player.get("entity", {}).get("created"):
            raise ValueError("created player required")
        ledger = player.setdefault("localRaidV1", {"nextIndex": 1, "receipts": {}})
        ledger.setdefault("receipts", {})
        encounters = ledger.setdefault("encounters", {})
        old = ledger.pop("current", None)
        if old is not None:
            encounters.setdefault(LEGACY_STARTER, old)
        return ledger

    @staticmethod
    def advance_index(ledger: dict) -> int:
        index = integer(ledger["nextIndex"], 1)
        ledger["nextIndex"] = integer(index + 1, 1)
        return index

    def owner(self, player: dict) -> dict:
        entity, avatar = player["entity"], player["decks"]["avatar"]
        card = player["characters"][character_id(avatar["id"])]
        return dict(playerId=entity["playerId"], name=entity["username"], avatar=card["baseId"], grade=avatar["grade"])

    @staticmethod
    def require_friend(actor: dict, owner: dict) -> None:
        a, b = actor["entity"]["playerId"], owner["entity"]["playerId"]
        if not owner["entity"].get("created") or b not in actor.get("friends", {}) or a not in owner.get("friends", {}):
            raise RaidPermissionError("raid rescue requires an accepted bilateral friendship")

    @staticmethod
    def status(current: dict, now: int) -> str:
        return "punish" if current["hp"] <= 0 else ("alive" if now < current["limitDate"] else "escape")

    def level_row(self, level: int) -> dict:
        return self.definition("raidBossLevel", str(integer(level, 1, 100)))

    def level_value(self, row: dict, low: int | float, high: int | float,
                    level: int, kind: str) -> Decimal:
        # Original table curves select the position in the source min/max range.
        # This normalization is our documented server policy, not recovered code.
        field = "param_d" if kind == "drop" else kind + "_" + row[
            "paramUpType" if kind == "param" else "paymentType"]
        try:
            value = Decimal(str(self.level_row(level)[field]))
            start, end = (Decimal(str(self.level_row(n)[field])) for n in (1, 100))
            low, high = Decimal(str(low)), Decimal(str(high))
            if not all(n.is_finite() for n in (value, start, end, low, high)) or not start <= value <= end or start >= end or low > high:
                raise ValueError("invalid raid level curve")
            return low + (high - low) * (value - start) / (end - start)
        except (KeyError, InvalidOperation) as exc:
            raise ValueError("invalid raid level curve") from exc

    def scaled(self, row: dict, field: str, level: int) -> int:
        return int(self.level_value(row, row["min" + field], row["max" + field], level, "param"))

    def next_level(self, row: dict, level: int, *, won: bool) -> int:
        field = ("up_" if won else "down_") + row["levelUpType"]
        change = integer(self.level_row(level)[field], 0, 100)
        return min(100, max(1, level + change if won else level - change))

    def boss_info(self, row: dict, current: dict, now: int) -> dict:
        level = integer(current.get("level", 1), 1, 100)
        # Preserve HP of encounters created before table curves were installed.
        legacy_max = row["minHp"] + (row["maxHp"] - row["minHp"]) * (level - 1) // 99
        return dict(id=row["id"], hp=current["hp"], maxHp=current.get("maxHp", max(current["hp"], legacy_max)),
                    level=level, limitDate=current["limitDate"], status=self.status(current, now))

    def spawn(self, player: dict, boss: str = STARTER) -> None:
        ledger, row = self.ledger(player), self.definition("raidBoss", boss)
        level = integer(ledger.get("levels", {}).get(boss,
            min(100, integer(ledger.get("defeated", {}).get(boss, 0)) + 1)), 1, 100)
        hp = self.scaled(row, "Hp", level)
        ledger["encounters"][boss] = dict(index=self.advance_index(ledger), level=level,
            hp=hp, maxHp=hp, limitDate=int(self.clock()) + integer(row["limitTime"], 1))
        ledger["encounters"][boss]["encounterId"] = f"{player['entity']['playerId']}:{boss}:{ledger['encounters'][boss]['index']}"
        ledger["activeBoss"] = boss
        self.append_log(ledger, dict(date=float(int(self.clock())), action="Encount",
            **{"from": {"name": player["entity"]["username"]}, "to": {"name": row["name"]}}))

    def active(self, player: dict) -> tuple[str, dict] | None:
        ledger = self.ledger(player)
        encounters = ledger["encounters"]
        boss = ledger.get("activeBoss")
        if boss in encounters:
            return boss, encounters[boss]
        return max(encounters.items(), key=lambda pair: pair[1]["index"], default=None)

    def rescue(self, player: dict, params: dict, *, rows: dict | None = None, **_: Any) -> dict:
        active = self.active(player)
        if not active or self.status(active[1], int(self.clock())) != "alive":
            raise ValueError("no active raid to request rescue")
        active[1]["rescue"] = True
        recipients = active[1].setdefault("rescueRecipients", {})
        friends = {}
        for pid, friend in (rows or {}).items():
            if pid != player["entity"]["playerId"] and pid in player.get("friends", {}):
                self.require_friend(player, friend)
                friends[pid] = {}
                if pid not in recipients:
                    self.append_log(self.ledger(friend), dict(date=float(int(self.clock())), action="ReceiveRescue",
                        **{"from": {"name": player["entity"]["username"]},
                           "to": {"name": self.definition("raidBoss", active[0])["name"]}}),
                        owner=player["entity"]["playerId"])
                    recipients[pid] = True  # Per encounter, not per attack index / HTTP retry.
        return friends

    def wrapper(self, player: dict, boss: str, current: dict) -> dict:
        owner = self.owner(player)
        return dict(ownerInfo=owner, entry=dict(owner=owner["playerId"], index=current["index"]),
                    raidBossInfo=self.boss_info(self.definition("raidBoss", boss), current, int(self.clock())))

    def entries(self, player: dict, params: dict, *, rows: dict | None = None, ranks: dict | None = None) -> dict:
        own = self.active(player)
        friends = {}
        for pid, friend in (rows or {}).items():
            if pid != player["entity"]["playerId"] and pid in player.get("friends", {}):
                self.require_friend(player, friend)
                active = self.active(friend)
                if active and active[1].get("rescue"):
                    friends[pid] = self.wrapper(friend, *active)
        total = integer(player.get("raidBossPoint", 0))
        mine = self.mine_rank(player, ranks, daily=True) if ranks else {"rank": -1}
        return dict(now=int(self.clock()), player=self.wrapper(player, *own) if own else {}, friend=friends,
                    score=mine.get("score", 0), normScore=total, rank=mine["rank"])

    @staticmethod
    def index(player: dict, entry: dict) -> int:
        entry = mapping(entry)
        if entry.get("owner") != player["entity"]["playerId"]:
            raise ValueError("raid owner mismatch")
        return integer(entry.get("index"), 1)

    def find(self, owner: dict, index: int) -> tuple[str, dict]:
        for boss, current in self.ledger(owner)["encounters"].items():
            if current["index"] == index:
                return boss, current
        raise RaidStateChanged("raid entry changed concurrently; refresh the boss list")

    def detail(self, player: dict, params: dict, *, rows: dict | None = None, **_: Any) -> dict:
        entry = mapping(params.get("entry"))
        owner = (rows or {player["entity"]["playerId"]: player}).get(entry.get("owner"))
        if owner is None:
            raise RaidPermissionError("raid owner is unavailable")
        try:
            boss, current = self.find(owner, self.index(owner, entry))
        except RaidStateChanged as exc:
            # RaidBossBattleInfoList's original OWNERACCEPT path returns to the
            # list when ownerInfo exists and raidBossInfo is empty. Never
            # substitute a different encounter behind the stale entry.
            raise RaidStateChanged(str(exc), now=int(self.clock()), ownerInfo=self.owner(owner),
                                   playersInfo={}, raidBossInfo={}) from exc
        return dict(now=int(self.clock()), ownerInfo=self.owner(owner),
                    playersInfo=deepcopy(current.get("participants", {})),
                    raidBossInfo=self.boss_info(self.definition("raidBoss", boss), current, int(self.clock())))

    def result_log(self, feed: dict) -> dict:
        log, defender = feed["log"], feed["information"]["defender"]
        return {"date": float(log["time"]), "action": "Result",
            "from": {"name": log["attackerName"]},
            "to": {"name": self.definition("raidBoss", log["defenderId"])["name"]},
            "values": {"damage": defender["initHp"] - defender["hp"]},
            "punish": log["winner"] == "attacker"}

    def history(self, ledger: dict) -> list[dict]:
        if "logs" not in ledger:
            # One-time migration preserves old attack history; no invented
            # encounter/rescue dates for pre-journal saves.
            # Storage sorts object keys, so receipt insertion order is not a
            # timeline. For legacy same-second ties use owner/numeric entry.
            receipts = []
            for key, receipt in ledger["receipts"].items():
                try:
                    payload = self.result_log(receipt["feed"])
                    receipts.append((payload["date"], key.rpartition(":")[0],
                                     int(key.rpartition(":")[2]), payload))
                except (KeyError, TypeError, ValueError, OverflowError):
                    continue  # One retired boss / malformed old receipt cannot block new play.
            receipts.sort(key=lambda row: row[:3])
            ledger["logs"] = [{"payload": row[3]} for row in receipts[-LOG_LIMIT:]]
        return ledger["logs"]

    def append_log(self, ledger: dict, payload: dict, *, owner: str | None = None) -> None:
        events = self.history(ledger)
        events.append(dict(payload=deepcopy(payload), **({"owner": owner} if owner else {})))
        del events[:-LOG_LIMIT]

    def logs(self, player: dict, params: dict, *, rows: dict | None = None, **_: Any) -> dict:
        events = self.history(self.ledger(player))
        visible = []
        for order, event in enumerate(events):
            owner = event.get("owner")
            if owner:
                friend = (rows or {}).get(owner)
                if (owner not in player.get("friends", {}) or friend is None
                        or not friend.get("entity", {}).get("created")
                        or player["entity"]["playerId"] not in friend.get("friends", {})):
                    continue
            payload = deepcopy(event["payload"])
            payload["date"] = float(payload["date"])  # Also normalize journals saved before this fix.
            visible.append((payload["date"], order, payload))
        # PC sorts numeric root keys ascending, not by date. Key 0 is newest;
        # commit order breaks same-second ties. Internal owner never reaches wire.
        visible.sort(key=lambda row: (row[0], row[1]), reverse=True)
        return {str(i): deepcopy(row[2]) for i, row in enumerate(visible)}

    def remove(self, player: dict, params: dict, **_: Any) -> dict:
        entry = params.get("entry", {"owner": params.get("ownerId"), "index": params.get("index")})
        index, ledger = self.index(player, entry), self.ledger(player)
        matches = [(b, c) for b, c in ledger["encounters"].items() if c["index"] == index]
        if not matches:
            return {}
        boss, current = matches[0]
        if self.status(current, int(self.clock())) == "alive":
            raise ValueError("raid is still active")
        if current["hp"] > 0:
            ledger.setdefault("levels", {})[boss] = self.next_level(
                self.definition("raidBoss", boss), current.get("level", 1), won=False)
        del ledger["encounters"][boss]
        if ledger.get("activeBoss") == boss:
            ledger.pop("activeBoss")
        return {}

    def execute(self, player: dict, params: dict, *, rows: dict | None = None, ranks: dict | None = None) -> dict:
        info = mapping(params.get("battleInformation"))
        entry, deck = mapping(info.get("entry")), mapping(info.get("deckIndex"))
        deck_index = integer(deck.get("attacker"), 0)
        if deck_index != 0 or integer(deck.get("defender")) != 0:
            raise ValueError("raid uses the owned quest deck 0")
        actor, owner_id = player["entity"]["playerId"], entry.get("owner")
        owner = (rows or {actor: player}).get(owner_id)
        if owner is None:
            raise RaidPermissionError("raid owner is unavailable")
        if owner_id != actor:
            self.require_friend(player, owner)
        index, ledger = self.index(owner, entry), self.ledger(player)
        key = str(index) if owner_id == actor else f"{owner_id}:{index}"
        operation = params.get("operationId")
        if operation is not None and (not isinstance(operation, str)
                or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", operation)):
            raise ValueError("invalid raid operationId")
        intent = [owner_id, index, deck_index]
        operations = ledger.get("operations", {})
        if operation in operations and operations[operation] != intent:
            raise ValueError("raid operationId was reused for a different entry")
        archived = (ranks or {}).get(archive_key(actor)) or {}
        old_intent = archived.get("operations", {}).get(operation_digest(operation)) if operation else None
        if old_intent is not None and old_intent != intent:
            raise ValueError("raid operationId was reused for a different entry")
        previous = ledger["receipts"].get(key)
        if previous:
            if previous["deckIndex"] != deck_index:
                raise ValueError("raid retry uses a different deck")
            if operation is not None:
                ledger.setdefault("operations", {})[operation] = intent
            return deepcopy(previous["feed"])
        boss, current = self.find(owner, index)
        if owner_id != actor and not current.get("rescue"):
            raise RaidPermissionError("owner has not requested rescue")
        now = int(self.clock())
        status = self.status(current, now)
        if status != "alive":
            raise RaidStateChanged("raid is defeated; refresh the boss list" if status == "punish"
                                   else "raid escaped or countdown expired; refresh the boss list")
        row = self.definition("raidBoss", boss)
        cost = integer(row["costBp" if owner_id == actor else "costBpFriend"], 1)
        if integer(player["actionPoints"]["battlePoint"]["point"]) < cost:
            raise ValueError("not enough battle points")
        rng = Random(randbits(128))
        feed, remaining = self.resolve(player, current, row, now, rng)
        used = Counter(feed["information"]["battle"]["usedTactics"]["attacker"].values())
        if any(player.get("tactics", {}).get(code, {}).get("amount", 0) < count for code, count in used.items()):
            raise ValueError("not enough copies of a used tactic")
        won = remaining == 0
        outcome, role = ("punish" if won else "lose"), ("Owner" if actor == owner_id else "Friend")
        level = current.get("level", 1)
        encounter_id = current.setdefault("encounterId", f"{owner_id}:{boss}:{index}")
        def award(field: str) -> int:
            low, high = row[outcome + field]
            value = self.level_value(row, low, high, level, "payment")
            return int(value * Decimal(str(row[outcome + field + role + "Ratio"])))
        score, souls = award("Point"), award("Soul")
        rewards = {PURPLE_SOUL: souls} if souls else {}
        jewel = self.jewel_drop(row, level, role, rng) if won else None
        if jewel:
            rewards[jewel] = rewards.get(jewel, 0) + 1
        # Delivery replaces the player's dict: reacquire mutable references.
        to_inbox = grant_or_parcel(self.service, player, rewards,
            issuance_id=f"{encounter_id}:{actor}:attack:{index}", authority="raid-attack",
            reference=encounter_id, created_time=now,
            card_issuance=CardIssuance(CardChannel.RAID, boss)) if rewards else {}
        ledger = self.ledger(player)
        if actor == owner_id:
            owner = player
        owner_ledger = self.ledger(owner)
        current = owner_ledger["encounters"][boss]
        player["actionPoints"]["battlePoint"]["point"] -= cost
        for code, count in used.items():
            player["tactics"][code]["amount"] -= count
        player["raidBossPoint"] = integer(player.get("raidBossPoint", 0) + score)
        participant = current.setdefault("participants", {}).setdefault(actor,
            dict(self.owner(player), attackCount=0, totalDamage=0, lastDate=0))
        participant.update(attackCount=participant["attackCount"] + 1,
            totalDamage=participant["totalDamage"] + current["hp"] - remaining, lastDate=now)
        current.update(hp=remaining, index=self.advance_index(owner_ledger))
        if won:
            defeated = owner_ledger.setdefault("defeated", {})
            defeated[boss] = integer(defeated.get(boss, 0) + 1)
            owner_ledger.setdefault("levels", {})[boss] = self.next_level(row, level, won=True)
            self.participant_awards(owner, boss, row, actor, rows or {actor: player}, ranks, now)
            # Direct delivery replaces entire saves, including the owner ledger.
            ledger, owner_ledger = self.ledger(player), self.ledger(owner)
            current = owner_ledger["encounters"][boss]
        feed["result"].update(point=score, payment=rewards)
        records = ledger.setdefault("records", {})
        records["totalWin"] = records.get("totalWin", 0) + int(won)
        records["consecutiveWin"] = records.get("consecutiveWin", 0) + 1 if won else 0
        display = feed["result"].setdefault("record", {})
        for field in ("totalWin", "consecutiveWin"):
            display[field] = {"update": won, "value": records[field]}
        for field, value in display.items():
            if field in ("totalWin", "consecutiveWin"):
                continue
            previous = records.get(field, 0)
            value["update"] = value["value"] > previous
            records[field] = max(previous, value["value"])
        transition = {"encounter": deepcopy(current), "defeated": deepcopy(owner_ledger.get("defeated")),
                      "records": deepcopy(records), "levels": deepcopy(owner_ledger.get("levels"))}
        if ranks is not None:
            transition["rankingBefore"] = deepcopy((ranks[RANK_KEY] or {}).get("players", {}).get(actor))
            self.record_score(player, score, now, ranks)
            transition["rankingAfter"] = deepcopy(ranks[RANK_KEY]["players"][actor])
        self.append_log(ledger, self.result_log(feed))
        if operation is not None:
            ledger.setdefault("operations", {})[operation] = intent
        ledger["receipts"][key] = {"deckIndex": deck_index, "feed": deepcopy(feed), "transition": transition,
            "owner": owner_id, "entryIndex": index, "encounterId": encounter_id,
            "limitDate": current["limitDate"], "settlementVersion": 1,
            "toInbox": to_inbox, "settled": won, **({"closedAt": now} if won else {})}
        if ranks is not None and archive_key(actor) in ranks:
            archived.setdefault("_revision", 0)
            archive_receipts(ledger, archived, now)
            if archived.get("count"):
                ranks[archive_key(actor)] = archived
        return deepcopy(feed)

    def participant_awards(self, owner: dict, boss: str, row: dict, killer: str,
                           rows: dict, ranks: dict | None, now: int) -> None:
        """Local Fix policy: finder + positive-damage contributors, once each.

        The last hit's existing punish award includes its participation share;
        never add a second Fix award to it. Former friends still earned theirs.
        The encounter receipts commit with HP, ALL inventories and rank scores.
        """
        current = self.ledger(owner)["encounters"][boss]
        owner_id, encounter_id = owner["entity"]["playerId"], current["encounterId"]
        recipients = {owner_id} | {pid for pid, p in current.get("participants", {}).items()
            if p.get("attackCount", 0) > 0 and p.get("totalDamage", 0) > 0}
        level = current.get("level", 1)
        for pid in sorted(recipients):
            awards = self.ledger(owner)["encounters"][boss].setdefault("participantAwards", {})
            if pid in awards:
                continue
            if pid not in rows:
                raise ValueError("raid participant is unavailable; retry settlement")
            player = rows[pid]
            identity = f"{encounter_id}:{pid}:participantAward"
            if pid == killer:
                receipt = {"issuanceId": identity, "includedInAttack": True}
            else:
                role = "Owner" if pid == owner_id else "Friend"
                def amount(field: str) -> int:
                    # Missing evidence in old/minimal tables means a zero placeholder.
                    bounds = row.get("punish" + field + "Fix")
                    if bounds is None:
                        return 0
                    ratio = Decimal(str(row["punish" + field + "Fix" + role + "Ratio"]))
                    return integer(int(self.level_value(row, *bounds, level, "payment") * ratio))
                point, souls = amount("Point"), amount("Soul")
                rewards = {PURPLE_SOUL: souls} if souls else {}
                inbox = grant_or_parcel(self.service, player, rewards, issuance_id=identity,
                    authority="raid-participant", reference=encounter_id, created_time=now,
                    card_issuance=CardIssuance(CardChannel.RAID, boss)) if rewards else {}
                self.rollover(player)
                player["raidBossPoint"] = integer(player.get("raidBossPoint", 0) + point)
                if ranks is not None and point:
                    self.record_score(player, point, now, ranks)
                receipt = dict(issuanceId=identity, point=point, rewards=rewards, toInbox=inbox)
            self.ledger(owner)["encounters"][boss].setdefault("participantAwards", {})[pid] = receipt
            for old in self.ledger(player)["receipts"].values():
                if old.get("encounterId") == encounter_id:
                    old.update(settled=True, closedAt=now)

    def jewel_drop(self, row: dict, level: int, role: str, rng: Random) -> str | None:
        if not row.get("jewelRatioBase"):
            return None
        low, high = row["jewelRatioBase"]
        chance = self.level_value(row, low, high, level, "drop") * Decimal(str(row["jewelCoef" + role]))
        if rng.randrange(10000) >= min(10000, max(0, int(chance * 100))):
            return None
        pool = self.jewel_pool(row)
        return rng.choice(pool) if pool else None

    def jewel_pool(self, row: dict) -> tuple[str, ...]:
        """Uniform local draw from legal original reward02 items, not original odds."""
        reference = row.get("jewelReward")
        if reference in (None, "", "none"):
            return ()  # No source pool: safely award souls/points only.
        try:
            reward = self.table("reward02_battle").get(reference)
        except ValueError:
            return ()  # Minimal fixtures / installations without this table.
        if not isinstance(reward, dict):
            return ()
        items = self.table("item08")
        return tuple(dict.fromkeys(code for index in range(1, 11)
            if isinstance(code := reward.get(f"itemId{index}"), str)
            and (item := items.get(code, {})).get("enable") is True
            and item.get("category") == "jewel"))

    def trophy_rules(self) -> list[dict]:
        rows = sorted((r for r in self.table("raidBoss_trophy").values()
                       if r.get("category") == "raidBossPoint"), key=lambda r: r["id"])
        if not rows or any(integer(r["clearAmount"], 1) >= integer(s["clearAmount"], 1)
                           for r, s in zip(rows, rows[1:])):
            raise ValueError("invalid raid trophy thresholds")
        return rows

    def rollover(self, player: dict) -> None:
        ledger = self.ledger(player)
        today = self.day(int(self.clock()))
        week = str(today - timedelta(days=today.weekday()))
        previous = ledger.setdefault("scoreWeek", week)
        if previous != week:
            ledger["scoreWeek"] = week
            ledger["trophyClaims"] = {}
            player["raidBossPoint"] = 0

    def trophy_progress(self, player: dict, params: dict, **_: Any) -> dict:
        rows, claims = self.trophy_rules(), self.ledger(player).get("trophyClaims", {})
        for level, row in enumerate(rows, 1):
            if row["id"] not in claims:
                return {"raidBossPoint": {"level": level,
                    "status": "complete" if player.get("raidBossPoint", 0) >= row["clearAmount"] else "accept"}}
        return {"raidBossPoint": {"level": len(rows), "status": "lock"}}

    def claim(self, player: dict, params: dict, **_: Any) -> dict:
        operation = params.get("operationId")
        if params.get("category") != "raidBossPoint" or not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", operation):
            raise ValueError("raid trophy requires a stable client operationId")
        previous = self.ledger(player).get("trophyOperations", {}).get(operation)
        if previous:
            if previous.get("undone"):
                raise ValueError("raid trophy operation was undone")
            return trophy_result(player, previous, self.trophy_progress(player, params))
        progress = self.trophy_progress(player, params)["raidBossPoint"]
        if progress["status"] != "complete":
            raise ValueError("raid trophy target not met or all tiers claimed")
        row = self.trophy_rules()[progress["level"] - 1]
        period = self.ledger(player)["scoreWeek"]
        reference = ":".join((period, row["id"], row["clearReward"]))
        payload = grant_trophy(self.service, player, row, scope="raidBoss",
            period=period, now=self.clock(), card_issuance=CardIssuance(CardChannel.RAID, reference))
        ledger = self.ledger(player)
        ledger.setdefault("trophyClaims", {})[row["id"]] = {"rewards": deepcopy(payload["rewards"])}
        ledger.setdefault("trophyOperations", {})[operation] = deepcopy(payload)
        return trophy_result(player, payload, self.trophy_progress(player, params))

    @staticmethod
    def day(now: int) -> date:
        return datetime.fromtimestamp(now, TZ).date()

    def record_score(self, player: dict, score: int, now: int, ranks: dict) -> None:
        record = ranks[RANK_KEY] or {"_revision": 0, "players": {}}
        pid = player["entity"]["playerId"]
        row = record["players"].setdefault(pid, {"days": {}})
        row.update(playerId=pid, username=player["entity"]["username"], country=player["entity"]["country"], score=player["raidBossPoint"])
        day = str(self.day(now))
        row["days"][day] = integer(row["days"].get(day, 0) + score)
        ranks[RANK_KEY] = record

    def rank_rows(self, ranks: dict, now: int, daily: bool = False, national: bool = False, last: bool = False, country: str | None = None) -> list[dict]:
        record, rows = ranks[RANK_KEY] or {"players": {}}, []
        date = self.day(now)
        day = str(date - timedelta(days=int(last)))
        week_start = date - timedelta(days=date.weekday() + 7 * int(last))
        for value in record["players"].values():
            if country is not None and not national and value["country"] != country:
                continue
            score = (value["days"].get(day, 0) if daily else
                     sum(v for d, v in value["days"].items() if str(week_start) <= d < str(week_start + timedelta(days=7))))
            if score:
                rows.append(dict(playerId=value["playerId"], username=value["username"], country=value["country"], score=score))
        if national:
            countries = {}
            for row in rows:
                countries[row["country"]] = countries.get(row["country"], 0) + row["score"]
            rows = [dict(country=k, score=v) for k, v in countries.items()]
        identity = "country" if national else "playerId"
        rows.sort(key=lambda r: (-r["score"], r[identity]))
        previous, rank = None, 0
        for index, row in enumerate(rows):
            if row["score"] != previous:
                rank = index + 1
            previous, row["rank"] = row["score"], rank
        return rows

    def mine_rank(self, player: dict, ranks: dict, **options: Any) -> dict:
        identity = "country" if options.get("national") else "playerId"
        mine = player["entity"]["country"] if options.get("national") else player["entity"]["playerId"]
        options.setdefault("country", player["entity"]["country"])
        return next(({"rank": r["rank"], "score": r["score"]}
            for r in self.rank_rows(ranks, int(self.clock()), **options) if r[identity] == mine), {"rank": -1})

    def rank_request(self, api: str, daily: bool, national: bool, brief: bool, params: dict, session: dict | None) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(api, "authentication required")
        try:
            player = state.load(actor)
            if not player.get("entity", {}).get("created"):
                raise ValueError("created player required")
            ranks = {RANK_KEY: self.ranking_reader()}
            options = dict(daily=daily, national=national, country=player["entity"]["country"])
            if brief:
                mine = self.mine_rank(player, ranks, **options)
                mine["lastRank"] = self.mine_rank(player, ranks, last=True, **options)["rank"]
                payload = {"brief": mine}
            else:
                if params.get("term") not in ("current", "last"):
                    raise ValueError("term must be current or last")
                options["last"] = params["term"] == "last"
                start = integer(params.get("startIndex"), 0)
                end = integer(params.get("stopIndex" if national else "endIndex"), start, start + 99)
                rows = self.rank_rows(ranks, int(self.clock()), **options)
                payload = dict(entries=len(rows), myRecord=self.mine_rank(player, ranks, **options),
                    rankers={str(i): row for i, row in enumerate(rows[start:end + 1])})
            return response_shapes.success(api, payload)
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))

    def prepare_fighters(self, fighters: list[Fighter], row: dict) -> None:
        """Activity-specific parameters; ordinary raids keep owned values."""

    def resolve(self, player: dict, current: dict, row: dict, now: int, rng: Random) -> tuple[dict, int]:
        level = integer(current.get("level", 1), 1, 100)
        max_hp = self.boss_info(row, current, now)["maxHp"]
        row = dict(row, **{"min" + stat: self.scaled(row, stat, level) for stat in ("Hp", "Atk", "Def", "Int")})
        fighters, cards = self.formation(player)
        self.prepare_fighters(fighters, row)
        monster_name = self.message("monsterMessage", row["name"])
        monster = Fighter("defender", "monster", {"atk": row["minAtk"], "def": row["minDef"],
                                                   "int": row["minInt"]}, row["attribute"], row["category"],
                          sex=row.get("sex", ""))
        monster.skills = [(self.definition("monsterSkill", skill), 1) for skill in row["skills"]]
        combat = RaidCombat(fighters, [monster], rng, mode=self.combat_mode, pve=True)
        initial = combat.total("attacker")
        initial_monster = dict(monster.stats)
        entity = player["entity"]
        faction = self.definition("country_setting", entity["country"])["attribute"]
        start_hp, monster_hp = sum(initial.values()), current["hp"]
        player_hp = start_hp
        combat.health.update(attacker=(player_hp, start_hp), defender=(monster_hp, max_hp))
        attack_damage, counter_damage = dict.fromkeys(POSITIONS, 0), dict.fromkeys(POSITIONS, 0)
        decision = {}
        combat.add("beginBattle")
        combat.apply_faction_bonus(faction, self.definition("commonEffect", FACTION_BONUS))
        combat.phase("battle", fighters, [monster])
        for fighter in fighters:
            cards[fighter.position]["work"] = dict(fighter.stats,
                                                   tactics=fighter.tactics["id"] if fighter.tactics else "empty")
        monster_card = dict(initial_monster, id=row["id"], name=monster_name, category=row["category"],
                            level=level, attribute=row["attribute"], maxHp=max_hp, voice=row["voice"],
                            work=dict(monster.stats, tactics="empty"), skills={})
        combat.add("beginTurn", turn=0)
        for fighter in fighters:
            order = fighter.position
            combat.add("beginRound", roundNumber=order, attacker=order, defender="monster",
                       attackerParam=dict(fighter.stats), defenderParam=dict(monster.stats))
            combat.add("beginPlayer")
            combat.turn(fighter, monster)
            damage, critical = fighter.hit(monster, rng)
            attack_damage[order] = damage
            monster_hp -= damage
            combat.health["defender"] = (max(0, monster_hp), max_hp)
            combat.add("playerAttack", turn=0, round=order, damage=damage, critical=critical,
                       coef={}, additionalDamage={})
            combat.add("endPlayer")
            if monster_hp > 0:
                combat.add("beginMonster")
                combat.turn(monster, fighter)
                damage, critical = monster.hit(fighter, rng)
                counter_damage[order] = damage
                player_hp -= damage
                combat.health["attacker"] = (max(0, player_hp), start_hp)
                combat.add("monsterAction", detail={"action": "attack", order: damage, "critical": critical})
                combat.add("endMonster")
            decision[order] = "attacker" if monster_hp <= 0 else "defender"
            combat.add("endRound")
            if monster_hp <= 0 or player_hp <= 0:
                break
        winner = "attacker" if monster_hp <= 0 else "defender"
        combat.add("endTurn")
        combat.add("endBattle", winner=winner)
        damage = sum(attack_damage.values())
        record = {key: {"update": False, "value": value} for key, value in {
            "skillCount": combat.skill_counts["attacker"], "comboCount": 0, "totalDamage": damage,
            "maxAttack": combat.max_attack, "totalWin": 0, "consecutiveWin": 0,
        }.items()}
        attacker = dict(category="troops", name=entity["username"], level=entity["level"], attribute=faction,
                        country=entity["country"], leaderPosition=fighters[-1].position, maxHp=start_hp,
                        initHp=start_hp, hp=max(0, player_hp), defaultTotal=initial,
                        totalParameter=combat.total("attacker"), maxDamage=max(attack_damage.values()),
                        totalDamage=damage, roundDamage=attack_damage, characters=cards,
                        positions={order: order for order in POSITIONS})
        defender = dict(category="monster", name=monster_name, level=level, attribute=row["attribute"], country="0",
                        leaderPosition="monster", maxHp=max_hp, initHp=current["hp"],
                        hp=max(0, monster_hp), defaultTotal=initial_monster, totalParameter=monster.stats,
                        roundDamage=counter_damage, characters={"monster": monster_card},
                        positions=dict.fromkeys(POSITIONS, "monster"))
        log = dict(time=str(now), isBot=False, attackerId=entity["playerId"], attackerName=entity["username"],
                   attackerCountryId=entity["country"], defenderId=row["id"], defenderName=monster_name,
                   defenderCountryId="0", winner=winner, decision={})
        battle = dict(isSettled=True, prevWinner="none", roundDecision=decision, effects={},
                      usedTactics=combat.used_tactics)
        return (dict(log=log, information=dict(attacker=attacker, defender=defender, battle=battle),
                     process=combat.process, result=dict(payment={}, bonus={}, record=record, skill={})),
                max(0, monster_hp))
