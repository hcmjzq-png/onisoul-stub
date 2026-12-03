"""Original PC skill inheritance, including the verified donor-protection potion.

Eligibility and preview: DeckConflate_Skill. The explicit local policy for
failure points is recorded in character-inheritance.md. Successful inheritance
resets the skill to level 1, as the native panel explicitly instructs.
Unkeyed ordinary calls remain compatible; protection requires the source shim's
operationId because its donor can survive failure. No binary is installed here.
"""
from __future__ import annotations

from copy import deepcopy
from functools import partial
import re
from secrets import randbelow

from app.business import character_collection
from app.business.card_issuance import CARD_ISSUANCE, CardIssuance
from app.business.character_material_rewards import MATERIAL_REWARDS
from app.business.character_powerup import CharacterPowerUp
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER, character_id, character_wire
from app.business.player_services import integer
from app.business.growth_rules import auxiliary

API = "deck/inheritCharacterSkill"
EMPTY = (None, "", "empty", "none")


class CharacterInheritance(CharacterPowerUp):
    def register(self, registry) -> None:
        registry.register(API, self.service._guard(API, partial(self.call, API, self.inherit)))

    @staticmethod
    def learned(card: dict, slot: str, grade: int) -> dict:
        skill = (card.get("skills") or {}).get(slot)
        if (not isinstance(skill, dict) or skill.get("id") in EMPTY
                or integer(skill.get("learning"), 1, 10) > grade):
            raise ValueError("只能在双方已经习得的对应技能槽之间继承。")
        integer(skill.get("level"), 1)
        integer(skill.get("exp"))
        return skill

    @staticmethod
    def odds(row: dict, target: dict, grade: int) -> int:
        # DeckConflate_Skill.getAccessionOdds: class/grade/condition gates are
        # checked before the ten-point guarantee can add 100 percentage points.
        if row.get("inheritFlag") is not True:
            raise ValueError("该技能不能继承。")
        classes = row.get("inheritClass")
        if (not isinstance(classes, list) or not classes
                or "all" not in classes and target.get("troopClass") not in classes):
            raise ValueError("主卡兵种不满足技能继承条件。")
        if integer(row.get("inheritGrade")) > grade:
            raise ValueError("主卡品阶不满足技能继承条件。")
        odds = integer(row.get("inheritRatio"), 0, 100)
        conditions = row.get("inheritConditions")
        if not isinstance(conditions, list):
            raise ValueError("no stub response: invalid inheritance condition table")
        for condition in conditions:
            parts = condition.split("_") if isinstance(condition, str) else []
            if len(parts) < 3 or parts[0] not in ("sex", "dominus", "code"):
                raise ValueError("no stub response: unsupported inheritance condition")
            key = {"sex": "sex", "dominus": "dominusId", "code": "characterCode"}[parts[0]]
            if key not in target:
                raise ValueError("no stub response: inheritance target metadata missing")
            matches = str(target[key]) in parts[2:]
            if parts[1] in ("valid", "invalid"):
                if matches != (parts[1] == "valid"):
                    raise ValueError("主卡不满足技能继承的限定条件。")
            elif re.fullmatch(r"-?\d+", parts[1]):
                if matches:
                    odds += int(parts[1])
            else:
                raise ValueError("no stub response: unsupported inheritance odds condition")
        return min(100, max(0, odds))

    def inherit(self, player: dict, params: dict) -> dict:
        self.require_player(player)
        if set(params) - {"token", "destCharacterId", "destSkillSlot", "srcCharacterId", "srcSkillSlot", "potionId", "operationId"}:
            raise ValueError("技能继承请求包含未知字段。")
        items, bonus = auxiliary(self, player, params.get("potionId"), "inheritskill")
        if items:
            # A protected donor survives failure; without an intent identity a
            # transport retry could consume a second potion and fee.
            self.require_identity(params)
        dest = character_id(params.get("destCharacterId"))
        src = character_id(params.get("srcCharacterId"))
        dest_slot = str(integer(params.get("destSkillSlot"), 0, 2))
        src_slot = str(integer(params.get("srcSkillSlot"), 0, 2))
        if dest == src or dest_slot != src_slot:
            raise ValueError("请选择不同武将上对应的技能槽。")
        owned, stored = player.get("characters") or {}, player.get("storedCharacters") or {}
        if owned.keys() & stored.keys():
            raise ValueError("no stub response: duplicate character inventory identity")
        if dest not in owned or src not in owned:
            raise ValueError("主卡或材料不在武将栏中，材料可能已被消耗，请刷新武将栏。")
        blocked = self.references(player, "characters") | set(
            (player.get("protectedCards") or {}).get("characters") or [])
        if src in blocked:
            raise ValueError("保护中、头像或编队中的武将不能作为继承材料。")
        target, food = owned[dest], owned[src]
        target_row, grade, _, _ = self.card(target)
        food_row, food_grade, _, _ = self.card(food)
        if target_row.get("characterCode") == 60001:
            raise ValueError("inheritance material cannot receive skills")
        previous = self.learned(target, dest_slot, grade)
        selected = self.learned(food, src_slot, food_grade)
        target_learning = integer(previous["learning"], 1, 10)
        donor_learning = integer(selected["learning"], 1, 10)
        # A grade-one dedicated donor can already carry a skill in its matching
        # physical slot. The recipient still needs its usual G2/G4/G6 unlock.
        dedicated = (food_row.get("characterCode") == 60001 and donor_learning == 1
                     and target_learning == 2 * (int(dest_slot) + 1))
        review = MATERIAL_REWARDS.get(food["baseId"])
        if review:
            issuance = CardIssuance.from_record(food.get(CARD_ISSUANCE))
            if not dedicated or food_grade != 1 or not review.allows(issuance) or selected["id"] not in review.skills:
                raise ValueError("inheritance material does not match its approved slot or source")
        if target_learning != donor_learning and not dedicated:
            raise ValueError("只能在习得品阶相同的技能槽之间继承。")
        definition = self.row("skill", selected["id"])
        odds = self.odds(definition, target_row, grade)
        if odds <= 0:
            raise ValueError("当前技能继承成功率为零。")
        points = integer(player.get("inheritPoint", 0), 0, 10)
        chance = 100 if points == 10 else min(100, odds + bonus)
        cost = integer(definition.get("inheritCost"))
        balance = integer(player["resources"]["gold"].get("amount"))
        if balance < cost:
            raise ValueError("金钱不足，未消耗继承材料。")
        upgraded = deepcopy(target)
        replacement = deepcopy(selected)
        # The native inheritance panel explicitly says success resets the
        # inherited skill to level 1, despite the preview copying the donor.
        # Retain the destination's already learned slot threshold.
        replacement.update(learning=previous["learning"], visible=True, level=1.0, exp=0.0)
        high = max(integer(player.get(CHARACTER_DEBUG_HIGH_WATER, 0)),
                   *(int(character_id(key)) for key in owned.keys() | stored.keys()))
        succeeded = chance == 100 or randbelow(100) < chance
        if succeeded:
            upgraded["skills"][dest_slot] = replacement
        removed = succeeded or not items
        if removed:
            character_collection.record(player, (owned[src],))
            del owned[src]
        owned[dest] = upgraded
        player["resources"]["gold"]["amount"] = balance - cost
        if items:
            player.setdefault("items", {}).update(items)
        player["inheritPoint"] = 0 if succeeded else min(10, points + 1)
        player[CHARACTER_DEBUG_HIGH_WATER] = high
        player.setdefault("counters", {})["characterCount"] = len(owned)
        return {"isSucceed": succeeded, "useCost": {"gold": float(cost)},
                # PC calls .ToString() and compares this with the source ID.
                "removeCharacterId": src if removed else "empty",
                "useItems": {"0": params["potionId"]} if items else {},
                "inheritPoint": float(player["inheritPoint"]), "destCharacter": character_wire(upgraded)}
