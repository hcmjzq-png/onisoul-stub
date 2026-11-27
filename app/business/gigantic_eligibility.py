"""Auditable server compatibility, never a client-supplied unlock bit.

Installed po_mission_00478/index 503 is disabled. Our policy permits a created
actor with server-derived construction, harvest, deck AND quest permissions to
join an open event. This is a local server rule, not recovered original behavior;
neither original tables nor mission completion/rewards are changed.
"""
from app.business.mission_chain import UNLOCK_BITS

POLICY = "gigantic-admission-v1: created + mission-derived construction/harvest/deck/quest + open event"
REQUIRED = sum(UNLOCK_BITS[key] for key in
               ("unlockConstruction", "unlockHarvest", "unlockDeck", "unlockQuest"))


def compatible(player: dict, derived_bits: int) -> bool:
    return bool(player.get("entity", {}).get("created") and derived_bits & REQUIRED == REQUIRED)


def unlocked(player: dict, derived_bits: int) -> bool:
    """Projection for the native button mask; never trusts cached unlockBits."""
    if not compatible(player, derived_bits):
        return False
    proofs = player.get("giganticRaidsV1", {}).get("eligibility", {})
    return any(proof.get("policy") == POLICY and proof.get("playerId") == player["entity"]["playerId"]
               and proof.get("eventId") == event_id for event_id, proof in proofs.items())


def awaken(player: dict, *, event_id: str, now: int, derived_bits: int) -> dict:
    """Called only inside successful open-event enrollment's transaction."""
    from app.business.gigantic_raids import GiganticRaids

    ledger = GiganticRaids.actor_ledger(player)
    return ledger.setdefault("eligibility", {}).setdefault(event_id, {
        "playerId": player["entity"]["playerId"], "eventId": event_id,
        "policy": POLICY, "source": "server-compatibility", "awakenedAt": now,
        "derivedBits": derived_bits,
        "missionStates": dict(player["missions"]),
    })
