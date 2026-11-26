"""City write receipts through the registered RPCs; no live client/DB required."""
import copy
from concurrent.futures import ThreadPoolExecutor
import json
import threading
import unittest
from unittest.mock import patch

from app import state
from app.business.city_services import CITY_OPERATIONS, CITY_OPERATION_LIMIT, CityServices
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from tests import test_city_services as city

UPGRADE = "politic/building/levelUpBuilding"
BATCH = "politic/building/levelUpBuildings"
COLLECTIVE = "politic/building/levelUpBuildingCollectively"
EVOLVE = "politic/building/conflateBuilding"
PROGRESS = "politic/task/progressBuildTask"
MOVE = "politic/map/relocateEnded"
STORE = "politic/building/putInBuildings"
DEPLOY = "politic/building/deployBuilding"
BUILD = "politic/task/submitBuildTask"
IMMEDIATE = "politic/task/submitBuildAndComplete"


def op(number):
    return f"{number:032x}"


class CASMemory:
    """Revision CAS and sorted JSON round trips, with optional competing saves."""
    def __init__(self, rows):
        self.rows = copy.deepcopy(rows)
        self.lock = threading.Lock()
        self.barrier = None
        self.writes = 0

    def load(self, player_id):
        with self.lock:
            return copy.deepcopy(self.rows.get(player_id, {}))

    def save(self, player, player_id):
        if self.barrier is not None:
            self.barrier.wait(timeout=10)
        with self.lock:
            revision = self.rows.get(player_id, {}).get("_revision", 0)
            if player.get("_revision", 0) != revision:
                raise state.StateConflictError("controlled competing city save")
            self.rows[player_id] = json.loads(json.dumps({**player, "_revision": revision + 1}, sort_keys=True))
            player["_revision"] = revision + 1
            self.writes += 1


