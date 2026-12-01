"""Roll equipment stats and its six-slot equipSkillLot mapping."""
from __future__ import annotations

from secrets import randbelow

from app.business.player_services import integer
from app.tables import TableError

STATS = ("atk", "def", "int")
SLOTS = tuple(str(index) for index in range(1, 7))
EMPTY_SKILLS = (None, "", "empty", "none")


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

    def load(self, name: str) -> dict:
        try:
            return self.service.catalog.load(name)
        except (TableError, KeyError) as exc:
            raise ValueError(f"stub has no assets: required table {name}") from exc

    @staticmethod
    def candidates(lot: dict, slot: str, definitions: dict) -> list[tuple[int, str, int, int]]:
        choices = []
        for letter in "abcd":
            key = slot + letter
            weight = integer(lot.get("rate" + key, 0), 0, 100)
            if not weight:
                continue
            code = lot.get("id" + key)
            learning = integer(lot.get("grade" + key), 1, 10)
            view = integer(lot.get("view" + key), 1, 10)
            definition = definitions.get(code) if isinstance(code, str) else None
            if not isinstance(definition, dict) or definition.get("id") != code or view != learning:
                raise ValueError(f"武具技能槽配置无效，待验证：{lot['id']} 槽 {slot}。")
            choices.append((weight, code, learning, view))
        if choices and sum(choice[0] for choice in choices) != 100:
            raise ValueError(f"武具技能槽权重无效：{lot['id']} 槽 {slot}。")
        return choices

    def fill_slots(self, card: dict, skills: dict, old_grade: int, new_grade: int) -> None:
        base = card["baseId"]
        lots = self.load("equipSkillLot")
        if base not in lots:
            return
        lot = lots[base]
        if not isinstance(lot, dict) or lot.get("id") != base:
            raise ValueError(f"武具技能映射无效：{base}。")
        definitions = self.load("equipSkill")
        for slot in SLOTS:
            if skills.get(slot, {}).get("id") not in EMPTY_SKILLS:
                continue
            if slot not in skills and len(skills) >= len(SLOTS):
                continue
            choices = self.candidates(lot, slot, definitions)
            # Backfill only unambiguously future slots on older inventory.
            # An occupied slot belongs to the saved card, even if it was
            # rolled by the old compatibility pool.
            if not choices or min(choice[2] for choice in choices) <= old_grade:
                continue
            ticket = self.sample(100) if len(choices) > 1 else 0
            for weight, code, learning, view in choices:
                if ticket < weight:
                    skills[slot] = {"id": code, "learning": float(learning), "level": 1.0,
                                    "exp": 0.0, "visible": new_grade >= view}
                    break
                ticket -= weight

    def awaken(self, card: dict, source: dict, old_grade: int, new_grade: int) -> dict:
        skills = card.get("skills", {})
        if (not isinstance(skills, dict) or len(skills) > len(SLOTS)
                or any(not isinstance(row, dict) for row in skills.values())):
            raise ValueError("武具技能存档无效。")
        code = integer(source.get("equipCode"))
        if code != 60000 and 65536 - code >= 10 and any(
                skills.get(slot, {}).get("id") in EMPTY_SKILLS for slot in SLOTS):
            self.fill_slots(card, skills, old_grade, new_grade)
        learned = {}
        for slot, skill in skills.items():
            if skill.get("id") not in EMPTY_SKILLS and old_grade < integer(skill.get("learning"), 1, 10) <= new_grade:
                skill["visible"] = True
                learned[slot] = dict(skill)
        card["skills"] = skills
        return learned

    def create(self, base: str, row: dict) -> dict:
        card = {"baseId": base, "grade": 1, "level": 1, "exp": 0,
                "combinedPoint": 0, "skills": {}, **self.stats(row),
                **{stat + "Add": 0 for stat in STATS}}
        self.awaken(card, row, 0, 1)
        return card
