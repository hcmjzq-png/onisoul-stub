"""Read the latest closed local campaign without granting an end-of-event award."""
from datetime import timedelta

from app.business import response_shapes
from app.business.local_turf_rankings import day_at, my_rank, rankers, record_points
from app.business.war_campaigns_events import replay_turf_roster

RESULT_LOG = "turfWar/getTurfWarResultLog"


def result_summary(record: dict, player_id: str, closed_at: float) -> dict:
    event = record["event"]
    plan = event["plan"]
    roster = replay_turf_roster(event)
    if player_id not in roster.members and player_id not in roster.withdrawn:
        raise ValueError("没有当前角色可以查看的天下割据战结果。")
    fields = plan["battlefields"].values()
    points = record_points(record, player_id, closed_at)

    def place(field, day=None):
        row = my_rank(rankers(record, field, "all", day), player_id)
        return {key: row[key] for key in ("score", "rank")}

    ended = {**place("global"), "defenseScore": points["totalDefensePoint"]}
    global_daily, fields_daily = {}, {}
    first, last = day_at(plan["opensAt"]), day_at(closed_at)
    for index in range(min((last - first).days + 1, 15)):
        day = first + timedelta(days=index)
        defense = sum(row["playerId"] == player_id and row["force"] == "defender" and day_at(row["at"]) == day
                      for row in record.get("victories", {}).values())
        global_daily[str(index)] = {**place("global", day), "defenseScore": defense}
        fields_daily[str(index)] = {field: place(field, day) for field in fields}
    return {"schedule": {"open": plan["opensAt"], "close": closed_at}, "gainRedSoul": 0, "bonuses": {},
            **ended, "global": {"end": ended, "daily": global_daily},
            "battlefield": {"end": {field: place(field) for field in fields}, "daily": fields_daily}}


class LocalTurfResults:
    def __init__(self, campaign) -> None:
        self.campaign = campaign

    def read(self, params, session) -> dict:
        service = self.campaign.service
        player_id = service._player_id(session)
        if not player_id:
            return service._failure(RESULT_LOG, "authentication required")
        try:
            closed = self.campaign.last_closed_record()
            if not closed:
                raise ValueError("当前没有已结束的本地天下割据战。")
            record, closed_at = closed
            return response_shapes.success(RESULT_LOG, result_summary(record, player_id, closed_at))
        except ValueError as exc:
            return service._failure(RESULT_LOG, str(exc), fatal=True)
