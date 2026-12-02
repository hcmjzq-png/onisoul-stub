"""Read country-owned active Kokugi for ordinary VS from the settlement transaction."""
from app.business.combat_rules import SkillBattleMode, allows_battle_mode, single_precision
from app.business.player_services import integer

KOKUGI = ("national_kokugi_v1", "active")


def active_levels(service, snapshot: dict | None, country: str, now: float) -> dict[str, int]:
    if snapshot is None:
        return {}
    start = integer(snapshot.get("start"), maximum=2**53 - 1)
    end = integer(snapshot.get("end"), start + 1, 2**53 - 1)
    if not start <= now < end:
        return {}
    countries = snapshot.get("countries")
    if not isinstance(countries, dict):
        raise ValueError("invalid country Kokugi snapshot")
    record = countries.get(country)
    if record is None:
        return {}
    if not isinstance(record, dict) or not isinstance(record.get("kokugiPoint"), dict):
        raise ValueError("invalid country Kokugi record")
    rate = record.get("levelRate")
    if type(rate) not in (int, float) or not 0 < rate <= 2**31 - 1:
        raise ValueError("invalid country Kokugi levelRate")
    rate = single_precision(rate)
    levels = {}
    for code, raw_points in record["kokugiPoint"].items():
        points = integer(raw_points)
        row = service.table("kokugi").get(code)
        if (not points or not row or row.get("valid") != "TRUE" or row.get("type") != "battle"
                or not allows_battle_mode(row, SkillBattleMode.VS)):
            continue
        for level in range(1, integer(row.get("maxLevel"), 1, 5) + 1):
            threshold = service.definition("kokugiLevel", str(level)).get(row["levelUpType"])
            required = int(single_precision(integer(threshold, 1) * rate))
            if required < 1:
                raise ValueError("invalid country Kokugi threshold")
            points -= required
            if points < 0:
                break
            levels[code] = level
    return levels
