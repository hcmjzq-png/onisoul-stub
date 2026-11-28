"""Shared table-backed skill EXP, level caps and evolution for rewards/items."""
from app.business.player_services import integer

# SERVER COMPATIBILITY: installed skillLevel has no hard1/2/3 columns.
# Use its three slowest original curves, in ascending difficulty. Prefer a
# real hard column if a future table version supplies it; unknown types fail.
HARD_CURVE_FALLBACKS = {"hard1": "verySlow", "hard2": "exSlow", "hard3": "superSlow"}


def experience_required(growth: dict, definition: dict) -> int:
    curve = definition.get("levelUpType")
    if curve not in growth:
        curve = HARD_CURVE_FALLBACKS.get(curve, curve)
    return integer(growth.get(curve), 1)


def grow_skill(service, selected: dict, gained: int) -> dict:
    code, level, remaining = selected["id"], integer(selected["level"], 1), integer(selected.get("exp", 0))
    remaining += integer(gained, 0)
    seen = set()
    for _ in range(1024):
        definition = service.table("skill").get(code)
        if not isinstance(definition, dict):
            raise ValueError("skill growth source missing")
        cap = integer(definition.get("changeLevel"), 1)
        if level > cap:
            raise ValueError("invalid saved skill level")
        if level == cap:
            change = definition.get("changeId")
            if change == "none":
                remaining = 0
                break
            if not isinstance(change, str) or change in seen:
                raise ValueError("invalid skill evolution chain")
            seen.add(code)
            code, level = change, 1
            continue
        growth = service.table("skillLevel").get(str(level + 1), {})
        need = experience_required(growth, definition)
        if remaining < need:
            break
        remaining -= need
        level += 1
    else:
        raise ValueError("skill growth exceeds supported chain")
    return dict(id=code, level=float(level), exp=float(remaining))
