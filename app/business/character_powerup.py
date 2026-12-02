"""Ordinary character strengthening through the original PC request/callback.

Preview/callback evidence: DeckConflate_Conflate, ConflateCharacterName and
character{Level,Grade} tables. Rank odds/multipliers are the explicit server
policy in growth_rules, not recovered original-server odds.
Attribute growth and capped EXP policy are documented in character-powerup.md.
"""
from __future__ import annotations

from copy import deepcopy
from functools import partial
import math
import struct

from app.business import character_collection
from app.business.growth_transactions import GrowthTransactions
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER, character_id, character_wire
from app.business.player_services import integer
from app.business.growth_rules import power_up_outcome

API = "deck/powerUpCharacter"
ATTRIBUTES = ("atk", "def", "int")


def single(value: float) -> float:
    """C# preview uses System.Single, including intermediate additions."""
    try:
        result = struct.unpack("<f", struct.pack("<f", value))[0]
    except (OverflowError, struct.error) as exc:
        raise ValueError("强化经验超出范围。") from exc
    if not math.isfinite(result):
        raise ValueError("强化经验超出范围。")
    return result


class CharacterPowerUp(GrowthTransactions):
    def register(self, registry) -> None:
        registry.register(API, self.service._guard(API, partial(self.call, API, self.power_up)))

    def row(self, table: str, key: str) -> dict:
        result = self.table(table).get(key)
        if not isinstance(result, dict):
            raise ValueError(f"no stub response: missing {table} row {key}")
        return result

    def card(self, data: dict) -> tuple[dict, int, int, int]:
        if not isinstance(data, dict) or not isinstance(data.get("baseId"), str):
            raise ValueError("no stub response: invalid saved character")
        source = self.row("character", data.get("baseId"))
        grade = integer(data.get("grade"), 1, 10)
        cap = integer(self.row("characterGrade", str(grade)).get("levelCap"), 1)
        level = integer(data.get("level"), 1, cap)
        self.row("characterLevel", f"{grade}_{level}")
        return source, grade, level, cap

    def power_up(self, player: dict, params: dict) -> dict:
        self.require_player(player)
        if set(params) - {"token", "baseId", "materialIds", "itemId", "operationId"}:
            raise ValueError("强化请求包含未知字段。")
        if params.get("itemId") != "empty":
            raise ValueError("普通强化不使用辅助道具。")
        base = character_id(params.get("baseId"))  # Instance ID, NOT a catalogue ID.
        materials = self.ids(params.get("materialIds"))
        if len(materials) > 8 or base in materials:
            raise ValueError("强化材料须为一至八张不同于主卡的武将。")
        owned, stored = player.get("characters") or {}, player.get("storedCharacters") or {}
        if owned.keys() & stored.keys():
            raise ValueError("no stub response: duplicate character inventory identity")
        if any(key not in owned for key in [base, *materials]):
            # Retried consumed instance IDs fail here, before gold or EXP changes.
            raise ValueError("主卡或材料不在武将栏中，材料可能已被消耗，请刷新武将栏。")
        blocked = self.references(player, "characters") | set(
            (player.get("protectedCards") or {}).get("characters") or [])
        if blocked.intersection(materials):
            raise ValueError("保护中、头像或编队中的武将不能作为强化材料。")

        target = owned[base]
        source, grade, level, cap = self.card(target)
        code = integer(source.get("characterCode"))
        if code in (60000, 60001) or 65536 - code < 10:
            raise ValueError("素材专用卡不能作为强化主卡。")
        if level >= cap:
            raise ValueError("武将已达到当前品阶的等级上限。")
        attribute = source.get("attribute")
        if attribute not in ("oni", "human", "evil"):
            raise ValueError("no stub response: unknown character attribute")
        coefficients = self.table("eventCoef")
        for key in ("power_up_exp_coef", "power_up_cost_coef"):
            # No event scheduler/active-period evidence is available. Do not
            # silently double-apply a campaign coefficient from the preview.
            if (coefficients.get(key) or {}).get("value") != 1:
                raise ValueError("活动强化倍率尚未接入，当前只支持普通强化。")

        points = 0.0
        for key in materials:
            material, material_grade, material_level, _ = self.card(owned[key])
            if material.get("attribute") not in ("oni", "human", "evil"):
                raise ValueError("no stub response: unknown material attribute")
            material_code = integer(material.get("characterCode"))
            if material_code == 60001 or 65536 - material_code < 10:
                raise ValueError("进化或技能专用素材不能用于普通强化。")
            material_row = self.row("characterLevel", f"{material_grade}_{material_level}")
            amount = integer(material_row.get("materialPoint")) + integer(material.get("materialPoint"))
            factor = 1.5 if material.get("attribute") == attribute else 1.0
            points = single(points + single(single(amount) * factor))
        cost_row = self.row("characterLevel", f"{grade}_{level}")
        cost = integer(int(single(integer(cost_row.get("cost")) * len(materials))))
        gold = integer(player["resources"]["gold"].get("amount"))
        if gold < cost:
            raise ValueError("金钱不足，未消耗强化材料。")

        remaining = integer(target.get("exp"))
        next_exp = integer(self.row("characterLevel", f"{grade}_{level + 1}").get("exp"), 1)
        if remaining >= next_exp:
            raise ValueError("no stub response: saved character EXP requires repair")
        rank, multiplier = power_up_outcome()
        gained = integer(int(single(points * multiplier)))
        remaining = integer(remaining + gained)
        upgraded = deepcopy(target)
        additions = dict.fromkeys(ATTRIBUTES, 0)
        old_level = level
        while level < cap:
            row = self.row("characterLevel", f"{grade}_{level + 1}")
            need = integer(row.get("exp"), 1)
            if remaining < need:
                break
            remaining -= need
            level += 1
            for field in ATTRIBUTES:
                additions[field] += integer(row.get(field))
        # A capped character has no next-level EXP bar. Excess is discarded as
        # an explicit local policy, not a recovered original-server rule.
        upgraded.update(level=float(level), exp=float(0 if level == cap else remaining))
        for field in ATTRIBUTES:
            upgraded[field] = float(integer(
                integer(target.get(field), maximum=9007199254740991) + additions[field],
                maximum=9007199254740991))

        # All validation precedes mutation. The existing per-player lock and
        # revision-checked single save commit cost, consumption and growth.
        high = max(integer(player.get(CHARACTER_DEBUG_HIGH_WATER, 0)),
                   *(int(character_id(key)) for key in owned.keys() | stored.keys()))
        character_collection.record(player, (owned[key] for key in materials))
        for key in materials:
            del owned[key]
        owned[base] = upgraded
        player[CHARACTER_DEBUG_HIGH_WATER] = high
        player["resources"]["gold"]["amount"] = gold - cost
        player.setdefault("counters", {})["characterCount"] = len(owned)
        return {"usedIds": {str(index): float(key) for index, key in enumerate(materials)},
                "usedResources": {"gold": float(cost)}, "addExp": float(gained),
                "addLevel": float(level - old_level),
                "addParams": {field: float(value) for field, value in additions.items()},
                "powerUpRank": float(rank), "characterData": character_wire(upgraded)}
