"""Typed item delivery shared by local grants and collection rewards.

Item categories/parameter IDs come from PC tables. Instance allocation and
whole-batch rollback are local server policy; these are not response fields.
"""
from __future__ import annotations

from copy import deepcopy
import re

from app.business import character_collection, decks
from app.business.card_issuance import GENERIC_ISSUANCE, CardIssuance
from app.business.player_services import PlayerServices, integer
from app.business.production_inventory import RESOURCES, SOULS
from app.business.storage_expansion import EXPANSION_TICKETS

EQUIP_HIGH_WATER = "localEquipDebugHighWater"
CATEGORIES = frozenset({"character", "equip", "tactics", "draft", "building", "ticket",
                        "consumable", "jewel", "artifact", "product", "parameter", "navigator",
                        "nearground", "farground", "cannonShot"})
POINT_ITEMS = {f"item11_000070{i}": key for i, key in enumerate(
    ("politicPoint", "missionPoint", "battlePoint", "politicPoint", "missionPoint", "battlePoint"), 1)}
RETIRED_PATHS = {(decks.CHARACTER_DEBUG_HIGH_WATER,), (EQUIP_HIGH_WATER,),
                 ("counters", "nextBuildingId")}


class InventoryFull(ValueError):
    """A valid reward that can be deferred; invalid rules must never be mailed."""


