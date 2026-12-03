"""Normal reward inventory and capacity-only overflow to durable reward parcels."""
from __future__ import annotations

from copy import deepcopy

from app.business.card_issuance import GENERIC_ISSUANCE, CardIssuance
from app.business.character_material_rewards import MATERIAL_REWARDS, MATERIAL_REWARD_ITEMS
from app.business.character_skill_policy import skill_policy
from app.business.item_delivery import ItemDelivery, InventoryFull
from app.business.player_services import integer
from app.business.production_inventory import RESOURCES, SOULS, PLAYER_EXP
from app.business.gigantic_reward_tables import original_table
from app.tables import MissingTableError, UnknownTableError, TableError

REWARD_CATEGORIES = frozenset({"character", "equip", "tactics", "draft", "ticket",
                               "consumable", "jewel", "artifact"})


class RewardDelivery(ItemDelivery):
    def table(self, name: str) -> dict:
        # Original ranking dependencies are a small audited fallback, also used
        # when claiming the resulting inbox parcel. Existing tables win.
        support = original_table(name)
        try:
            rows = self.service.catalog.load(name)
        except (KeyError, MissingTableError, UnknownTableError):
            if not support:
                raise ValueError("stub has no assets: required reward table " + name)
            rows = {}
        except TableError as exc:
            raise ValueError("invalid installed reward table: " + name) from exc
        return {**support, **rows}

    def definition(self, code: str) -> dict:
        if code in MATERIAL_REWARD_ITEMS:
            base = MATERIAL_REWARD_ITEMS[code]
            if not MATERIAL_REWARDS[base].allows(self.issuance):
                raise ValueError("item is disabled outside its approved inheritance reward source")
            row = self.table("item01").get(code, {})
            if row.get("enable") is not False or row.get("category") != "character" or row.get("parameterId") != base:
                raise ValueError("no stub response: reviewed inheritance material item changed")
            return row
        # Four original ranking prizes are retired in BOTH original/installed
        # item01. Reward-only allowlist, never enable them in shops or alter raw
        # table values; inbox redemption must follow the same route.
        retired = {"item01_0203901": "chara1_02039_01", "item01_0204001": "chara1_02040_01",
                   "item01_0204501": "chara1_02045_01", "item01_0204601": "chara1_02046_01"}
        if code in retired:
            row = self.table("item01").get(code, {})
            if row.get("category") == "character" and row.get("parameterId") == retired[code]:
                return row
        return super().definition(code)

    def validate(self, rewards: dict) -> dict[str, int]:
        if not isinstance(rewards, dict) or not rewards:
            raise ValueError("nonempty reward quantities required")
        result = {}
        references = {"character": "character", "equip": "equip", "tactics": "tactics",
                      "draft": "draft", "consumable": "potion"}
        for code, value in rewards.items():
            amount = integer(value, 1)
            if code in SOULS:
                integer(self.table("defines")["soul_limit"]["value"], 1)
            if code not in {*RESOURCES, *SOULS, PLAYER_EXP}:
                row = self.definition(code)
                kind = row["category"]
                if kind not in REWARD_CATEGORIES:
                    raise ValueError("parcel reward category is not implemented")
                if kind in references:
                    definition = self.table(references[kind]).get(row.get("parameterId"))
                    if not isinstance(definition, dict):
                        raise ValueError("reward item parameter reference is invalid")
                    if kind == "consumable" and definition.get("itemID") != code:
                        raise ValueError("reward consumable reverse reference is invalid")
                    if kind == "character":
                        if any(type(definition.get(stat)) not in (int, float) for stat in ("atk", "def", "int")):
                            raise ValueError("reward character statistics are missing")
                        skill_policy(self.service).validate_issuance(row["parameterId"], definition, self.issuance)
            result[code] = amount
        return result

    def deliver(self, player: dict, code: str, count: int) -> None:
        if code == PLAYER_EXP:
            player["entity"]["exp"] = integer(integer(player["entity"].get("exp", 0)) + count)
            return
        if code in SOULS:
            limit = integer(self.table("defines")["soul_limit"]["value"], 1)
            if integer(player.get("souls", {}).get(SOULS[code], 0)) + count > limit:
                raise InventoryFull("soul capacity is insufficient")
        super().deliver(player, code, count)

    def grant(self, player: dict, rewards: dict) -> None:
        super().grant(player, self.validate(rewards))


def grant_or_parcel(service, player: dict, rewards: dict, *, issuance_id: str,
                    authority: str, reference: str, created_time: float,
                    card_issuance: CardIssuance = GENERIC_ISSUANCE,
                    record_character_history: bool = True) -> dict:
    """All direct, or one entire parcel; local policy, no silent truncation.

    The caller owns the same player transaction and its gameplay receipt. Bad
    items/rules fail before queueing. A capacity error alone may defer rewards.
    """
    already_queued = issuance_id in player.get("socialInboxIssuances", {}).get("grants", {})
    needs_material_source = isinstance(rewards, dict) and bool(rewards.keys() & MATERIAL_REWARD_ITEMS.keys())
    issuance = card_issuance if not already_queued or needs_material_source else GENERIC_ISSUANCE
    delivery = RewardDelivery(service, issuance=issuance, record_character_history=record_character_history)
    amounts = delivery.validate(rewards)
    if already_queued:
        from app.business.social_inbox_services import SocialInboxServices

        SocialInboxServices(service).stage_parcel(player, issuance_id=issuance_id,
            source={"kind": "gameplay", "authority": authority, "reference": reference},
            rewards=amounts, created_time=created_time, card_issuance=card_issuance)
        return deepcopy(amounts)
    candidate = deepcopy(player)
    try:
        delivery.grant(candidate, amounts)
    except InventoryFull:
        from app.business.social_inbox_services import SocialInboxServices

        SocialInboxServices(service).stage_parcel(player, issuance_id=issuance_id,
            source={"kind": "gameplay", "authority": authority, "reference": reference},
            rewards=amounts, created_time=created_time, card_issuance=card_issuance)
        return deepcopy(amounts)
    player.clear()
    player.update(candidate)
    return {}
