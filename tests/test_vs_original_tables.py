import os
from copy import deepcopy
from pathlib import Path
from random import Random
from unittest import TestCase, skipUnless

from app.business.combat_rules import Fighter
from app.business.player_skill_effects import skill_description
from app.business.vs_combat import VsCombat
from app.tables import TableCatalog
from tools.audit_vs_rules import audit


@skipUnless(os.environ.get("ONI_VS_TABLE_DIR"), "requires installed original combat tables")
class VsOriginalTablesTest(TestCase):
    def test_original_seal_recovery_equipment_requires_a_seal_and_can_act_through_it(self):
        catalog = TableCatalog(Path(os.environ["ONI_VS_TABLE_DIR"]))
        row = catalog.load("equipSkill")["eskill1_10013_01"]
        a = Fighter("attacker", "1st", {"atk": 100, "def": 100, "int": 100}, "human")
        d = Fighter("defender", "1st", {"atk": 100, "def": 100, "int": 100}, "evil")
        a.skills = [(dict(row, _equipment=True, _description=skill_description(
            catalog.load("equipSkillMessage.json"), row)), 1)]
        combat = VsCombat([a], [d], Random(3), catalog.load("defines"),
                          {"attacker": "human", "defender": "evil"})
        combat.phase("round", [a], [d])
        self.assertEqual(combat.skill_count, 0)
        self.assertFalse(any(e["event"] == "execSkill" for e in combat.process.values()))
        a.sealed = True
        combat.phase("round", [a], [d])
        self.assertFalse(a.sealed)
        self.assertEqual(combat.skill_count, 1)

    def test_original_pools_compile_and_missing_reward_bases_are_reported(self):
        proof = audit(TableCatalog(Path(os.environ["ONI_VS_TABLE_DIR"])))
        self.assertEqual(proof["catalogs"]["equipSkill"], {"ready": 71, "unimplemented_reward_base": 4})
        self.assertEqual(proof["catalogs"]["skill"]["unimplemented_reward_base"], 1)
        self.assertEqual(proof["catalogs"]["skill"]["unsupported_effect"], 1)
        self.assertEqual(proof["catalogs"]["tactics"], {"inactive": 385, "ready": 200})
        for source, expected in (("skillRefreshG2", 154), ("skillRefreshG4", 205), ("skillRefreshG6", 134)):
            self.assertEqual(proof["catalogs"][source], {"ready": expected}, source)
        # A usable acquisition pool does not erase gaps in the wider catalogue.
        self.assertGreater(proof["catalogs"]["skill"].get("missing_description", 0), 0)
        self.assertTrue(proof["unresolved_settlement"])

    def test_original_troop_and_skill_odds_tactics_apply_all_their_effects(self):
        catalog = TableCatalog(Path(os.environ["ONI_VS_TABLE_DIR"]))
        for code, troop, intelligence, modifier in (("card1_00126_01", "navy", 160, 0),
                                                   ("card1_00161_01", "blade", 180, 15),
                                                   ("card1_00196_01", "blade", 100, 0)):
            with self.subTest(code=code):
                a = Fighter("attacker", "1st", {"atk": 100, "def": 100, "int": 100}, "human", troop="blade", sex="male")
                d = Fighter("defender", "1st", {"atk": 100, "def": 100, "int": 100}, "evil")
                a.tactics = catalog.load("tactics")[code]
                combat = VsCombat([a], [d], Random(3), catalog.load("defines"), {"attacker":"human", "defender":"evil"})
                combat.phase("battle", [a], [d])
                self.assertEqual((a.troop, a.stats["int"], a.skill_chance_modifier), (troop, intelligence, modifier))
                if code == "card1_00196_01":
                    self.assertEqual((a.sex, d.sex, d.stats["def"]), ("male", "female", 75))
                self.assertEqual(combat.used_tactics["attacker"], {"1st": code})

    def test_recovered_three_original_skills_execute_with_original_conditions(self):
        catalog = TableCatalog(Path(os.environ["ONI_VS_TABLE_DIR"]))
        team = [Fighter("attacker", order, {"atk": 100, "def": 100, "int": 100}, "human", sex="male")
                for order in ("1st", "2nd", "3rd", "4th", "5th")]
        defender = Fighter("defender", "5th", {"atk": 100, "def": 100, "int": 100}, "evil")
        skills, messages = catalog.load("skill"), catalog.load("skillMessage.json")
        for code in ("skill1_06403_01", "skill1_08545_01", "skill1_15255_01"):
            row = skills[code]
            team[1].skills.append((dict(row, ratio=100, _description=skill_description(messages, row)), 1))
        combat = VsCombat(team, [defender], Random(3), deepcopy(catalog.load("defines")),
                          {"attacker": "human", "defender": "evil"})
        combat.phase("round", [team[1]], [defender])
        self.assertEqual((team[1].stats["def"], team[4].stats["def"]), (190, 190))
        self.assertEqual((team[1].critical_bonus, team[4].critical_bonus), (-30, -30))
        self.assertTrue(defender.sealed)
        self.assertEqual((team[2].stats["atk"], team[2].critical_chance), (200, 20))
