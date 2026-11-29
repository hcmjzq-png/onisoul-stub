from copy import deepcopy
from random import Random
from unittest import TestCase

from app.business.combat_rules import Combat, Fighter, activation_chance, battle_skill_rule, hp_damage
from app.business.raid_battles import EXECUTE, LEGACY_STARTER, RAID, STARTER, TROPHY_PROGRESS, RaidBattles
from app.business.registry import Registry


class CombatRulesTest(TestCase):
    def test_recorded_damage(self):
        self.assertEqual(hp_damage(14650, 9375), 13966)
        self.assertEqual(hp_damage(14650, 12450), 12941)
        self.assertEqual(hp_damage(1779, 9709), 889)
        self.assertEqual(hp_damage(85264, 150000, critical=True), 74211)
        self.assertEqual(hp_damage(18850, 12450, critical=True, critical_bonus=80), 41034)
        self.assertEqual(hp_damage(1086, 7195, damage_bonus=70), 923)
        self.assertEqual(hp_damage(150000, 14100, damage_bonus=100), 300000)

    def test_phase_uses_current_values_and_filters_modes(self):
        group = {"conditionType": "normal", "sign": "none", "multiple": True,
                 "minActivateRatio": 100, "maxActivateRatio": 100, "changeLevel": 20}
        team_buff = dict(group, id="skill_fixture_team", timing="battle", battleType=[7],
                         _description="发动率：{0}\n部队的攻击上升20%。")
        restricted = dict(group, id="skill_fixture_restricted", timing="round", battleType=[1],
                          _description="自身的攻击上升10%。")
        attack = Fighter("attacker", "1st", {"atk": 1000, "def": 500, "int": 300}, "human",
                         skills=[(team_buff, 1), (restricted, 1)])
        follower = Fighter("attacker", "2nd", {"atk": 1000, "def": 500, "int": 300}, "human",
                           skills=[(team_buff, 1)])
        buff = dict(id="mskill_test", timing="round", conditionType="normal", sign="none",
                    ratio=100, multiple=True, effect1Target="self", effect1Action="paramUpRatio",
                    effect1ValueA="attack", effect1ValueB=50)
        boss = Fighter("defender", "monster", {"atk": 1000, "def": 200, "int": 100},
                       "evil", skills=[(buff, 1)])
        combat = Combat([attack, follower], [boss], Random(1), mode=7)
        combat.phase("battle", [attack, follower], [boss])
        self.assertEqual(attack.stats["atk"], 1440)
        combat.turn(attack, boss)
        self.assertEqual(attack.stats["atk"], 1440)
        combat.turn(boss, attack)
        self.assertEqual(boss.hit(attack, combat.rng), (1500, False))
        self.assertEqual(activation_chance(dict(group, minActivateRatio=70, maxActivateRatio=90,
                                                 changeLevel=21), 11), 80)

    def test_original_descriptions_apply_all_effects_to_selected_positions(self):
        skill = dict(id="skill_fixture", timing="battle", ratio=100, conditionType="normal", sign="higher",
                     condition1A="friends", condition1B="countGun", condition2A="value", condition2B=1,
                     _description="发动率：{0}\n※部队里「兵科：铁炮」有2人以上时发动。\n"
                                  "部队的先锋、次锋的攻击、防御上升20%。\n"
                                  "自身智略的50%追加至攻击。")
        team = [Fighter("attacker", pos, {"atk": 1000, "def": 500, "int": 300}, "human",
                        troop="gun" if pos in ("1st", "2nd") else "spear")
                for pos in ("1st", "2nd", "5th")]
        boss = Fighter("defender", "monster", {"atk": 1000, "def": 700, "int": 350}, "evil", "class4")
        team[0].skills = [(skill, 1)]
        combat = Combat(team, [boss], Random(1), mode=7)
        combat.phase("battle", team, [boss])
        self.assertEqual([member.stats["atk"] for member in team], [1350, 1200, 1000])
        self.assertEqual([member.stats["def"] for member in team], [600, 600, 500])
        self.assertEqual(combat.process["0"]["value"]["target"]["target1"],
                         {"attacker": {"0": "1st", "1": "2nd"}})

    def test_unresolved_second_effect_does_not_apply_first_effect(self):
        row = dict(id="skill_fixture", timing="battle", ratio=100,
                   conditionType="normal", sign="none",
                   _description="部队的攻击上升20%。\n消耗100金钱。")
        self.assertEqual(battle_skill_rule(row), ((), "unimplemented_resource_cost"))
        owner = Fighter("attacker", "1st", {"atk": 100, "def": 50, "int": 20}, "human", skills=[(row, 1)])
        rival = Fighter("defender", "monster", {"atk": 100, "def": 50, "int": 20}, "evil")
        combat = Combat([owner], [rival], Random(1), mode=7)
        combat.phase("battle", [owner], [rival])
        self.assertEqual(owner.stats["atk"], 100)
        self.assertFalse(combat.process)

    def test_boss_opening_skill_lowers_following_player_skill_chance(self):
        class Rolls:
            values = iter((49, 85))

            def randrange(self, limit):
                return next(self.values)

        weapon_skill = dict(id="skill1_01001_01", timing="round", ratio=100,
                            conditionType="normal", sign="none", _description="自身的攻击上升10%。")
        debuff = dict(id="mskill1_00004_01", timing="battle", ratio=50,
                      conditionType="normal", sign="none", effect1Target="rivals",
                      effect1Action="skillDownRatio", effect1ValueA=20)
        card = Fighter("attacker", "1st", {"atk": 1000, "def": 500, "int": 300}, "human",
                       skills=[(weapon_skill, 1)])
        boss = Fighter("defender", "monster", {"atk": 1000, "def": 700, "int": 350}, "evil",
                       skills=[(debuff, 1)])
        combat = Combat([card], [boss], Rolls(), mode=7)
        combat.phase("battle", [card], [boss])
        combat.turn(card, boss)
        self.assertEqual(card.skill_chance_modifier, -20)
        self.assertEqual(card.stats["atk"], 1000)
        self.assertEqual([step["value"]["id"] for step in combat.process.values()
                          if step["event"] == "execSkill"], [debuff["id"]])


