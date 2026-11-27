"""bundle: DeckEquip_Evo.cs:200-273 and EquipStatus.cs:86-123.

All returned result/usedId/usedResources/grade/learningSkills/equipData fields
are native callback reads. images is the equip-table-derived asset name.
SERVER POLICY (待验证): retain rolled totals and additives, reset level/EXP,
clear the old strengthening anchor; additional skills use EquipGeneration's
documented legal pool. No original server stat-reset formula is claimed.
"""
from __future__ import annotations

from copy import deepcopy
from functools import partial
from secrets import randbelow

from app.business.decks import character_id
from app.business.equip_generation import EquipGeneration
from app.business.equip_powerup import EquipPowerUp, GROWTH, MAX_STAT, STATS
from app.business.growth_rules import auxiliary
from app.business.item_delivery import EQUIP_HIGH_WATER
from app.business.player_services import integer

API = "deck/gradeUpEquip"


class EquipEvolution(EquipPowerUp):
    def register(self, registry):
        registry.register(API, self.service._guard(API, partial(self.call, API, self.evolve)))

    def evolve(self, player: dict, params: dict) -> dict:
        self.require_player(player)
        if set(params) - {"token", "baseId", "materialId", "itemId", "operationId"}:
            raise ValueError("武具进化请求包含未知字段。")
        base, food = character_id(params.get("baseId")), character_id(params.get("materialId"))
        if base == food:
            raise ValueError("主武具不能作为自己的进化材料。")
        owned = player.get("equips") or {}
        if base not in owned or food not in owned:
            raise ValueError("主武具或材料不在装备栏中，材料可能已消耗，请刷新。")
        blocked = self.references(player, "equips") | set(
            (player.get("protectedCards") or {}).get("equips") or [])
        # Conservative local eligibility for both target and donor. The PC
        # disables protection controls during the operation; original equipped
        # target evolution semantics are not proven, so require unassignment.
        if {base, food} & blocked:
            raise ValueError("请先解除主武具及材料的保护和所有编队占用。")
        target = owned[base]
        source, grade, level, cap = self.card(target)
        code = integer(source.get("equipCode"))
        if code == 60000 or 65536 - code < 10:
            raise ValueError("素材专用武具不能作为进化主武具。")
        if level != cap or grade >= 10:
            raise ValueError("主武具须达到当前品阶等级上限，且未到最高品阶。")
        material, food_grade, _, _ = self.card(owned[food])
        material_code = integer(material.get("equipCode"))
        wild = 65536 - material_code < 10
        if source["id"] != material["id"] and not wild:
            raise ValueError("进化材料须为同种武具或万能进化祭品。")
        if wild:
            food_grade = integer(65536 - material_code + 1, 1, 10)
        row = self.row("equipGrade", str(grade))
        self.row("equipGrade", str(grade + 1))
        self.row("equipLevel", f"{grade + 1}_1")
        for key in ("equip_up_cost_coef", "equip_up_success_coef"):
            if (self.table("eventCoef").get(key) or {}).get("value") != 1:
                raise ValueError("活动武具进化倍率尚未验证，未消耗材料。")
        odds = integer(row.get(f"gradeMin{food_grade}"), 0, 100)
        if integer(row.get(f"gradeMax{food_grade}"), 0, 100) != odds:
            raise ValueError("可变武具进化概率尚未验证，未消耗材料。")
        items, bonus = auxiliary(self, player, params.get("itemId"), "gradeup")
        odds = min(100, odds + bonus)
        cost = integer(row.get("cost"))
        gold = integer(player["resources"]["gold"].get("amount"))
        if gold < cost:
            raise ValueError("金钱不足，未消耗进化材料。")
        upgraded = deepcopy(target)
        for stat in STATS:
            if integer(target.get(stat), maximum=MAX_STAT) < integer(target.get(stat + "Add"), maximum=MAX_STAT):
                raise ValueError("武具属性存档不一致，未消耗材料。")
        skills = upgraded.get("skills", {})
        if (not isinstance(skills, dict) or len(skills) > 6
                or any(not isinstance(row, dict) for row in skills.values())):
            raise ValueError("武具技能存档无效。")
        for skill in skills.values():
            if skill.get("id") not in (None, "", "empty", "none"):
                self.row("equipSkill", skill["id"])
                integer(skill.get("learning"), 1, 10)
                integer(skill.get("level"), 1)
                integer(skill.get("exp"))
        growth = player.get(GROWTH) or {}
        if not isinstance(growth, dict):
            raise ValueError("武具成长记录无效。")
        high = max(integer(player.get(EQUIP_HIGH_WATER, 0)), *(int(character_id(k)) for k in owned))
        succeeded = odds == 100 or odds > 0 and randbelow(100) < odds
        learning = {}
        if succeeded:
            learning = EquipGeneration(self.service).awaken(upgraded, source, grade, grade + 1)
            upgraded.update(grade=float(grade + 1), level=1.0, exp=0.0)
        # Consumption and all validation use one staged player/CAS. Even a
        # failed evolution retires the material ID; unkeyed repeats cannot draw.
        del owned[food]
        owned[base] = upgraded
        player["resources"]["gold"]["amount"] = gold - cost
        if items:
            player.setdefault("items", {}).update(items)
        player[EQUIP_HIGH_WATER] = high
        player[GROWTH] = {k: v for k, v in growth.items() if k != food and (not succeeded or k != base)}
        player.setdefault("counters", {})["equipCount"] = len(owned)
        return {"result": "succeeded" if succeeded else "failed", "usedId": float(food),
                "usedResources": {"gold": float(cost)}, "grade": upgraded["grade"],
                "learningSkills": learning, "equipData": upgraded,
                "images": f"{source['images']}_{int(upgraded['grade']):02d}"}
