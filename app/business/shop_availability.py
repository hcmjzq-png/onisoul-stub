"""Ordinary shop eligibility and persistent building milestones."""
from __future__ import annotations

from collections.abc import Iterable

from app.business.mission_chain import UNLOCK_BITS
from app.business.mission_validation import state_of

SHOP_UNLOCKS = "shopUnlockedItems"

# The original G1 Lv7 factory milestones open the corresponding automatic
# resource goods. This server uses those same milestones for processing shops.
PROCESSING_SHOPS = {
    "building200_041_01_01_1_1": ("shop0000032", "shop0000043"),  # Food
    "building200_039_01_01_1_1": ("shop0000033", "shop0000044"),  # Wood
    "building200_040_01_01_1_1": ("shop0000034", "shop0000045"),  # Iron
}
DECOR_SHOPS = {
    5: ("shop0000080", "shop0000081", "shop0000082"),
    10: ("shop0000617",),
}


def shop_item_is_open(player: dict, code: str, row: dict) -> bool:
    return bool(player["unlockBits"] & UNLOCK_BITS["unlockShop"]) and (
        row.get("isInitialSale") is True or code in player.get(SHOP_UNLOCKS, ())
    )


def restore_building_shop_unlocks(player: dict, definitions: dict) -> None:
    buildings = player["buildings"].values()
    if isinstance(player.get(SHOP_UNLOCKS), list):
        # Existing ledgers need only the earlier castle repair and the source
        # milestones used by the new processing shops.
        buildings = (
            record for record in buildings if isinstance(record, dict) and (
                record.get("buildingTypeId") in PROCESSING_SHOPS or (
                    record.get("deployedMapKey") == "map001"
                    and definitions.get(record.get("buildingTypeId"), {}).get("category") == "castle"
                )
            )
        )
    remember_shop_unlocks(player, definitions, buildings)


def remember_compatibility_shop_unlocks(player: dict, mission_rows: dict) -> None:
    saved = player.get(SHOP_UNLOCKS)
    unlocked = {item for item in saved if isinstance(item, str)} if isinstance(saved, list) else set()
    earned = {shop for resource, shop in PROCESSING_SHOPS.values() if resource in unlocked}
    for level, shops in DECOR_SHOPS.items():
        if player["entity"]["level"] >= level:
            earned.update(shops)
    # The next original commission requires a finished swamp.
    predecessor = "po_mission_00293"
    if predecessor in mission_rows and state_of(player, mission_rows, predecessor) == "closed":
        earned.add("shop0000616")
    if earned - unlocked:
        player[SHOP_UNLOCKS] = sorted(unlocked | earned)


def remember_shop_unlocks(player: dict, definitions: dict, buildings: Iterable[dict]) -> None:
    saved = player.get(SHOP_UNLOCKS)
    unlocked = {item for item in saved if isinstance(item, str)} if isinstance(saved, list) else set()
    for record in buildings:
        if not isinstance(record, dict) or record.get("status") not in ("none", "waiting", "producing"):
            continue
        level = record.get("level")
        if type(level) not in (int, float):
            continue
        row = definitions.get(record.get("buildingTypeId"), {})
        for number in range(1, 4):
            target_level = row.get(f"openLevel{number}")
            targets = row.get(f"openShopItemId{number}")
            if isinstance(targets, list) and type(target_level) is int and 1 <= target_level <= level:
                unlocked.update(item for item in targets if isinstance(item, str) and item)
    player[SHOP_UNLOCKS] = sorted(unlocked)
