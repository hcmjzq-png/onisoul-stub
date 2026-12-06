"""Persisted deck wire format; evidence and bootstrap policy: docs/api_schema.md."""
from __future__ import annotations

import copy
import math
from typing import Any

from app.business.card_issuance import CARD_ISSUANCE
from app.business.character_material_rewards import MATERIAL_REWARDS

KINDS = ("attack", "defense", "politic", "quest", "strategy", "siege")
CHARACTER_DEBUG_HIGH_WATER = "localCharacterDebugHighWater"


def character_payload(card: dict) -> dict:
    result = copy.deepcopy(card)
    result.pop(CARD_ISSUANCE, None)
    return result


def character_wire(card: dict) -> dict:
    """PC inheritance windows index exactly three skills, including empty ones.

    CharacterStatus creates an empty Skill from id=empty without reading other
    fields. Keep padding out of the save so it cannot become a learned skill.
    """
    result = character_payload(card)
    skills = result.get("skills") or {}
    result["skills"] = {str(slot): skills.get(str(slot), {"id": "empty"}) for slot in range(3)}
    return result


def character_id(value: Any) -> str:
    if isinstance(value, bool):
        raise ValueError("invalid character id")
    if isinstance(value, str) and value.isascii() and value.isdigit():
        number = int(value)
    elif isinstance(value, int):
        number = value
    elif isinstance(value, float) and math.isfinite(value) and int(value) == value:
        number = int(value)
    else:
        raise ValueError("invalid character id")
    if not 0 < number <= 2147483647:
        raise ValueError("invalid character id")
    return str(number)


def empty_deck() -> dict[str, dict]:
    return {"ids": {}, "tactics": {}, "equip": {}}


def equipment_grade_warning(value: dict, player: dict, load_table) -> dict:
    """Bundle: DeckMake.deckSave reads the first native equipment warning."""
    posts = [(deck["ids"][slot], equip_id)
             for kind in KINDS for deck in value[kind].values()
             for slot, equip_id in deck["equip"].items() if equip_id != "empty"]
    if not posts:
        return {}
    from app.business.player_services import integer

    definitions = load_table("equip")
    for member_id, equip_id in posts:
        equipment = player["equips"][equip_id]
        definition = definitions.get(equipment["baseId"])
        if definition is not None:
            grade = integer(player["characters"][character_id(member_id)]["grade"], 1, 10)
            if grade < integer(definition["equipGrade"], 1, 10):
                return {"equipDeckWarning": {"0": "failedCharacterGrade"}}
    return {}


def equipped_cards(player: dict, deck: dict, definitions: dict) -> dict[str, dict]:
    """Owned, unique equipment on occupied posts, subject to equipGrade.

    Ignore stale equipment slots in old saves without rewriting them. Saving a
    loadout remains strict in validate(); malformed character data still fails.
    """
    # PlayerServices imports this module, so share its parser after module load.
    from app.business.player_services import integer

    ids, equips = deck.get("ids", {}), deck.get("equip", {})
    positions = {str(i) for i in range(5)}
    if not isinstance(ids, dict) or not set(ids) <= positions:
        raise ValueError("invalid deck slots")
    members, seen = {}, set()
    for slot, raw in ids.items():
        if raw == "empty":
            continue
        key = character_id(raw)
        card = player.get("characters", {}).get(key)
        if not isinstance(card, dict) or key in seen:
            raise ValueError("invalid/unowned/duplicate deck member")
        seen.add(key)
        members[slot] = card
    result, seen = {}, set()
    if not isinstance(equips, dict):
        return result
    for slot in sorted(positions):
        raw = equips.get(slot, "empty")
        if slot not in members or raw == "empty":
            continue
        try:
            key = character_id(raw)
        except ValueError:
            continue
        equip = player.get("equips", {}).get(key)
        if not isinstance(equip, dict) or key in seen:
            continue
        definition = definitions.get(equip.get("baseId"))
        if not isinstance(definition, dict):
            continue
        grade = integer(members[slot].get("grade"), 1, 10)
        required = integer(definition.get("equipGrade"), 1, 10)
        if grade >= required:
            result[slot] = equip
            seen.add(key)
    return result


def counts(player: dict, level: dict) -> dict[str, int]:
    bits = int(player.get("unlockBits") or 0)
    return {"attack": max(1, int(level.get("attackDeckCount") or 1)), "defense": 1,
            "politic": 3 if bits & 0x04000000 else 2 if bits & 0x01000000 else 1,
            "quest": 1, "strategy": 2, "siege": 2}


