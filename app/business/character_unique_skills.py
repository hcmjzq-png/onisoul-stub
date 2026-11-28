"""Load server-only research exclusions and explicit special-slot approvals."""
from __future__ import annotations

from functools import lru_cache
import json
from math import isfinite
from pathlib import Path
import re

from app.business.card_issuance import APPROVAL_CHANNELS, GUARANTEED_CHANNELS

CONFIG_PATH = Path(__file__).with_name("character_unique_skills.json")
SLOT_NAMES = {2: "g2", 4: "g4", 6: "g6"}


def _number(value: object, *, probability: bool = False) -> bool:
    return (type(value) in (int, float) and isfinite(value)
            and (0 <= value < 1 if probability else value > 0))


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
        # Keep one skill ID in at most one configured slot per character.
        used = set()
        for rule in slots.values():
            if not isinstance(rule, dict) or rule.get("mode") != "chance":
                raise ValueError("invalid unique skill mode")
            if not _number(rule.get("chance"), probability=True):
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
    blocked = config.get("research_blocklist", [])
    if (not isinstance(blocked, list)
            or any(not isinstance(code, str) or not re.fullmatch(r"skill\d_\d{5}_\d{2}", code) for code in blocked)
            or len(set(blocked)) != len(blocked)):
        raise ValueError("invalid researched skill blocklist")
    approvals(config)
    return config


def approvals(config: dict) -> dict:
    """Only these operational rows may open a special slot; catalog rows cannot."""
    rows = config.get("approved_issuance", [])
    if not isinstance(rows, list):
        raise ValueError("invalid approved card issuance configuration")
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("invalid approved card issuance row")
        channel, reference, card, slot = (row.get(field) for field in ("channel", "reference", "card_id", "slot"))
        key = channel, reference, card, slot
        if (not all(isinstance(part, str) for part in key) or channel not in APPROVAL_CHANNELS
                or not re.fullmatch(r"[A-Za-z0-9_.:/-]{1,200}", reference)
                or not re.fullmatch(r"chara\d_\d{5}_\d{2}", card)
                or slot not in SLOT_NAMES.values() or key in result):
            raise ValueError("invalid or duplicate approved card issuance scope")
        mode, chance = row.get("mode"), row.get("chance")
        if mode == "guaranteed":
            if channel not in GUARANTEED_CHANNELS or type(chance) not in (float, int) or chance != 1:
                raise ValueError("skill guarantee requires an explicit perk or step bonus")
        elif mode != "chance" or not _number(chance, probability=True):
            raise ValueError("invalid approved card skill probability")
        pool = row.get("pool")
        if not isinstance(pool, list) or not pool:
            raise ValueError("empty approved card skill pool")
        used = set()
        for item in pool:
            if (not isinstance(item, dict) or not isinstance(item.get("skill_id"), str)
                    or not re.fullmatch(r"skill\d_\d{5}_\d{2}", item["skill_id"])
                    or item["skill_id"] in used or not _number(item.get("weight"))):
                raise ValueError("invalid or duplicate approved skill ID/weight")
            used.add(item["skill_id"])
        result[key] = row
    return result


@lru_cache(maxsize=1)
def load_config() -> dict:
    return validate_config(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
