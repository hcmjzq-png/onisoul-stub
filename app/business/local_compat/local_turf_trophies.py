"""Local per-campaign attack-point trophies backed by the original reward table."""
from copy import deepcopy
from functools import partial

from app import state
from app.business import response_shapes
from app.business.local_compat.local_turf_rankings import record_points
from app.business.placeholders import make_handler
from app.business.player_services import PlayerServices
from app.business.trophy_rewards import grant_trophy, trophy_result
from app.business.vs_combat import duel_operation
from app.business.war_campaigns_commands import player_country
from app.business.war_campaigns_events import turf_war_phase

PROGRESS = "trophy/getTrophyProgress"
CLAIM = "trophy/completeTrophy"
ACCESS = "turfWarBattle"
CATEGORY = "turfWarBattlePoint"
RECEIPTS = "localTurfTrophyReceiptsV1"


class LocalTurfTrophies(PlayerServices):
    def __init__(self, campaign, active_key) -> None:
        super().__init__(campaign.service)
        self.campaign = campaign
        self.active_key = active_key

    def rules(self) -> list[dict]:
        rows = sorted(self.table("turfWarBattle_trophy").values(), key=lambda row: row["clearAmount"])
        if not rows:
            raise ValueError("stub has no assets: empty turfWarBattle trophy table")
        return rows

    def progress(self, record: dict, player: dict, now: float) -> dict:
        event = record.get("event")
        if not event or turf_war_phase(event, now) != "open":
            return {CATEGORY: {"level": 1, "status": "lock"}}
        player_id = player["entity"]["playerId"]
        points = record_points(record, player_id, now)["totalAttackPoint"]
        claims = record.get("trophyClaims", {}).get(player_id, {})
        rows = self.rules()
        for level, row in enumerate(rows, 1):
            if row["id"] not in claims:
                return {CATEGORY: {"level": level, "status": "complete" if points >= row["clearAmount"] else "accept"}}
        return {CATEGORY: {"level": len(rows), "status": "lock"}}

    def view(self, player_id: str) -> dict:
        record = self.campaign.active_record() or {}
        event_id = record.get("event", {}).get("plan", {}).get("eventId")
        key = (self.active_key[0], event_id) if event_id else None
        with state.snapshot(player_ids=(player_id,), shared_keys=(self.active_key, key) if key else ()) as unit:
            player = unit.players[player_id]
            player_country(player, player_id)
            current = unit.records[key] if key and (unit.records[self.active_key] or {}).get("eventId") == event_id else {}
            return self.progress(current or {}, player, self.campaign.clock())

    def claim(self, player_id: str, params: dict) -> dict:
        if params.get("category") != CATEGORY:
            raise ValueError("invalid turfWar trophy category")
        operation = duel_operation(params)
        with self.service._lock_for(player_id):
            active = self.campaign.active()
            event_id = active["plan"]["eventId"] if active else None
            key = (self.active_key[0], event_id) if event_id else None
            with state.atomic(player_ids=(player_id,), shared_keys=(self.active_key, key) if key else ()) as unit:
                player = unit.players[player_id]
                player_country(player, player_id)
                now = self.campaign.clock()
                current = unit.records[key] if key and (unit.records[self.active_key] or {}).get("eventId") == event_id else {}
                prior = player.get(RECEIPTS, {}).get(operation)
                progress = self.progress(current or {}, player, now)
                if prior:
                    return trophy_result(player, prior, progress)
                step = progress[CATEGORY]
                if step["status"] != "complete":
                    raise ValueError("当前没有可以领取的天下割据战目标奖励。")
                rule = self.rules()[step["level"] - 1]
                reward = grant_trophy(self.service, player, rule, scope=ACCESS, period=event_id, now=now)
                current.setdefault("trophyClaims", {}).setdefault(player_id, {})[rule["id"]] = True
                player.setdefault(RECEIPTS, {})[operation] = deepcopy(reward)
                return trophy_result(player, reward, self.progress(current, player, now))

    def handle(self, api, previous, params, session) -> dict:
        if params.get("access") != ACCESS:
            return previous(params, session)
        player_id = self.service._player_id(session)
        if not player_id:
            return self.service._failure(api, "authentication required")
        try:
            payload = self.view(player_id) if api == PROGRESS else self.claim(player_id, params)
            return response_shapes.success(api, payload)
        except (KeyError, ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc), fatal=True)

    def register(self, registry) -> None:
        for api in (PROGRESS, CLAIM):
            previous = registry._handlers.get(api, make_handler(api))
            registry.register(api, partial(self.handle, api, previous))
