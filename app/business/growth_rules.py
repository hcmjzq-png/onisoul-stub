"""Shared growth policies; bundle fields and local rules are kept distinct.

bundle: Deck{Conflate,Equip}_Conflate reads rank, plays rank-1 and loads
Result_01/02 for ranks 2/3. The client only previews ordinary EXP: original
server odds/multipliers are not in those sources (待验证).
SERVER POLICY: normal/great/super = 80/15/5 percent, EXP = 1/1.5/2.
Pass an integer draw callable for deterministic tests; never accept client odds.
"""
from __future__ import annotations

from secrets import randbelow

from app.business.player_services import integer

POWER_UP_RANKS = ((1, 80, 1.0), (2, 15, 1.5), (3, 5, 2.0))


def power_up_outcome(draw=None, ranks=POWER_UP_RANKS) -> tuple[int, float]:
    if (tuple(row[0] for row in ranks) != (1, 2, 3)
            or sum(integer(row[1], 0, 100) for row in ranks) != 100
            or any(row[2] not in (1.0, 1.5, 2.0) for row in ranks)):
        raise ValueError("invalid server strengthening policy")
    ticket = integer((draw or randbelow)(100), 0, 99)
    for rank, weight, multiplier in ranks:
        if ticket < weight:
            return rank, multiplier
        ticket -= weight
    raise ValueError("invalid server strengthening distribution")


def auxiliary(service, player: dict, potion_id: str, category: str) -> tuple[dict, int]:
    """bundle: DeckConflate uses potion ID, effects[0] adds percentage points.

    Only the installed gradeup 304/305 and inheritskill 605 are supported.
    605 has zero added odds and protects the donor on failure (native callback
    removeCharacterId/useItems). Inventory is keyed by potion.itemID.
    Return a validated consumption plan; caller commits it with the result.
    """
    if potion_id == "empty":
        return {}, 0
    supported = {"gradeup": {"potion0000304", "potion0000305"},
                 "inheritskill": {"potion0000605"}}
    if not isinstance(potion_id, str) or potion_id not in supported[category]:
        raise ValueError("该辅助道具没有已核对的养成规则，请取消后重试。")
    row = service.row("potion", potion_id)
    if (row.get("id") != potion_id or row.get("category") != category
            or row.get("uses") != [] or row.get("range") != []
            or not isinstance(row.get("effects"), list) or len(row["effects"]) != 1):
        raise ValueError("辅助道具原表规则不完整，未消耗道具。")
    bonus = integer(row["effects"][0], 0, 100)
    if category == "inheritskill" and bonus != 0:
        raise ValueError("该继承辅助道具规则尚未验证。")
    code = row.get("itemID")
    item = service.row("item07", code)
    if (item.get("enable") is not True or item.get("category") != "consumable"
            or item.get("parameterId") != potion_id):
        raise ValueError("辅助道具物品关联无效。")
    balance = integer((player.get("items") or {}).get(code, 0))
    if balance < 1:
        raise ValueError("辅助道具不足，未消耗材料。")
    return {code: balance - 1}, bonus
