"""Ordinary VS reward settlement and the original PC result projection."""
from app.business.combat_rules import POSITIONS
from app.business.decks import character_id
from app.business.player_services import integer
from app.business.skill_growth import experience_required, grow_skill_with_steps

GOLD = "item11_0000101"
PLAYER_EXP = "item11_0000501"
SKILL_EXP = "item11_0000601"


def apply_vs_rewards(service, player: dict, deck_index: int, feed: dict, ratios: dict[str, int]) -> None:
    # The original selector is unknown. This local policy takes only fixed
    # parameter slots from the identified rows, leaving all drops alone.
    won = feed["log"]["winner"] == "attacker"
    rows = service.table("reward02_battle")
    exp_row = f"reward02_01_{min(integer(player['entity']['level'], 1), 20):05}"
    gold = fixed_amount(rows, "reward02_02_00001_01", GOLD, 9) if won else 0
    player_exp = fixed_amount(rows, exp_row, PLAYER_EXP, 8) if won else 0
    skill_exp = fixed_amount(rows, exp_row, SKILL_EXP, 7)
    gold = integer(gold * (100 + ratios.get("gold", 0)) // 100)
    skill_exp = integer(skill_exp * (100 + ratios.get("skillExp", 0)) // 100)

    gold_box = player["resources"]["gold"]
    balance, capacity = integer(gold_box["amount"]), integer(gold_box["maxAmount"], -1)
    gold = min(gold, max(0, (capacity if capacity >= 0 else 2**31 - 1) - balance))
    gold_box["amount"] = integer(balance + gold)
    entity = player["entity"]
    if player_exp:
        entity["exp"] = integer(integer(entity.get("exp", 0)) + player_exp)
    # The native renderer first sets the post-cost resource snapshot, then
    # applies payment locally. Send actual credited amounts and the skill bars.
    feed["result"]["payment"] = {item: amount for item, amount in (
        (GOLD, gold), (PLAYER_EXP, player_exp), (SKILL_EXP, skill_exp if won else 0)) if amount}
    feed["result"]["skill"] = grow_attacking_skills(service, player, deck_index, skill_exp)


def fixed_amount(rows: dict, code: str, item: str, slot: int) -> int:
    row = rows.get(code) or {}
    amount = row.get(f"count{slot}min")
    if row.get(f"itemId{slot}") != item or amount != row.get(f"count{slot}max"):
        raise ValueError(f"stub has no assets: missing fixed VS reward {code} slot {slot}")
    return integer(amount, 1)


def grow_attacking_skills(service, player: dict, index: int, amount: int) -> dict:
    ids = player["decks"]["attack"][str(index)]["ids"]
    wire = {order: {"1": {}} for order in POSITIONS}
    changed = False
    for slot, order in enumerate(POSITIONS):
        instance = ids.get(str(slot), "empty")
        if instance == "empty":
            continue
        card = player["characters"][character_id(instance)]
        for skill_slot in map(str, range(3)):
            skill = card.get("skills", {}).get(skill_slot)
            if (not skill or skill.get("id") in (None, "", "none", "empty")
                    or skill.get("learning", 99) > card["grade"]):
                continue
            if skill["id"] not in service.table("skill"):
                continue  # A retired skill in a historical save cannot gain experience.
            previous_ratio = skill_ratio(service, skill)
            grown, steps = grow_skill_with_steps(service, skill, amount)
            after_ratio = skill_ratio(service, grown)
            # The PC animates steps*100 + ratio. Reaching the terminal level
            # should fill the last bar once, with no extra level-up event.
            if steps and after_ratio == 100:
                after_ratio = 0
            wire[order][str(int(skill_slot) + 1)] = dict(
                prevRatio=previous_ratio, afterRatio=after_ratio, levelUpCount=steps,
                changeId=grown["id"] if skill["id"] != grown["id"] else "none")
            skill.update(grown)
            changed = True
    # Result.Skill.setup compacts empty positions before indexing the bars.
    return wire if changed else {}


def skill_ratio(service, skill: dict) -> int:
    definition = service.definition("skill", skill["id"])
    level = integer(skill["level"], 1)
    if level >= integer(definition.get("changeLevel"), 1):
        return 100
    growth = service.definition("skillLevel", str(level + 1))
    return min(99, integer(skill.get("exp", 0)) * 100 // experience_required(growth, definition))
