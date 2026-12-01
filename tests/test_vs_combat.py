from copy import deepcopy
from random import Random
from types import SimpleNamespace
from unittest import TestCase

from app.business.combat_rules import Fighter
from app.business.vs_combat import VsCombat, VsFormation


DEFINES = {key: {"value": value} for key, value in {
    "critical_activate_ratio": 0.1, "critical_effect_ratio": 1.5,
    "skill_activate_up_max": 30, "skill_activate_down_max": 30,
    "skill_activate_min": 5, "skill_activate_max": 95,
    "equip_skill_activate_up_max": 30, "equip_skill_activate_down_max": 30,
    "equip_skill_activate_min": 5, "equip_skill_activate_max": 100,
}.items()}


def fighter(side, **stats):
    return Fighter(side, "1st", {"atk": 100, "def": 100, "int": 100} | stats, "human")


def skill(text, **overrides):
    return dict(id="skill_test", category="both", type="battle", battleType=[1],
                timing="round", multiple=True, ratio=100, conditionType="normal", sign="none",
                _description=text) | overrides


def battle(a, d, seed=0):
    return VsCombat([a], [d], Random(seed), deepcopy(DEFINES), {"attacker": "human", "defender": "evil"})


class VsCombatTests(TestCase):
    def test_equipment_group_numbers_do_not_block_unrelated_character_skills(self):
        for equipment_first in (False,True):
            with self.subTest(equipment_first=equipment_first):
                a,d=fighter("attacker"),fighter("defender")
                hero=skill("自身的攻击上升40%。",id="skill_hero",group=2004,multiple=False)
                gear=skill("自身的攻击上升10%。",id="eskill_gear",group=2004,
                           multiple=False,_equipment=True)
                a.skills=[(r,1) for r in ([gear,hero] if equipment_first else [hero,gear])]
                combat=battle(a,d,seed=3)
                combat.phase("round",[a],[d])
                self.assertEqual(a.stats["atk"],154)
                self.assertEqual(combat.skill_count,2)
                self.assertEqual({e["value"]["id"] for e in combat.process.values() if e["event"]=="execSkill"},
                                 {"skill_hero","eskill_gear"})

    def test_group_evolutions_still_deduplicate_within_each_skill_source_and_side(self):
        a,d=fighter("attacker"),fighter("defender")
        follower=fighter("attacker");follower.position="2nd"
        for card in (a,follower,d):
            card.skills=[(skill("自身的攻击上升40%。",id="skill_"+card.position,group=2004,multiple=False),1),
                         (skill("自身的攻击上升10%。",id="eskill_"+card.position,group=2004,
                                multiple=False,_equipment=True),1)]
        combat=VsCombat([a,follower],[d],Random(3),deepcopy(DEFINES),
                        {"attacker":"human","defender":"evil"})
        combat.phase("round",[a,follower],[d])
        self.assertEqual((a.stats["atk"],follower.stats["atk"],d.stats["atk"]),(154,100,154))
        self.assertEqual(combat.skill_count,4)

    def test_character_skill_slots_control_noncommuting_effects_not_learning_grades(self):
        p=dict(entity=dict(country="country30"),characters={"1":dict(baseId="card",grade=6,level=1,
            atk=100,**{"def":10,"int":1},voice=0,skills={
                "2":dict(id="skill_double",learning=2,level=1),
                "1":dict(id="skill_swap",learning=6,level=1)})},
            decks={"attack":{"0":dict(ids={"0":"1"},equip={},tactics={})}})
        definitions={"skill_swap":skill("自身的攻击与防御互换。",id="skill_swap"),
                     "skill_double":skill("自身的攻击上升100%。",id="skill_double")}
        tables={"character":{"card":dict(attribute="human",troopClass="blade",sex="male",characterCode=1)},
            "item01":{"i":dict(parameterId="card",nameId="NAME")},"item01Message.json":{"NAME":{"tw":"将"}},
            "skill":definitions,"skillMessage.json":{}}
        formation=VsFormation(SimpleNamespace(catalog=SimpleNamespace(load=tables.__getitem__)))
        # skill_description reads source text from the message table.
        for code,row in definitions.items():
            row["desc"]=code
            tables["skillMessage.json"][code]={"tw":row["_description"]}
        before=deepcopy(p)
        attackers,_=formation.formation(p)
        defender=fighter("defender",**{"def":15})
        defines=deepcopy(DEFINES)
        defines["critical_activate_ratio"]["value"]=0
        combat=VsCombat(attackers,[defender],Random(1),defines,{"attacker":"human","defender":"evil"})
        combat.phase("round",attackers,[defender])
        self.assertEqual([e["value"]["id"] for e in combat.process.values() if e["event"]=="execSkill"],
                         ["skill_swap","skill_double"])
        self.assertEqual(attackers[0].stats,{"atk":20,"def":100,"int":1})
        # Sorting by learning would double first, then swap to attack 10 and lose.
        self.assertEqual(combat.compare_round(attackers[0],defender)[0],"attacker")
        self.assertEqual(p,before)
        p["characters"]["1"]["grade"]=2
        locked,_=formation.formation(p)
        self.assertEqual([row["id"] for row,level in locked[0].skills],["skill_double"])

    def test_missing_direction_is_not_guessed_for_unknown_or_changed_source_rows(self):
        for overrides in ({}, {"id":"skill1_09067_01","group":9066,"changeId":"none"},
                          {"id":"skill1_09067_01","group":999,"changeId":"skill1_09068_01"},
                          {"id":"skill1_09067_01","group":9066,"changeId":"skill1_09068_01",
                           "_description":"对方的智略59%。"}):
            with self.subTest(overrides=overrides):
                a, d = fighter("attacker"), fighter("defender")
                a.skills = [(skill("对方的智略58%。",**overrides),1)]
                with self.assertRaisesRegex(ValueError,"unsupported_effect"):
                    battle(a,d)

    def test_unknown_equipment_condition_stays_dormant(self):
        a, d = fighter("attacker"), fighter("defender")
        a.skills = [(skill("※尚未支持的条件时发动。\n自身的攻击上升10%。",
                           id="eskill_unknown", _equipment=True), 1)]
        combat = battle(a, d)
        before = dict(a.stats)
        combat.phase("round", [a], [d])
        self.assertEqual(a.stats, before)
        self.assertEqual(combat.skill_count, 0)

    def test_faction_bonus_uses_each_players_attribute_and_attack_defense_role(self):
        a, d = fighter("attacker"), fighter("defender")
        d.attribute = "evil"
        combat = battle(a, d)
        rows = {}
        for number, category, stat in ((1, "attack", "attack"), (2, "defense", "defense")):
            rows[str(number)] = dict(id="effect" + str(number), category=category, type="none", rule="none",
                timing="battle", activateRatio=100, multiple=True, conditionType="normal",
                condition1A="self", condition1B="playerAttribute", condition2A="self", condition2B="characterAttribute",
                sign="equal", effect1Target="self", effect1Action="paramUpRatio", effect1ValueA=stat, effect1ValueB=25)
        combat.apply_factions(rows)
        self.assertEqual(a.stats, {"atk": 125, "def": 100, "int": 100})
        self.assertEqual(d.stats, {"atk": 100, "def": 125, "int": 100})
        self.assertEqual(combat.skill_count, 0)  # Passive faction effects are not learned skills.

    def test_sparse_opponent_does_not_borrow_a_character_from_another_position(self):
        a, d = fighter("attacker"), fighter("defender")
        d.position = "3rd"
        combat = battle(a, d)
        empty = combat.opponent(d, [a])
        self.assertEqual(empty.category, "empty")
        self.assertEqual(combat.targets("rival", d, empty), [])

    def test_equipment_conditions_and_effects_share_actual_skill_execution(self):
        a, d = fighter("attacker", atk=200), fighter("defender")
        a.skills = [(skill("发动率：{0}\n自身的攻击上升3～6%。", id="eskill_test", _equipment=True), 1)]
        combat = battle(a, d)
        combat.phase("round", [a], [d])
        self.assertTrue(206 <= a.stats["atk"] <= 212)
        self.assertEqual(combat.skill_count, 1)
        self.assertTrue(any(e["event"] == "execSkill" and e["value"]["id"] == "eskill_test" for e in combat.process.values()))

    def test_cross_player_stat_exchange_changes_both_replay_parameters(self):
        a, d = fighter("attacker", int=300), fighter("defender", **{"def": 20})
        a.skills = [(skill("自身的智略跟对方的防御互换。"), 1)]
        combat = battle(a, d)
        combat.phase("round", [a], [d])
        self.assertEqual((a.stats["int"], d.stats["def"]), (20, 300))
        changed = [e["value"]["type"] for e in combat.process.values() if e["event"] == "changeParam"]
        self.assertIn("attacker", changed)
        self.assertIn("defender", changed)

    def test_missing_opponent_does_not_crash_swap_or_erase_copied_stat(self):
        a, d = fighter("attacker", int=300), fighter("defender")
        d.position = "3rd"
        combat = battle(a, d)
        empty = combat.opponent(a, [d])
        combat.apply_effect(a, a, empty, "crossSwap", "intelligence", ("rival", "defense"))
        combat.apply_effect(a, a, empty, "copyParam", "intelligence", ("rival", "defense"))
        self.assertEqual(a.stats["int"], 300)
        self.assertFalse(combat.process)

    def test_tactic_trait_changes_affect_following_skill_conditions_and_native_events(self):
        for field, value, trait, event_name in (("troop", "navy", "countNavy", "troopClass"),
                                                ("sex", "female", "countFemale", "sex")):
            with self.subTest(field=field):
                a, d = fighter("attacker"), fighter("defender")
                a.tactics = skill("", id="card_change", timing="battle", effect1Target="self",
                    effect1Action="changeParam", effect1ValueA=field, effect1ValueB=value,
                    effect2Target="self", effect2Action="paramUpRatio", effect2ValueA="intelligence", effect2ValueB=60)
                a.skills = [(skill("自身的攻击上升100%。", timing="battle", condition1A="friends",
                    condition1B=trait, condition2A="value", condition2B=0, sign="higher"), 1)]
                combat = battle(a, d, seed=3)
                combat.phase("battle", [a], [d])
                self.assertEqual((getattr(a, field), a.stats["int"], a.stats["atk"]), (value, 160, 200))
                event = next(e["value"] for e in combat.process.values() if e["event"] == "changeStaticParam")
                self.assertEqual(event["paramName"], event_name)
                self.assertEqual(event["value"], value)
                self.assertEqual(combat.used_tactics["attacker"], {"1st": "card_change"})

    def test_tactic_skill_up_ratio_changes_real_activation_odds(self):
        a, d = fighter("attacker"), fighter("defender")
        a.tactics = skill("", id="card_odds", timing="battle", effect1Target="self",
            effect1Action="skillUpRatio", effect1ValueA=15, effect1ValueB="none")
        a.skills = [(skill("自身的攻击上升100%。", timing="battle", ratio=70), 1)]
        combat = battle(a, d, seed=3)  # The skill draw is 75: fails 70%, succeeds after +15.
        combat.phase("battle", [a], [d])
        self.assertEqual((a.skill_chance_modifier, a.stats["atk"], combat.skill_count), (15, 200, 1))

    def test_unimplemented_active_tactic_is_not_silently_skipped(self):
        a, d = fighter("attacker"), fighter("defender")
        a.tactics = skill("", id="card_unknown", effect1Target="self", effect1Action="unknown")
        with self.assertRaisesRegex(ValueError, "card_unknown.*unsupported_action"):
            battle(a, d)

    def test_random_choice_applies_one_alternative_including_absorption(self):
        a, d = fighter("attacker"), fighter("defender")
        a.skills = [(skill("发动率：{0}\n※可发动以下技能之一。\n甲：自身攻击上升40%。\n乙：吸收对方50%的防御至自身攻击。"), 1)]
        combat = battle(a, d)
        combat.phase("round", [a], [d])
        self.assertIn((a.stats["atk"], d.stats["def"]), ((140, 100), (150, 50)))

    def test_equipment_stat_restoration_requires_a_real_debuff(self):
        a, d = fighter("attacker"), fighter("defender")
        a.skills = [(skill("发动率：{0}\n※自身攻击减少时发动。\n自身的攻击力恢复至战斗开始时。",
                          id="eskill_restore", _equipment=True), 1)]
        combat = battle(a, d)
        combat.phase("round", [a], [d])
        self.assertEqual(combat.skill_count, 0)
        combat.apply_effect(a, d, a, "paramDownRatio", "attack", 50)
        combat.phase("round", [a], [d])
        self.assertEqual(a.stats["atk"], 100)
        self.assertNotIn(("attackRatio", "down"), a.effect_flags)

    def test_attack_is_compared_to_defense_not_sum_of_three_stats(self):
        a, d = fighter("attacker", atk=101, int=0), fighter("defender", atk=999999, **{"def": 100})
        combat = battle(a, d)
        combat.defines["critical_activate_ratio"]["value"] = 0
        self.assertEqual(combat.compare_round(a, d)[0], "attacker")
        a.stats["atk"], a.stats["int"] = 99, 9999999
        self.assertEqual(combat.compare_round(a, d)[0], "defender")

    def test_default_and_modified_critical_use_table_rates(self):
        a, d = fighter("attacker"), fighter("defender", **{"def": 140})
        combat = battle(a, d)
        a.critical_chance, d.critical_chance = 90, -10
        winner, ap, dp = combat.compare_round(a, d)
        self.assertEqual((winner, ap["atk"], ap["critical"], dp["critical"]), ("attacker", 150, True, False))

    def test_stat_category_does_not_disable_skills_on_either_side_but_mode_still_filters(self):
        a, d = fighter("attacker"), fighter("defender")
        d.skills = [(skill("自身的防御上升100%。", category="attack"), 1)]
        a.skills = [(skill("自身的攻击上升100%。", battleType=[7]), 1)]
        combat = battle(a, d)
        combat.phase("round", [a], [d])
        self.assertEqual((a.stats["atk"], d.stats["def"], combat.skill_count), (100, 200, 1))

    def test_original_over_100_percent_absorption_never_makes_donor_negative(self):
        a, d = fighter("attacker"), fighter("defender")
        receiver = fighter("attacker")
        receiver.position = "3rd"
        a.position = "2nd"
        a.skills = [(skill("部队中坚吸收自身150%的智略。", category="etc"), 1)]
        combat = VsCombat([a, receiver], [d], Random(0), deepcopy(DEFINES), {"attacker": "human", "defender": "evil"})
        combat.phase("round", [a], [d])
        self.assertEqual((a.stats["int"], receiver.stats["int"]), (0, 250))

    def test_intentional_loss_is_not_silently_discarded(self):
        a, d = fighter("attacker", atk=999999), fighter("defender")
        a.skills = [(skill("故意战败。"), 1)]
        combat = battle(a, d)
        combat.phase("round", [a], [d])
        self.assertEqual(combat.compare_round(a, d)[0], "defender")

    def test_previous_round_and_win_loss_count_conditions_use_live_battle(self):
        a, d = fighter("attacker"), fighter("defender")
        a.skills = [(skill("自身的攻击上升100%。", condition1A="self", condition1B="loseCount",
                          condition2A="value", condition2B=0, sign="higher"), 1)]
        combat = battle(a, d)
        combat.defines["critical_activate_ratio"]["value"] = 0
        self.assertEqual(combat.compare_round(a, d)[0], "defender")
        combat.phase("round", [a], [d])
        self.assertEqual(combat.compare_round(a, d)[0], "attacker")

    def test_unknown_equipped_skill_prevents_fabricated_settlement(self):
        a, d = fighter("attacker"), fighter("defender")
        a.skills = [(skill("不存在的效果。"), 1)]
        with self.assertRaisesRegex(ValueError, "unimplemented VS skill rules"):
            battle(a, d)

    def test_reward_modifier_without_recovered_base_cannot_silently_settle(self):
        a, d = fighter("attacker"), fighter("defender")
        a.skills = [(skill("报酬所获得的「技能经验值」增加50%。"), 1)]
        with self.assertRaisesRegex(ValueError, "unimplemented_reward_base"):
            battle(a, d)

    def test_original_wording_targets_critical_effect_seal_and_traditional_back_slot(self):
        a, d = fighter("attacker"), fighter("defender")
        a.position, d.position = "2nd", "5th"
        follower = fighter("attacker")
        follower.position = "3rd"
        a.skills = [(skill("部队的次锋、大将防御上升90%。部队的次锋、大将攻击致命一击效果减少30%。"), 1),
                    (skill("对方部队的技能发动率减少10%。封住对方大将的技能。", id="skill_seal"), 1),
                    (skill("發動率：{0}(不可重複發動)\n自身「後方」1名武將的攻擊力上升100%。\n自身「後方」1名武將的致命一擊發動率上升20%。", id="skill_back"), 1)]
        combat = VsCombat([a, follower], [d], Random(3), deepcopy(DEFINES), {"attacker": "human", "defender": "evil"})
        # Execute against the actual enemy roster; the other side's same slot is empty.
        combat.phase("round", [a], [d])
        self.assertEqual((a.stats["def"], a.critical_bonus), (190, -30))
        self.assertTrue(d.sealed)
        self.assertEqual(d.skill_chance_modifier, -10)
        self.assertEqual((follower.stats["atk"], follower.critical_chance), (200, 20))

    def test_equipment_stats_and_country_rank_are_applied_without_mutating_owned_cards(self):
        p = dict(entity=dict(country="country30"), countryRankId="countryRank_001",
                 characters={"1": dict(baseId="card", grade=1, level=1, atk=100, **{"def": 100, "int": 100}, voice=0)},
                 equips={"3": dict(baseId="equip", grade=1, atk=500, **{"def": 20, "int": 0}, atkAdd=10)},
                 decks={"attack": {"0": dict(ids={"0": "1"}, equip={"0": "3"}, tactics={})}})
        tables = {"character": {"card": dict(attribute="human", troopClass="blade", sex="male", characterCode=1)},
                  "item01": {"i": dict(parameterId="card", nameId="NAME")}, "item01Message.json": {"NAME": {"tw": "将"}},
                  "equip": {"equip": {"equipGrade": 1}}, "countryRank": {"countryRank_001": {"attackDeckAtk": 15, "attackDeckDef": 15, "attackDeckInt": 15}}}
        formation = VsFormation(SimpleNamespace(catalog=SimpleNamespace(load=tables.__getitem__)))
        before = deepcopy(p)
        fighters, cards = formation.formation(p)
        self.assertEqual(fighters[0].stats, {"atk": 690, "def": 138, "int": 115})
        self.assertEqual(cards["1st"]["bonus"]["countryRank"], {"atk": 90, "def": 18, "int": 15})
        self.assertEqual(p, before)

    def test_equipment_character_grade_gate_disables_stats_and_skills_but_keeps_office(self):
        p = dict(entity=dict(country="country30"), countryRankId="office",
            characters={"1": dict(baseId="card",grade=2,level=1,atk=100,**{"def":100,"int":100},voice=0)},
            equips={"3": dict(baseId="gear",grade=10,atk=500,**{"def":20,"int":10},
                skills={"1": dict(id="missing-rule",learning=1,level=1)})},
            decks={"attack":{"0":dict(ids={"0":"1"},equip={"0":"3"},tactics={})}})
        tables = {"character":{"card":dict(attribute="human",troopClass="blade",sex="male",characterCode=1)},
            "item01":{"i":dict(parameterId="card",nameId="NAME")},"item01Message.json":{"NAME":{"tw":"将"}},
            "equip":{"gear":{"equipGrade":3}},"countryRank":{"office":{"attackDeckAtk":15}}}
        formation=VsFormation(SimpleNamespace(catalog=SimpleNamespace(load=tables.__getitem__)))
        before=deepcopy(p)
        fighters,cards=formation.formation(p)
        self.assertEqual(fighters[0].stats,{"atk":115,"def":100,"int":100})
        self.assertEqual(fighters[0].skills,[])
        self.assertEqual(cards["1st"]["bonus"]["countryRank"],{"atk":15,"def":0,"int":0})
        self.assertEqual(p,before)
        # At exactly G3 the equipment works even at its own G1; an equipment
        # skill's learning grade still refers to the equipment's evolution.
        p["characters"]["1"]["grade"]=3
        p["equips"]["3"]["grade"]=1
        p["equips"]["3"]["skills"]={"1":dict(id="active",learning=1,level=1),
                                      "2":dict(id="not-yet-learned",learning=2,level=1)}
        tables["equipSkill"]={"active":dict(id="active",type="battle")}
        tables["equipSkillMessage.json"]={}
        fighters,cards=formation.formation(p)
        self.assertEqual(fighters[0].stats,{"atk":690,"def":120,"int":110})
        self.assertEqual([row["id"] for row,level in fighters[0].skills],["active"])
        self.assertEqual(cards["1st"]["atk"],600)
        # Inactive ownership and duplicate constraints still apply.
        p["characters"]["1"]["grade"]=2
        p["characters"]["2"]=deepcopy(p["characters"]["1"])
        p["decks"]["attack"]["0"]["ids"]["1"]="2"
        p["decks"]["attack"]["0"]["equip"]["1"]="3"
        with self.assertRaisesRegex(ValueError,"duplicate"):
            formation.formation(p)
        p["equips"]={}
        with self.assertRaisesRegex(ValueError,"ownership"):
            formation.formation(p)

    def test_deck_bonus_exposes_real_office_without_faking_special_card_bonuses(self):
        from app.business.player_services import PlayerServices
        service = PlayerServices(SimpleNamespace(catalog=SimpleNamespace(load=lambda _: {"countryRank_001": {}})))
        p = dict(countryRankId="countryRank_001", decks={"attack": {"0": {"ids": {"0": "1"}}}})
        before = deepcopy(p)
        result = service.deck_bonus(p, {})
        self.assertEqual(result["countryRankId"], "countryRank_001")
        self.assertEqual(result["deck"]["attack"]["0"], dict(id="1", bonus={}))
        self.assertEqual(p, before)
        for empty in (None, "none", ""):
            p["countryRankId"] = empty
            self.assertNotIn("countryRankId", service.deck_bonus(p, {}))
        p["countryRankId"] = "invalid"
        with self.assertRaisesRegex(ValueError, "missing countryRank"):
            service.deck_bonus(p, {})
