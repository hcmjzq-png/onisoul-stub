"""Conservative *issuance* gate, independent from the original refresh pools.

Both ordinary PvE and VS must be able to execute a new default skill. This
does not rewrite saved slots or alter paid refresh odds. Conditional skills
still require their documented formation/stat conditions to fire.
"""
from app.business.combat_rules import (
    SkillBattleMode, activation_chance, allows_battle_mode, battle_skill_rule,
)
from app.business.player_skill_effects import skill_description
from app.business.vs_combat import VsCombat
from app.business.vs_skill_effects import compile_vs_effects


def issuance_rule_status(definition: dict, messages: dict) -> str:
    if definition.get("type") != "battle":
        return "not_battle"
    row = dict(definition, _description=skill_description(messages, definition))
    try:
        if any(not allows_battle_mode(row, mode) for mode in (
                SkillBattleMode.VS, SkillBattleMode.STORY_MONSTER,
                SkillBattleMode.RAID_BOSS, SkillBattleMode.GIGANTIC_RAID_BOSS)):
            return "restricted_battle_mode"
        if activation_chance(row, 1) <= 0:
            return "inactive"
        effects, status = battle_skill_rule(row, pve=True)
        if status != "ready" or not effects:
            return status if status != "ready" else "no_effect"
        effects, status = compile_vs_effects(row)
        if status != "ready" or not effects:
            return status if status != "ready" else "no_effect"
        if not all(VsCombat.supports(effect) for effect in effects):
            return "unsupported_vs_action"
        if VsCombat.needs_reward_base(effects):
            return "unimplemented_reward_base"
    except (KeyError, TypeError, ValueError, ZeroDivisionError):
        return "invalid_skill_definition"
    return "ready"
