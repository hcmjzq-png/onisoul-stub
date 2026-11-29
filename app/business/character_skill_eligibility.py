"""Validate approved source skills and all-purpose ordinary refresh candidates."""
from app.business.combat_rules import (
    LIVE_MODES, SkillBattleMode, activation_chance, allows_battle_mode, battle_skill_rule,
)
from app.business.player_skill_effects import skill_description


def issuance_rule_status(definition: dict, messages: dict, *, generic: bool = False) -> str:
    if definition.get("type") != "battle":
        return "not_battle"
    row = dict(definition, _description=skill_description(messages, definition))
    try:
        # Ordinary candidates remain all-purpose. Historical exact-source slots
        # can carry a skill for any applicable implemented calculator mode.
        required = LIVE_MODES if generic else tuple(SkillBattleMode)
        modes = [mode for mode in required if allows_battle_mode(row, mode)]
        if not modes or generic and len(modes) != len(required):
            return "restricted_battle_mode"
        if activation_chance(row, 1) <= 0:
            return "inactive"
        statuses = [battle_skill_rule(row, mode=mode)[1] for mode in modes]
        if generic:
            return next((status for status in statuses if status != "ready"), "ready")
        return "ready" if "ready" in statuses else statuses[0]
    except (KeyError, TypeError, ValueError, OverflowError, ZeroDivisionError):
        return "invalid_skill_definition"