class RaidRouteTest(TestCase):
    def test_raid_uses_the_quest_deck_even_with_an_attack_deck(self):
        class Raids(RaidBattles):
            def table(self, table):
                if table == "skillMessage.json":
                    return {"skillDescription": {"tw": "自身的攻击上升10%。"}}
                return {"questItem": {"parameterId": "questCard", "nameId": "questName"}}

            def definition(self, table, code):
                if table == "skill":
                    return dict(id=code, type="battle", timing="round", ratio=100, desc="skillDescription",
                                conditionType="normal", sign="none")
                return {"characterCode": 1, "attribute": "human", "troopClass": "gun", "sex": "female"}

            def message(self, table, code):
                return code

        player = {"decks": {"attack": {"0": {"ids": {"4": 2}}},
                            "quest": {"0": {"ids": {"4": 1}}}},
                  "characters": {"1": {"baseId": "questCard", "grade": 1, "level": 1, "voice": "none",
                                       "atk": 100, "def": 200, "int": 300,
                                       "skills": {"0": {"id": "skill_fixture", "level": 1, "learning": 1}}}}}
        raids = Raids(None)
        fighters, cards = raids.formation(player)
        self.assertEqual([fighter.position for fighter in fighters], ["5th"])
        self.assertEqual(cards["5th"]["baseId"], "questCard")
        boss = Fighter("defender", "monster", {"atk": 100, "def": 100, "int": 100}, "evil", "class4")
        Combat(fighters, [boss], Random(42), mode=7).turn(fighters[0], boss)
        self.assertEqual(fighters[0].stats["atk"], 110)
        del player["decks"]["quest"]
        with self.assertRaisesRegex(ValueError, "quest combat deck is missing"):
            raids.formation(player)
