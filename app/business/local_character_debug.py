"""Local character generation for the original debug wrapper."""
from __future__ import annotations

from app.business.decks import CHARACTER_DEBUG_HIGH_WATER
from app.business.local_card_debug import LocalCardDebug, enabled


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


def register(registry, gameplay) -> None:
    if enabled():
        registry.register(API, gameplay._guard(API, LocalCharacterDebug(gameplay).request))
