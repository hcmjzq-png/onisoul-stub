"""Audited, repository-contained original tables; no machine-local paths.

Raw current/next files retain their original bytes. Only the 16 event award
rows are frozen into an event. Supporting rows retain original values, including
the four retired character items' enable=False (reward-only policy lives in
RewardDelivery, never in the source tables).
"""
from copy import deepcopy
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path

from app.minijson import parse_json_document

DATA = Path(__file__).with_name("gigantic_data")
CATEGORIES = {"contribution": ("giganticRaidBoss_personal", 11),
              "maxDamage": ("maxDamageInGiganticRaidBoss_personal", 5)}


@lru_cache(maxsize=1)
def _tables() -> dict:
    manifest = json.loads((DATA / "manifest.json").read_text(encoding="utf-8"))
    tables = {}
    for record in manifest["files"]:
        raw = (DATA / record["file"]).read_bytes()
        if hashlib.sha256(raw).hexdigest() != record["sha256"]:
            raise ValueError("gigantic original table checksum mismatch: " + record["file"])
        tables.update(parse_json_document(raw))
    return tables


def original_table(name: str) -> dict:
    return deepcopy(_tables().get(name, {}))


def freeze_tables() -> dict:
    version = os.environ.get("ONISOUL_GIGANTIC_RANKING_VERSION", "current")
    if version not in ("current", "next"):
        raise ValueError("gigantic ranking version must be current or next")
    name = "reward08_ranking_" + version
    pool, rules = original_table(name), original_table("ranking_reward")
    selected, tiers = {}, {}
    for category, (prefix, count) in CATEGORIES.items():
        tiers[category] = []
        for index in range(1, count + 1):
            row = rules[prefix + "_" + str(index)]
            selected[row["reward"]] = pool[row["reward"]]
            tiers[category].append(row)
    frozen = dict(version=version, rewards=selected, tiers=tiers,
                  gains=original_table("giganticRaidBossCountryRank"))
    frozen["sha256"] = hashlib.sha256(json.dumps(frozen, sort_keys=True,
        separators=(",", ":")).encode()).hexdigest()
    return frozen


def fixed_reward(row: dict) -> dict[str, int]:
    """All 11+5 original award slots are independent, fixed 100% quantities."""
    from app.business.player_services import integer

    result = {}
    for index in range(1, 11):
        code = row.get(f"itemId{index}")
        if code in (None, "", "none"):
            continue
        if (row.get(f"group{index}"), row.get(f"ratio{index}min"), row.get(f"ratio{index}max")) != ("none", 100, 100):
            raise ValueError("unsupported gigantic ranking reward slot")
        amount = integer(row[f"count{index}min"], 1)
        if amount != row[f"count{index}max"]:
            raise ValueError("nonfixed gigantic ranking reward slot")
        result[code] = integer(result.get(code, 0) + amount, 1)
    if not result:
        raise ValueError("empty gigantic ranking reward")
    return result


def gain_percent(event: dict, rank: int) -> int:
    gains = event.get("rewardTables", {}).get("gains")
    if gains is None:
        gains = original_table("giganticRaidBossCountryRank")
    return gains.get("rank_" + str(rank), {}).get("gain", 0)
