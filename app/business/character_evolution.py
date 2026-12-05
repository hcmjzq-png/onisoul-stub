"""Normal PC character evolution, including charged/material-consuming failure.

Wire reads, costs and odds: DeckConflate_Evo and characterGrade. Level reset,
stat retention: character-evolution.md. New skill selection is explicitly the
replaceable SERVER_COMPAT_SKILL_POLICY, not recovered original awakening odds.
"""
from __future__ import annotations

from copy import deepcopy
from functools import partial
from secrets import randbelow

from app.business import character_collection
from app.business.character_powerup import CharacterPowerUp
from app.business.character_skill_policy import skill_policy
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER, character_id, character_wire
from app.business.player_services import integer
from app.business.growth_rules import auxiliary

API = "deck/gradeUpCharacter"
MAX_EVOLUTION_GRADE = 7
EVOLUTION_COST_EVENT_COEFFICIENT = 0.1


def evolution_gold_cost(base_cost: int, coefficient: object) -> int:
    cost = integer(base_cost)
    if type(coefficient) not in (int, float) or coefficient not in (1, EVOLUTION_COST_EVENT_COEFFICIENT):
        raise ValueError("武将进化费用倍率无效，仅支持原价或活动一折。")
    # Keep the whole-gold settlement and the PC preview on the same integer rule.
    return cost if coefficient == 1 else cost // 10


class CharacterEvolution(CharacterPowerUp):
    def register(self, registry) -> None:
        registry.register(API, self.service._guard(API, partial(self.call, API, self.evolve)))

    def validate_skills(self, card: dict) -> None:
        skills = card.get("skills") or {}
        if not isinstance(skills, dict):
            raise ValueError("no stub response: invalid saved skill slots")
        for slot, skill in skills.items():
            if not isinstance(skill, dict):
                raise ValueError("no stub response: invalid saved skill")
            code = skill.get("id")
            if code in (None, "", "empty", "none"):
                continue
            if not isinstance(code, str):
                raise ValueError("no stub response: invalid saved skill id")
            self.row("skill", code)
            integer(skill.get("learning"), 1, 10)

    def awaken(self, card: dict, old_grade: int, new_grade: int) -> dict:
        skill_policy(self.service).fill_crossed_slots(
            card, self.row("character", card["baseId"]), old_grade, new_grade)
        newly = {}
        for slot, skill in (card.get("skills") or {}).items():
            if skill.get("id") in (None, "", "empty", "none"):
                continue
            learning = integer(skill.get("learning"), 1, 10)
            if old_grade < learning <= new_grade:
                newly[slot] = deepcopy(skill)
        return newly

    def evolve(self, player: dict, params: dict) -> dict:
        self.require_player(player)
        if set(params) - {"token", "baseId", "materialId", "itemId", "operationId"}:
            raise ValueError("进化请求包含未知字段。")
        items, bonus = auxiliary(self, player, params.get("itemId"), "gradeup")
        base, material = character_id(params.get("baseId")), character_id(params.get("materialId"))
        if base == material:
            raise ValueError("主卡不能作为自己的进化材料。")
        owned, stored = player.get("characters") or {}, player.get("storedCharacters") or {}
        if owned.keys() & stored.keys():
            raise ValueError("no stub response: duplicate character inventory identity")
        if base not in owned or material not in owned:
            raise ValueError("主卡或材料不在武将栏中，材料可能已被消耗，请刷新武将栏。")
        blocked = self.references(player, "characters") | set(
            (player.get("protectedCards") or {}).get("characters") or [])
        if material in blocked:
            raise ValueError("保护中、头像或编队中的武将不能作为进化材料。")
        target = owned[base]
        source, grade, level, cap = self.card(target)
        code = integer(source.get("characterCode"))
        if code in (60000, 60001) or 65536 - code < 10:
            raise ValueError("素材专用卡不能作为普通进化主卡。")
        if grade >= MAX_EVOLUTION_GRADE:
            raise ValueError(f"普通进化最高开放至 G{MAX_EVOLUTION_GRADE}。")
        if level != cap:
            raise ValueError("主卡须达到当前品阶的最高等级才能进化。")
        next_grade = grade + 1
        self.row("characterGrade", str(next_grade))
        self.row("characterLevel", f"{next_grade}_1")
        food, food_grade, _, _ = self.card(owned[material])
        wild = 65536 - integer(food.get("characterCode")) < 10
        if target["baseId"] != owned[material]["baseId"] and not wild:
            raise ValueError("进化材料须为同种武将或万能进化祭品。")
        if wild:
            food_grade = integer(65536 - integer(food.get("characterCode")) + 1, 1, 10)
        if self.row("eventCoef", "grade_up_success_coef").get("value") != 1:
            raise ValueError("活动进化成功率倍率尚未接入。")
        row = self.row("characterGrade", str(grade))
        odds = integer(row.get(f"gradeMin{food_grade}"), 0, 100)
        if integer(row.get(f"gradeMax{food_grade}"), 0, 100) != odds:
            raise ValueError("no stub response: variable evolution odds require verified rules")
        odds = min(100, odds + bonus)
        cost = evolution_gold_cost(row.get("cost"), self.row("eventCoef", "grade_up_cost_coef").get("value"))
        balance = integer(player["resources"]["gold"].get("amount"))
        if balance < cost:
            raise ValueError("金钱不足，未消耗进化材料。")
        upgraded = deepcopy(target)
        for field in ("atk", "def", "int", "atkAdd", "defAdd", "intAdd"):
            integer(upgraded.get(field), maximum=9007199254740991)
        self.validate_skills(upgraded)
        high = max(integer(player.get(CHARACTER_DEBUG_HIGH_WATER, 0)),
                   *(int(character_id(key)) for key in owned.keys() | stored.keys()))

        # Draw only after validation. A successful commit consumes the material
        # identity on either outcome, so retries cannot reroll or charge again.
        succeeded = odds == 100 or odds > 0 and randbelow(100) < odds
        if succeeded:
            learning = self.awaken(upgraded, grade, next_grade)
            upgraded.update(grade=float(next_grade), level=1.0, exp=0.0)
            character_collection.record(player, (upgraded,))
        else:
            learning = {}
        character_collection.record(player, (owned[material],))
        del owned[material]
        owned[base] = upgraded
        player["resources"]["gold"]["amount"] = balance - cost
        if items:
            player.setdefault("items", {}).update(items)
        player[CHARACTER_DEBUG_HIGH_WATER] = high
        player.setdefault("counters", {})["characterCount"] = len(owned)
        return {"result": "succeeded" if succeeded else "failed", "usedId": float(material),
                "usedResources": {"gold": float(cost)}, "grade": upgraded["grade"],
                "learningSkills": learning, "characterData": character_wire(upgraded)}
