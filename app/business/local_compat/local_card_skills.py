"""Test-profile skill assignment for newly issued cards and legacy empty slots."""
from __future__ import annotations

from secrets import choice

from app.business.card_issuance import CARD_ISSUANCE


# Plain defensive skills with definitions and descriptions in the PC bundle.
COMMON_POOL = ("skill1_04001_01", "skill1_04006_01", "skill1_04011_01")
# Keys are (grant kind, country or reward ID, item ID). Add only known sources.
LIMITED_POOLS: dict[tuple[str, ...], tuple[str, ...]] = {}
LEGACY_MARKER = "localCardSkillsV1"
ENABLE_FILE = "local-card-skills.enabled"


class LocalCardSkills:
    def __init__(self, definitions: dict) -> None:
        self.available = frozenset(definitions)

    def roll(self, source: tuple[str, ...] = ()) -> dict:
        limited_ids = {skill for pool in LIMITED_POOLS.values() for skill in pool}
        common = tuple(skill for skill in COMMON_POOL if skill not in limited_ids)
        pool = [skill for skill in (*common, *LIMITED_POOLS.get(source, ()))
                if skill in self.available]
        if not pool:
            return {}
        # G2 is the first awakening grade used by this test pool.
        # 待验证: slot assignment, remaining initial values and uniform weights.
        return {"1": {"id": choice(pool), "learning": 2, "level": 1,
                      "exp": 0, "visible": True}}

    def backfill(self, player: dict) -> None:
        if player.get(LEGACY_MARKER) or not self.available:
            return
        complete = True
        for inventory in ("characters", "storedCharacters"):
            cards = player.get(inventory)
            if not isinstance(cards, dict):
                continue
            for card in cards.values():
                if not isinstance(card, dict) or not card.get("baseId") or CARD_ISSUANCE in card:
                    continue
                if card.get("skills") not in (None, {}):
                    continue
                slots = self.roll()
                if slots:
                    card["skills"] = slots
                else:
                    complete = False
        if complete:
            player[LEGACY_MARKER] = True
