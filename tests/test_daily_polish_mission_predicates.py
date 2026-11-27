"""Offline audit of all 535 original rows and grade/level boundary semantics."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import unittest

from app.business import mission_validation as missions
from app.business.mission_chain import FRIEND_TUTORIAL, SYSTEM_MISSION
from tests import test_audit_batch1_errors_missions as fixtures

DATA = json.loads((Path(__file__).parent / "fixtures/daily_polish/mission-predicates.json").read_bytes())


class BuildingMissionTests(unittest.TestCase):
    def setUp(self):
        self.rows, self.buildings = deepcopy(DATA["missions"]), deepcopy(DATA["buildings"])
        self.player = dict(entity=dict(currentMapKey="map001", level=240), missions={},
            buildings={}, resources={key: {"amount": 0} for key in ("gold", "food", "wood", "iron")},
            kokudaka=0, counters={})

    def building(self, key, category="farmHouse", grade=2, level=15, **extra):
        code = next(k for k, row in self.buildings.items() if row["category"] == category and row["grade"] == grade)
        self.player["buildings"][key] = dict(buildingTypeId=code, level=level,
            deployedMapKey="map001", status="none", **extra)
        return code

    def measure(self, kind="categoryGradeCount", grade="2", level="15", target="farmHouse"):
        return missions._measure(self.player, self.rows, self.buildings, kind, grade, level, target, "test")

    def test_all_417_enabled_user_rows_measure_without_unsupported_predicates(self):
        self.assertEqual(len(self.rows), 535)
        self.assertEqual(Counter(r["bootCheckFunc"] for r in self.rows.values()),
                         dict(none=2, clear_mission=410, disable=117, player_level=6))
        self.player["missions"] = {str(row["index"]): "A" for row in self.rows.values()}
        checked = 0
        for code, row in self.rows.items():
            if row["bootCheckFunc"] == "disable" or code == SYSTEM_MISSION:
                continue
            with self.subTest(code=code):
                self.assertIsInstance(missions.completed(self.player, self.rows, self.buildings, code,
                    default_map_name="Original town"), bool)
            checked += 1
        self.assertEqual(checked, 417)

    def test_all_117_disabled_rows_remain_ineligible_and_cannot_open(self):
        self.player["missions"] = {str(row["index"]): "C" for row in self.rows.values()}
        for code, row in self.rows.items():
            if row["bootCheckFunc"] != "disable":
                continue
            with self.subTest(code=code):
                self.player["missions"].pop(str(row["index"]), None)
                self.assertFalse(missions.eligible(self.player, self.rows, code, level_limit=999))
                with self.assertRaisesRegex(ValueError, "prerequisites"):
                    missions.transition(self.player, self.rows, self.buildings, code, "opened", level_limit=999)

    def test_category_threshold_is_grade_then_level_not_independent_minima(self):
        for grade, level, expected in ((1, 99, 0), (2, 14, 0), (2, 15, 1), (2, 16, 1), (3, 1, 1)):
            with self.subTest(grade=grade, level=level):
                self.player["buildings"] = {}
                self.building("1", grade=grade, level=level)
                self.assertEqual(self.measure(), expected)

    def test_any_grade_level_and_completed_active_map_filters(self):
        self.building("1", grade=1, level=5)
        self.building("2", grade=2, level=1)
        self.building("3", grade=3, level=1)
        self.building("4", grade=3, level=99)
        self.player["buildings"]["4"]["deployedMapKey"] = "none"
        self.building("5", grade=3, level=99)
        self.player["buildings"]["5"].update(status="building", remainedClickCount=0)
        self.building("6", category="castle", grade=2)
        self.assertEqual(self.measure(grade="any", level="any"), 3)
        self.assertEqual(self.measure(grade="any", level="5"), 1)
        self.assertEqual(self.measure(grade="2", level="any"), 2)
        self.player["entity"]["currentMapKey"] = "none"
        self.assertEqual(self.measure(grade="any", level="any"), 0)

    def test_total_count_ignores_grade_level_and_preserves_ready_build_order(self):
        code = self.building("1", grade=1, level=1)
        self.player["buildings"]["1"]["deployedMapKey"] = "none"
        self.player["buildings"]["2"] = dict(self.player["buildings"]["1"], status="building", remainedClickCount=0)
        self.player["buildings"]["3"] = dict(self.player["buildings"]["1"], status="building", remainedClickCount=1)
        self.assertEqual(self.measure("totalBuildingCount", "3", "99", code), 2)
        self.assertEqual(self.measure("currentBuildingCount", "3", "1", code), 0)

    def test_original_high_grade_row_finishes_on_higher_grade_lower_level(self):
        code = "po_mission_00105"  # original G2/L15, any one of three categories
        self.player["missions"] = {str(self.rows[k]["index"]): "C" for k in self.rows[code]["bootCheckData"]}
        missions.transition(self.player, self.rows, self.buildings, code, "opened")
        self.building("1", grade=2, level=14)
        with self.assertRaisesRegex(ValueError, "completion conditions"):
            missions.transition(self.player, self.rows, self.buildings, code, "finished")
        self.building("1", grade=3, level=1)
        missions.transition(self.player, self.rows, self.buildings, code, "finished")
        missions.transition(self.player, self.rows, self.buildings, code, "closed")
        self.assertEqual(self.player["missions"][str(self.rows[code]["index"])], "C")

    def test_original_high_grade_rpc_reward_is_real_and_idempotent(self):
        f = fixtures.Batch1Fixture()
        f.setUp()
        self.addCleanup(f.doCleanups)
        synthetic = f.prepare_reward({"item11_0000101": 7})
        reward = f.extra["politicMission"][synthetic]["clearReward"]
        code = "po_mission_00131"
        f.extra["politicMission"].update(deepcopy(self.rows))
        f.extra["politicMission"][code]["clearReward"] = reward  # TEST fixed reward row
        f.extra["building"] = deepcopy(self.buildings)
        player = f.saved()
        player["missions"] = {"0": "C", **{str(self.rows[k]["index"]): "C" for k in self.rows[code]["bootCheckData"]}}
        player.update(missionProgress={}, missionChecks={})
        self.building("1", category="castle", grade=2, level=1)
        player["buildings"] = deepcopy(self.player["buildings"])
        f.save(player)
        api = "politic/mission/changeState"
        change = f.service._guard(api, f.service.change_mission_state)
        for target in ("opened", "finished", "closed"):
            result = change({"missionIds": [code], "states": [target]}, f.session)
            self.assertTrue(result["succeeded"], result)
        self.assertEqual(f.saved()["resources"]["gold"]["amount"], player["resources"]["gold"]["amount"] + 7)
        before = f.saved()
        self.assertTrue(change({"missionIds": [code], "states": ["closed"]}, f.session)["succeeded"])
        self.assertEqual(f.saved(), before)

    def test_system_and_friend_tutorial_special_cases_remain_bounded(self):
        with self.assertRaisesRegex(ValueError, "unknown mission"):
            missions.transition(self.player, self.rows, self.buildings, SYSTEM_MISSION, "closed")
        self.player["friendTutorialOpened"] = True
        self.assertEqual(missions._measure(self.player, self.rows, self.buildings,
            "friendFirstClick", "any", "any", "any", FRIEND_TUTORIAL), 1)
