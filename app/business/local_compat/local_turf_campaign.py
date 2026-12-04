"""The local PC enrollment campaign and its normal client projections."""
from __future__ import annotations

from contextlib import ExitStack, contextmanager
from copy import deepcopy
from functools import partial
import json
from random import Random
from secrets import randbits
from time import time
from uuid import uuid4

from app import db, environment, state
from app.business import response_shapes, turf_war
from app.business.local_compat.local_turf_history import BATTLE_RECEIPTS, LocalTurfHistory
from app.business.local_compat.local_turf_rankings import LocalTurfRankings, record_points, team_situation
from app.business.local_compat.local_turf_results import RECEIPTS, LocalTurfResults, result_member
from app.business.local_compat.local_turf_trophies import LocalTurfTrophies
from app.business.player_services import integer
from app.business.placeholders import make_handler
from app.business.vs_combat import (VsFormation, battle_deck_costs, check_duel_resources, consume_duel_resources,
                                    defense_deck_preview, duel_operation)
from app.business.war_campaigns_commands import move_turf_war, player_country, restore_turf_enrollment, withdraw_turf_war
from app.business.war_campaigns_events import declare_turf_war, replay_turf_roster, turf_war_phase
from app.business.war_campaigns_services import WarEnrollmentServices
from app.business.war_campaigns_views import turf_enrollment

STATUS = "common/getEventStatuses"
WITHDRAW = "debug/withdrawTurfWar"
RIVALS = "battle/getRivals2"
SELF_RECORD = "battle/getSelfRecord"
EXECUTE = "battle/executeBattle"
MOVE = "turfWar/moveBattlefield"
NAMESPACE = "local_turf_campaign_v1"
ACTIVE = (NAMESPACE, "active")
BATTLE_SEQUENCE = (NAMESPACE, "battleSequence")
WINDOW_SECONDS = 30 * 60


def enabled() -> bool:
    return environment.identity().get("environment") == "local-test"


def read_record(cursor, key: tuple[str, str]) -> dict:
    cursor.execute("SELECT state_json FROM shared_records WHERE namespace = %s AND record_key = %s", key)
    row = cursor.fetchone()
    return json.loads(row["state_json"]) if row and row["state_json"] else {}


