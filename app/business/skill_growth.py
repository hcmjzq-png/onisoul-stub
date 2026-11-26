"""Shared table-backed skill EXP, level caps and evolution for rewards/items."""
from app.business.player_services import integer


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
        need = integer(growth.get(definition.get("levelUpType")), 1)
        if remaining < need:
            break
        remaining -= need
        level += 1
    else:
        raise ValueError("skill growth exceeds supported chain")
    return dict(id=code, level=float(level), exp=float(remaining))
