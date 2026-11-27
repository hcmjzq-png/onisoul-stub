"""Main-city base kokudaka; original interpolation, explicit aggregation policy.

Installed completed buildings count during production too. Storage and active
construction do not count. Officer/skill modifiers and subcities are separate,
unimplemented components; this projection never imports an old cached score.
"""
from __future__ import annotations

from app.business.city_production_rules import preview_amount
from app.business.player_services import integer


class KokudakaError(ValueError):
    """Missing source/state must not be presented as a zero score."""


def main_city_kokudaka(player: dict, buildings: dict) -> int:
    records = player.get("buildings", {})
    if not isinstance(records, dict):
        raise KokudakaError("no stub response: invalid building collection for base kokudaka")
    if not isinstance(buildings, dict):
        raise KokudakaError("stub has no assets: building base kokudaka catalogue missing")
    total = 0
    for record in records.values():
        if not isinstance(record, dict):
            raise KokudakaError("no stub response: invalid building record for base kokudaka")
        if record.get("deployedMapKey") != "map001" or record.get("status") == "building":
            continue
        if record.get("status") not in ("none", "waiting", "producing", "dead"):
            raise KokudakaError("no stub response: unsupported building state for base kokudaka")
        code = record.get("buildingTypeId")
        if not isinstance(code, str):
            raise KokudakaError("no stub response: invalid building base kokudaka reference")
        row = buildings.get(code)
        if row is None:
            raise KokudakaError("no stub response: unknown building base kokudaka reference")
        if not isinstance(row, dict) or any(key not in row for key in ("grade", "kokudakaMin", "kokudakaMax")):
            raise KokudakaError("stub has no assets: building base kokudaka definition missing")
        try:
            # This is a base-value projection, independent of x/y or footprints.
            # Malformed coordinates cannot crash a profile read or invent road
            # bonuses; city layout writes validate/repair geometry separately.
            total = integer(total + preview_amount(row["grade"], record.get("level"),
                                                   row["kokudakaMin"], row["kokudakaMax"]))
        except ValueError as exc:
            raise KokudakaError("no stub response: invalid building base kokudaka inputs") from exc
    # Future verified officer/skill/subcity terms belong in separate projections;
    # never mix cached totals or guessed office formulas into this base sum.
    return total
