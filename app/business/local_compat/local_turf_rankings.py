"""Read local rankings from committed battle victories, one point per victory."""
from datetime import date, datetime, timedelta, timezone
from functools import partial

from app.business import response_shapes, turf_war
from app.business.player_services import integer
from app.business.war_campaigns_events import turf_war_phase

TOP = "ranking/getTopRankersInTurfWar"
RANKS = "ranking/getRankersInTurfWar"
DAILY = "ranking/getDailyRankersInTurfWar"
BRIEF = "ranking/getBriefOfTurfWar"
DAILY_BRIEF = "ranking/getBriefOfTurfWarDaily"
TZ = timezone(timedelta(hours=8))


def day_at(now: float) -> date:
    return datetime.fromtimestamp(now, TZ).date()


def victories(record: dict, *, battlefield: str = "global", team: str = "all", day: date | None = None):
    for row in record.get("victories", {}).values():
        if battlefield not in ("global", row["battlefield"]) or team not in ("all", row["team"]):
            continue
        if day is None or day_at(row["at"]) == day:
            yield row


def rankers(record: dict, battlefield: str, team: str, day: date | None) -> list[dict]:
    totals = {}
    for row in sorted(victories(record, battlefield=battlefield, team=team, day=day), key=lambda r: r["at"]):
        player_id = row["playerId"]
        score = totals.get(player_id, {}).get("score", 0) + 1
        totals[player_id] = {key: row[key] for key in ("playerId", "username", "country", "avatar")}
        totals[player_id]["score"] = score
    ranked = sorted(totals.values(), key=lambda row: (-row["score"], row["playerId"]))
    previous = None
    for number, row in enumerate(ranked, 1):
        if row["score"] != previous:
            rank, previous = number, row["score"]
        row["rank"] = rank
    return ranked


def record_points(record: dict, player_id: str, now: float) -> dict:
    today = day_at(now)
    points = {"dailyAttackPoint": 0, "dailyDefensePoint": 0, "totalAttackPoint": 0, "totalDefensePoint": 0}
    for row in victories(record):
        if row["playerId"] == player_id:
            side = "AttackPoint" if row["force"] == "attacker" else "DefensePoint"
            points["total" + side] += 1
            if day_at(row["at"]) == today:
                points["daily" + side] += 1
    return points


def my_rank(rows: list[dict], player_id: str) -> dict:
    return next((row for row in rows if row["playerId"] == player_id), {"rank": -1, "score": 0})


def team_situation(record: dict, fields) -> dict:
    counts = {field: {"east": 0, "west": 0} for field in fields}
    totals = {"east": 0, "west": 0}
    for row in victories(record):
        counts[row["battlefield"]][row["team"]] += 1
        totals[row["team"]] += 1

    def advantage(scores):
        return turf_war.EVEN if scores["east"] == scores["west"] else max(scores, key=scores.get)

    battlefields = {}
    for field, scores in counts.items():
        total = sum(scores.values())
        battlefields[field] = {"advantage": advantage(scores), **{side + "Point": score for side, score in scores.items()},
                               **{side: score * 100 / total if total else 0.0 for side, score in scores.items()}}
    return {"global": {"advantage": advantage(totals)}, "battlefields": battlefields}


class LocalTurfRankings:
    def __init__(self, campaign) -> None:
        self.campaign = campaign

    def handle(self, api, params, session) -> dict:
        service = self.campaign.service
        player_id = service._player_id(session)
        if not player_id:
            return service._failure(api, "authentication required")
        try:
            payload = self.query(api, player_id, params)
            return response_shapes.success(api, payload)
        except (KeyError, ValueError) as exc:
            return service._failure(api, str(exc))

    def query(self, api: str, player_id: str, params: dict) -> dict:
        now = self.campaign.clock()
        term = params.get("term")
        closed_term = api == RANKS and term == "last"
        if closed_term:
            closed = self.campaign.last_closed_record(now)
            record = closed[0] if closed else {}
        else:
            record = self.campaign.active_record() or {}
        event = record.get("event")
        battlefield, team = params.get("battlefield"), params.get("team")
        if team not in ("all", "east", "west") or not isinstance(battlefield, str):
            raise ValueError("invalid turfWar ranking team or battlefield")
        if api == TOP and (not event or turf_war_phase(event, now) != "open" or team == "all"
                           or battlefield not in event["plan"]["battlefields"].values()):
            raise ValueError("invalid top-rankers scope for the open battlefield")
        requested_field = battlefield
        if event:
            fields = event["plan"]["battlefields"]
            battlefield = fields.get(battlefield, battlefield)
            if battlefield != "global" and battlefield not in fields.values():
                raise ValueError("invalid turfWar ranking battlefield")
            if not closed_term and turf_war_phase(event, now) != "open":
                record = {}
        daily = api in (DAILY, DAILY_BRIEF)
        today = day_at(now) if daily else None
        if api == TOP:
            top = rankers(record, battlefield, team, None)[:5]
            return {"rankers": {str(i): row for i, row in enumerate(top)}}
        if api in (BRIEF, DAILY_BRIEF):
            mine = my_rank(rankers(record, battlefield, team, today), player_id)
            if daily:
                prior = rankers(record, battlefield, team, today - timedelta(days=1))
            else:
                closed = self.campaign.last_closed_record(now)
                prior = []
                if closed:
                    fields = closed[0]["event"]["plan"]["battlefields"]
                    prior = rankers(closed[0], fields.get(requested_field, requested_field), team, None)
            prior_rank = my_rank(prior, player_id)["rank"]
            return {"brief": {"score": mine["score"], "rank": mine["rank"], "lastRank": prior_rank}}
        if term not in ("current", "last"):
            raise ValueError("term must be current or last")
        if term == "last" and daily:
            today -= timedelta(days=1)
        ranked = rankers(record, battlefield, team, today)
        start = integer(params.get("startIndex"), 0)
        end = integer(params.get("endIndex"), start)
        timestamp = datetime.fromtimestamp(now, timezone.utc).strftime("%Y-%m-%dT%H:%M:%S+0000")
        return {"entries": len(ranked), "myRecord": my_rank(ranked, player_id), "timestamp": timestamp,
                "rankers": {str(i): row for i, row in enumerate(ranked[start:min(start + 100, end + 1)])}}

    def register(self, registry) -> None:
        for api in (TOP, RANKS, DAILY, BRIEF, DAILY_BRIEF):
            registry.register(api, partial(self.handle, api))