class ItemDelivery(PlayerServices):
    def __init__(self, service, *, issuance: CardIssuance = GENERIC_ISSUANCE,
                 record_character_history: bool = True) -> None:
        super().__init__(service)
        self.issuance = issuance
        self.record_character_history = record_character_history

    def definition(self, code: str) -> dict:
        if isinstance(code, str) and code in EXPANSION_TICKETS:
            return {"id": code, "category": "ticket", "enable": True}
        if not isinstance(code, str) or not re.fullmatch(r"item\d{2}_\d{7}", code):
            raise ValueError("invalid item id")
        row = self.table(code[:6]).get(code)
        if not isinstance(row, dict) or row.get("enable") is not True or row.get("category") not in CATEGORIES:
            raise ValueError("item is disabled or its definition is invalid")
        return row

    def category(self, code: str) -> str:
        # These pre-existing parameter routes also support small unit fixtures.
        if code in RESOURCES or code in SOULS:
            return "parameter"
        return self.definition(code)["category"]

    def amount(self, player: dict, code: str):
        category = self.category(code)
        if code in RESOURCES:
            return player["resources"][RESOURCES[code]].get("amount")
        if code in SOULS:
            return player.get("souls", {}).get(SOULS[code])
        if category == "parameter":
            if code in ("item11_0000501", "item11_0000502"):
                return player["entity"].get("exp")
            if code in POINT_ITEMS:
                return player["actionPoints"][POINT_ITEMS[code]].get("point")
            if code.startswith("item11_00008"):
                return player["resources"]["credit"].get("amount")
        row = self.definition(code)
        base = row.get("parameterId")
        if category in ("character", "equip", "building"):
            inventory = {"character": "characters", "equip": "equips", "building": "buildings"}[category]
            field = "buildingTypeId" if category == "building" else "baseId"
            return sum(card.get(field) == base for card in player.get(inventory, {}).values())
        if category == "tactics":
            return player.get("tactics", {}).get(base, {}).get("amount")
        return player.get("items", {}).get(code)

    def grant(self, player: dict, rewards: dict[str, int]) -> None:
        if not isinstance(rewards, dict) or not rewards:
            raise ValueError("nonempty item quantities required")
        # Validate and apply to a draft even when used outside a DB transaction.
        candidate = deepcopy(player)
        for code, value in rewards.items():
            self.deliver(candidate, code, integer(value, 1))
        player.clear()
        player.update(candidate)

    def deliver(self, player: dict, code: str, count: int) -> None:
        category = self.category(code)
        if code in RESOURCES:
            box = player["resources"][RESOURCES[code]]
            total = integer(integer(box.get("amount")) + count)
            if total > integer(box.get("maxAmount")):
                raise InventoryFull("resource capacity is insufficient")
            box["amount"] = total
            return
        if code in SOULS:
            box, key = player.setdefault("souls", {}), SOULS[code]
            box[key] = integer(integer(box.get(key, 0)) + count)
            return
        row = self.definition(code)
        base = row.get("parameterId")
        if category == "parameter":
            if code in ("item11_0000501", "item11_0000502"):
                player["entity"]["exp"] = integer(count + (integer(player["entity"].get("exp", 0))
                                                           if code.endswith("501") else 0))
            elif code in POINT_ITEMS:
                point = player["actionPoints"][POINT_ITEMS[code]]
                point["point"] = integer(count + (integer(point["point"]) if int(code[-1]) <= 3 else 0))
            elif code.startswith("item11_00008"):
                box = player["resources"]["credit"]
                box["amount"] = integer(integer(box.get("amount", 0)) + count)
            elif code in ("item11_0000601", "item11_0000602"):
                raise ValueError("level/cap control parameters are not inventory items; use the level debug action")
            else:
                raise ValueError("unknown parameter item effect")
            return
        if category in ("character", "equip", "building"):
            self.instances(player, category, base, count)
            return
        references = {"tactics": "tactics", "draft": "draft", "consumable": "potion",
                      "product": "product", "navigator": "navigator", "cannonShot": "cannon_shot"}
        if category in references and base not in self.table(references[category]):
            raise ValueError("item parameter reference is invalid")
        if category == "tactics":
            box = player.setdefault("tactics", {}).setdefault(base, {})
            box["amount"] = integer(integer(box.get("amount", 0)) + count)
        else:
            # Drafts already project items through getDrafts. Other stackable
            # goods retain original item IDs, as existing shop/trophy delivery.
            box = player.setdefault("items", {})
            box[code] = integer(integer(box.get(code, 0)) + count)

    def instances(self, player: dict, kind: str, base: str, count: int) -> None:
        row = self.table(kind).get(base)
        if not isinstance(row, dict):
            raise ValueError("item instance definition is missing")
        inventory = {"character": "characters", "equip": "equips", "building": "buildings"}[kind]
        owned = player.setdefault(inventory, {})
        capacity = integer(self.service._possession_limits(player)[kind]["result"])
        if len(owned) + count > capacity:
            raise InventoryFull(f"{kind} capacity is insufficient")
        occupied = owned.keys() | (player.get("storedCharacters", {}).keys() if kind == "character" else set())
        index = max((int(decks.character_id(key)) for key in occupied), default=0)
        if kind == "building":
            index = max(index, integer(player.get("counters", {}).get("nextBuildingId", 1), 1) - 1)
        else:
            water = decks.CHARACTER_DEBUG_HIGH_WATER if kind == "character" else EQUIP_HIGH_WATER
            index = max(index, integer(player.get(water, 0)))
        integer(index + count, 1)
        for offset in range(1, count + 1):
            key = str(index + offset)
            if kind == "character":
                if any(type(row.get(stat)) not in (int, float) for stat in ("atk", "def", "int")):
                    raise ValueError("character statistics are missing")
                card = self.service._new_character(base, row, issuance=self.issuance)
                if self.record_character_history:
                    character_collection.record(player, (card,))
            elif kind == "equip":
                from app.business.equip_generation import EquipGeneration

                card = EquipGeneration(self.service).create(base, row)
            else:
                card = {"instanceId": int(key), "buildingTypeId": base, "level": 1, "exp": 0,
                        "x": 0, "y": 0, "deployedMapKey": "none", "status": "none",
                        "remainedClickCount": 0, "durability": integer(row.get("durability"), 1)}
            owned[key] = card
        player.setdefault("counters", {})[f"{kind}Count"] = len(owned)
        if kind == "building":
            player["counters"]["nextBuildingId"] = index + count + 1
        else:
            player[water] = index + count
