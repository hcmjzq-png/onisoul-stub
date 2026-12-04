"""The original PC attack/defense history and replay of local turf battles."""
from datetime import datetime, timedelta, timezone
from functools import partial

from app import state
from app.business import response_shapes
from app.business.local_compat.local_turf_results import result_member
from app.business.placeholders import make_handler
from app.business.player_services import PlayerServices, integer
from app.business.war_campaigns_commands import player_country

LOGS = "battle/getVsBattleLogs"
REPLAY = "battle/getVsReplayData"
REPLAY_ALIAS = "battle/getTurfWarReplayData"
BATTLE_RECEIPTS = "localTurfBattleReceiptsV1"
DEFENSE_HISTORY = "localTurfDefenseHistoryV1"
TZ = timezone(timedelta(hours=8))


class LocalTurfHistory(PlayerServices):
    def __init__(self, campaign) -> None:
        super().__init__(campaign.service)
        self.campaign = campaign

    def limits(self) -> tuple[int, int]:
        defines = self.table("defines")
        return tuple(integer(defines[key]["value"], 1) for key in ("turf_war_log_max", "turf_war_detail_max"))

    def remember_defense(self, defender: dict, operation: str, receipt: dict) -> None:
        limit, _ = self.limits()
        log = receipt["feed"]["log"]
        history = defender.setdefault(DEFENSE_HISTORY, {})
        history[log["battleId"]] = {"operationId": operation, "battlefield": receipt["battlefield"], "log": log}
        for battle_id in sorted(history, key=int, reverse=True)[limit:]:
            del history[battle_id]

    @staticmethod
    def history(player: dict, force: str, limit: int) -> list[tuple[str, dict]]:
        if force == "attacker":
            rows = {rec["feed"]["log"]["battleId"]: {"log": rec["feed"]["log"],
                        "battlefield": rec["battlefield"], "operationId": operation}
                    for operation, rec in player.get(BATTLE_RECEIPTS, {}).items()}
        else:
            rows = player.get(DEFENSE_HISTORY, {})
        return sorted(rows.items(), key=lambda row: int(row[0]), reverse=True)[:limit]

    def logs(self, player_id: str, params: dict) -> dict:
        force = params.get("force")
        if force not in ("attacker", "defender"):
            raise ValueError("force must be attacker or defender")
        limit, details = self.limits()
        with state.snapshot(player_ids=(player_id,)) as unit:
            player = unit.players[player_id]
            player_country(player, player_id)
            rows = self.history(player, force, limit)
        rival = "defender" if force == "attacker" else "attacker"
        logs = {}
        for battle_id, entry in rows:
            row = entry["log"]
            logs[battle_id] = dict(battleType="TurfWar", type="attack" if force == "attacker" else "defense",
                field=entry["battlefield"], date=datetime.fromtimestamp(int(row["time"]), TZ).strftime("%Y/%m/%d %H:%M"),
                winner=row["winner"], rival=row[rival + "Name"], rivalId=row[rival + "Id"],
                country=row[rival + "CountryId"], isBot=False,
                decision={order: ("win" if side == force else "lose") if side else ""
                          for order, side in row["decision"].items()})
        closed = self.campaign.last_closed_record()
        log_count = int(bool(closed and result_member(closed[0], player_id)))
        return dict(logs=logs, details={str(i): int(battle_id) for i, (battle_id, _) in enumerate(rows[:details])},
                    turfWarResultLogCount=log_count)

    def replay_entry(self, player: dict, battle_id: str, details: int) -> dict:
        for force in ("attacker", "defender"):
            entry = dict(self.history(player, force, details)).get(battle_id)
            if entry is not None:
                return entry
        raise ValueError("battle replay unavailable or not owned")

    def replay(self, player_id: str, params: dict) -> dict:
        battle_id = str(integer(params.get("battleId"), 1))
        limit, details = self.limits()
        details = min(limit, details)
        with state.snapshot(player_ids=(player_id,)) as unit:
            entry = self.replay_entry(unit.players[player_id], battle_id, details)
        attacker = entry["log"]["attackerId"]
        with state.snapshot(player_ids=tuple(sorted({player_id, attacker}))) as unit:
            player = unit.players[player_id]
            player_country(player, player_id)
            entry = self.replay_entry(player, battle_id, details)
            receipt = unit.players[attacker].get(BATTLE_RECEIPTS, {}).get(entry["operationId"])
            if (not receipt or receipt["battlefield"] != entry["battlefield"] or receipt["feed"]["log"] != entry["log"]
                    or player_id not in (entry["log"]["attackerId"], entry["log"]["defenderId"])):
                raise ValueError("battle replay unavailable or not owned")
            return receipt["feed"]

    def handle(self, api, previous, params, session) -> dict:
        if params.get("type") != "turfWar":
            return previous(params, session)
        player_id = self.service._player_id(session)
        if not player_id:
            return self.service._failure(api, "authentication required")
        try:
            payload = self.logs(player_id, params) if api == LOGS else self.replay(player_id, params)
            return response_shapes.success(api, payload)
        except (KeyError, ValueError) as exc:
            return self.service._failure(api, str(exc), fatal=True)

    def register(self, registry) -> None:
        for api in (LOGS, REPLAY, REPLAY_ALIAS):
            previous = registry._handlers.get(api, make_handler(api))
            registry.register(api, partial(self.handle, api, previous))
