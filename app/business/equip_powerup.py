"""Ordinary PC equipment strengthening; limits: docs/analysis/equip-powerup.md.

Cost, material EXP and level thresholds are original-client/table evidence.
The rate-based stat curve is an explicit local policy, not recovered server code.
"""
from __future__ import annotations

from copy import deepcopy
from fractions import Fraction
from functools import partial

from app.business.character_powerup import CharacterPowerUp, single
from app.business.item_delivery import EQUIP_HIGH_WATER
from app.business.decks import character_id
from app.business.player_services import integer
from app.business.growth_rules import power_up_outcome

API = "deck/powerUpEquip"
GROWTH = "equipStrengtheningV1"  # Internal anchor, never an HTTP field.
STATS = ("atk", "def", "int")
MAX_STAT = 9007199254740991


class EquipPowerUp(CharacterPowerUp):
    def register(self, registry) -> None:
        registry.register(API, self.service._guard(API, partial(self.call, API, self.power_up)))

    def card(self, data: dict) -> tuple[dict, int, int, int]:
        if not isinstance(data, dict) or not isinstance(data.get("baseId"), str):
            raise ValueError("no stub response: invalid saved equipment")
        row = self.row("equip", data["baseId"])
        grade = integer(data.get("grade"), 1, 10)
        cap = integer(self.row("equipGrade", str(grade)).get("levelCap"), 1)
        level = integer(data.get("level"), 1, cap)
        self.row("equipLevel", f"{grade}_{level}")
        return row, grade, level, cap

    @staticmethod
    def attributes(target: dict, source: dict, anchor: dict | None, grade: int,
                   level: int, new_level: int) -> tuple[dict, dict]:
        rate = source.get("growRate")
        if type(rate) not in (int, float):
            raise ValueError("no stub response: missing equipment growth rate")
        rate = Fraction(str(rate))
        if rate < 0:
            raise ValueError("no stub response: invalid equipment growth rate")
        totals = {stat: integer(target.get(stat), maximum=MAX_STAT) for stat in STATS}
        adds = {stat: integer(target.get(stat + "Add"), maximum=MAX_STAT) for stat in STATS}
        if any(totals[stat] < adds[stat] for stat in STATS):
            raise ValueError("no stub response: inconsistent equipment totals/Add")
        if anchor is None:
            anchor = {"baseId": target["baseId"], "grade": grade, "level": level,
                      "stats": {stat: totals[stat] - adds[stat] for stat in STATS}}
        if (not isinstance(anchor, dict) or anchor.get("baseId") != target["baseId"]
                or anchor.get("grade") != grade or not isinstance(anchor.get("stats"), dict)):
            raise ValueError("no stub response: equipment growth anchor needs repair")
        start = integer(anchor.get("level"), 1, level)
        denominator = 100 + rate * (start - 1)
        updated = {}
        for stat in STATS:
            initial = integer(anchor["stats"].get(stat), maximum=MAX_STAT)
            expected = initial * (100 + rate * (level - 1)) // denominator
            if expected + adds[stat] != totals[stat]:
                raise ValueError("no stub response: equipment changed outside its growth anchor")
            updated[stat] = float(integer(
                initial * (100 + rate * (new_level - 1)) // denominator + adds[stat],
                maximum=MAX_STAT))
        # Keeping the first owned-state anchor prevents split/batch rounding drift
        # and preserves existing rolled values, grade bonuses and doping additions.
        return updated, deepcopy(anchor)

    def power_up(self, player: dict, params: dict) -> dict:
        self.require_player(player)
        if set(params) - {"token", "baseId", "materialIds", "itemId", "operationId"}:
            raise ValueError("武具强化请求包含未知字段。")
        if params.get("itemId") != "empty":
            raise ValueError("普通武具强化不使用辅助道具。")
        base, materials = character_id(params.get("baseId")), self.ids(params.get("materialIds"))
        if len(materials) > 8 or base in materials:
            raise ValueError("武具强化材料须为一至八件不同于主武具的装备。")
        owned = player.get("equips") or {}
        if any(key not in owned for key in [base, *materials]):
            raise ValueError("主武具或材料不在装备栏中，材料可能已消耗，请刷新。")
        blocked = self.references(player, "equips") | set((player.get("protectedCards") or {}).get("equips") or [])
        if blocked.intersection(materials):
            raise ValueError("保护或编队中的装备不能作为强化材料。")
        target = owned[base]
        source, grade, level, cap = self.card(target)
        code = integer(source.get("equipCode"))
        if code == 60000 or 65536 - code < 10:
            raise ValueError("素材专用武具不能作为普通强化主武具。")
        if level >= cap:
            raise ValueError("武具已达到当前品阶等级上限。")
        coefficients = self.table("eventCoef")
        # The actual PC preview reads the common keys, not equip_power_up_cost_coef.
        for key in ("power_up_exp_coef", "power_up_cost_coef"):
            if (coefficients.get(key) or {}).get("value") != 1:
                raise ValueError("活动武具强化倍率尚未接入，当前只支持普通强化。")
        points = 0.0
        for key in materials:
            material, food_grade, food_level, _ = self.card(owned[key])
            if 65536 - integer(material.get("equipCode")) < 10:
                raise ValueError("进化专用武具不能作为普通强化材料。")
            row = self.row("equipLevel", f"{food_grade}_{food_level}")
            amount = integer(row.get("materialPoint")) + integer(material.get("materialPoint"))
            points = single(points + single(amount))  # No character faction bonus.
        cost = integer(int(single(integer(self.row("equipLevel", f"{grade}_{level}").get("cost")) * len(materials))))
        gold = integer(player["resources"]["gold"].get("amount"))
        if gold < cost:
            raise ValueError("金钱不足，未消耗强化材料。")
        remaining = integer(target.get("exp"))
        if remaining >= integer(self.row("equipLevel", f"{grade}_{level + 1}").get("exp"), 1):
            raise ValueError("no stub response: saved equipment EXP needs repair")
        rank, multiplier = power_up_outcome()
        gained = integer(int(single(points * multiplier)))
        remaining, new_level = integer(remaining + gained), level
        while new_level < cap:
            need = integer(self.row("equipLevel", f"{grade}_{new_level + 1}").get("exp"), 1)
            if remaining < need:
                break
            remaining -= need
            new_level += 1
        growth = player.get(GROWTH) or {}
        if not isinstance(growth, dict):
            raise ValueError("no stub response: invalid equipment growth anchors")
        attributes, anchor = self.attributes(target, source, growth.get(base), grade, level, new_level)
        upgraded = deepcopy(target)
        upgraded.update(attributes, level=float(new_level), exp=float(0 if new_level == cap else remaining))
        high = max(integer(player.get(EQUIP_HIGH_WATER, 0)), *(int(character_id(key)) for key in owned))
        updated_growth = {key: value for key, value in growth.items() if key not in materials}
        updated_growth[base] = anchor
        # All validation precedes mutation; one lock/CAS covers the whole transaction.
        for key in materials:
            del owned[key]
        owned[base] = upgraded
        player[GROWTH], player[EQUIP_HIGH_WATER] = updated_growth, high
        player["resources"]["gold"]["amount"] = gold - cost
        player.setdefault("counters", {})["equipCount"] = len(owned)
        return {"usedIds": {str(index): float(key) for index, key in enumerate(materials)},
                "usedResources": {"gold": float(cost)}, "addExp": float(gained),
                "addLevel": float(new_level - level), "powerUpRank": float(rank),
                "addParams": {stat: attributes[stat] - target[stat] for stat in STATS},
                "equipData": upgraded}
