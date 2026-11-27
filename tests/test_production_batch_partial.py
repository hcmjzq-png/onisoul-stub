"""Opt-in partial harvest; default PC RPC remains safely all-or-nothing."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.business.production_batch import ProductionBatch
from app.business.production_inventory import HarvestCapacityError, ProductionInventory
from app.state import StateConflictError
from tests import test_production_batch as batches
from tests import test_production_lifecycle as lifecycle


class PartialProductionBatchTests(unittest.TestCase):
    def setUp(self):
        self.f = batches.ProductionBatchTest()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.batch = self.f.service.production_batch

    def ready(self, bids=None, codes=None):
        bids = bids or [batches.FURNITURE, batches.FORESTRY]
        codes = codes or [batches.FURNITURE, batches.WOOD_RECIPE]
        self.f.place_many(bids)
        response = self.f.call(batches.BULK, buildingIds=[1, 2], productIds=codes)
        self.assertTrue(response["succeeded"], response)
        self.f.now += 900
        return self.f.saved()

    def partial(self, ids=(1, 2)):
        # Test-only adapter exercises the real player guard/save boundary. The
        # production registry deliberately does NOT mount this opt-in interface.
        def action(player, params):
            return self.batch.harvest_partial(player, params["buildingIds"]).payload(player)

        guarded = self.f.service._guard(batches.HARVEST, lambda params, session:
            self.batch.call(batches.HARVEST, action, params, session))
        return guarded({"buildingIds": list(ids)}, self.f.session)

    def test_explicit_partial_collects_other_resource_preserves_blocked_generation_and_retries(self):
        player = self.ready()
        player["resources"]["gold"]["amount"] = player["resources"]["gold"]["maxAmount"]
        self.f.save(player)
        result = self.partial()
        self.assertTrue(result["succeeded"], result)
        self.assertNotIn("errorReason", result)
        self.assertEqual(set(result["producings"]), {"2"})
        self.assertEqual(set(result["buildings"]), {"2"})
        self.assertEqual(set(result["retainedProducings"]), {"1"})
        self.assertEqual(result["retainedProducings"]["1"]["producing"], player["produce"]["1"])
        self.assertEqual(result["completeCount"], 1)
        self.assertEqual(result["usedPoint"], 10)
        self.assertIn("保留原产量", result["message"])
        after = self.f.saved()
        for field in ("buildings", "produce", "fixedResourceProductionV1"):
            self.assertEqual(after[field]["1"], player[field]["1"])
        self.assertNotIn("2", after["produce"])
        self.assertEqual(after["resources"]["gold"], player["resources"]["gold"])
        self.assertGreater(after["resources"]["wood"]["amount"], player["resources"]["wood"]["amount"])
        self.assertEqual(after["actionPoints"]["politicPoint"]["point"],
                         player["actionPoints"]["politicPoint"]["point"] - 10)
        # A stale original batch cannot pay successful buildings twice.
        self.assertFalse(self.partial()["succeeded"])
        self.assertEqual(self.f.saved(), after)
        after["resources"]["gold"]["amount"] -= 10000
        self.f.save(after)
        retry = self.partial((1,))
        self.assertTrue(retry["succeeded"], retry)
        self.assertEqual(retry["retainedProducings"], {})
        self.assertEqual(retry["usedPoint"], 1)

    def test_default_rpc_remains_atomic_and_recoverable_for_old_pc(self):
        player = self.ready()
        player["resources"]["wood"]["amount"] = player["resources"]["wood"]["maxAmount"]
        self.f.save(player)
        # The later blocked building rolls back the first building too.
        result = self.f.fails(batches.HARVEST, buildingIds=[1, 2])
        self.assertTrue(result["recoverable"])
        self.assertNotIn("errorReason", result)
        self.assertIn("全部产量保留", result["message"])
        self.assertEqual(result["producings"], {})
        self.assertEqual(self.f.saved(), player)

    def test_all_full_rejects_without_points_rewards_or_task_mutation(self):
        player = self.ready()
        for key in ("gold", "wood"):
            player["resources"][key]["amount"] = player["resources"][key]["maxAmount"]
        before = deepcopy(player)
        with self.assertRaisesRegex(HarvestCapacityError, "本批建筑均无法收获"):
            self.batch.harvest_partial(player, ["1", "2"])
        self.assertEqual(player, before)
        self.f.save(player)
        response = self.partial()
        self.assertFalse(response["succeeded"])
        self.assertTrue(response["recoverable"])
        self.assertNotIn("errorReason", response)
        self.assertEqual(self.f.saved(), before)

    def test_combined_capacity_admits_one_whole_reward_without_truncating_next(self):
        player = self.ready([batches.FURNITURE] * 2, [batches.FURNITURE] * 2)
        player["resources"]["gold"]["amount"] = player["resources"]["gold"]["maxAmount"] - 200
        before = deepcopy(player)
        result = self.batch.harvest_partial(player, ["1", "2"])
        self.assertEqual(set(result.harvested), {"1"})
        self.assertEqual(set(result.retained), {"2"})
        amount = result.harvested["1"]["reward"]["item11_0000101"]
        self.assertEqual(player["resources"]["gold"]["amount"], before["resources"]["gold"]["amount"] + amount)
        self.assertEqual(player["produce"]["2"], before["produce"]["2"])

    def test_legacy_restaurant_capacity_message_is_retained_too(self):
        player = self.ready([batches.RESTAURANT, batches.FORESTRY],
                            [batches.RESTAURANT, batches.WOOD_RECIPE])
        player["resources"]["gold"]["amount"] = player["resources"]["gold"]["maxAmount"]
        result = self.batch.harvest_partial(player, ["1", "2"])
        self.assertEqual(set(result.harvested), {"2"})
        self.assertEqual(set(result.retained), {"1"})

    def test_corrupt_or_early_later_building_rolls_back_preceding_success(self):
        active = self.ready()
        for change in (lambda p: p["fixedResourceProductionV1"]["2"].update(generation=""),
                       lambda p: p["produce"]["2"].update(dueTime=self.f.now + 1),
                       lambda p: p["entity"].update(exp=2147483647)):
            player = deepcopy(active)
            change(player)
            before = deepcopy(player)
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.batch.harvest_partial(player, ["1", "2"])
            self.assertEqual(player, before)

    def test_insufficient_points_duplicate_ids_and_unknown_buildings_are_atomic(self):
        active = self.ready()
        for keys in (["1", "1"], ["1", "999"]):
            player = deepcopy(active)
            with self.assertRaises(ValueError):
                self.batch.harvest_partial(player, keys)
            self.assertEqual(player, active)
        player = deepcopy(active)
        player["actionPoints"]["politicPoint"]["point"] = 9
        before = deepcopy(player)
        with self.assertRaisesRegex(ValueError, "insufficient politic points"):
            self.batch.harvest_partial(player, ["1", "2"])
        self.assertEqual(player, before)

    def test_save_conflict_and_parallel_partial_batches_never_credit_twice(self):
        player = self.ready()
        player["resources"]["gold"]["amount"] = player["resources"]["gold"]["maxAmount"]
        self.f.save(player)
        with patch.object(self.f.service, "_save", side_effect=StateConflictError("concurrent test")):
            self.assertFalse(self.partial()["succeeded"])
        self.assertEqual(self.f.saved(), player)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.partial(), range(8)))
        self.assertEqual(sum(r["succeeded"] for r in results), 1)
        self.assertEqual(self.f.saved()["actionPoints"]["politicPoint"]["point"],
                         player["actionPoints"]["politicPoint"]["point"] - 10)

    def test_payload_is_a_detached_projection_and_empty_input_is_noop(self):
        player = self.ready()
        result = self.batch.harvest_partial(player, ["1", "2"])
        before = deepcopy(player)
        snapshot = deepcopy(result)
        payload = result.payload(player)
        payload["producings"]["1"]["reward"].clear()
        payload["buildings"]["1"]["exp"] = -1
        self.assertEqual(player, before)
        self.assertEqual(result, snapshot)
        empty = self.batch.harvest_partial(player, [])
        self.assertEqual(empty.harvested, {})
        self.assertEqual(empty.retained, {})
        self.assertEqual(empty.point_cost, 0)
        self.assertEqual(player, before)

    def test_retained_auto_timer_and_finite_durability_survive_while_other_building_renews(self):
        f = lifecycle.ProductionLifecycleTest()
        f.setUp()
        self.addCleanup(f.doCleanups)
        f.auto("finite_auto")
        player = f.saved()
        finite, auto = lifecycle.CASES["finite_auto"], lifecycle.CASES["infinite_auto"]
        player["buildings"]["1"]["durability"] = 1
        player[f.service.automatic_production.PLAN_KEY]["1"]["buildingDurability"] = 1
        player["buildings"]["2"] = {**deepcopy(player["buildings"]["1"]), "instanceId": 2,
            "buildingTypeId": auto, "durability": f.tables["building"][auto]["durability"],
            "status": "none", "x": 20}
        player["occupiedGrids"]["20,10"] = "2"
        f.service.automatic_production.activate(player, "2")
        self.assertNotEqual(finite, auto)
        player["resources"]["gold"]["amount"] = player["resources"]["gold"]["maxAmount"]
        f.now += 7200
        before = deepcopy(player)
        result = f.service.production_batch.harvest_partial(player, ["1", "2"])
        self.assertEqual(set(result.harvested), {"2"})
        self.assertEqual(player["buildings"]["1"], before["buildings"]["1"])
        self.assertEqual(player["produce"]["1"], before["produce"]["1"])
        self.assertEqual(player[f.service.automatic_production.PLAN_KEY]["1"],
                         before[f.service.automatic_production.PLAN_KEY]["1"])
        self.assertEqual(set(result.payload(player)["autoProducings"]), {"2"})
        self.assertEqual(player["produce"]["2"]["createdTime"], f.now)


class ProductionInventoryCapacityTests(unittest.TestCase):
    def test_integer_limit_full_resource_is_capacity_failure_and_grant_is_atomic(self):
        player = {"resources": {"gold": {"amount": 2147483647, "maxAmount": 2147483647}},
                  "entity": {"exp": 0}}
        before = deepcopy(player)
        with self.assertRaises(HarvestCapacityError):
            ProductionInventory(SimpleNamespace()).grant(player,
                {"item11_0000501": 1, "item11_0000101": 1})
        self.assertEqual(player, before)

    def test_aliased_inventory_keys_accumulate_without_partial_overflow(self):
        inventory = ProductionInventory(SimpleNamespace())
        for space in (4, 5):
            player = {"resources": {"gold": {"amount": 10, "maxAmount": 10 + space}}}
            before = deepcopy(player)
            with patch.object(inventory, "route", return_value=("resource", "gold")):
                if space == 4:
                    with self.assertRaises(HarvestCapacityError):
                        inventory.grant(player, {"alias1": 2, "alias2": 3})
                    self.assertEqual(player, before)
                else:
                    inventory.grant(player, {"alias1": 2, "alias2": 3})
                    self.assertEqual(player["resources"]["gold"]["amount"], 15)


if __name__ == "__main__":
    unittest.main()
