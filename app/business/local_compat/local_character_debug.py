"""Local character generation for the original debug wrapper."""
from __future__ import annotations

from app import state
from app.business import response_shapes
from app.business.card_growth_services import CardGrowthServices
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER, character_wire
from app.business.local_compat.local_card_debug import ATTRIBUTES, LocalCardDebug, enabled, value
from app.state.player import revision


API = "debug/debugCreateCharacter"
NAMESPACE = "local_character_debug_v1"


class LocalCharacterDebug(LocalCardDebug):
    api = API
    namespace = NAMESPACE
    kind = "character"
    label = "武将"
    inventory = "characters"
    storage = "storedCharacters"
    high_water = CHARACTER_DEBUG_HIGH_WATER
    receipt = "character"
    item_table = "item01"
    skill_table = "skill"
    slot_count = 3

    def default_card(self, base: str, row: dict) -> dict:
        # The native debug blueprint always supplies an explicit skills dict
        # (including {}). Do not mix random defaults into it: retries compare
        # the exact blueprint against the persisted debug receipt.
        return self.service._new_character(base, row, skills={})

    def level_details(self, grade: int, level: int) -> tuple[int, int]:
        row = self.table("characterLevel").get(f"{grade}_{level}")
        if not row or "cap" not in row:
            raise ValueError("武将等级缺少原表经验或养成上限。")
        # A capped card has no remaining EXP bar, as in normal power-up.
        level_cap = self.table("characterGrade")[str(grade)]["levelCap"]
        return (0 if level == level_cap else value(row["exp"]), value(row["cap"], 1))

    def blueprint(self, base: object, status: object, skills: object) -> dict:
        card = super().blueprint(base, status, skills)
        card["exp"], cap = self.level_details(card["grade"], card["level"])
        for field, name in zip(ATTRIBUTES, ("攻击", "防御", "知略")):
            total, added = card[field], card[field + "Add"]
            if added > total:
                raise ValueError(f"{name}追加值不能超过总值。")
            if total > cap:
                raise ValueError(f"{name}总值不能超过当前等级的养成上限 {cap}。")
        card["skills"] = self.saved_slots(card["skills"])
        return card

    @staticmethod
    def saved_slots(skills: dict) -> dict:
        return {str(int(slot) - 1): skill for slot, skill in skills.items()}

    def active_card_matches(self, record: dict, card: dict) -> bool:
        previous = record[self.receipt]
        if record.get("slotBase") is None:
            # Old receipts retain the exact saved card so it can still be recalled.
            previous = {**previous, "skills": self.saved_slots(previous["skills"])}
            if card["level"] == self.table("characterGrade")[str(card["grade"])]["levelCap"]:
                previous["exp"] = 0
        return previous == card

    def preview(self, player_id: str, card: dict) -> dict:
        key = (self.namespace, player_id)
        with state.snapshot(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, record = unit.players[player_id], unit.records[key] or {}
            CardGrowthServices.require_player(player)
            if record.get("active"):
                raise ValueError("请先撤回或结束当前武将测试。")
            count, limit = self.check_capacity(player)
            return {"character": character_wire(card), "count": count, "limit": limit,
                    "versions": [revision(player), revision(record)]}

    def create(self, player_id: str, params: dict) -> None:
        versions = None
        if "versions" in params:
            raw = params["versions"]
            if (not isinstance(raw, list) or len(raw) != 2
                    or any(type(number) is not int or number < 0 for number in raw)):
                raise ValueError("预览版本无效，请重新预览。")
            versions = (raw[0], raw[1])
        card = self.blueprint(params.get("baseId"), params.get("status"), params.get("skills"))
        try:
            self.commit_card(player_id, card, versions=versions, receipt_metadata={"slotBase": 0})
        except state.StateConflictError as exc:
            if versions is None:
                raise
            raise ValueError("存档已变化，请重新预览后再确认。") from exc

    def request(self, params: dict, session: dict | None) -> dict:
        if "preview" not in params:
            return super().request(params, session)
        player_id = self.service._player_id(session)
        if not enabled() or not player_id:
            return self.service._failure(self.api, "需要登录本地测试服。")
        try:
            if params["preview"] is not True or "versions" in params:
                raise ValueError("武将预览参数无效。")
            card = self.blueprint(params.get("baseId"), params.get("status"), params.get("skills"))
            return response_shapes.success(self.api, {"preview": self.preview(player_id, card)})
        except ValueError as exc:
            return self.service._failure(self.api, str(exc))


def register(registry, gameplay) -> None:
    if enabled():
        registry.register(API, gameplay._guard(API, LocalCharacterDebug(gameplay).request))
