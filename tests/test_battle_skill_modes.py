from random import Random

import pytest

from app.business.character_skill_eligibility import issuance_rule_status
from app.business.combat_rules import Combat, Fighter, MAX_BATTLE_STAT, SkillBattleMode, battle_skill_rule
from app.business.vs_combat import VsCombat
from tests.test_vs_combat import DEFINES


def card(side="attacker", position="1st", *, attribute="oni", troop="gun", category="troops"):
    return Fighter(side, position, {"atk": 100, "def": 50, "int": 20}, attribute, category, troop)


def ability(text, *, modes=None, **fields):
    return dict(id="skill_fixture", type="battle", conditionType="normal", sign="none", multiple=True,
                timing="round", battleType=[0] if modes is None else modes, ratio=100, _description=text) | fields


@pytest.mark.parametrize("allowed", [*[[int(mode)] for mode in SkillBattleMode], [0], [], [4, 7, 9], [1, 3, 8]])
def test_original_modes_are_independent_at_preflight_and_activation(allowed):
    for mode in SkillBattleMode:
        owner, rival = card(), card("defender")
        row = ability("自身攻击上升20%。", modes=allowed)
        owner.skills = [(row, 1)]
        expected = allowed in ([0], []) or mode in allowed
        assert (battle_skill_rule(row, mode=mode)[1] == "ready") is expected
        if mode in (SkillBattleMode.VS, SkillBattleMode.SIEGE, SkillBattleMode.STRATEGY):
            combat = VsCombat([owner], [rival], Random(1), DEFINES, {}, mode=mode)
            combat.phase("round", [owner], [rival])
        else:
            combat = Combat([owner], [rival], Random(1), mode)
            combat.turn(owner, rival)
        assert owner.stats["atk"] == (120 if expected else 100)
        assert combat.skill_count == int(expected)


def test_exact_source_accepts_one_mode_while_ordinary_candidates_stay_all_purpose():
    row = ability("", modes=[8], desc="desc")
    messages = {"desc": {"tw": "自身攻击上升20%。"}}
    assert issuance_rule_status(row, messages) == "ready"
    assert issuance_rule_status(row, messages, generic=True) == "restricted_battle_mode"
    assert issuance_rule_status(dict(row, battleType=[0]), messages, generic=True) == "ready"
    for malformed in (3, [True], ["8"], None, [0, 99]):
        assert issuance_rule_status(dict(row, battleType=malformed), messages) == "restricted_battle_mode"


def test_count_match_relative_slots_and_transfer_use_live_parameters():
    owner, ally, other = card(), card(position="2nd"), card(position="5th", troop="blade")
    rival = card("defender", "monster", category="class4", attribute="evil")
    combat = Combat([owner, ally, other], [rival], Random(1), SkillBattleMode.RAID_BOSS)
    owner.skills = [(ability("接受效果的对象攻击上升50%。", conditionType="match_friends",
                             condition1A="self", condition1B="countGun", condition2A="value", condition2B=1,
                             sign="higherEqual"), 1),
                    (ability("自身与自身「后方」的1名武将攻击、防御和智略上升40%。\n"
                             "双方部队的智略的100%追加至自身攻击。\n"
                             "自身攻击的50%让部队的大将吸收。", id="skill_transfer"), 1)]
    combat.turn(owner, rival)
    assert owner.stats == {"atk": 153, "def": 70, "int": 28}
    assert ally.stats == {"atk": 210, "def": 70, "int": 28}
    assert other.stats == {"atk": 253, "def": 50, "int": 20}
    assert combat.process["0"]["value"]["target"]["target1"] == {"attacker": {"0": "1st", "1": "2nd"}}


def test_seal_immunity_and_unseal_follow_attack_then_defense_order():
    owner, rival = card(), card("defender")
    activate = ability("自身攻击上升100%。", id="skill_boost")
    seal = ability("封印对方的技能。", id="skill_seal")
    react = ability("解除自身所遭受的技能封印效果。", id="skill_react", condition1A="self",
                    condition1B="activeEffect", condition2A="skillCancel", condition2B="active")
    immune = ability("避免自身遭受技能封印效果的攻击。", id="skill_immunity", timing="battle")
    owner.skills, rival.skills = [(seal, 1)], [(react, 1), (activate, 1)]
    combat = Combat([owner], [rival], Random(1), SkillBattleMode.VS)
    combat.phase("round", [owner], [rival])
    assert not rival.sealed and rival.stats["atk"] == 200
    rival.skills.insert(0, (immune, 1))
    combat.phase("battle", [owner], [rival])
    combat.phase("round", [owner], [rival])
    assert not rival.sealed and rival.stats["atk"] == 400
    assert [step["value"]["id"] for step in combat.process.values() if step["event"] == "execSkill"] == [
        "skill_seal", "skill_react", "skill_boost", "skill_immunity", "skill_seal", "skill_boost"]


def test_hp_conditions_and_pve_skill_dependencies_use_current_battle_state():
    owner, rival = card(), card("defender", "monster", category="class4")
    follow = ability("自身发动「斗念律‧一波」时，部队攻击上升40%。", id="skill_follow")
    lead = ability("自身攻击上升20%。", id="skill_lead", _name="斗念律‧一波",
                   condition1A="rival", condition1B="hpRatio", sign="lowerEqual", condition2A="value", condition2B=50)
    owner.skills = [(lead, 1), (follow, 1)]
    combat = Combat([owner], [rival], Random(1), SkillBattleMode.RAID_BOSS)
    for health in ((0, 0), (51, 100), (51, 101)):
        combat.health["defender"] = health
        combat.turn(owner, rival)
    assert owner.stats["atk"] == 100
    combat.health["defender"] = 50, 100
    combat.turn(owner, rival)
    assert owner.stats["atk"] == 168
    assert combat.skill_count == 2


def test_critical_swap_and_chain_are_bounded_and_mode_specific():
    owner, rival = card(), card("defender", "monster")
    row = ability("自身的攻击与智略互换。\n自身致命一击发动率上升100%。\n"
                  "自身致命一击效果增加150%。\n攻击巨大恶鬼罗刹时连锁数增加1。", modes=[9])
    owner.skills = [(row, 1)]
    combat = Combat([owner], [rival], Random(1), SkillBattleMode.GIGANTIC_RAID_BOSS)
    combat.turn(owner, rival)
    assert owner.stats == {"atk": 20, "def": 50, "int": 100}
    assert owner.hit(rival, combat.rng) == (30, True)
    assert combat.chain_bonus == 1
    for action, amount in (("paramDownRatio", 10**9), ("paramUp", 10**90), ("paramUpRatio", 10**9)):
        combat.apply_effect(owner, owner, rival, action, "attack", amount)
        assert 0 <= owner.stats["atk"] <= MAX_BATTLE_STAT
    assert battle_skill_rule(row, mode=SkillBattleMode.RAID_BOSS) == ((), "restricted_battle_mode")
