"""The local PC enrollment campaign and its normal client projections."""
from __future__ import annotations

from contextlib import contextmanager
from functools import partial
import json
from time import time
from uuid import uuid4

from app import db, environment, state
from app.business import response_shapes, turf_war
from app.business.player_services import PlayerServices
from app.business.war_campaigns_commands import restore_turf_enrollment, withdraw_turf_war
from app.business.war_campaigns_events import declare_turf_war, replay_turf_roster, turf_war_phase
from app.business.war_campaigns_services import WarEnrollmentServices
from app.business.war_campaigns_views import turf_enrollment

STATUS = "common/getEventStatuses"
WITHDRAW = "debug/withdrawTurfWar"
TOP_RANKERS = "ranking/getTopRankersInTurfWar"
NAMESPACE = "local_turf_campaign_v1"
ACTIVE = (NAMESPACE, "active")
WINDOW_SECONDS = 30 * 60


def enabled() -> bool:
    return environment.identity().get("environment") == "local-test"


def read_record(cursor, key: tuple[str, str]) -> dict:
    cursor.execute("SELECT state_json FROM shared_records WHERE namespace = %s AND record_key = %s", key)
    row = cursor.fetchone()
    return json.loads(row["state_json"]) if row and row["state_json"] else {}


class LocalTurfCampaign(PlayerServices):
    def __init__(self, gameplay, *, clock=time) -> None:
        super().__init__(gameplay)
        self.clock = clock

    def active(self) -> dict | None:
        if not enabled():
            return None
        with db.connection() as con, con.cursor() as cursor:
            current = read_record(cursor, ACTIVE).get("eventId")
            if not current:
                return None
            return self.event(read_record(cursor, (NAMESPACE, current)), current)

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
            unit.records[ACTIVE] = {"eventId": event_id, "closesAt": event["plan"]["closesAt"],
                                    "_revision": pointer.get("_revision", 0)}
        return event

    def stop(self, event_id: str) -> None:
        if not enabled():
            raise ValueError("合战排程仅可在本地测试服操作。")
        with state.atomic(shared_keys=(ACTIVE,)) as unit:
            pointer = unit.records[ACTIVE] or {}
            if pointer.get("eventId") != event_id:
                raise ValueError("合战场次已切换，请刷新当前状态。")
            unit.records[ACTIVE] = {"eventId": None, "_revision": pointer["_revision"]}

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
        if not event:
            return base
        roster = replay_turf_roster(event)
        if turf_war_phase(event, self.clock(), roster=roster) != "open":
            return base
        if player_id in roster.withdrawn:
            # StatusView calls entryWar automatically on open + team=none.
            return {key: value for key, value in base.items() if key != "turfWar"}
        plan = event["plan"]
        # The local enrollment window has a single end boundary and no result phase.
        return {**base, "turfWar": {"status": "open", "closeWarTime": plan["closesAt"],
                                   "endWarTime": plan["closesAt"], "resultCloseTime": plan["closesAt"],
                                   "updateTime": plan["closesAt"]}}

    def situation(self, params, session) -> dict:
        player_id = self.service._player_id(session)
        event = self.active() if player_id else None
        now = self.clock()
        if not event or turf_war_phase(event, now) != "open":
            return turf_war.handler(params, session)
        plan = event["plan"]
        fields = plan["battlefields"]
        payload = turf_war.body()
        # The map has its own clock consumer on getWarSituation, separate from
        # the main-city icon's getEventStatuses countdown.
        payload.update(openWarTime=plan["opensAt"], endWarTime=plan["closesAt"],
                       updateTime=plan["closesAt"])
        payload["bonus"]["endTime"] = -1.0  # The native map hides a negative/no rescue window.
        neutral = payload["situation"]["battlefields"].pop(turf_war.NONE)
        payload["situation"]["battlefields"] = {field: neutral.copy() for field in fields.values()}
        active_rows = self.table("turf_war_battlefield")
        payload["battleRules"] = {field: active_rows[slot]["day0"] for slot, field in fields.items()}
        enrollment = turf_enrollment(event, player_id, now)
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

    def top_rankers(self, params, session) -> dict:
        if not self.service._player_id(session):
            return self.service._failure(TOP_RANKERS, "authentication required")
        event = self.active()
        if not event or turf_war_phase(event, self.clock()) != "open":
            return self.service._failure(TOP_RANKERS, "当前没有开启的本地合战。")
        if (params.get("team") not in ("east", "west") or
                params.get("battlefield") not in event["plan"]["battlefields"].values()):
            return self.service._failure(TOP_RANKERS, "无效的阵营或战场。")
        # The enrollment campaign has no scoring actions. The PC's detail panel
        # waits for both teams' ranker callbacks and handles an empty Hashtable.
        return response_shapes.success(TOP_RANKERS, {"rankers": {}})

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
    registry.register(STATUS, partial(campaign.statuses, registry._handlers[STATUS]))
    registry.register(turf_war.API, campaign.situation)
    registry.register(WITHDRAW, campaign.withdraw)
    registry.register(TOP_RANKERS, campaign.top_rankers)
    for api in WarEnrollmentServices.APIS:
        registry.register(api, partial(campaign.enroll, api))
