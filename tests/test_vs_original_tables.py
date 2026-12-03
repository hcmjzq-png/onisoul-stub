import os
from copy import deepcopy
from pathlib import Path
from random import Random
from unittest import TestCase, skipUnless
from unittest.mock import patch

from app.business.combat_rules import Fighter, STATS, battle_skill_rule
from app.business.normal_vs import NormalVs
from app.business.player_skill_effects import skill_description
from app.business.vs_combat import VsCombat, VsFormation
from app.business.vs_kokugi import active_levels
from app.business.vs_rewards import apply_vs_rewards
from types import SimpleNamespace
from app.tables import TableCatalog
from tools.audit_vs_rules import audit


@skipUnless(os.environ.get("ONI_VS_TABLE_DIR"), "requires installed original combat tables")
class VsOriginalTablesTest(TestCase):
    def test_original_kokugi_country_levels_and_table_effects_reach_the_duel(self):
        catalog = TableCatalog(Path(os.environ["ONI_VS_TABLE_DIR"]))
        vs = NormalVs(SimpleNamespace(catalog=catalog), clock=lambda: 100, local_bots=False)
        boost, unlock = "kokugi_01010_01", "kokugi_01016_01"
        snapshot = dict(start=90, end=101, countries={"country30": dict(levelRate=1.25, kokugiPoint={
            boost: 165, unlock: 69, "kokugi_01017_01": 999, "kokugi_01001_01": 999, "kokugi_01007_01": 999})})
        levels = active_levels(vs, snapshot, "country30", 100)
        self.assertEqual(levels, {boost: 2})
        snapshot["countries"]["country30"]["kokugiPoint"][unlock] = 70
        levels = active_levels(vs, snapshot, "country30", 100)
        self.assertEqual(levels, {boost: 2, unlock: 1})
        self.assertEqual(active_levels(vs, snapshot, "country31", 100), {})
        self.assertEqual(active_levels(vs, snapshot, "country30", 101), {})
        item = next(r for r in catalog.load("item01").values()
                    if r.get("nameId") and r.get("parameterId") in catalog.load("character"))

        def owner(country, kind):
            card = {"baseId": item["parameterId"], "grade": 1, "level": 1, "atk": 100,
                    "def": 110, "int": 100, "voice": 1,
                    "skills": {"0": dict(id="skill1_15030_01", learning=1, level=20)}}
            return dict(entity=dict(country=country, playerId=country, username=country, level=4, exp=0),
                        characters={"1": card}, decks={kind: {"0": dict(ids={"0": "1"})}})

        attacker, defender = owner("country30", "attack"), owner("country31", "defense")
        definition = catalog.load("skill")["skill1_15030_01"]
        row = dict(definition, _description=skill_description(catalog.load("skillMessage.json"), definition))
        self.assertEqual(battle_skill_rule(row)[1], "unsupported_condition")
        self.assertEqual(battle_skill_rule(row, vs_kokugi=True)[1], "ready")
        feed = vs.resolve(attacker, defender, 0, Random(3), {"attacker": levels, "defender": {}})
        effects = [event for event in feed["process"].values() if event["event"] == "execCommonEffect"]
        national = [event["value"] for event in effects if event["value"]["id"] == "effect_30004_01"]
        self.assertEqual(len(national), 1)
        self.assertEqual(national[0]["owner"], {"attacker": {"0": "1st"}})
        self.assertEqual(feed["log"]["winner"], "attacker")
        with patch.object(VsCombat, "chance", return_value=100):
            feed = vs.resolve(attacker, defender, 0, Random(3), {"attacker": {boost: 2, unlock: 2}})
        fired = [event for event in feed["process"].values() if event["event"] == "execSkill"]
        self.assertEqual([e["value"]["id"] for e in fired], ["skill1_15030_01"])
        fresh = vs.resolve(attacker, defender, 0, Random(3))
        self.assertFalse(any(event["event"] == "execSkill" for event in fresh["process"].values()))

        attacker["resources"] = {"gold": dict(amount=1000, maxAmount=2000)}
        apply_vs_rewards(vs, attacker, 0, feed, {"gold": 20, "skillExp": 20})
        self.assertEqual(feed["result"]["payment"], {
            "item11_0000101": 276, "item11_0000501": 9, "item11_0000601": 6})

    def test_original_equipment_requirement_uses_character_grade_in_both_formations(self):
        catalog=TableCatalog(Path(os.environ["ONI_VS_TABLE_DIR"]))
        item=next(r for r in catalog.load("item01").values()
                  if r.get("nameId") and r.get("parameterId") in catalog.load("character"))
        gear=catalog.load("equip")["equip_00013_01"]
        self.assertEqual(gear["equipGrade"],3)
        player=dict(entity=dict(country="country30"),characters={"1":dict(
            baseId=item["parameterId"],grade=2,level=1,atk=100,**{"def":100,"int":100},voice=1,skills={})},
            equips={"2":dict(baseId=gear["id"],grade=10,atk=gear["atkMin"],**{"def":0,"int":0},
                skills={"1":dict(id="eskill1_01003_01",learning=1,level=1)})},
            decks={kind:{"0":dict(ids={"0":"1"},equip={"0":"2"},tactics={})}
                   for kind in ("attack","defense")})
        formation=VsFormation(SimpleNamespace(catalog=catalog))
        for kind in ("attack","defense"):
            for character_grade,equipment_grade,enabled in ((2,10,False),(3,1,True)):
                with self.subTest(kind=kind,character_grade=character_grade,equipment_grade=equipment_grade):
                    p=deepcopy(player)
                    p["characters"]["1"]["grade"]=character_grade
                    p["equips"]["2"]["grade"]=equipment_grade
                    before=deepcopy(p)
                    fighters,cards=formation.formation(p,kind,side="attacker" if kind=="attack" else "defender")
                    self.assertEqual(fighters[0].stats["atk"],100+(gear["atkMin"] if enabled else 0))
                    self.assertEqual([row["id"] for row,level in fighters[0].skills],
                                     ["eskill1_01003_01"] if enabled else [])
                    self.assertEqual(cards["1st"]["atk"],fighters[0].stats["atk"])
                    self.assertEqual(p,before)

    def test_original_defense_book_is_shared_including_when_the_first_post_is_empty(self):
        catalog = TableCatalog(Path(os.environ["ONI_VS_TABLE_DIR"]))
        item = next(r for r in catalog.load("item01").values()
                    if r.get("nameId") and r.get("parameterId") in catalog.load("character"))
        code = "card1_00006_01"  # Original self-defense +25%, round timing, 90%.
        player = dict(entity=dict(country="country30"), characters={str(i+1):dict(
            baseId=item["parameterId"], grade=1, level=1, atk=100, **{"def":100,"int":100},
            voice=1, skills={}) for i in range(5)}, equips={}, tactics={code:dict(amount=1)},
            decks=dict(defense={"0":dict(ids={str(i):str(i+1) for i in range(5)},
                 equip={}, tactics={"0":code})}))
        formation = VsFormation(SimpleNamespace(catalog=catalog))
        for first_empty in (False, True):
            with self.subTest(first_empty=first_empty):
                p = deepcopy(player)
                if first_empty:
                    p["decks"]["defense"]["0"]["ids"]["0"] = "empty"
                defenders, _ = formation.formation(p, "defense", side="defender")
                self.assertTrue(all(f.tactics and f.tactics["id"] == code for f in defenders))
                attackers = [Fighter("attacker", f.position, dict(f.stats), "human") for f in defenders]
                combat = VsCombat(attackers, defenders, Random(3), catalog.load("defines"),
                                  {"attacker":"human","defender":"evil"})
                for a,d in zip(attackers,defenders):
                    combat.phase("round", [a], [d])
                self.assertTrue(all(f.stats["def"] == 125 for f in defenders))
                self.assertEqual(set(combat.used_tactics["defender"]), {f.position for f in defenders})
                p["tactics"][code]["amount"] = 0
                exhausted, _ = formation.formation(p, "defense", side="defender")
                self.assertTrue(all(f.tactics is None for f in exhausted))
                self.assertEqual(p["decks"]["defense"]["0"]["tactics"], {"0":code})
        # A non-repeating team book must not stack five times just because
        # the single defense assignment was projected onto five members.
        shared = deepcopy(player)
        team_book = catalog.load("tactics")["card1_00036_01"]
        shared["tactics"] = {team_book["id"]:dict(amount=1)}
        shared["decks"]["defense"]["0"]["tactics"] = {"0":team_book["id"]}
        defenders, _ = formation.formation(shared,"defense",side="defender")
        attackers = [Fighter("attacker",f.position,dict(f.stats),"human") for f in defenders]
        combat = VsCombat(attackers,defenders,Random(3),catalog.load("defines"),
                          {"attacker":"human","defender":"evil"})
        combat.phase("battle",attackers,defenders)
        self.assertEqual(sum(e["event"]=="execTactics" for e in combat.process.values()),1)
        stat = STATS[team_book["effect1ValueA"]]
        self.assertTrue(all(f.stats[stat]==100*(100+team_book["effect1ValueB"])//100 for f in defenders))
        bad = deepcopy(player)
        bad["decks"]["defense"]["0"]["tactics"]["1"] = code
        with self.assertRaisesRegex(ValueError, "shared.*slot 0"):
            formation.formation(bad, "defense", side="defender")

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

    def test_original_pools_compile_and_unknown_original_reward_selector_is_reported(self):
        proof = audit(TableCatalog(Path(os.environ["ONI_VS_TABLE_DIR"])))
        self.assertEqual(proof["reward_sources"]["rows"], 403)
        self.assertEqual(proof["reward_sources"]["rows_with_parameter"], {
            "item11_0000101": 4, "item11_0000501": 136, "item11_0000601": 94})
        self.assertEqual(proof["reward_sources"]["referenced_reward_rows"], {
            "turf_war_battlefield": 9, "raidBoss": 99})
        self.assertIn("unresolved", proof["reward_sources"]["ordinary_vs_selection"])
        self.assertEqual(proof["catalogs"]["equipSkill"], {"ready": 75})
        self.assertNotIn("unimplemented_reward_base", proof["catalogs"]["skill"])
        self.assertEqual(proof["catalogs"]["skill"].get("unsupported_effect", 0), 0)
        self.assertEqual([r["id"] for r in proof["inferred_rules"]], ["skill1_09067_01"])
        self.assertIn("independent confirmation of inferred source-text repairs",proof["unresolved_settlement"])
        self.assertEqual(proof["catalogs"]["tactics"], {"inactive": 385, "ready": 200})
        for source, expected in (("skillRefreshG2", 154), ("skillRefreshG4", 205), ("skillRefreshG6", 134)):
            self.assertEqual(proof["catalogs"][source], {"ready": expected}, source)
        # A usable acquisition pool does not erase gaps in the wider catalogue.
        self.assertGreater(proof["catalogs"]["skill"].get("missing_description", 0), 0)
        self.assertTrue(proof["unresolved_settlement"])

    def test_original_evolution_chain_supports_one_missing_verb_without_inventing_a_rate(self):
        catalog = TableCatalog(Path(os.environ["ONI_VS_TABLE_DIR"]))
        skills, messages = catalog.load("skill"), catalog.load("skillMessage.json")
        for code, reduction in (("skill1_09066_01",56), ("skill1_09067_01",58),
                                ("skill1_09068_01",60), ("skill1_09069_01",61), ("skill1_09070_01",62)):
            with self.subTest(code=code):
                row = skills[code]
                self.assertEqual(row["group"],9066)
                text = skill_description(messages,row)
                self.assertIn(f"对方的智略{'' if code=='skill1_09067_01' else '减少'}{reduction}%",text)
                a = Fighter("attacker","1st",{"atk":100,"def":100,"int":200},"human")
                d = Fighter("defender","1st",{"atk":100,"def":100,"int":100},"evil")
                a.skills = [(dict(row,_description=text),1)]
                combat = VsCombat([a],[d],Random(3),catalog.load("defines"),
                                  {"attacker":"human","defender":"evil"})
                combat.phase("round",[a],[d])
                # Reduction precedes the original int/def swap.
                self.assertEqual((d.stats["int"],d.stats["def"]),(100,100-reduction))
                self.assertEqual(combat.skill_count,1)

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
