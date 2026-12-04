"""Local equipment generation for the original debug wrapper."""
from __future__ import annotations

import hashlib
import json
import random

from app.business.local_compat.local_card_debug import LocalCardDebug, enabled
from app.business.item_delivery import EQUIP_HIGH_WATER
from app.business.equip_generation import EquipGeneration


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
        return EquipGeneration(self.service, draw=self._debug_draw).create(base, row)

    def blueprint(self, base, status, skills):
        # The reversible debug action compares its blueprint with a saved
        # receipt on retries. Seed this debug-only blueprint by its full input;
        # ordinary rewards call EquipGeneration directly and roll independently.
        seed = hashlib.sha256(json.dumps([base, status, skills], sort_keys=True).encode()).digest()
        self._debug_draw = random.Random(seed).randrange
        card = super().blueprint(base, status, skills)
        EquipGeneration(self.service, draw=self._debug_draw).awaken(
            card, self.table("equip")[base], 1, card["grade"])
        return card


def register(registry, gameplay) -> None:
    if enabled():
        registry.register(API, gameplay._guard(API, LocalEquipDebug(gameplay).request))
