"""Load the extensible, curated SERVER configuration (not a client table).

Names/IDs come from the installed tables. Character associations, slots and
odds are curated_table_compat policy, 待验证 against original acquisition data.
Invalid configured references fail issuance before a reward can be committed.
"""
from __future__ import annotations

from functools import lru_cache
import json
from math import isfinite
from pathlib import Path

CONFIG_PATH = Path(__file__).with_name("character_unique_skills.json")
SLOT_NAMES = {2: "g2", 4: "g4", 6: "g6"}


def _number(value: object, *, probability: bool = False) -> bool:
    return (type(value) in (int, float) and isfinite(value)
            and (0 <= value <= 1 if probability else value > 0))


def validate_config(config: dict) -> dict:
    if config.get("schema_version") != 1 or not isinstance(config.get("characters"), dict):
        raise ValueError("invalid character unique skill configuration")
    for character, entry in config["characters"].items():
        if (not isinstance(character, str) or not isinstance(entry, dict)
                or not all(isinstance(entry.get(key), str) and entry[key].strip()
                           for key in ("character_name", "source", "note"))):
            raise ValueError("invalid unique skill character metadata")
        slots = entry.get("slots")
        if not isinstance(slots, dict) or not slots or slots.keys() - set(SLOT_NAMES.values()):
            raise ValueError("invalid unique skill slots")
        # Disjoint configured pools prevent an earlier roll stealing a later
        # guaranteed skill, while issuance excludes all these IDs from fallback.
        used = set()
        for rule in slots.values():
            if not isinstance(rule, dict) or rule.get("mode") not in ("guaranteed", "chance"):
                raise ValueError("invalid unique skill mode")
            if rule["mode"] == "chance" and not _number(rule.get("chance"), probability=True):
                raise ValueError("invalid unique skill probability")
            pool = rule.get("pool")
            if not isinstance(pool, list) or not pool:
                raise ValueError("empty unique skill pool")
            for skill in pool:
                if (not isinstance(skill, dict) or not isinstance(skill.get("skill_id"), str)
                        or skill["skill_id"] in used or not _number(skill.get("weight"))
                        or not all(isinstance(skill.get(key), str) and skill[key].strip()
                                   for key in ("skill_name", "source", "note"))):
                    raise ValueError("invalid or duplicate unique skill entry")
                used.add(skill["skill_id"])
    return config


@lru_cache(maxsize=1)
def load_config() -> dict:
    return validate_config(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))


def character_config(source: dict, config: dict) -> dict:
    # Exact version IDs only; never infer shared acquisition from name/code.
    return config["characters"].get(source.get("id")) or {}
