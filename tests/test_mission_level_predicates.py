"""Original player_level boot check and server-owned kokudaka proof."""
from copy import deepcopy
import unittest

from app.business import mission_validation as missions


class MissionLevelPredicatesTest(unittest.TestCase):
    def setUp(self):
        self.code = "po_mission_07000"
        self.rows = {self.code: {"index": 69, "bootCheckFunc": "player_level", "bootCheckData": ["5"],
            "needClearCount": 1, "conditionCount1": 1, "conditionTypes1": ["getKokudaka"],
            "conditionGrades1": ["any"], "conditionLevels1": ["any"], "conditionTargets1": ["any"],
            "conditionCheckers1": ["eq_greater_than"], "conditionArgs1": [1200]}}
        self.player = {"entity": {"level": 5}, "missions": {}, "kokudaka": 1626, "buildings": {}}

    def test_original_level_lower_bound_and_global_limit_are_both_required(self):
        self.assertTrue(missions.eligible(self.player, self.rows, self.code, level_limit=240))
        self.player["entity"]["level"] = 4
        self.assertFalse(missions.eligible(self.player, self.rows, self.code, level_limit=240))
        self.player["entity"]["level"] = 5
        self.assertFalse(missions.eligible(self.player, self.rows, self.code, level_limit=5))
        self.assertFalse(missions.eligible(self.player, self.rows, self.code))

    def test_malformed_or_unsupported_boot_conditions_remain_closed(self):
        for data in ([], [True], [5], ["-5"], ["５"], ["0"], ["99999999999"], ["5", "6"]):
            with self.subTest(data=data):
                self.rows[self.code]["bootCheckData"] = data
                self.assertFalse(missions.eligible(self.player, self.rows, self.code, level_limit=240))

    def test_open_then_precompleted_finish_uses_saved_kokudaka_without_granting_rewards(self):
        self.assertEqual(missions.transition(self.player, self.rows, {}, self.code, "opened", level_limit=240), "locked")
        self.assertEqual(missions.transition(self.player, self.rows, {}, self.code, "finished", level_limit=240), "opened")
        self.assertEqual(self.player["missions"]["69"], "F")
        self.assertEqual(self.player["missionChecks"][self.code], [1])
        self.assertNotIn("missionRewards", self.player)

    def test_below_level_cannot_open_and_below_kokudaka_cannot_finish(self):
        self.player["entity"]["level"] = 4
        original = deepcopy(self.player)
        with self.assertRaisesRegex(ValueError, "prerequisites"):
            missions.transition(self.player, self.rows, {}, self.code, "opened", level_limit=240)
        self.assertEqual(self.player, original)
        self.player["entity"]["level"] = 5
        missions.transition(self.player, self.rows, {}, self.code, "opened", level_limit=240)
        self.player["kokudaka"] = 1199
        with self.assertRaisesRegex(ValueError, "completion conditions"):
            missions.transition(self.player, self.rows, {}, self.code, "finished", level_limit=240)
        self.assertEqual(self.player["missions"]["69"], "O")

    def test_unverified_kokudaka_variants_do_not_pass(self):
        self.rows[self.code]["conditionTargets1"] = ["other-map"]
        with self.assertRaisesRegex(ValueError, "unsupported mission predicate"):
            missions.completed(self.player, self.rows, {}, self.code)