class LocalTurfCampaign(VsFormation):
    def __init__(self, gameplay, *, clock=time) -> None:
        super().__init__(gameplay)
        self.clock = clock
        self.history = LocalTurfHistory(self)
        self.trophies = LocalTurfTrophies(self, ACTIVE)

    def active_record(self) -> dict | None:
        if not enabled():
            return None
        with db.connection() as con, con.cursor() as cursor:
            current = read_record(cursor, ACTIVE).get("eventId")
            if not current:
                return None
            record = read_record(cursor, (NAMESPACE, current))
            self.event(record, current)
            return record

    def active(self) -> dict | None:
        record = self.active_record()
        return record["event"] if record else None

    @staticmethod
    def closed_term(pointer: dict, now: float) -> tuple[str, float] | None:
        event_id, closed_at = pointer.get("eventId"), pointer.get("closesAt")
        if event_id and closed_at is not None and now >= closed_at:
            return event_id, closed_at
        event_id, closed_at = pointer.get("previousEventId"), pointer.get("previousClosedAt")
        if event_id and closed_at is not None and now >= closed_at:
            return event_id, closed_at
        return None

    def last_closed_record(self, now: float | None = None) -> tuple[dict, float] | None:
        if not enabled():
            return None
        with db.connection() as con, con.cursor() as cursor:
            term = self.closed_term(read_record(cursor, ACTIVE), self.clock() if now is None else now)
            if term is None:
                return None
            event_id, closed_at = term
            record = read_record(cursor, (NAMESPACE, event_id))
            self.event(record, event_id)
            return record, closed_at

    @contextmanager
    def atomic_closed_result(self, event_id: str, player_id: str, closed_at: float):
        key = (NAMESPACE, event_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(ACTIVE, key)) as unit:
            if self.closed_term(unit.records[ACTIVE] or {}, self.clock()) != (event_id, closed_at):
                raise ValueError("天下割据战结果已切换，请刷新后重试。")
            record = unit.records[key]
            self.event(record, event_id)
            yield record, unit.players[player_id]

    def visible_result(self, player_id: str, now: float) -> tuple[float, dict] | None:
        closed = self.last_closed_record(now)
        if not closed:
            return None
        record, closed_at = closed
        if now >= closed_at + WINDOW_SECONDS or player_id in record.get(RECEIPTS, {}):
            return None
        member = result_member(record, player_id)
        if member and member["battlefield"] != turf_war.NONE:
            return closed_at, {key: member[key] for key in ("team", "battlefield")}
        return None

    @staticmethod
    def event(record: dict, event_id: str) -> dict:
        event = (record or {}).get("event")
        if not isinstance(event, dict) or event.get("plan", {}).get("eventId") != event_id:
            raise ValueError("本地合战的活动记录缺失。")
        return event

    def start(self) -> dict:
        if not enabled():
            raise ValueError("合战排程仅可在本地测试服操作。")
        countries = self.table("country_setting")
        # Predictable test allocation, separate from the original game matching policy.
        teams = {country: ("east" if i % 2 == 0 else "west")
                 for i, country in enumerate(sorted(countries))}
        battlefields = self.table("turf_war_battlefield")
        catalogue = self.table("turf_war_battlefield_catalog")
        event_id = f"trial-{uuid4().hex}"
        key = (NAMESPACE, event_id)
        with state.atomic(shared_keys=(ACTIVE, key)) as unit:
            pointer = unit.records[ACTIVE] or {}
            now = self.clock()
            if pointer.get("eventId") and now < pointer["closesAt"]:
                raise ValueError("已有本地合战，请先结束当前场次。")
            if unit.records[key] is not None:
                raise ValueError("合战场次编号已使用，请重试。")
            opens = int(now) + 3
            event = declare_turf_war(
                event_id=event_id, opens_at=opens, closes_at=opens + WINDOW_SECONDS,
                country_teams=teams, authorization_ref="local-test-enrollment", now=now,
                countries=countries, battlefields=battlefields, catalogue=catalogue,
            )
            unit.records[key] = {"event": event, "_revision": 0}
            previous_id = pointer.get("eventId") or pointer.get("previousEventId")
            previous_close = pointer.get("closesAt") if pointer.get("eventId") else pointer.get("previousClosedAt")
            unit.records[ACTIVE] = {"eventId": event_id, "opensAt": opens, "closesAt": event["plan"]["closesAt"],
                                    "previousEventId": previous_id, "previousClosedAt": previous_close,
                                    "_revision": pointer.get("_revision", 0)}
        return event

    def stop(self, event_id: str) -> None:
        if not enabled():
            raise ValueError("合战排程仅可在本地测试服操作。")
        with state.atomic(shared_keys=(ACTIVE,)) as unit:
            pointer = unit.records[ACTIVE] or {}
            if pointer.get("eventId") != event_id:
                raise ValueError("合战场次已切换，请刷新当前状态。")
            now = self.clock()
            opened = now >= pointer.get("opensAt", pointer["closesAt"] - WINDOW_SECONDS)
            unit.records[ACTIVE] = {"eventId": None, "_revision": pointer["_revision"],
                                    "previousEventId": event_id if opened else pointer.get("previousEventId"),
                                    "previousClosedAt": min(now, pointer["closesAt"]) if opened else pointer.get("previousClosedAt")}

    @contextmanager
    def atomic_event(self, event_id: str, player_id: str):
        key = (NAMESPACE, event_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(ACTIVE, key)) as unit:
            if (unit.records[ACTIVE] or {}).get("eventId") != event_id:
                raise ValueError("本地合战场次已结束或切换。")
            event = self.event(unit.records[key], event_id)
            yield {"event": event, "player": unit.players[player_id]}

    def statuses(self, previous, params, session) -> dict:
        base = previous(params, session)
        player_id = self.service._player_id(session)
        if not player_id or base.get("succeeded") is False:
            return base
        event = self.active()
        now = self.clock()
        roster = replay_turf_roster(event) if event else None
        if event and turf_war_phase(event, now, roster=roster) == "open":
            if player_id in roster.withdrawn:
                # StatusView calls entryWar automatically on open + team=none.
                return {key: value for key, value in base.items() if key != "turfWar"}
            status, closes = "open", event["plan"]["closesAt"]
        else:
            result = self.visible_result(player_id, now)
            if result is None:
                return base
            status, closes = "close", result[0]
        return {**base, "turfWar": {"status": status, "closeWarTime": closes, "endWarTime": closes,
                                   "resultCloseTime": closes + WINDOW_SECONDS, "updateTime": closes}}

    def situation(self, params, session) -> dict:
        player_id = self.service._player_id(session)
        record = self.active_record() if player_id else None
        event = record["event"] if record else None
        now = self.clock()
        if not event or turf_war_phase(event, now) != "open":
            result = self.visible_result(player_id, now) if player_id else None
            if result:
                _, belong = result
                return response_shapes.success(turf_war.API, {**turf_war.body(), **belong, "selfBelong": belong})
            return turf_war.handler(params, session)
        plan = event["plan"]
        fields = plan["battlefields"]
        payload = turf_war.body()
        # The map has its own clock consumer on getWarSituation, separate from
        # the main-city icon's getEventStatuses countdown.
        payload.update(openWarTime=plan["opensAt"], endWarTime=plan["closesAt"],
                       updateTime=plan["closesAt"])
        payload["bonus"]["endTime"] = -1.0  # The native map hides a negative/no rescue window.
        payload["situation"] = team_situation(record, fields.values())
        active_rows = self.table("turf_war_battlefield")
        payload["battleRules"] = {field: active_rows[slot]["day0"] for slot, field in fields.items()}
        enrollment = turf_enrollment(event, player_id, now)
        enrollment["isMovable"] = (enrollment["selfBelong"]["battlefield"] != turf_war.NONE
                                  and player_id not in replay_turf_roster(event).moved)
        payload.update(enrollment["selfBelong"], **enrollment)
        return response_shapes.success(turf_war.API, payload)

    def enroll(self, api, params, session) -> dict:
        if not self.service._player_id(session):
            return self.service._failure(api, "authentication required")
        event = self.active()
        if not event:
            return self.service._failure(api, "当前没有开启的本地合战。")
        service = WarEnrollmentServices(self.service, event_id=event["plan"]["eventId"],
                                        atomic=self.atomic_event, clock=self.clock)
        return service.enroll(api, params, session)

    def move(self, params, session) -> dict:
        player_id = self.service._player_id(session)
        if not player_id:
            return self.service._failure(MOVE, "authentication required")
        try:
            field = params.get("battlefield")
            if set(params) - {"token", "battlefield"} or not isinstance(field, str):
                raise ValueError("无效的转场参数。")
            event = self.active()
            if not event:
                raise ValueError("当前没有开放的本地合战。")
            with self.atomic_event(event["plan"]["eventId"], player_id) as draft:
                move_turf_war(draft["event"], draft["player"], player_id, field, now=self.clock())
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(MOVE, str(exc), fatal=True)
        return response_shapes.success(MOVE)

    @staticmethod
    def rival_ids(members: dict, player_id: str) -> tuple[str, ...]:
        own = members.get(player_id)
        if not own or own["battlefield"] == turf_war.NONE:
            return ()
        return tuple(sorted(pid for pid, member in members.items()
                            if member["battlefield"] == own["battlefield"] and member["team"] != own["team"]))

    @staticmethod
    def rival_preview(player: dict, pid: str, country: str, daily_points: int) -> dict | None:
        try:
            if player_country(player, pid) != country:
                return None
            entity, deck = player["entity"], defense_deck_preview(player)
            if not any(card["baseId"] != "empty" for card in deck.values()):
                return None
            return {
                "username": entity["username"], "country": country, "level": entity["level"],
                "countryRank": player.get("countryRankId") or "none", "deck": deck,
                "record": {"dailyPoint": daily_points},
                "gainPoint": {"base": 1, "countryRankBonus": 0, "hierarchy": "near"},
            }
        except (KeyError, TypeError, ValueError):
            # A reset role or an outdated defense reference is not a rival.
            return None

    def rivals(self, previous, params, session) -> dict:
        if params.get("matchingType") != "turfWar":
            return previous(params, session)
        player_id = self.service._player_id(session)
        if not player_id:
            return self.service._failure(RIVALS, "authentication required")
        # An expired or unselected cached PC screen can still ask for rivals.
        # An empty list is safe for its unguarded Hashtable callback.
        result = {"rivals": {}, "updateTime": int(self.clock())}
        try:
            event = self.active()
            if event:
                result["rivals"] = self.campaign_rivals(event, player_id)
        except ValueError as exc:
            return self.service._failure(RIVALS, str(exc), payload=result)
        return response_shapes.success(RIVALS, result)

    def campaign_rivals(self, event: dict, player_id: str) -> dict:
        event_id = event["plan"]["eventId"]
        key = (NAMESPACE, event_id)
        for _ in range(2):
            hinted = replay_turf_roster(event)
            selected = self.rival_ids(hinted.members, player_id)
            with state.snapshot(player_ids=(player_id, *selected), shared_keys=(ACTIVE, key)) as unit:
                if (unit.records[ACTIVE] or {}).get("eventId") != event_id:
                    break
                event = self.event(unit.records[key], event_id)
                roster = replay_turf_roster(event)
                now = self.clock()
                if turf_war_phase(event, now, roster=roster) != "open":
                    break
                member = roster.members.get(player_id)
                if not member or member["battlefield"] == turf_war.NONE:
                    break
                if selected != self.rival_ids(roster.members, player_id):
                    # Roster changed between discovery and the consistent read.
                    continue
                if player_country(unit.players[player_id], player_id) != member["country"]:
                    break
                rivals = {}
                for pid in selected:
                    points = record_points(unit.records[key], pid, now)
                    preview = self.rival_preview(unit.players[pid], pid, roster.members[pid]["country"],
                                                 points["dailyAttackPoint"] + points["dailyDefensePoint"])
                    if preview is None:
                        continue
                    rivals[pid] = preview
                    if len(rivals) == 8:
                        break
                return rivals
        return {}

    def self_record(self, previous, params, session) -> dict:
        if params.get("matchingType") != "turfWar":
            return previous(params, session)
        player_id = self.service._player_id(session)
        if not player_id:
            return self.service._failure(SELF_RECORD, "authentication required")
        record, stats = {}, {}
        try:
            event = self.active()
            event_id = event["plan"]["eventId"] if event else None
            key = (NAMESPACE, event_id) if event_id else None
            with state.snapshot(player_ids=(player_id,), shared_keys=(ACTIVE, key) if key else ()) as unit:
                player = unit.players[player_id]
                player_country(player, player_id)
                load_rows = partial(self.table, "battleCost")
                costs = {key: battle_deck_costs(player, int(key), load_rows, category=2)
                         for key in player["decks"]["attack"]}
                now = self.clock()
                if key and (unit.records[ACTIVE] or {}).get("eventId") == event_id:
                    current = unit.records[key]
                    if turf_war_phase(self.event(current, event_id), now) == "open":
                        record = current
                        stats = current.get("battleRecords", {}).get(player_id, {})
                trophies = self.trophies.progress(record, player, now)
        except (KeyError, ValueError) as exc:
            return self.service._failure(SELF_RECORD, str(exc))
        won, lost = stats.get("won", 0), stats.get("lost", 0)
        return response_shapes.success(SELF_RECORD, {
            "costs": costs, "verificationCode": "",
            "record": {"won": won, "lost": lost, "average": won * 100 // (won + lost) if won + lost else 0,
                       **record_points(record, player_id, now)},
            "bonus": {"team": turf_war.NONE, "battlefield": turf_war.NONE, "endTime": -1.0},
            **trophies,
        })

    def execute(self, previous, params, session) -> dict:
        info = params.get("battleInformation")
        if not isinstance(info, dict) or info.get("battleType") != "VS_BATTLE" or info.get("isTurfWar") is not True:
            return previous(params, session)
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(EXECUTE, "authentication required")
        try:
            operation = duel_operation(info)
            rival = info.get("rivalId")
            if (not isinstance(rival, str) or not rival or len(rival) > 128 or rival == actor
                    or info.get("isBot") is not False or info.get("itemId") != "none"):
                raise ValueError("本地天下割据战只支持同场真人对战，秘宝尚未接入。")
            decks = info.get("deckIndex")
            if not isinstance(decks, dict) or set(decks) != {"attacker", "defender"} or integer(decks["defender"]) != 0:
                raise ValueError("invalid turfWar deckIndex")
            index = integer(decks["attacker"])
            feed = self.settle_battle(actor, rival, index, operation)
        except (KeyError, TypeError, ValueError, state.StateConflictError) as exc:
            # The native full/skip callbacks assume a battle feed and may debit
            # the HUD before parsing it. Use the existing native error gate.
            return self.service._failure(EXECUTE, str(exc), fatal=True)
        return response_shapes.success(EXECUTE, feed)

    def settle_battle(self, actor: str, rival: str, index: int, operation: str) -> dict:
        ids = tuple(sorted((actor, rival)))
        signature = [rival, index]
        with ExitStack() as locks:
            for pid in ids:
                locks.enter_context(self.service._lock_for(pid))
            active = self.active()
            event_id = active["plan"]["eventId"] if active else None
            key = (NAMESPACE, event_id) if event_id else None
            keys = (ACTIVE, key, BATTLE_SEQUENCE) if key else ()
            with state.atomic(player_ids=ids, shared_keys=keys) as unit:
                player, other = unit.players[actor], unit.players[rival]
                prior = player.get(BATTLE_RECEIPTS, {}).get(operation)
                if prior:
                    if prior["request"] != signature:
                        raise ValueError("operationId was reused for a different turfWar battle")
                    return prior["feed"]
                if not key or (unit.records[ACTIVE] or {}).get("eventId") != event_id:
                    raise ValueError("本地合战场次已结束或切换。")
                record = unit.records[key]
                now = self.clock()
                field = self.require_battlefield(self.event(record, event_id), player, other, actor, rival, now)
                costs = battle_deck_costs(player, index, partial(self.table, "battleCost"), category=2)
                check_duel_resources(player, costs)
                feed = self.resolve_duel(player, other, index, Random(randbits(128)), now)
                consume_duel_resources(player, other, costs, feed)
                sequence = unit.records[BATTLE_SEQUENCE] or {"nextId": 1}
                battle_id = str(integer(sequence["nextId"], 1, 2147483646))
                sequence["nextId"] += 1
                unit.records[BATTLE_SEQUENCE] = sequence
                feed["log"]["battleId"] = battle_id
                stats = record.setdefault("battleRecords", {})
                winning_side = feed["log"]["winner"]
                winner = actor if winning_side == "attacker" else rival
                feed["result"]["points"] = {side: int(side == winning_side) for side in ("attacker", "defender")}
                army = feed["information"][winning_side]
                leader = army["characters"][army["leaderPosition"]]
                record.setdefault("victories", {})[battle_id] = {
                    "playerId": winner, "username": army["name"], "country": army["country"], "at": now,
                    "team": record["event"]["plan"]["countryTeams"][army["country"]], "battlefield": field,
                    "force": winning_side, "avatar": {name: leader[name] for name in ("baseId", "grade")},
                }
                for pid in ids:
                    row = stats.setdefault(pid, {"won": 0, "lost": 0, "consecutiveWin": 0})
                    row["won" if pid == winner else "lost"] += 1
                    row["consecutiveWin"] = row["consecutiveWin"] + 1 if pid == winner else 0
                for name, key_name in (("totalWin", "won"), ("consecutiveWin", "consecutiveWin")):
                    feed["result"]["record"][name] = {"value": stats[actor][key_name], "update": winner == actor}
                receipt = {
                    "request": signature, "eventId": event_id, "battlefield": field, "feed": deepcopy(feed),
                }
                player.setdefault(BATTLE_RECEIPTS, {})[operation] = receipt
                self.history.remember_defense(other, operation, receipt)
            for pid in ids:
                self.service._reads.invalidate(pid)
        return feed

    def require_battlefield(self, event: dict, player: dict, other: dict, actor: str, rival: str, now: float) -> str:
        roster = replay_turf_roster(event)
        if turf_war_phase(event, now, roster=roster) != "open":
            raise ValueError("当前没有开放的本地合战。")
        if rival not in self.rival_ids(roster.members, actor):
            raise ValueError("对手须为同一战场的敌方角色。")
        for pid, row in ((actor, player), (rival, other)):
            if player_country(row, pid) != roster.members[pid]["country"]:
                raise ValueError("角色所属国已改变，请刷新合战状态。")
        field = roster.members[actor]["battlefield"]
        slot = next(slot for slot, value in event["plan"]["battlefields"].items() if value == field)
        if self.definition("turf_war_battlefield", slot)["day0"] != "none":
            raise ValueError("本地天下割据战暂只支持无特殊规则的战场。")
        return field

    def withdraw(self, params, session) -> dict:
        player_id = self.service._player_id(session)
        if not enabled() or not player_id:
            return self.service._failure(WITHDRAW, "需要登录本地测试服。")
        if set(params) - {"token"}:
            return self.service._failure(WITHDRAW, "退场只使用当前角色的会话。")
        try:
            event = self.active()
            if not event:
                raise ValueError("当前没有开放的本地合战。")
            with self.atomic_event(event["plan"]["eventId"], player_id) as draft:
                withdraw_turf_war(draft["event"], draft["player"], player_id, now=self.clock())
        except ValueError as exc:
            return self.service._failure(WITHDRAW, str(exc))
        except state.StateConflictError:
            return self.service._failure(WITHDRAW, "合战记录同时发生更新，请重试。")
        return response_shapes.success(WITHDRAW)

    def restore_withdrawal(self, event_id: str, player_id: str, withdrawal_seq: int) -> None:
        if not enabled():
            raise ValueError("恢复报名仅可在本地测试服操作。")
        with self.atomic_event(event_id, player_id) as draft:
            restore_turf_enrollment(draft["event"], draft["player"], player_id,
                                    now=self.clock(), withdrawal_seq=withdrawal_seq)


def register(registry, gameplay) -> None:
    if not enabled():
        return
    campaign = LocalTurfCampaign(gameplay)
    campaign.history.register(registry)
    campaign.trophies.register(registry)
    LocalTurfRankings(campaign).register(registry)
    LocalTurfResults(campaign).register(registry)
    registry.register(STATUS, partial(campaign.statuses, registry._handlers[STATUS]))
    registry.register(turf_war.API, campaign.situation)
    registry.register(WITHDRAW, campaign.withdraw)
    registry.register(MOVE, campaign.move)
    previous = registry._handlers.get(RIVALS) or make_handler(RIVALS)
    registry.register(RIVALS, partial(campaign.rivals, previous))
    previous = registry._handlers.get(SELF_RECORD) or make_handler(SELF_RECORD)
    registry.register(SELF_RECORD, partial(campaign.self_record, previous))
    previous = registry._handlers.get(EXECUTE) or make_handler(EXECUTE)
    registry.register(EXECUTE, partial(campaign.execute, previous))
    for api in WarEnrollmentServices.APIS:
        registry.register(api, partial(campaign.enroll, api))
