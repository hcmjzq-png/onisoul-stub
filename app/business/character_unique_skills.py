"""Load server-only research exclusions and explicit special-slot approvals."""
from __future__ import annotations

from functools import lru_cache
from hashlib import sha256
import json
from math import isfinite
from pathlib import Path
import re

from app.business.card_issuance import APPROVAL_CHANNELS, GUARANTEED_CHANNELS, CardChannel

CONFIG_PATH = Path(__file__).with_name("character_unique_skills.json")
CATALOG_PATH = Path(__file__).with_name("character_unique_skills_catalog.json")
SLOT_NAMES = {2: "g2", 4: "g4", 6: "g6"}
CARD_ID = re.compile(r"chara\d_\d{5}_\d{2}")
SKILL_ID = re.compile(r"skill\d_\d{5}_\d{2}")
ITEM_ID = re.compile(r"item01_\d{7}")

CATALOG_CHANNELS = {
    "booster_pack": CardChannel.PAID_PACK,
    "premium_soul_lottery": CardChannel.PREMIUM_SOUL,
    "raid_relic": CardChannel.RAID,
    "raid_ranking": CardChannel.RAID_RANKING,
    "dream_completion": CardChannel.DREAM,
    "dream_gold_chest": CardChannel.DREAM,
    "dream_relic": CardChannel.DREAM,
    "dream_relic_exchange": CardChannel.DREAM,
    "giant_raid_rank": CardChannel.GIGANTIC,
    "giant_raid_reward": CardChannel.GIGANTIC,
    "event_clear": CardChannel.EVENT,
    "event_progress": CardChannel.EVENT,
    "event_relic": CardChannel.EVENT,
    "event_relic_exchange": CardChannel.EVENT,
    "battle_ranking": CardChannel.EVENT,
    "booster_bonus_event": CardChannel.PERK,
    "invitation_reward": CardChannel.PERK,
    "referral_reward": CardChannel.PERK,
    "login_bonus": CardChannel.PERK,
    "login_reward": CardChannel.PERK,
    "serial_code_bonus": CardChannel.PERK,
    "serial_reward": CardChannel.PERK,
    "step_up_bonus": CardChannel.STEP_BONUS,
}


def catalog_reference(region: str, kind: str, scope: str, date: str) -> str:
    parts = json.dumps([region, kind, scope, date], ensure_ascii=False, separators=(",", ":"))
    return "catalog75:" + sha256(parts.encode("utf-8")).hexdigest()[:24]


CLASSIC_REFERENCE = catalog_reference("JP", "booster_pack", "日服 天下布武‧壹 BP｜FC2 武将技表", "2013-03-08")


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
    _validate_blocklist(config.get("research_blocklist", []))
    approvals(config)
    return config


def _validate_blocklist(blocked: list) -> None:
    if (not isinstance(blocked, list)
            or any(not isinstance(code, str) or not SKILL_ID.fullmatch(code) for code in blocked)
            or len(set(blocked)) != len(blocked)):
        raise ValueError("invalid researched skill blocklist")


def approvals(config: dict) -> dict:
    """Index exact source/card/slot approvals, never the historical input directly."""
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
                or not CARD_ID.fullmatch(card)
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
                    or not SKILL_ID.fullmatch(item["skill_id"])
                    or item["skill_id"] in used or not _number(item.get("weight"))):
                raise ValueError("invalid or duplicate approved skill ID/weight")
            used.add(item["skill_id"])
        result[key] = row
    if "catalog_sync" in config:
        for key, rule in catalog_approvals(config["catalog_sync"]).items():
            if key in result:
                raise ValueError("catalog approval duplicates a manual approval")
            result[key] = rule
    return result


def catalog_approvals(sync: dict) -> dict:
    if (not isinstance(sync, dict) or sync.get("schema_version") != 1 or sync.get("source") != "compat"
            or not isinstance(sync.get("scopes"), dict)):
        raise ValueError("invalid generated catalog approvals")
    chance = sync.get("chance")
    if not _number(chance, probability=True) or chance == 0:
        raise ValueError("invalid catalog compatibility probability")
    _validate_blocklist(sync.get("research_blocklist"))
    result = {}
    for reference, entry in sync["scopes"].items():
        if not isinstance(entry, dict):
            raise ValueError("invalid generated catalog source")
        region, kind, scope, date = (entry.get(field) for field in ("region", "kind", "scope", "date"))
        if (not all(isinstance(part, str) and part for part in (region, kind, scope, date))
                or region not in ("CN", "JP", "TW") or kind not in CATALOG_CHANNELS
                or reference != catalog_reference(region, kind, scope, date)
                or entry.get("channel") != CATALOG_CHANNELS[kind]
                or not isinstance(entry.get("cards"), dict) or not entry["cards"]):
            raise ValueError("invalid generated catalog source")
        for card, slots in entry["cards"].items():
            if not isinstance(card, str) or not CARD_ID.fullmatch(card) or not isinstance(slots, dict) or not slots:
                raise ValueError("invalid generated catalog card")
            used = set()
            for slot, codes in slots.items():
                if (slot not in SLOT_NAMES.values() or not isinstance(codes, list) or not codes
                        or any(not isinstance(code, str) or not SKILL_ID.fullmatch(code) for code in codes)
                        or len(used | set(codes)) != len(used) + len(codes)):
                    raise ValueError("invalid or conflicting generated catalog slot")
                result[entry["channel"], reference, card, slot] = {
                    "mode": "chance", "chance": chance, "source": "compat",
                    "pool": [{"skill_id": code, "weight": 1} for code in codes],
                }
                used.update(codes)
    classic = sync.get("local_classic_items")
    approved_cards = sync["scopes"].get(CLASSIC_REFERENCE, {}).get("cards", {})
    if (not isinstance(classic, dict) or not classic or not classic.keys() <= approved_cards.keys()
            or any(not isinstance(item, str) or not re.fullmatch(r"item01_\d{7}", item) for item in classic.values())
            or len(set(classic.values())) != len(classic)):
        raise ValueError("invalid local classic prize whitelist")
    validate_materials(sync.get("inheritance_materials", {}))
    return result


def validate_materials(materials: dict) -> None:
    if not isinstance(materials, dict):
        raise ValueError("invalid inheritance material configuration")
    items = set()
    for card, entry in materials.items():
        if (not CARD_ID.fullmatch(card) or not isinstance(entry, dict)
                or not isinstance(entry.get("item_id"), str)
                or not ITEM_ID.fullmatch(entry["item_id"]) or entry["item_id"] in items
                or type(entry.get("preset")) is not bool):
            raise ValueError("invalid inheritance material identity")
        items.add(entry["item_id"])
        candidates = entry.get("candidates")
        if (not isinstance(candidates, dict) or not candidates
                or any(not SKILL_ID.fullmatch(code) or not isinstance(slots, list) or not slots
                       or any(slot not in SLOT_NAMES.values() for slot in slots)
                       or len(set(slots)) != len(slots) or (entry["preset"] and len(slots) != 1)
                       for code, slots in candidates.items())):
            raise ValueError("invalid inheritance material candidates")


@lru_cache(maxsize=1)
def load_config() -> dict:
    config = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    config["catalog_sync"] = json.loads(CATALOG_PATH.read_text(encoding="utf-8"))
    return validate_config(config)
