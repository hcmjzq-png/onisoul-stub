"""TurfWar enrollment transitions over an isolated event/player transaction.

Wire: WebApiClient.cs:2784-2806; TurfWarBriefCache.cs:379-393;
TurfWarWorldMap.cs:291-328. No client-provided team, country, event ID or clock.
"""
from __future__ import annotations

from typing import Any, ContextManager, Protocol

from app.business.war_campaigns_events import (
    append_turf_event, replay_turf_roster, turf_war_phase,
)


class AtomicWarEnrollment(Protocol):
    def __call__(self, event_id: str, player_id: str) -> ContextManager[dict[str, Any]]:
        """Yield {'event': existing event, 'player': existing player} drafts.

        Follow the state store's player-then-shared-record lock order.
        Read the country inside this transaction, never from a stale
        earlier load. Commit journal and revisions once on normal exit, otherwise
        roll back. No default event, auto-create player or partial commits. The
        adapter belongs to I and MUST use the same store as GameplayService.
        """
        ...


def player_country(player: dict, player_id: str) -> str:
    entity = player.get("entity") if isinstance(player, dict) else None
    if (not isinstance(entity, dict) or entity.get("created") is not True
            or entity.get("playerId") != player_id):
        raise ValueError("no stub response: created authenticated player required")
    return entity.get("country")


def enroll_turf_war(event: dict, player: dict, player_id: str, *, now: float,
                    battlefield: str | None = None) -> dict:
    """Real source of entry/selection records, not an imported alive snapshot.

    Idempotent same-event retries return only absolute team/empty acknowledgment;
    no resource deltas. First choice is permanent in this supported subset.
    Other choices must use moveBattlefield, whose cooldown/cost rules are unknown.
    """
    roster = replay_turf_roster(event)
    if turf_war_phase(event, now, roster=roster) != "open":
        raise ValueError("no stub response: turfWar enrollment is not open")
    country = player_country(player, player_id)
    if not isinstance(country, str) or country not in event["plan"]["countryTeams"]:
        raise ValueError("no stub response: player country has no declared allocation")
    if player_id in roster.withdrawn:
        if battlefield is None:
            # A PC with a cached open status may still attempt automatic entry.
            return {"team": "none"}
        raise ValueError("本场合战已退场。")
    member = roster.members.get(player_id)
    if member is not None and member["country"] != country:
        raise ValueError("no stub response: enrolled country changed; migration unsupported")
    if battlefield is None:
        if member is None:
            append_turf_event(event, "entered", now, playerId=player_id, country=country)
        return {"team": event["plan"]["countryTeams"][country]}
    if member is None:
        raise ValueError("no stub response: enter turfWar before selecting a battlefield")
    # HTTP uses catalogue IDs, not active-table slot names battlefield01..03.
    # TurfWarInformation.cs:45-49 resolves the same key through the catalogue.
    if not isinstance(battlefield, str) or battlefield not in event["plan"]["battlefields"].values():
        raise ValueError("no stub response: battlefield is not in the declared event")
    if member["battlefield"] not in ("none", battlefield):
        raise ValueError("no stub response: battlefield movement is unsupported")
    if member["battlefield"] == "none":
        append_turf_event(event, "selected", now, playerId=player_id, battlefield=battlefield)
    return {}


def move_turf_war(event: dict, player: dict, player_id: str, battlefield: str, *, now: float) -> None:
    roster = replay_turf_roster(event)
    if turf_war_phase(event, now, roster=roster) != "open":
        raise ValueError("当前没有开放的本地合战。")
    member = roster.members.get(player_id)
    if (not member or member["battlefield"] == "none" or player_country(player, player_id) != member["country"]
            or battlefield not in event["plan"]["battlefields"].values()):
        raise ValueError("当前角色或目标战场无法转场。")
    if member["battlefield"] != battlefield:
        if player_id in roster.moved:
            raise ValueError("当前角色已使用本场转场机会。")
        append_turf_event(event, "moved", now, playerId=player_id, battlefield=battlefield)


def withdraw_turf_war(event: dict, player: dict, player_id: str, *, now: float) -> None:
    roster = replay_turf_roster(event)
    if turf_war_phase(event, now, roster=roster) != "open":
        raise ValueError("当前没有开放的本地合战。")
    player_country(player, player_id)
    if player_id in roster.withdrawn:
        return
    if player_id not in roster.members:
        raise ValueError("当前角色尚未报名本场合战。")
    append_turf_event(event, "withdrawn", now, playerId=player_id)


def restore_turf_enrollment(event: dict, player: dict, player_id: str, *,
                            now: float, withdrawal_seq: int) -> None:
    roster = replay_turf_roster(event)
    if turf_war_phase(event, now, roster=roster) != "open":
        raise ValueError("合战已结束，无法恢复当前场次的报名。")
    prior = roster.withdrawn.get(player_id)
    if not prior or prior["seq"] != withdrawal_seq:
        raise ValueError("退场记录已改变，请刷新。")
    if player_country(player, player_id) != prior["member"]["country"]:
        raise ValueError("角色所属国已改变，无法恢复原报名。")
    append_turf_event(event, "restored", now, playerId=player_id, withdrawalSeq=withdrawal_seq)
