"""Base kokudaka updates use the same installed buildings across reads/writes."""
import copy
import unittest

from app.business.city_kokudaka import KokudakaError, main_city_kokudaka
from tests import test_city_services as city


class CityKokudakaTest(unittest.TestCase):
    setUp = city.CityTest.setUp
    saved = city.CityTest.saved
    save = city.CityTest.save
    call = city.CityTest.call
    failed_without_writes = city.CityTest.failed_without_writes

    def test_old_zero_cache_is_rebuilt_on_login_queries(self):
        player = self.saved()
        player["kokudaka"] = 0
        self.save(player)
        result = self.call("common/getPlayerParams")
        self.assertEqual(result["kokudaka"], 20)
        self.assertEqual(self.saved()["kokudaka"], 20)
        self.assertEqual(self.call("politic/mypage/getPlayerProfile")["eachKokudaka"], {"0": 20.0})
        self.assertEqual(self.call("common/getPlayerParams")["kokudaka"], 20)

    def test_construction_completion_and_retry_do_not_double_count(self):
        placed = self.call("politic/task/submitBuildTask", draftId="draft2000041", originCoord=[20, 20])
        self.assertTrue(placed["succeeded"], placed)
        self.assertEqual(placed["kokudaka"], 20)
        result = self.call("politic/task/completeTasks", buildingIds=[placed["buildingId"]])
        self.assertTrue(result["succeeded"], result)
        self.assertEqual(result["kokudaka"], 30)
        result = self.call("politic/task/completeTasks", buildingIds=[placed["buildingId"]])
        self.assertEqual(result["kokudaka"], 30)
        self.assertEqual(self.call("common/getPlayerParams")["kokudaka"], 30)

    def test_upgrade_storage_redeployment_and_move_refresh_same_score(self):
        player = self.saved()
        player["buildings"]["1"]["exp"] = 100
        self.save(player)
        result = self.call("politic/building/levelUpBuilding", buildingId=1)
        self.assertTrue(result["succeeded"], result)
        self.assertEqual(result["kokudaka"], 23)
        stored = self.call("politic/building/putInBuildings", buildingIds=[1])
        self.assertTrue(stored["succeeded"], stored)
        self.assertEqual(stored["kokudaka"], 10)
        deployed = self.call("politic/building/deployBuilding", buildingId=1, originCoord=[10, 10])
        self.assertTrue(deployed["succeeded"], deployed)
        self.assertEqual(deployed["kokudaka"], 23)
        moved = self.call("politic/map/relocateEnded", relocatedGrids={"x12y10": 1, "x16y10": 2})
        self.assertTrue(moved["succeeded"], moved)
        self.assertNotIn("kokudaka", moved)
        self.assertEqual(self.call("common/getPlayerParams")["kokudaka"], 23)

    def test_production_and_officer_assignment_do_not_remove_base_building_score(self):
        player = self.saved()
        player["buildings"]["1"]["status"] = "producing"
        player["decks"]["politic"]["0"]["ids"] = {"0": 1.0}
        self.save(player)
        self.assertEqual(self.call("common/getPlayerParams")["kokudaka"], 20)
        player = self.saved()
        player["buildings"]["1"]["status"] = "dead"
        self.save(player)
        self.assertEqual(self.call("common/getPlayerParams")["kokudaka"], 20)

    def test_storage_and_other_maps_do_not_count_as_installed_main_city(self):
        player = self.saved()
        player["buildings"]["1"]["deployedMapKey"] = "none"
        player["buildings"]["2"]["deployedMapKey"] = "map002"
        self.save(player)
        self.assertEqual(self.call("common/getPlayerParams")["kokudaka"], 0)

    def test_unknown_sources_or_invalid_levels_never_silently_become_zero(self):
        player = self.saved()
        rows = self.service._table("building")
        for field in ("grade", "kokudakaMin", "kokudakaMax"):
            bad = copy.deepcopy(rows)
            del bad[city.FIELD][field]
            with self.subTest(field=field), self.assertRaisesRegex(KokudakaError, "stub has no assets"):
                main_city_kokudaka(player, bad)
        for level in (None, 0, True, 1.5, 11):
            player["buildings"]["1"]["level"] = level
            with self.subTest(level=level), self.assertRaisesRegex(KokudakaError, "no stub response"):
                main_city_kokudaka(player, rows)


class KokudakaBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.rows = {"castle": {"grade": 1, "kokudakaMin": 10, "kokudakaMax": 100},
                     "farm": {"grade": 2, "kokudakaMin": 5, "kokudakaMax": 43},
                     "road": {"grade": 1, "kokudakaMin": 0, "kokudakaMax": 0}}

    @staticmethod
    def record(code="castle", level=1, status="none", map_key="map001"):
        return {"buildingTypeId": code, "level": level, "status": status, "deployedMapKey": map_key}

    def test_empty_city_and_zero_value_roads_ignore_cached_score(self):
        self.assertEqual(main_city_kokudaka({}, self.rows), 0)
        self.assertEqual(main_city_kokudaka({"buildings": {}, "kokudaka": 9999}, self.rows), 0)
        self.assertEqual(main_city_kokudaka({"buildings": {"1": self.record("road")}}, self.rows), 0)

    def test_multitype_max_levels_and_intermediate_float32_interpolation(self):
        player = {"buildings": {"1": self.record(level=10), "2": self.record("farm", 20),
                                "3": self.record("road", 10), "4": self.record(level=5)}}
        before = copy.deepcopy(player)
        self.assertEqual(main_city_kokudaka(player, self.rows), 100 + 43 + 0 + 50)
        self.assertEqual(player, before)

    def test_only_installed_completed_main_city_buildings_count_in_each_supported_state(self):
        for status in ("none", "waiting", "producing", "dead"):
            records = {"1": self.record(status=status),
                       "2": self.record(status="building"),
                       "3": self.record(map_key="none"), "4": self.record(map_key="map002")}
            with self.subTest(status=status):
                self.assertEqual(main_city_kokudaka({"buildings": records}, self.rows), 10)

    def test_invalid_coordinates_cannot_crash_or_change_geometry_independent_base_score(self):
        for coordinate in (None, True, "invalid", -100, 1.5, float("nan"), [], {}):
            record = self.record()
            record.update(x=coordinate, y=coordinate)
            with self.subTest(coordinate=coordinate):
                self.assertEqual(main_city_kokudaka({"buildings": {"1": record}}, self.rows), 10)
                self.assertIs(record["x"], coordinate)

    def test_malformed_collection_record_reference_and_catalogue_raise_domain_errors(self):
        for records in (None, [], {"1": None}, {"1": []},
                        {"1": self.record(code=[])}, {"1": self.record(code="unknown")},
                        {"1": self.record(status="unexpected")}):
            with self.subTest(records=records), self.assertRaises(KokudakaError):
                main_city_kokudaka({"buildings": records}, self.rows)
        with self.assertRaises(KokudakaError):
            main_city_kokudaka({}, None)

    def test_invalid_bounds_grade_levels_and_sum_overflow_never_silently_zero(self):
        for field, value in (("grade", True), ("grade", 0), ("kokudakaMin", -1),
                             ("kokudakaMin", 101), ("kokudakaMax", float("inf"))):
            rows = copy.deepcopy(self.rows)
            rows["castle"][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(KokudakaError):
                main_city_kokudaka({"buildings": {"1": self.record()}}, rows)
        rows = {"castle": {"grade": 1, "kokudakaMin": 1500000000, "kokudakaMax": 1500000000}}
        with self.assertRaises(KokudakaError):
            main_city_kokudaka({"buildings": {"1": self.record(), "2": self.record()}}, rows)


if __name__ == "__main__":
    unittest.main()
