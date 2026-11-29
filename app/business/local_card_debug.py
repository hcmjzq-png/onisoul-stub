"""Shared local creation and recall for original character and equipment cards."""
from __future__ import annotations

from copy import deepcopy

from app import environment, state
from app.business import response_shapes
from app.business.card_growth_services import CardGrowthServices
from app.business.decks import character_id
from app.business.player_services import PlayerServices, integer


ATTRIBUTES = ("atk", "def", "int")
ADDITIONS = ("atkAdd", "defAdd", "intAdd")
STATUS_FIELDS = {"grade", "level", *ATTRIBUTES, *ADDITIONS}


def enabled() -> bool:
    return environment.identity().get("environment") == "local-test"


def value(raw, minimum=0, maximum=2147483647) -> int:
    # The original menu writes decimal strings; keep the stored PC projection numeric.
    if isinstance(raw, str) and 0 < len(raw) <= 10 and raw.isascii() and raw.isdigit():
        raw = int(raw)
    return integer(raw, minimum, maximum)


class LocalCardDebug(PlayerServices):
    storage = None
    high_water = None

    def enabled_items(self) -> dict:
        cards = self.table(self.kind)
        return {row["parameterId"]: row for row in self.table(self.item_table).values()
                if row.get("category") == self.kind and row.get("enable") is True
                and row.get("parameterId") in cards}

    def names(self) -> dict[str, str]:
        messages = self.table(f"{self.item_table}Message.json")
        return {base: messages.get(item.get("nameId"), {}).get("tw") or base
                for base, item in self.enabled_items().items()}

    def skill_names(self) -> dict[str, str]:
        messages = self.table(f"{self.skill_table}Message.json")
        return {code: messages.get(row.get("name"), {}).get("tw") or code
                for code, row in self.table(self.skill_table).items()}

    def blueprint(self, base: object, status: object, skills: object) -> dict:
        if not isinstance(base, str) or base not in self.enabled_items():
            raise ValueError(f"请选择本地已开放的{self.label}。")
        if not isinstance(status, dict) or status.keys() - STATUS_FIELDS:
            raise ValueError(f"{self.label}属性字段无效。")
        if not isinstance(skills, dict) or skills.keys() - {str(index) for index in range(1, self.slot_count + 1)}:
            raise ValueError(f"{self.label}技能槽须为 1 到 {self.slot_count}。")
        row = self.table(self.kind)[base]
        grades = self.table(f"{self.kind}Grade")
        max_grade = max(int(key) for key in grades)
        grade = value(status.get("grade", 1), 1, max_grade)
        grade_row = grades.get(str(grade))
        if grade_row is None:
            raise ValueError(f"该{self.label}品阶未开放。")
        level = value(status.get("level", 1), 1, grade_row["levelCap"])
        level_row = self.table(f"{self.kind}Level").get(f"{grade}_{level}")
        if level_row is None:
            raise ValueError(f"该{self.label}等级缺少原表记录。")
        card = self.default_card(base, row)
        card.update(grade=grade, level=level, exp=integer(level_row["exp"]))
        for field in ATTRIBUTES:
            card[field] = value(status.get(field, card[field]))
        for field in ADDITIONS:
            card[field] = value(status.get(field, 0))
        catalogue = self.table(self.skill_table) if skills else {}
        for slot, skill in skills.items():
            if not isinstance(skill, dict) or skill.keys() != {"id", "learning"}:
                raise ValueError("请为每个技能填写技能和习得品阶。")
            code = skill["id"]
            if not isinstance(code, str) or code not in catalogue:
                raise ValueError(f"请选择已有的{self.label}技能。")
            learning = value(skill["learning"], 1, max_grade)
            card["skills"][slot] = {"id": code, "learning": learning, "level": 1, "exp": 0, "visible": True}
        return card

    def blocked(self, player: dict) -> set[str]:
        protected = (player.get("protectedCards") or {}).get(self.inventory) or []
        return CardGrowthServices.references(player, self.inventory) | set(protected)

    def check_capacity(self, player: dict) -> tuple[int, int]:
        count = len(player.get(self.inventory, {}))
        limit = self.service._possession_limits(player)[self.kind]["result"]
        if count >= limit:
            raise ValueError(f"{self.label}栏已满。")
        return count, limit

    def active_card_matches(self, record: dict, card: dict) -> bool:
        return record[self.receipt] == card

    def create(self, player_id: str, params: dict) -> None:
        card = self.blueprint(params.get("baseId"), params.get("status"), params.get("skills"))
        self.commit_card(player_id, card)

    def commit_card(self, player_id: str, card: dict, *, versions: tuple[int, int] | None = None,
                    receipt_metadata: dict | None = None) -> None:
        key = (self.namespace, player_id)
        expected = {} if versions is None else {
            "expected_players": {player_id: versions[0]}, "expected_records": {key: versions[1]},
        }
        with state.atomic(player_ids=(player_id,), shared_keys=(key,), **expected) as unit:
            player, record = unit.players[player_id], unit.records[key] or {}
            CardGrowthServices.require_player(player)
            if record.get("active"):
                if not self.active_card_matches(record, card):
                    raise ValueError(f"请先撤回或结束当前{self.label}测试。")
                return
            self.check_capacity(player)
            owned = player.setdefault(self.inventory, {})
            occupied = owned.keys() | self.blocked(player)
            if self.storage:
                occupied |= player.get(self.storage, {}).keys()
            latest = max((int(character_id(card_id)) for card_id in occupied), default=0)
            if self.high_water:
                latest = max(latest, player.get(self.high_water, 0))
            instance = character_id(max(latest, record.get("lastId", 0)) + 1)
            if self.high_water:
                player[self.high_water] = int(instance)
            owned[instance] = card
            player["counters"][f"{self.kind}Count"] = len(owned)
            unit.records[key] = {**(receipt_metadata or {}), "_revision": record.get("_revision", 0), "active": True,
                                 "lastId": int(instance), self.receipt: deepcopy(card), "beforeCount": len(owned) - 1}

    def finish(self, player_id: str, *, remove: bool) -> None:
        key = (self.namespace, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, record = unit.players[player_id], unit.records[key]
            if not record or not record.get("active"):
                raise ValueError(f"当前没有可结束的{self.label}测试。")
            if remove:
                instance = str(record["lastId"])
                owned = player[self.inventory]
                if owned.get(instance) != record[self.receipt] or instance in self.blocked(player):
                    raise ValueError(f"{self.label}已变化、已保护或正在编队中，已保留当前存档和本次记录。")
                del owned[instance]
                player["counters"][f"{self.kind}Count"] = len(owned)
            unit.records[key] = {"_revision": record["_revision"], "active": False, "lastId": record["lastId"]}

    def request(self, params: dict, session: dict | None) -> dict:
        player_id = self.service._player_id(session)
        if not enabled() or not player_id:
            return self.service._failure(self.api, "需要登录本地测试服。")
        try:
            self.create(player_id, params)
        except ValueError as exc:
            return self.service._failure(self.api, str(exc))
        return response_shapes.success(self.api)