def initialize(player: dict, level: dict, equipment: dict, items: dict) -> dict:
    """Fill absent structures only; never replace a player's saved formation."""
    stored = copy.deepcopy(player.get("decks") or {})
    characters = player.get("characters") or {}
    # Do not persist an empty bootstrap before createPlayer installs its characters.
    if not characters:
        return stored
    by_base = {row["baseId"]: key for key, row in characters.items() if "baseId" in row}
    for kind, count in counts(player, level).items():
        group = stored.setdefault(kind, {})
        for index in range(count):
            if str(index) in group:
                continue
            deck = empty_deck()
            if index == 0 and kind in ("attack", "defense", "quest"):
                for item in equipment.get(kind + "Characters") or []:
                    key = by_base.get((items.get(item) or {}).get("parameterId"))
                    if key and len(deck["ids"]) < 5:
                        # Attack/defense/quest mark their last character post as leader.
                        position = (4, 0, 1, 2, 3)[len(deck["ids"])]
                        deck["ids"][str(position)] = float(key)
            group[str(index)] = deck
    if "avatar" not in stored:
        quest = stored["quest"]["0"]["ids"]
        first = next((v for v in quest.values() if v != "empty"), next(iter(characters)))
        stored["avatar"] = {"id": float(character_id(first)), "grade": 1.0}
    return stored


def validate(value: Any, player: dict, level: dict) -> dict:
    if not isinstance(value, dict) or set(value) != set(KINDS) | {"avatar"}:
        raise ValueError("decks must contain avatar and all six deck groups")
    avatar = value["avatar"]
    if not isinstance(avatar, dict) or set(avatar) != {"id", "grade"}:
        raise ValueError("invalid avatar")
    avatar_id = character_id(avatar["id"])
    if avatar_id not in player["characters"] or type(avatar["grade"]) not in (int, float) or avatar["grade"] != 1:
        raise ValueError("avatar must be an owned character with display grade 1")
    result = {"avatar": {"id": float(avatar_id), "grade": 1.0}}
    for kind, count in counts(player, level).items():
        group = value[kind]
        expected = {str(i) for i in range(count)}
        if not isinstance(group, dict):
            raise ValueError(f"invalid {kind} deck indexes")
        if set(group) != expected:
            # A local debug level-up can unlock attack pages while the PC still
            # caches its old level. Keep only omitted, empty suffix pages; never
            # drop an owned formation or accept sparse/out-of-range indexes.
            if (kind != "attack" or not 0 < len(group) < count
                    or set(group) != {str(i) for i in range(len(group))}):
                raise ValueError(f"invalid {kind} deck indexes")
            group = copy.deepcopy(group)
            stored = (player.get("decks") or {}).get(kind) or {}
            for index in expected - group.keys():
                missing = stored.get(index, empty_deck())
                if (not isinstance(missing, dict) or set(missing) != {"ids", "equip", "tactics"}
                        or any(not isinstance(slots, dict) or any(raw != "empty" for raw in slots.values())
                               for slots in missing.values())):
                    raise ValueError(f"invalid {kind} deck indexes")
                group[index] = copy.deepcopy(missing)
        result[kind] = {}
        for index, deck in group.items():
            if not isinstance(deck, dict) or set(deck) != {"ids", "equip", "tactics"}:
                raise ValueError(f"invalid {kind} deck")
            clean = empty_deck()
            for field, inventory in (("ids", "characters"), ("equip", "equips"), ("tactics", "tactics")):
                slots = deck[field]
                owned = player.get(inventory) or {}
                if not isinstance(slots, dict) or any(k not in {str(i) for i in range(5)} for k in slots):
                    raise ValueError(f"invalid {field} slots")
                if kind == "defense" and field == "tactics" and any(
                        slot != "0" and raw != "empty" for slot, raw in slots.items()):
                    raise ValueError("defense uses one shared tactic in slot 0")
                seen = set()
                for slot, raw in slots.items():
                    if raw == "empty":
                        clean[field][slot] = "empty"
                        continue
                    key = character_id(raw) if field in ("ids", "equip") else str(raw)
                    if key not in owned:
                        raise ValueError(f"{field} contains an unowned card")
                    if field == "ids" and isinstance(owned[key], dict) and owned[key].get("baseId") in MATERIAL_REWARDS:
                        raise ValueError("inheritance material cannot join a deck")
                    if field in ("ids", "equip") and key in seen:
                        raise ValueError(f"duplicate {field} within a deck")
                    seen.add(key)
                    clean[field][slot] = float(key) if field == "ids" else key
            if any(raw != "empty" and clean["ids"].get(slot, "empty") == "empty"
                   for slot, raw in clean["equip"].items()):
                raise ValueError("empty character slot cannot carry equipment")
            result[kind][index] = clean
    return result
