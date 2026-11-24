"""Local equipment generation for the original debug wrapper."""
from __future__ import annotations

from app.business.local_card_debug import ATTRIBUTES, LocalCardDebug, enabled
from app.business.item_delivery import EQUIP_HIGH_WATER


API = "debug/debugCreateEquip"
NAMESPACE = "local_equip_debug_v1"


class LocalEquipDebug(LocalCardDebug):
    api = API
    namespace = NAMESPACE
    kind = "equip"
    label = "装备"
    inventory = "equips"
    high_water = EQUIP_HIGH_WATER
    receipt = "equipment"
    item_table = "item16"
    skill_table = "equipSkill"
    slot_count = 6

    def default_card(self, base: str, row: dict) -> dict:
        return {"baseId": base, "combinedPoint": 0, "skills": {},
                **{field: row[f"{field}Min"] for field in ATTRIBUTES}}


def register(registry, gameplay) -> None:
    if enabled():
        registry.register(API, gameplay._guard(API, LocalEquipDebug(gameplay).request))
