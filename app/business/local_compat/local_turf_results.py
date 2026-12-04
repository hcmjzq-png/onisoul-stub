"""Result projection and atomic red-soul claims for the latest closed local campaign."""
from collections import Counter
from datetime import timedelta
from functools import partial

from app import state
from app.business import response_shapes, turf_war
from app.business.local_compat.local_turf_rankings import day_at, my_rank, rankers, record_points, team_situation
from app.business.player_services import integer
from app.business.reward_delivery import grant_or_parcel
from app.business.war_campaigns_commands import player_country
from app.business.war_campaigns_events import replay_turf_roster

RESULT_LOG = "turfWar/getTurfWarResultLog"
RECEIVE_REWARD = "turfWar/receiveTurfWarReward"
RECEIPTS = "endRewardClaimsV1"
RED_SOUL = "item11_0001201"
RED_SOUL_PER_POINT = 4  # Archived player examples, see the S10.3 evidence notes.


def result_member(record: dict, player_id: str) -> dict | None:
    roster = replay_turf_roster(record["event"])
    return roster.members.get(player_id) or roster.withdrawn.get(player_id, {}).get("member")


def red_soul_award(defines: dict, points: int, rank: int, member: dict,
                   battlefields: dict, field_score: int) -> tuple[int, dict]:
    if not points:
        return 0, {}

    def rule(name: str) -> int:
        return integer(defines[name]["value"], 1)

    team = member["team"]
    field = member["battlefield"]
    field_wins = sum(row["advantage"] == team for row in battlefields.values())
    base = points * RED_SOUL_PER_POINT
    bonuses = {}
    if field_wins > len(battlefields) // 2:
        ratio = rule("turf_war_reward_won_ratio")
        bonuses["teamWon"] = ratio
    else:
        ratio = rule("turf_war_reward_lost_ratio")
    amount = base * ratio
    if field_score and battlefields[field]["advantage"] == team:
        ratio = rule("turf_war_reward_adjust_ratio")
        bonuses["fieldWon"] = ratio
        amount += field_score * RED_SOUL_PER_POINT * (ratio - 1)
    if 0 < rank <= rule("turfwar_total_ranking_bonus_limit"):
        amount += points  # Local policy: one additional red soul per point for the final global ranking.
    return min(amount, rule("turf_war_reward_limit")), bonuses


def result_summary(record: dict, player_id: str, closed_at: float, defines: dict) -> dict:
    plan = record["event"]["plan"]
    member = result_member(record, player_id)
    if not member:
        raise ValueError("没有当前角色可以查看的天下割据战结果。")
    fields = plan["battlefields"].values()
    points = record_points(record, player_id, closed_at)

    def place(field, day=None) -> dict:
        row = my_rank(rankers(record, field, "all", day), player_id)
        return {key: row[key] for key in ("score", "rank")}

    rank = place("global")["rank"]
    ended = {"rank": rank, "score": points["totalAttackPoint"], "defenseScore": points["totalDefensePoint"]}
    fields_end = {field: place(field) for field in fields}
    amount, bonuses = red_soul_award(defines, ended["score"] + ended["defenseScore"], rank, member,
                                     team_situation(record, fields)["battlefields"],
                                     fields_end.get(member["battlefield"], {}).get("score", 0))
    defense_by_day = Counter(day_at(row["at"]) for row in record.get("victories", {}).values()
                             if row["playerId"] == player_id and row["force"] == "defender")
    global_daily, fields_daily = {}, {}
    first, last = day_at(plan["opensAt"]), day_at(closed_at)
    for index in range(min((last - first).days + 1, 15)):
        day = first + timedelta(days=index)
        daily = place("global", day)
        defense = defense_by_day[day]
        global_daily[str(index)] = {**daily, "score": daily["score"] - defense, "defenseScore": defense}
        fields_daily[str(index)] = {field: place(field, day) for field in fields}
    return {"schedule": {"open": plan["opensAt"], "close": closed_at}, "gainRedSoul": amount, "bonuses": bonuses,
            **ended, "global": {"end": ended, "daily": global_daily},
            "battlefield": {"end": fields_end, "daily": fields_daily}}


class LocalTurfResults:
    def __init__(self, campaign) -> None:
        self.campaign = campaign

    def summary(self, record: dict, player_id: str, closed_at: float) -> dict:
        prior = record.get(RECEIPTS, {}).get(player_id)
        if prior is not None:
            return prior
        return result_summary(record, player_id, closed_at, self.campaign.table("defines"))

    def claim(self, record: dict, player_id: str, closed_at: float) -> dict:
        event_id = record["event"]["plan"]["eventId"]
        service = self.campaign.service
        with service._lock_for(player_id):
            with self.campaign.atomic_closed_result(event_id, player_id, closed_at) as (current, player):
                player_country(player, player_id)
                prior = current.get(RECEIPTS, {}).get(player_id)
                if prior is not None:
                    result = prior
                else:
                    result = self.summary(current, player_id, closed_at)
                    if result["gainRedSoul"]:
                        grant_or_parcel(service, player, {RED_SOUL: result["gainRedSoul"]},
                                        issuance_id=f"turf-war-end:{event_id}", authority="turfWar",
                                        reference=event_id, created_time=closed_at)
                    current.setdefault(RECEIPTS, {})[player_id] = result
            service._reads.invalidate(player_id)
        return result

    def handle(self, api: str, params: dict, session: dict | None) -> dict:
        service = self.campaign.service
        player_id = service._player_id(session)
        if not player_id:
            return service._failure(api, "authentication required")
        try:
            if set(params) - {"token"}:
                raise ValueError("天下割据战结果只使用当前角色的会话。")
            closed = self.campaign.last_closed_record()
            if not closed:
                raise ValueError("当前没有已结束的本地天下割据战。")
            record, closed_at = closed
            action = self.claim if api == RECEIVE_REWARD else self.summary
            return response_shapes.success(api, action(record, player_id, closed_at))
        except (KeyError, ValueError, state.StateConflictError) as exc:
            return service._failure(api, str(exc), fatal=True)

    def register(self, registry) -> None:
        for api in (RESULT_LOG, RECEIVE_REWARD):
            registry.register(api, partial(self.handle, api))
