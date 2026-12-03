"""Reviewed disabled donors and the only sources allowed to issue them."""
from dataclasses import dataclass

from app.business.card_issuance import CardChannel, CardIssuance


@dataclass(frozen=True)
class MaterialReward:
    item_id: str
    story_rewards: tuple[str, str]
    skills: tuple[str, str]

    def allows(self, issuance: CardIssuance) -> bool:
        return (issuance == CardIssuance(CardChannel.MATERIAL_REVIEW, self.item_id)
                or (issuance.channel == CardChannel.STORY and issuance.reference in self.story_rewards))


# Capcom 2013-06-06 (notice 1093) and the PC country reward tables.
# See docs/analysis/material-cards-unlock-20261202.md.
MATERIAL_REWARDS = {
    "chara1_02024_01": MaterialReward("item01_0202401", ("quest_3_0112_09_001", "quest_3_0112_09_101"),
                                     ("skill1_03726_01", "skill1_06347_01")),
    "chara1_02027_01": MaterialReward("item01_0202701", ("quest_3_0115_09_001", "quest_3_0115_09_101"),
                                     ("skill1_03729_01", "skill1_06350_01")),
}
MATERIAL_REWARD_ITEMS = {entry.item_id: card for card, entry in MATERIAL_REWARDS.items()}
