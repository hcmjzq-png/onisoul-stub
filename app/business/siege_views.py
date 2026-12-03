"""Native Siege wire projections over the local campaign state."""
from copy import deepcopy
from datetime import datetime, timezone

from app.business.decks import character_id
from app.business.player_services import integer

SPOTS = ("1", "2", "3")
SIDES = ("attacker", "defender")
RESOURCES = ("gold", "wood", "food", "iron")


def advantage(attack: int, defense: int) -> str:
    if attack == defense:
        return "even"
    return "attacker" if attack > defense else "defender"


def pairing(campaign: dict, country: str) -> tuple[dict, str]:
    for group in campaign["groups"]:
        for role in SIDES:
            if country in group[role]:
                return group, role
    raise ValueError("当前国家没有攻城对阵。")


def wire_pair(group: dict) -> dict:
    return {side: {str(i): country for i, country in enumerate(group[side])} for side in SIDES}


def field_scores(campaign: dict, group: dict) -> dict:
    return campaign["fields"][group["defender"][0]]


def stage_winners(campaign: dict, group: dict, now: float) -> dict:
    fields = field_scores(campaign, group)
    winner = advantage(*(sum(row[side] for row in fields.values()) for side in SIDES))
    return {"day0": winner if now >= campaign["end"] and winner != "even" else "none",
            "day1": "none", "day2": "none"}


def summary(campaign: dict, group: dict, role: str, joined: bool, now: float) -> dict:
    return dict(day=0, stage=0, isEntry=joined, role=role,
                winner=stage_winners(campaign, group, now), **wire_pair(group))


def ranking(campaign: dict, role: str) -> list[dict]:
    members = (m for m in campaign["members"].values() if m["score"] > 0
               and (role == "all" or m["role"] == role))
    ordered = sorted(members, key=lambda m: (-m["score"], m["playerId"]))
    return [dict(rank=i, score=m["score"], name=m["username"],
                 username=m["username"], countryId=m["country"], country=m["country"],
                 playerId=m["playerId"], level=m["level"])
            for i, m in enumerate(ordered, 1)]


def situation(campaign: dict, group: dict, now: float) -> dict:
    spots = {}
    for spot, row in field_scores(campaign, group).items():
        a, d = (row[side] for side in SIDES)
        share = a * 100 // (a + d) if a + d else 50
        spots[spot] = dict(attackerScore=a, defenderScore=d, attacker=share, defender=100 - share,
                           advantage=advantage(a, d))
    return dict(stage=0, day=0, todayEndTime=campaign["end"], lastDayEndTime=campaign["end"],
                now=int(now), spots=spots)


def charge(member: dict) -> dict:
    current = member.get("charge") or {}
    power, wins = current.get("power", 0), current.get("wins", 0)
    return dict(spot=int(current.get("spot", -1)), power=power, nextPower=power + bool(current),
                level=min(2, wins), consecutiveWinCount=wins)


def card_row(card: dict, entity: dict, rank: str) -> dict:
    return dict(playerId=entity["playerId"], username=entity["username"], rank=rank,
                **{k: card[k] for k in ("baseId", "grade", "level", "atk", "def", "int")})


def preview(player: dict, index: int) -> dict:
    deck = player["decks"]["siege"][str(index)]
    result = {}
    for slot, raw in deck["ids"].items():
        if raw != "empty":
            result[slot] = card_row(player["characters"][character_id(raw)], player["entity"],
                                    player.get("countryRankId") or "none")
    result.update({part: deepcopy(deck.get(part, {})) for part in ("equip", "tactics")})
    return result


def self_deck(player: dict, index: int) -> dict:
    # Siege deck editor stores the leader in slot 0. The native status screen
    # reserves visual slot 4 for that same leader (vsSetting_Siege:432-470).
    source = preview(player, index)
    visual = {str((int(key) - 1) % 5): row for key, row in source.items() if key.isdigit()}
    for part in ("equip", "tactics"):
        visual[part] = {str((int(key) - 1) % 5): value for key, value in source[part].items()}
    return visual


def cost(table: dict, player: dict, index: int) -> dict:
    leader = preview(player, index).get("0")
    if leader is None:
        return {}
    grade, level = leader["grade"], leader["level"]
    rows = [row for row in table.values() if row["category"] == 3 and row["index"] == grade
            and row["range"][0] <= level and (row["range"][1] < 0 or level < row["range"][1])]
    if len(rows) != 1:
        raise ValueError("stub has no assets: missing or ambiguous Siege battleCost")
    return {key: integer(rows[0][key]) for key in RESOURCES}


def result_log(campaign: dict, group: dict, member: dict, now: float) -> dict:
    place = next((row["rank"] for row in ranking(campaign, "all")
                  if row["playerId"] == member["playerId"]), -1)
    return dict(schedule=dict(open=campaign["start"], close=campaign["end"]),
                record=dict(rank=place, globalTotalScore=str(member["score"])),
                winner=stage_winners(campaign, group, now), role=member["role"], **wire_pair(group))
