"""Production and travel consume one equipment/intelligence qualification rule."""
from copy import deepcopy
import unittest

from app.business.production_modifiers import ProductionModifiers
from tests import test_audit_batch1_integrity as integrity
from tests import test_travel_trade as travel


class ProductionIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.f = integrity.FormationIntegrityTest()
        self.f.setUp()

    def test_all_valid_character_and_required_equipment_grades_agree(self):
        self.f.formation["equip"] = {"0": "1"}
        for grade in range(1, 11):
            self.f.player["characters"]["1"]["grade"] = grade
            for required in range(1, 11):
                self.f.definitions["equip"]["equipGrade"] = required
                with self.subTest(grade=grade, required=required):
                    self.assertEqual(self.f.totals(), 5500 + (30 if grade >= required else 0))

    def test_empty_slots_unowned_equipment_duplicates_and_missing_definitions_are_inert(self):
        self.f.formation["ids"]["0"] = "empty"
        self.f.formation["equip"] = {"0": "1", "1": 1.0, "2": "1", "3": "99", "4": "2"}
        # Invalid high-grade/empty-slot equipment cannot raise the intelligence
        # of valid members, nor consume the duplicate's first eligible position.
        self.f.player["equips"]["2"]["baseId"] = "missing"
        before = deepcopy(self.f.player)
        self.assertEqual(self.f.totals(), 4430)
        stats = self.f.modifiers.intelligence(self.f.player)
        self.assertEqual(stats["1"], (1100, 30))
        self.assertEqual(stats["2"], (1100, 0))
        self.assertNotIn("0", stats)
        self.assertEqual(self.f.player, before)

    def test_saved_add_fields_are_metadata_in_both_character_and_equipment_stats(self):
        self.f.formation["equip"] = {"0": "1"}
        self.f.player["characters"]["1"]["intAdd"] = 123456
        self.f.player["equips"]["1"]["intAdd"] = 123456
        self.assertEqual(self.f.totals(), 5530)
        self.assertEqual(self.f.trade.deck_view(self.f.player)["politicDeck"]["0"]["intAdd"], 30)

    def test_both_paths_reject_bad_or_overflowing_authoritative_stats(self):
        for value in (None, True, "1100", -1, 1.5, float("nan"), float("inf"), 2147483648):
            self.f.player["characters"]["1"]["int"] = value
            before = deepcopy(self.f.player)
            for read in (self.f.modifiers.skills, self.f.trade.deck_view):
                with self.subTest(value=value, read=read), self.assertRaises(ValueError):
                    read(self.f.player)
            # nan deliberately needs identity rather than equality semantics.
            self.assertIs(self.f.player["characters"]["1"]["int"], value)
            self.assertEqual(self.f.player["decks"], before["decks"])
        for key in self.f.player["characters"]:
            self.f.player["characters"][key]["int"] = 500000000
        for read in (self.f.modifiers.skills, self.f.trade.deck_view):
            with self.assertRaisesRegex(ValueError, "integer parameter out of range"):
                read(self.f.player)

    def test_missing_or_invalid_equip_grade_is_never_treated_as_unrestricted(self):
        self.f.formation["equip"] = {"0": "1"}
        for required in (None, True, 0, 11, "2", 1.5):
            self.f.definitions["equip"]["equipGrade"] = required
            for read in (self.f.modifiers.skills, self.f.trade.deck_view):
                with self.subTest(required=required, read=read), self.assertRaises(ValueError):
                    read(self.f.player)
        del self.f.definitions["equip"]["equipGrade"]
        for read in (self.f.modifiers.skills, self.f.trade.deck_view):
            with self.assertRaises(ValueError):
                read(self.f.player)

    def test_journey_threshold_cannot_be_met_by_empty_slot_or_ineligible_equipment(self):
        f = travel.TravelTradeTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        player = f.saved()
        member = next(iter(player["characters"]))
        player["characters"][member].update(int=999, intAdd=100, grade=1)
        player["equips"] = {"1": {"baseId": "e", "int": 10, "intAdd": 100}}
        f.tables["equip"] = {"e": {"equipGrade": 2}}
        for slots in ({"1": "1"}, {"0": "1"}, {"0": "1", "1": "1"}):
            player["decks"]["politic"]["0"]["equip"] = slots
            f.states.save(player, f.session["playerId"])
            self.assertEqual(ProductionModifiers(f.service).skills(player)[1], 999)
            self.assertEqual(f.call("getStatus3")["0"]["totalIntelligence"], 999)
            rejected = f.call("send3")
            self.assertFalse(rejected["succeeded"], rejected)
            self.assertEqual(f.saved(), player)
        f.tables["equip"]["e"]["equipGrade"] = 1
        self.assertEqual(ProductionModifiers(f.service).skills(player)[1], 1009)
        self.assertTrue(f.call("send3")["succeeded"])


if __name__ == "__main__":
    unittest.main()
