"""Create and undo one native-format test equipment card at a time."""
from __future__ import annotations

from copy import deepcopy

from app import environment, state
from app.business import response_shapes
from app.business.card_growth_services import CardGrowthServices
from app.business.decks import character_id
from app.business.player_services import PlayerServices, integer


API = "debug/debugCreateEquip"
NAMESPACE = "local_equip_debug_v1"
ATTRIBUTES = ("atk", "def", "int")
ADDITIONS = ("atkAdd", "defAdd", "intAdd")
STATUS_FIELDS = {"grade", "level", *ATTRIBUTES, *ADDITIONS}
SKILL_SLOTS = {str(index) for index in range(1, 7)}


def enabled() -> bool:
    return environment.identity().get("environment") == "local-test"


def value(raw, minimum=0, maximum=2147483647) -> int:
    # The original menu writes decimal strings; keep the stored PC projection numeric.
    if isinstance(raw, str) and 0 < len(raw) <= 10 and raw.isascii() and raw.isdigit():
        raw = int(raw)
    return integer(raw, minimum, maximum)


class LocalEquipDebug(PlayerServices):
    def enabled_items(self) -> dict:
        equipment = self.table("equip")
        return {row["parameterId"]: row for row in self.table("item16").values()
                if row.get("category") == "equip" and row.get("enable") is True
                and row.get("parameterId") in equipment}

    def names(self) -> dict[str, str]:
        messages = self.table("item16Message.json")
        return {base: messages.get(item.get("nameId"), {}).get("tw") or base
                for base, item in self.enabled_items().items()}

    def skill_names(self) -> dict[str, str]:
        messages = self.table("equipSkillMessage.json")
        return {code: messages.get(row.get("name"), {}).get("tw") or code
                for code, row in self.table("equipSkill").items()}

    def blueprint(self, base: object, status: object, skills: object) -> dict:
        if not isinstance(base, str) or base not in self.enabled_items():
            raise ValueError("请选择本地已开放的装备。")
        if not isinstance(status, dict) or status.keys() - STATUS_FIELDS:
            raise ValueError("装备属性字段无效。")
        if not isinstance(skills, dict) or skills.keys() - SKILL_SLOTS:
            raise ValueError("装备技能槽须为 1 到 6。")
        row = self.table("equip")[base]
        grades = self.table("equipGrade")
        max_grade = max(int(key) for key in grades)
        grade = value(status.get("grade", 1), 1, max_grade)
        grade_row = grades.get(str(grade))
        if grade_row is None:
            raise ValueError("该装备品阶未开放。")
        level = value(status.get("level", 1), 1, grade_row["levelCap"])
        level_row = self.table("equipLevel").get(f"{grade}_{level}")
        if level_row is None:
            raise ValueError("该装备等级缺少原表记录。")
        card = {"baseId": base, "grade": grade, "level": level, "exp": integer(level_row["exp"]),
                "combinedPoint": 0, "skills": {}}
        for field in ATTRIBUTES:
            card[field] = value(status.get(field, row[f"{field}Min"]))
        for field in ADDITIONS:
            card[field] = value(status.get(field, 0))
        catalogue = self.table("equipSkill") if skills else {}
        for slot, skill in skills.items():
            if not isinstance(skill, dict) or skill.keys() != {"id", "learning"}:
                raise ValueError("请为每个技能填写技能和习得品阶。")
            code = skill["id"]
            if not isinstance(code, str) or code not in catalogue:
                raise ValueError("请选择已有的装备技能。")
            learning = value(skill["learning"], 1, max_grade)
            card["skills"][slot] = {"id": code, "learning": learning, "level": 1, "exp": 0, "visible": True}
        return card

    @staticmethod
    def blocked(player: dict) -> set[str]:
        protected = (player.get("protectedCards") or {}).get("equips") or []
        return CardGrowthServices.references(player, "equips") | set(protected)

    def create(self, player_id: str, params: dict) -> None:
        card = self.blueprint(params.get("baseId"), params.get("status"), params.get("skills"))
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, record = unit.players[player_id], unit.records[key] or {}
            CardGrowthServices.require_player(player)
            if record.get("active"):
                if record["equipment"] != card:
                    raise ValueError("请先撤回或结束当前装备测试，再生成其他装备。")
                return
            owned = player.setdefault("equips", {})
            if len(owned) >= self.service._possession_limits(player)["equip"]["result"]:
                raise ValueError("装备栏已满。")
            used_ids = [int(character_id(equip)) for equip in owned.keys() | self.blocked(player)]
            instance = character_id(max([record.get("lastId", 0), *used_ids]) + 1)
            owned[instance] = card
            player["counters"]["equipCount"] = len(owned)
            unit.records[key] = {"_revision": record.get("_revision", 0), "active": True,
                                 "lastId": int(instance), "equipment": deepcopy(card), "beforeCount": len(owned) - 1}

    def finish(self, player_id: str, *, remove: bool) -> None:
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, record = unit.players[player_id], unit.records[key]
            if not record or not record.get("active"):
                raise ValueError("当前没有可结束的装备测试。")
            if remove:
                instance = str(record["lastId"])
                owned = player["equips"]
                if owned.get(instance) != record["equipment"] or instance in self.blocked(player):
                    raise ValueError("装备已变化、已保护或正在编队中，已保留当前存档和本次记录。")
                del owned[instance]
                player["counters"]["equipCount"] = len(owned)
            unit.records[key] = {"_revision": record["_revision"], "active": False, "lastId": record["lastId"]}

    def request(self, params: dict, session: dict | None) -> dict:
        player_id = self.service._player_id(session)
        if not enabled() or not player_id:
            return self.service._failure(API, "需要登录本地测试服。")
        try:
            self.create(player_id, params)
        except ValueError as exc:
            return self.service._failure(API, str(exc))
        return response_shapes.success(API)


def register(registry, gameplay) -> None:
    if enabled():
        registry.register(API, gameplay._guard(API, LocalEquipDebug(gameplay).request))
