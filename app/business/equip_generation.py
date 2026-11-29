"""Generate only NEW equipment, never normalize/re-roll existing inventory.

bundle: equip Min/Max, equipSkill IDs/rarity, EquipStatus skills fields.
The installed tables have NO equip -> skill link or drop distribution.
SERVER POLICY (待验证): independent uniform inclusive stats; one uniform legal
battle skill at G1, further skills at G2/G4/G6, without replacement, rarity
no greater than equipment rarity. Six native slots are the hard upper bound.
Only skills executable in their applicable live battle modes enter the pool.
This is a compatibility pool, not a recovered original random-drop pool.
"""
from __future__ import annotations

from secrets import randbelow

from app.business.combat_rules import LIVE_MODES, allows_battle_mode, battle_skill_rule
from app.business.player_services import integer
from app.business.player_skill_effects import skill_description
from app.business.vs_skill_effects import prepare_equipment_condition
from app.tables import TableError

AWAKEN_GRADES = (1, 2, 4, 6)
STATS = ("atk", "def", "int")


def executable_equipment_skill(definition: dict, messages: dict) -> bool:
    row = prepare_equipment_condition(dict(definition, _equipment=True,
                                          _description=skill_description(messages, definition)))
    modes = [mode for mode in LIVE_MODES if allows_battle_mode(row, mode)]
    return bool(modes) and all(battle_skill_rule(row, mode=mode)[1] == "ready" for mode in modes)


class EquipGeneration:
    def __init__(self, service, *, draw=None):
        self.service = service
        self.draw = draw or randbelow

    def sample(self, size: int) -> int:
        return integer(self.draw(size), 0, size - 1)

    def stats(self, row: dict) -> dict:
        result = {}
        for stat in STATS:
            if any(type(row.get(stat + bound)) not in (int, float) for bound in ("Min", "Max")):
                # Installed equip_00046_01 has blank atkMin/atkMax. Do not turn
                # a source-data gap into invented zero attack or a white card.
                raise ValueError("武具原表属性区间缺失，待验证，未发放装备。")
            lo, hi = integer(row.get(stat + "Min")), integer(row.get(stat + "Max"))
            if hi < lo:
                raise ValueError("武具原表属性区间无效。")
            result[stat] = lo + self.sample(hi - lo + 1)
        return result

    def awaken(self, card: dict, source: dict, old_grade: int, new_grade: int) -> dict:
        skills = card.get("skills", {})
        if (not isinstance(skills, dict) or len(skills) > 6
                or any(not isinstance(row, dict) for row in skills.values())):
            raise ValueError("武具技能存档无效。")
        crossed = [grade for grade in AWAKEN_GRADES if old_grade < grade <= new_grade]
        if not crossed:
            return {}
        try:
            rows = self.service.catalog.load("equipSkill")
            messages = self.service.catalog.load("equipSkillMessage.json")
        except (TableError, KeyError) as exc:
            raise ValueError("stub has no assets: required equipSkill tables") from exc
        rarity = integer(source.get("rarity"), 1)
        # No undisclosed conditions/class restrictions are guessed.
        pool = sorted(code for code, row in rows.items()
                      if row.get("id") == code and row.get("type") == "battle"
                      and row.get("inheritClass") == ["all"]
                      and row.get("inheritConditions") == []
                      and integer(row.get("inheritGrade"), 1, 10) <= new_grade
                      and integer(row.get("rarity"), 1) <= rarity
                      and executable_equipment_skill(row, messages))
        used = {row.get("id") for row in skills.values() if isinstance(row, dict)}
        candidates = [code for code in pool if code not in used]
        learned = {}
        for threshold in crossed:
            # Respect all legacy layouts and occupied slots, including explicit
            # local presets at this threshold; never overwrite a historic skill.
            if any(row.get("learning") == threshold and row.get("id") not in
                   (None, "", "empty", "none") for row in skills.values()):
                continue
            free = next((str(i) for i in range(1, 7) if str(i) not in skills
                         or skills[str(i)].get("id") in (None, "", "empty", "none")), None)
            if free is None:
                continue
            if not candidates:
                raise ValueError("武具没有合法的技能候选，未发放或消耗材料。")
            code = candidates.pop(self.sample(len(candidates)))
            skills[free] = {"id": code, "learning": float(threshold), "level": 1.0,
                            "exp": 0.0, "visible": True}
            learned[free] = dict(skills[free])
        card["skills"] = skills
        return learned

    def create(self, base: str, row: dict) -> dict:
        card = {"baseId": base, "grade": 1, "level": 1, "exp": 0,
                "combinedPoint": 0, "skills": {}, **self.stats(row),
                **{stat + "Add": 0 for stat in STATS}}
        code = integer(row.get("equipCode"))
        if code != 60000 and 65536 - code >= 10:
            self.awaken(card, row, 0, 1)
        return card
