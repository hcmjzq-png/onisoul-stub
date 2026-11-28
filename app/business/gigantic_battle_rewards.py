"""Safe subset of the three original reward15_01 rows, with durable gaps.

Group A is a weighted, guaranteed black-soul group handled by the existing
reward-group resolver. The independent slots' original probability algorithm
and country_*_random source are unverified: retain all raw slots as pending;
do not reinterpret reward99_country's _self mapping as random probabilities.
"""
from copy import deepcopy
from random import Random
from typing import TYPE_CHECKING

from app.business.card_issuance import CardChannel, CardIssuance
from app.business.collection_rewards import CollectionServices
from app.business.reward_delivery import grant_or_parcel

if TYPE_CHECKING:
    from app.business.gigantic_raids import GiganticRaids


def grant_basic(raids: "GiganticRaids", player: dict, event: dict, row: dict, difficulty: int,
                operation: str, now: int) -> tuple[dict, dict]:
    rewards = row.get("reward")
    if not rewards:
        return {}, {}  # Old minimal fixtures have no source reference.
    reference = rewards[difficulty]
    source = raids.extra_table("reward15_gigantic").get(reference)
    eid, pid = event["id"], player["entity"]["playerId"]
    country = player["giganticRaidsV1"]["events"][eid]["country"]
    saved = player["giganticRaidsV1"]["events"][eid].get("basicRewards", {}).get(operation)
    if saved:
        if saved["rewardId"] != reference or saved["countryId"] != country:
            raise ValueError("gigantic basic reward operation conflict")
        return deepcopy(saved["reward"]), deepcopy(saved["toInbox"])
    receipt = dict(rewardId=reference, countryId=country, status="pending",
                   operationId=operation, reward={}, toInbox={})
    if source is None:
        receipt["reason"] = "missingOriginalRewardRow"
    else:
        receipt["source"] = deepcopy(source)
        definition, unresolved = {}, []
        for i in range(1, 11):
            code = source.get(f"itemId{i}")
            if code in (None, "", "none"):
                continue
            slot = {field: source.get(field) for field in
                    (f"group{i}", f"ratio{i}min", f"ratio{i}max", f"itemId{i}", f"count{i}min", f"count{i}max")}
            if source.get(f"group{i}") == "A" and code == "item11_0001601":
                definition.update(slot)
            else:
                unresolved.append(dict(slot=i, source=slot, reference=code,
                    reason="missingRandomRewardTable" if code.endswith("_random") else "independentProbabilityUnverified"))
        if definition:
            rng = Random("gigantic-basic-v1:" + eid + ":" + pid + ":" + operation)
            granted = CollectionServices(raids.service, random_number=rng.randrange).reward(
                reference, country, table="reward15_gigantic", definition=definition)
            overflow = grant_or_parcel(raids.service, player, granted,
                issuance_id="gigantic-basic:" + eid + ":" + operation,
                authority="gigantic", reference=reference, created_time=now,
                card_issuance=CardIssuance(CardChannel.GIGANTIC, eid + ":" + reference))
            receipt.update(reward=granted, toInbox=overflow)
        receipt.update(unresolvedSlots=unresolved, status="pending" if unresolved else "issued")
    player["giganticRaidsV1"]["events"][eid].setdefault("basicRewards", {})[operation] = receipt
    return deepcopy(receipt["reward"]), deepcopy(receipt["toInbox"])