class CityReplayTest(unittest.TestCase):
    saved = city.CityTest.saved
    save = city.CityTest.save
    call = city.CityTest.call

    def setUp(self):
        # Existing verified fixture setup only; no imported TestCase discovery.
        self.addCleanup(patch.stopall)
        patch("app.business.gameplay._now", return_value=1800000000.0).start()
        patch("app.protocol.envelope._now", return_value=1800000000.0).start()
        city.CityTest.setUp(self)
        self.states = CASMemory(self.states.rows)
        self.service.load_state, self.service.save_state = self.states.load, self.states.save
        self.group = CityServices(self.service)
        self.group.register(self.registry)
        player = self.saved()
        for record in player["buildings"].values():
            record["exp"] = 120
        self.save(player)

    def rejected(self, api, **params):
        before, writes = self.saved(), self.states.writes
        result = self.call(api, **params)
        self.assertIs(result.get("succeeded"), False, result)
        self.assertTrue(result.get("message") or result.get("errorReason"), result)
        self.assertEqual(self.saved(), before)
        self.assertEqual(self.states.writes, writes)
        return result

    def replay(self, api, original, **params):
        before = self.saved()
        with patch.object(self.service, "_save", side_effect=AssertionError("replay attempted save")):
            with patch("app.protocol.envelope._now", return_value=1800009999.0):
                result = self.call(api, **params)
        self.assertEqual(result, original)
        self.assertEqual(self.saved(), before)
        return result

    def construction(self, *, remaining=3):
        player = self.saved()
        player["buildings"]["1"].update(status="building", remainedClickCount=remaining)
        self.save(player)

    def evolution(self):
        # Controlled material charge/next grade on the verified field fixture.
        # These fixture-only rows are not claims about original evolution fees.
        load = self.service.catalog.load
        buildings = copy.deepcopy(load("building"))
        buildings["fixture-evolved-field"] = {**buildings[city.FIELD], "id": "fixture-evolved-field", "grade": 2}
        extra = {"building": buildings, "building_evolutions": {
            city.FIELD: {"fabrics": ["fixture-potion"], "amount": [2]}},
            "potion": {"fixture-potion": {"itemID": "fixture-material"}}}
        patch.object(self.service.catalog, "load", side_effect=lambda name: extra[name] if name in extra else load(name)).start()
        player = self.saved()
        for record in player["buildings"].values():
            record.update(level=10, exp=0, deployedMapKey="none", status="waiting")
        player["occupiedGrids"] = {}
        player["items"]["fixture-material"] = 20
        self.save(player)

    def race(self, api, first, second):
        other = GameplayService(catalog=self.service.catalog, load_state=self.states.load,
                                save_state=self.states.save, session_store=self.sessions)
        other_registry = other.register(Registry()).register_contract_defaults()
        before, writes = self.saved(), self.states.writes
        self.states.barrier = threading.Barrier(2)
        try:
            with ThreadPoolExecutor(max_workers=2) as pool:
                futures = [pool.submit(registry.dispatch, api, params, self.session)
                           for registry, params in ((self.registry, first), (other_registry, second))]
                results = [future.result(timeout=15) for future in futures]
        finally:
            self.states.barrier = None
        self.assertEqual([status for status, _ in results], [200, 200])
        winners = [i for i, (_, result) in enumerate(results) if result.get("succeeded") is True]
        self.assertEqual(len(winners), 1, results)
        loser = results[1 - winners[0]][1]
        self.assertIs(loser.get("succeeded"), False)
        self.assertTrue(loser.get("message") or loser.get("errorReason"))
        self.assertEqual(self.states.writes, writes + 1)
        ledger = self.saved()[CITY_OPERATIONS]
        winner_params = (first, second)[winners[0]]
        self.assertEqual(ledger["order"], [winner_params["operationId"]])
        self.assertEqual(set(ledger["receipts"]), {winner_params["operationId"]})
        self.replay(api, results[winners[0]][1], **winner_params)
        return before, results

    def test_upgrade_modes_replay_full_response_without_spending_or_next_level(self):
        baseline = self.saved()
        for api, params, key in (
            (UPGRADE, {"buildingId": 1}, "building"),
            (BATCH, {"buildingIds": [1, 2]}, "output_buildings"),
            (COLLECTIVE, {"buildingIds": [1, 2], "levelUpTimes": [1, 1]}, "resultBuildings"),
        ):
            with self.subTest(api=api):
                # Preserve the current CAS revision when resetting the fixture.
                self.save({**copy.deepcopy(baseline), "_revision": self.saved()["_revision"]})
                before, writes = self.saved(), self.states.writes
                params = {**params, "operationId": op(1), "expectedLevel": 1}
                original = self.call(api, **params)
                self.assertIs(original.get("succeeded"), True, original)
                self.assertEqual(self.states.writes, writes + 1)
                count = 1 if api == UPGRADE else 2
                self.assertEqual(self.saved()["resources"]["gold"]["amount"], before["resources"]["gold"]["amount"] - 100 * count)
                self.assertEqual(self.saved()["actionPoints"]["politicPoint"]["point"], before["actionPoints"]["politicPoint"]["point"] - count)
                returned = self.replay(api, original, **params)
                returned[key].clear()  # Replay must not alias the durable snapshot.
                original_copy = copy.deepcopy(original)
                original[key].clear()  # Nor may the first success alias its receipt.
                self.replay(api, original_copy, **params)
                self.assertEqual(self.saved()["buildings"]["1"]["level"], 2)

    def test_delayed_upgrade_returns_original_even_after_another_legitimate_upgrade(self):
        first = self.call(UPGRADE, buildingId=1, operationId=op(1))
        second = self.call(UPGRADE, buildingId=1, operationId=op(2))
        self.assertEqual(second["building"]["level"], 3)
        self.replay(UPGRADE, first, buildingId=1, operationId=op(1))
        self.assertEqual(self.saved()["buildings"]["1"]["level"], 3)

    def test_legacy_continuous_upgrades_and_optional_expected_level(self):
        first = self.call(UPGRADE, buildingId=1)
        self.assertEqual(first["building"]["level"], 2)
        self.rejected(UPGRADE, buildingId=1, expectedLevel=1, operationId=op(1))
        self.assertNotIn(CITY_OPERATIONS, self.saved())
        second = self.call(UPGRADE, buildingId=1, expectedLevel=2)
        self.assertEqual(second["building"]["level"], 3)
        self.assertNotIn(CITY_OPERATIONS, self.saved())
        # A genuinely absent precondition still allows 1 -> 2 -> 3 on another target.
        self.assertEqual(self.call(UPGRADE, buildingId=2)["building"]["level"], 2)
        self.assertEqual(self.call(UPGRADE, buildingId=2)["building"]["level"], 3)

    def test_expected_level_rejects_stale_batch_and_invalid_scalar_without_receipt(self):
        for api, params in ((UPGRADE, {"buildingId": 1}), (BATCH, {"buildingIds": [1, 2]}),
                            (COLLECTIVE, {"buildingIds": [1, 2], "levelUpTimes": [1, 1]})):
            for value in (0, True, 1.5, "1", None, 2):
                with self.subTest(api=api, expected=value):
                    self.rejected(api, **params, expectedLevel=value, operationId=op(1))
        self.assertNotIn(CITY_OPERATIONS, self.saved())

    def test_operation_identity_conflicts_bind_target_parameters_and_api(self):
        self.call(UPGRADE, buildingId=1, operationId=op(1))
        for api, params in (
            (UPGRADE, {"buildingId": 2}), (UPGRADE, {"buildingId": 1, "expectedLevel": 2}),
            (UPGRADE, {"buildingId": 1, "extraIntent": "changed"}),
            (BATCH, {"buildingIds": [1]}), (STORE, {"buildingIds": [1]}),
        ):
            self.rejected(api, **params, operationId=op(1))

    def test_operation_identity_validation_is_optional_but_strict_when_present(self):
        for value in (None, "", "a" * 31, "A" * 32, "g" * 32, 12, True):
            self.rejected(UPGRADE, buildingId=1, operationId=value)
        self.assertNotIn(CITY_OPERATIONS, self.saved())

    def test_progress_delayed_replay_never_reduces_clicks_or_points_twice(self):
        self.construction()
        before = self.saved()
        first = self.call(PROGRESS, buildingId=1, operationId=op(1))
        self.assertEqual(first["remainedClickCount"], 2)
        second = self.call(PROGRESS, buildingId=1, operationId=op(2))
        self.assertEqual(second["remainedClickCount"], 1)
        self.replay(PROGRESS, first, buildingId=1, operationId=op(1))
        self.rejected(PROGRESS, buildingId=2, operationId=op(1))
        self.assertEqual(self.saved()["actionPoints"]["politicPoint"]["point"], before["actionPoints"]["politicPoint"]["point"] - 2)

    def test_progress_final_click_replays_after_construction_completion(self):
        self.construction(remaining=1)
        result = self.call(PROGRESS, buildingId=1, operationId=op(1))
        self.assertEqual(result["remainedClickCount"], 0)
        complete = self.call("politic/task/completeTasks", buildingIds=[1])
        self.assertIs(complete.get("succeeded"), True, complete)
        self.replay(PROGRESS, result, buildingId=1, operationId=op(1))
        self.rejected(PROGRESS, buildingId=1, operationId=op(2))

    def test_legacy_progress_still_advances_separate_clicks(self):
        self.construction()
        self.assertEqual(self.call(PROGRESS, buildingId=1)["remainedClickCount"], 2)
        self.assertEqual(self.call(PROGRESS, buildingId=1)["remainedClickCount"], 1)
        self.assertNotIn(CITY_OPERATIONS, self.saved())

    def test_evolution_replays_consumed_instances_and_materials_after_restart(self):
        self.evolution()
        before = self.saved()
        result = self.call(EVOLVE, first=1, second=2, operationId=op(1))
        self.assertIs(result.get("succeeded"), True, result)
        self.assertEqual(set(self.saved()["buildings"]), {"3"})
        self.assertEqual(self.saved()["items"]["fixture-material"], 18)
        self.assertEqual(self.saved()["resources"], before["resources"])
        self.assertEqual(self.saved()["actionPoints"], before["actionPoints"])
        self.registry = self.service.register(Registry()).register_contract_defaults()
        self.replay(EVOLVE, result, first=1, second=2, operationId=op(1))
        self.rejected(EVOLVE, first=2, second=1, operationId=op(1))
        self.rejected(EVOLVE, first=3, second=2, operationId=op(1))
        self.rejected(EVOLVE, first=1, second=2, operationId=op(2))

    def test_legacy_evolution_has_no_receipt_and_cannot_consume_missing_instances(self):
        self.evolution()
        result = self.call(EVOLVE, first=1, second=2)
        self.assertIs(result.get("succeeded"), True, result)
        self.assertNotIn(CITY_OPERATIONS, self.saved())
        self.rejected(EVOLVE, first=1, second=2)

    def test_evolution_insufficient_materials_cannot_leave_receipt_or_partial_state(self):
        self.evolution()
        player = self.saved()
        player["items"]["fixture-material"] = 1
        self.save(player)
        self.rejected(EVOLVE, first=1, second=2, operationId=op(1))
        self.assertNotIn(CITY_OPERATIONS, self.saved())

    def test_build_paths_replay_exact_response_after_target_changes(self):
        player = self.saved()
        player["drafts"]["draft2000041"] = 3
        self.save(player)
        for index, api in enumerate((BUILD, IMMEDIATE), 1):
            before = self.saved()
            params = {"draftId": "draft2000041", "originCoord": [20 + 3 * index, 20], "operationId": op(index)}
            result = self.call(api, **params)
            self.assertIs(result.get("succeeded"), True, result)
            self.assertEqual(self.saved()["resources"]["gold"]["amount"], before["resources"]["gold"]["amount"] - 200)
            self.assertEqual(self.saved()["drafts"]["draft2000041"], before["drafts"]["draft2000041"] - 1)
            if api == IMMEDIATE:
                self.call(STORE, buildingIds=[int(result["buildingId"])])
            self.replay(api, result, **params)
            self.rejected(api, **{**params, "originCoord": [29, 20]})

    def test_storage_replay_after_deploy_does_not_store_building_again(self):
        result = self.call(STORE, buildingIds=[1], operationId=op(1))
        self.call(DEPLOY, buildingId=1, originCoord=[20, 20], operationId=op(2))
        self.replay(STORE, result, buildingIds=[1], operationId=op(1))
        self.assertEqual(self.saved()["buildings"]["1"]["deployedMapKey"], "map001")

    def test_deploy_replay_after_storage_does_not_deploy_building_again(self):
        self.call(STORE, buildingIds=[1])
        result = self.call(DEPLOY, buildingId=1, originCoord=[20, 20], operationId=op(1))
        self.call(STORE, buildingIds=[1])
        self.replay(DEPLOY, result, buildingId=1, originCoord=[20, 20], operationId=op(1))
        self.assertEqual(self.saved()["buildings"]["1"]["deployedMapKey"], "none")

    def test_relocation_replay_does_not_restore_an_obsolete_layout(self):
        params = {"relocatedGrids": {"x14y10": 1, "x10y10": 2}, "operationId": op(1)}
        result = self.call(MOVE, **params)
        self.call(MOVE, relocatedGrids={"x10y10": 1, "x14y10": 2})
        self.replay(MOVE, result, **params)
        self.assertEqual(self.saved()["buildings"]["1"]["x"], 10)

    def test_road_responses_keep_original_serial_shape_on_replay(self):
        for index, suffix in enumerate(("submitBulkBuildAndComplete", "submitSerialBuildAndComplete"), 1):
            api = "politic/task/" + suffix
            params = {"draftId": "draft2000051", "originCoords": [[20 + index, 20]], "operationId": op(index)}
            result = self.call(api, **params)
            self.replay(api, result, **params)
            if suffix == "submitSerialBuildAndComplete":
                self.assertEqual(set(result), {"0", "now", "autoProducings"})
            self.assertNotIn("operationId", result)
            self.assertNotIn(CITY_OPERATIONS, result)

    def test_fifo_rolls_past_512_without_lockout_and_replay_does_not_refresh_age(self):
        oldest = op(0xffff)  # Sorts after newer IDs in JSON object order.
        first = self.call(UPGRADE, buildingId=1, operationId=oldest)
        params = {"relocatedGrids": {"x10y10": 1, "x14y10": 2}}
        for number in range(2, CITY_OPERATION_LIMIT + 1):
            result = self.call(MOVE, **params, operationId=op(number))
            self.assertIs(result.get("succeeded"), True, result)
        self.replay(UPGRADE, first, buildingId=1, operationId=oldest)
        # Persisted objects were sorted by the test CAS; FIFO must use its list.
        self.call(MOVE, **params, operationId=op(513))
        ledger = self.saved()[CITY_OPERATIONS]
        self.assertEqual(ledger["order"], [op(i) for i in range(2, 514)])
        self.assertEqual(len(ledger["receipts"]), 512)
        self.assertNotIn(oldest, ledger["receipts"])
        # An evicted identity is a new intent; this bounded-window boundary is documented.
        result = self.call(UPGRADE, buildingId=1, operationId=oldest)
        self.assertEqual(result["building"]["level"], 3)
        self.replay(UPGRADE, result, buildingId=1, operationId=oldest)
        self.assertEqual(len(self.saved()[CITY_OPERATIONS]["order"]), 512)

    def test_evolution_receipt_uses_same_rolling_window_without_permanent_lockout(self):
        self.evolution()
        first = self.call(EVOLVE, first=1, second=2, operationId=op(1))
        for number in range(2, 514):
            result = self.call(MOVE, relocatedGrids={}, operationId=op(number))
            self.assertIs(result.get("succeeded"), True, result)
        ledger = self.saved()[CITY_OPERATIONS]
        self.assertEqual(len(ledger["receipts"]), 512)
        self.assertNotIn(op(1), ledger["receipts"])
        # Its consumed source IDs remain absent even when its receipt expires.
        self.rejected(EVOLVE, first=1, second=2, operationId=op(1))
        self.assertEqual(self.saved()["items"]["fixture-material"], 18)
        self.assertEqual(first["building"]["buildingTypeId"], "fixture-evolved-field")
        self.assertIs(self.call(MOVE, relocatedGrids={}, operationId=op(514)).get("succeeded"), True)

    def test_same_identity_concurrent_requests_under_player_lock_replay_one_success(self):
        params = {"buildingId": 1, "operationId": op(1)}
        before, writes = self.saved(), self.states.writes
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.registry.dispatch(UPGRADE, params, self.session), range(2)))
        self.assertEqual(results[0], results[1])
        self.assertIs(results[0][1].get("succeeded"), True)
        self.assertEqual(self.states.writes, writes + 1)
        self.assertEqual(self.saved()["actionPoints"]["politicPoint"]["point"], before["actionPoints"]["politicPoint"]["point"] - 1)

    def test_damaged_receipt_structures_fail_closed_even_for_legacy_writes(self):
        self.call(UPGRADE, buildingId=1, operationId=op(1))
        valid = self.saved()[CITY_OPERATIONS]
        cases = [None, [], {}, {"order": [], "receipts": {op(1): {}}},
                 {"order": [op(1), op(1)], "receipts": valid["receipts"]},
                 {"order": [[]], "receipts": {}},
                 {"order": [op(i) for i in range(513)], "receipts": {}},
                 {"order": ["invalid"], "receipts": {"invalid": {}}}]
        for field, value in (("api", []), ("intent", "invalid"), ("response", {}),
                             ("responseDigest", "broken"), ("response", {"succeeded": True, "now": float("nan")})):
            ledger = copy.deepcopy(valid)
            ledger["receipts"][op(1)][field] = value
            cases.append(ledger)
        player = self.saved()
        for damaged in cases:
            # Inject corruption without going through the JSON store's NaN policy.
            self.states.rows[self.session["playerId"]] = {**copy.deepcopy(player), CITY_OPERATIONS: damaged}
            for params in ({"buildingId": 1}, {"buildingId": 1, "operationId": op(2)}):
                self.rejected(UPGRADE, **params)

    def test_read_endpoint_ignores_operation_id_and_never_creates_write_receipt(self):
        result = self.call("politic/building/getProductsByBuilding", buildingId=1, operationId=op(1))
        self.assertIn("products", result)
        self.assertNotIn(CITY_OPERATIONS, self.saved())

    def test_failed_batch_does_not_publish_partial_deductions_or_receipts(self):
        self.rejected(BATCH, buildingIds=[1, 999], operationId=op(1))
        self.assertNotIn(CITY_OPERATIONS, self.saved())
        result = self.call(UPGRADE, buildingId=1, operationId=op(1))
        self.assertIs(result.get("succeeded"), True, result)

    def test_replay_ignores_read_normalization_dirtiness_and_rotated_token(self):
        result = self.call(UPGRADE, buildingId=1, operationId=op(1), token="original-token")
        player = self.saved()
        player["counters"]["buildingCount"] = 999  # _load would ordinarily save this repair.
        self.save(player)
        self.replay(UPGRADE, result, buildingId=1, operationId=op(1), token="new-token")

    def test_receipts_are_scoped_to_player_and_require_authentication(self):
        result = self.call(UPGRADE, buildingId=1, operationId=op(1))
        denied = self.registry.dispatch(UPGRADE, {"buildingId": 1, "operationId": op(1)}, None)[1]
        self.assertIs(denied.get("succeeded"), False)
        self.assertTrue(denied.get("message") or denied.get("errorReason"))
        other_session, _ = self.service._issue_login("other-city-replay")
        other_player = self.saved()
        other_player.pop(CITY_OPERATIONS)
        other_player["entity"]["playerId"] = other_session["playerId"]
        other_player["_revision"] = 0
        self.states.save(other_player, other_session["playerId"])
        status, other_result = self.registry.dispatch(UPGRADE, {"buildingId": 1, "operationId": op(1)}, other_session)
        self.assertEqual(status, 200)
        self.assertEqual(other_result["building"]["level"], 3)
        self.replay(UPGRADE, result, buildingId=1, operationId=op(1))

    def test_concurrent_upgrade_cas_commits_one_fee_level_and_receipt(self):
        before, _ = self.race(UPGRADE, {"buildingId": 1, "operationId": op(1)},
                              {"buildingId": 1, "operationId": op(2)})
        self.assertEqual(self.saved()["buildings"]["1"]["level"], 2)
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], before["resources"]["gold"]["amount"] - 100)

    def test_concurrent_progress_same_identity_cas_commits_one_click_and_receipt(self):
        self.construction()
        params = {"buildingId": 1, "operationId": op(1)}
        before, _ = self.race(PROGRESS, params, params)
        self.assertEqual(self.saved()["buildings"]["1"]["remainedClickCount"], 2)
        self.assertEqual(self.saved()["actionPoints"]["politicPoint"]["point"], before["actionPoints"]["politicPoint"]["point"] - 1)

    def test_concurrent_evolution_cas_commits_one_material_charge_and_receipt(self):
        self.evolution()
        self.race(EVOLVE, {"first": 1, "second": 2, "operationId": op(1)},
                  {"first": 1, "second": 2, "operationId": op(2)})
        self.assertEqual(self.saved()["items"]["fixture-material"], 18)
        self.assertEqual(set(self.saved()["buildings"]), {"3"})


if __name__ == "__main__":
    unittest.main()
