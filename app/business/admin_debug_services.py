"""Research I policy inventory and the enabled local debug exceptions.

The original wrapper is protocol evidence, not administrator authentication.
In particular forcePresents sends client-selected rewards without a token.
See docs/analysis/research-331/results/i-infrastructure/endpoints.tsv.
"""
from __future__ import annotations

from typing import Any

from app.protocol import envelope

CONTROLLED_ADMIN = frozenset({"admin/inbox/present"})
TEST_HELPERS = frozenset({
    "debug/addCollections", "debug/addItems", "debug/debugAccelerateProduceTask",
    "debug/debugAddBuildingExp", "debug/debugCreateCharacter", "debug/debugCreateEquip",
    "debug/debugCreateQuestEncount", "debug/debugCreateRaidBossWork",
    "debug/debugGetQuestCompleteFlags", "debug/debugGradeUpBuildings",
    "debug/debugIncreasePlayerLevel", "debug/debugOpenQuest",
    "debug/debugRankingNationalPowerAddScoreWithSwitch",
    "debug/debugRentalNavigatorBarelyExpiration", "debug/dedicate",
    "debug/forceCompleteQuest", "debug/forceFeedbackFriendOffer",
    "debug/forceProgressGiganticChain", "debug/forceProgressGiganticPhase",
    "debug/forceProgressQuest", "debug/setQuestStep",
})
RETAIN_CLOSED = frozenset({
    "debug/clearBuildings", "debug/clearLastMigrateTime", "debug/debugDeleteAllCharacter",
    "debug/debugDeleteAllEquip", "debug/debugLoginCog", "debug/debugResetCreditStepCount",
    "debug/resetDedication", "debug/resetPlayer", "debug/resetQuest", "debug/withdrawTurfWar",
})
DISABLED_ENDPOINTS = CONTROLLED_ADMIN | TEST_HELPERS | RETAIN_CLOSED


def denial(api: str, session: dict[str, Any] | None = None) -> dict[str, Any] | None:
    """Allow each implemented local tool only under its own gate and a resolved session."""
    if api not in DISABLED_ENDPOINTS:
        return None
    from app.business.local_compat.local_quest_debug import FORCE_PROGRESS, QUEST_FLAGS, QUEST_OPEN, SET_QUEST_STEP, enabled
    from app.business.local_compat.local_inventory_debug import API as ADD_ITEMS, enabled as inventory_enabled
    from app.business.local_compat.local_equip_debug import API as CREATE_EQUIP, enabled as equip_enabled
    from app.business.local_compat.local_character_debug import API as CREATE_CHARACTER, enabled as character_enabled
    from app.business.local_compat.local_production_debug import API as ACCELERATE_PRODUCTION, enabled as production_enabled
    from app.business.local_compat.local_raid_debug import API as CREATE_RAID, enabled as raid_enabled
    from app.business.local_compat.local_state_debug import enabled as state_debug_enabled
    from app.business.local_compat.local_turf_campaign import WITHDRAW, enabled as turf_enabled
    from app.business.local_compat.local_national_power import DEBUG_APIS as NATIONAL_DEBUG, enabled as national_enabled
    from app.business.local_compat.local_gigantic import DEBUG_APIS as GIANT_DEBUG, enabled as giant_enabled
    from app.business.local_compat.local_cog_login import API as COG_LOGIN, enabled as cog_enabled
    from app.business.local_compat.local_player_reset import API as PLAYER_RESET, enabled as reset_enabled

    if api in {SET_QUEST_STEP, QUEST_FLAGS, QUEST_OPEN, FORCE_PROGRESS} and session and session.get("playerId") and enabled():
        return None
    if api == ADD_ITEMS and session and session.get("playerId") and inventory_enabled():
        return None
    if api == CREATE_EQUIP and session and session.get("playerId") and equip_enabled():
        return None
    if api == CREATE_CHARACTER and session and session.get("playerId") and character_enabled():
        return None
    if api == ACCELERATE_PRODUCTION and session and session.get("playerId") and production_enabled():
        return None
    if api == CREATE_RAID and session and session.get("playerId") and raid_enabled():
        return None
    if session and session.get("playerId") and state_debug_enabled(api):
        return None
    if api == WITHDRAW and session and session.get("playerId") and turf_enabled():
        return None
    if api in NATIONAL_DEBUG and session and session.get("playerId") and national_enabled():
        return None
    if api in GIANT_DEBUG and session and session.get("playerId") and giant_enabled():
        return None
    if api == COG_LOGIN and cog_enabled():
        # The handler authenticates a short-lived server-issued local ticket.
        return None
    if api == PLAYER_RESET and session and session.get("playerId") and reset_enabled():
        return None
    message = f"no stub response: {api}; administrative/debug endpoint disabled"
    # GameRestarter.cs:79-99 checks errorReason before invoking success callbacks.
    return envelope.error(envelope.ERR_UNAUTHORIZED, message, {"errorReason": message})
