"""Shared trophy delivery: exact inventory, capacity-only parcels and replay view."""
from copy import deepcopy

from app.business.card_issuance import CardChannel, CardIssuance
from app.business.collection_rewards import CollectionServices
from app.business.reward_delivery import grant_or_parcel
from app.business.social_inbox_services import SocialInboxServices


def inventory_status(player: dict) -> dict:
    return {"resources": deepcopy(player["resources"]),
        "actionPoints": deepcopy(player["actionPoints"]), "entity": deepcopy(player["entity"]),
        "characterCount": len(player.get("characters", {})), "equipCount": len(player.get("equips", {})),
        "inboxParcelCount": len(SocialInboxServices.ledger(player)["pending"])}


def trophy_result(player: dict, response: dict, progress: dict) -> dict:
    # Old receipts predate these maps. Rewards remain frozen; current progress
    # and absolute inventory prevent delayed replies from reverting the UI.
    return {"characters": {}, "equips": {}, "toInbox": {}, **deepcopy(response),
        "progress": progress, "inventoryStatus": inventory_status(player)}


def grant_trophy(service, player: dict, rule: dict, *, scope: str, period: str, now: float,
                 rewards: dict | None = None, card_issuance: CardIssuance | None = None) -> dict:
    if rewards is None:
        rewards = CollectionServices(service).reward(rule["clearReward"], player["entity"]["country"], table="reward06_trophy")
    cards, equips = set(player.get("characters", {})), set(player.get("equips", {}))
    identity = scope + ":" + period + ":" + rule["id"]
    deferred = grant_or_parcel(service, player, rewards, issuance_id="trophy:" + identity,
        authority="trophy", reference=identity, created_time=now,
        card_issuance=card_issuance or CardIssuance(CardChannel.EVENT, identity))
    return {"rewards": rewards, "toInbox": deferred,
        "characters": {key: {} for key in player.get("characters", {}).keys() - cards},
        "equips": {key: {} for key in player.get("equips", {}).keys() - equips}}
