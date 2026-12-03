"""Private, server-assigned provenance of a new character instance."""
from dataclasses import dataclass
from enum import StrEnum

CARD_ISSUANCE = "cardIssuance"
ISSUANCE_POLICY = "source-gated-g246-v1"


class CardChannel(StrEnum):
    GENERIC = "generic"
    STARTER = "starter"
    MISSION = "mission"
    STORY = "story"
    TRAVEL = "travel"
    SOUL = "soul"
    LOCAL_SOUL = "local-soul"
    PREMIUM_SOUL = "premium-soul"
    PAID_PACK = "paid-pack"
    RAID = "raid"
    RAID_RANKING = "raid-ranking"
    DREAM = "dream"
    GIGANTIC = "gigantic"
    SHOP = "shop"
    COLLECTION = "collection"
    EVENT = "event"
    PERK = "perk"
    STEP_BONUS = "step-bonus"
    MATERIAL_REVIEW = "material-review"


GUARANTEED_CHANNELS = frozenset({CardChannel.PERK, CardChannel.STEP_BONUS})
APPROVAL_CHANNELS = GUARANTEED_CHANNELS | frozenset({
    CardChannel.PREMIUM_SOUL, CardChannel.PAID_PACK, CardChannel.RAID,
    CardChannel.RAID_RANKING, CardChannel.DREAM, CardChannel.GIGANTIC, CardChannel.SHOP,
    CardChannel.COLLECTION, CardChannel.EVENT,
})


@dataclass(frozen=True)
class CardIssuance:
    channel: CardChannel = CardChannel.GENERIC
    reference: str = ""

    def record(self) -> dict[str, str]:
        return {"policy": ISSUANCE_POLICY, "channel": self.channel.value,
                "reference": self.reference}

    @classmethod
    def from_record(cls, record: object) -> "CardIssuance":
        # Historical or unknown provenance must never authorize a special skill.
        if not isinstance(record, dict) or record.keys() != {"policy", "channel", "reference"}:
            return GENERIC_ISSUANCE
        if record["policy"] != ISSUANCE_POLICY or not isinstance(record["reference"], str):
            return GENERIC_ISSUANCE
        try:
            return cls(CardChannel(record["channel"]), record["reference"])
        except (TypeError, ValueError):
            return GENERIC_ISSUANCE


GENERIC_ISSUANCE = CardIssuance()
