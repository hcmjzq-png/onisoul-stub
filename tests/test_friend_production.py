"""Atomic visitor/owner production, quotas, permissions and friend-only buildings."""
import copy
from concurrent.futures import ThreadPoolExecutor

from app.business.friend_production import FriendProduction
from app.business.social_services import SocialServices
from tests.test_production_completion import CompletionCase, CASES
from tests.test_social_services import AtomicMemory


class FriendProductionTest(CompletionCase):
    def setUp(self):
        super().setUp()
        self.place("building200_032_01_01_1_1", player_level=1)
        old = self.states
        self.states = AtomicMemory()
        self.states.rows = copy.deepcopy(old.rows)
        self.mount()
        self.actor = self.session
        self.owner, _ = self.service._issue_login("production-owner-isolated")
        result = self.service.create_player({"username": "production-owner-isolated", "countryId": "country01",
            "navigatorId": "navi8000101", "colorIndex": "color1"}, self.owner)
        self.assertTrue(result["succeeded"], result)
        for session, target in ((self.actor, self.owner), (self.owner, self.actor)):
            player = self.states.load(session["playerId"])
            player["friends"] = {target["playerId"]: {}}
            player["actionPoints"]["politicPoint"].update(point=25, confirmTime=0.0)
            for kind in ("gold", "wood", "food", "iron", "credit"):
                player["resources"][kind]["amount"] = 0
            self.states.save(player, session["playerId"])
        self.register_friend()
        self.set_owner("building200_032_01_01_1_1")

    def register_friend(self):
        self.social = SocialServices(self.service, atomic_players=self.states.transaction, clock=lambda: self.now)
        self.friend = FriendProduction(self.service, self.social)
        self.friend.register(self.registry)

    def set_owner(self, bid):
        player = self.states.load(self.owner["playerId"])
        player["buildings"] = {"1": {"instanceId": 1, "buildingTypeId": bid, "level": 1, "exp": 0,
            "status": "none", "durability": self.tables["building"][bid]["durability"],
            "deployedMapKey": "map001", "x": 10, "y": 10, "remainedClickCount": 0}}
        player["occupiedGrids"] = {"10,10": "1"}
        player["produce"] = {}
        player["automaticResourceProductionV1"] = {}
        player["counters"].update(nextBuildingId=2, buildingCount=1)
        self.states.save(player, self.owner["playerId"])
        mapped = self.f("getFriendMapData2", mapId=-1)
        self.assertTrue(mapped["succeeded"], mapped)
        return mapped

    def f(self, name, **params):
        params.setdefault("friendPlayerId", self.owner["playerId"])
        status, result = self.registry.dispatch("friend/" + name, params, self.actor)
        self.assertEqual(status, 200, result)
        return result

    def set_relationship(self, pending=False):
        for session, target, status in ((self.actor, self.owner, "send"), (self.owner, self.actor, "receive")):
            player = self.states.load(session["playerId"])
            player["friends"] = {}
            player["socialOffers"] = {target["playerId"]: {"status": status, "createdAt": self.now}} if pending else {}
            self.states.save(player, session["playerId"])

    def test_public_visit_is_read_only_and_projects_only_the_main_city(self):
        self.set_relationship()
        owner_id = self.owner["playerId"]
        owner = self.states.load(owner_id)
        for key, map_key in (("2", "none"), ("3", "map002")):
            owner["buildings"][key] = {**owner["buildings"]["1"], "deployedMapKey": map_key}
            owner["occupiedGrids"][f"{key},0"] = key
        owner["buildings"]["1"]["privateMarker"] = "building"
        owner["navigator"]["privateMarker"] = "navigator"
        self.states.save(owner, owner_id)
        before = copy.deepcopy(self.states.rows)
        for name in ("getFriendMap", "getFriendMapData", "getFriendMapData2"):
            mapped = self.f(name)
            self.assertTrue(mapped["succeeded"], mapped)
            self.assertEqual((mapped["completecount"], mapped["acceleratecount"]), (0, 0))
            self.assertEqual(set(mapped["buildings"]), {"1"})
            self.assertEqual(set(mapped["map"]["occupiedGrids"].values()), {"1"})
            self.assertEqual(mapped["tasks"], {"buildings": {}, "producings": {}})
            self.assertEqual(mapped["producings"], {})
            self.assertNotIn("privateMarker", mapped["buildings"]["1"])
            self.assertTrue({"resources", "items", "decks", "friendProductionV1"}.isdisjoint(mapped))
        visit = self.f("visitFriendMap")
        self.assertEqual(visit["navigator"], {"id": "navi8000101", "colorIndex": "color1"})
        self.assertEqual((visit["reward"], visit["toInbox"]), ({}, {}))
        self.assertEqual(self.states.rows, before)

    def test_pending_public_visit_never_unlocks_help_or_restarts_owner_production(self):
        self.set_relationship(pending=True)
        owner = self.states.load(self.owner["playerId"])
        owner["produce"] = {}
        owner["automaticResourceProductionV1"] = {}
        self.states.save(owner, self.owner["playerId"])
        before = copy.deepcopy(self.states.rows)
        self.assertTrue(self.f("getFriendMapData2", mapId=0)["succeeded"])
        self.assertTrue(self.f("visitFriendMap")["succeeded"])
        for name in ("building/getFriendProductsByBuilding", "task/completeFriendTasks",
                     "task/accelerateFriendProduceTask"):
            self.assertFalse(self.f(name, buildingId="1", id="friend_accel", status="ok")["succeeded"])
        self.assertEqual(self.states.rows, before)

    def test_public_visit_rechecks_privacy_and_rejects_invalid_targets(self):
        self.set_relationship()
        self.assertTrue(self.f("getFriendMapData2", mapId=-1)["succeeded"])
        owner = self.states.load(self.owner["playerId"])
        owner["publicVisit"] = False
        self.states.save(owner, self.owner["playerId"])
        for name in ("getFriendMap", "getFriendMapData", "getFriendMapData2", "visitFriendMap"):
            self.assertFalse(self.f(name)["succeeded"])
        owner["publicVisit"] = True
        owner["entity"]["username"] = ""
        self.states.save(owner, self.owner["playerId"])
        before = copy.deepcopy(self.states.rows)
        for params in ({}, {"friendPlayerId": "missing"}, {"friendPlayerId": self.actor["playerId"]}, {"mapId": 1}):
            self.assertFalse(self.f("getFriendMapData2", **params)["succeeded"])
        status, result = self.registry.dispatch("friend/getFriendMapData2", {"friendPlayerId": self.owner["playerId"]}, None)
        self.assertEqual(status, 200)
        self.assertFalse(result["succeeded"])
        self.assertEqual(self.states.rows, before)

    def test_only_mutual_friends_can_help_private_main_city(self):
        owner = self.states.load(self.owner["playerId"])
        owner["publicVisit"] = False
        owner["buildings"]["1"]["deployedMapKey"] = "map002"
        self.states.save(owner, self.owner["playerId"])
        self.assertTrue(self.f("visitFriendMap")["succeeded"])
        for name in ("task/completeFriendTasks", "task/accelerateFriendProduceTask"):
            self.assertEqual(self.f(name, mapId=0, buildingId="1", id="friend_accel")["errno"], 2)
        owner = self.states.load(self.owner["playerId"])
        owner["buildings"]["1"]["deployedMapKey"] = "map001"
        self.states.save(owner, self.owner["playerId"])
        self.now += 7200
        self.assertIn("producings", self.f("task/completeFriendTasks", mapId=0, buildingId="1"))
        self.set_relationship()
        self.assertFalse(self.f("visitFriendMap")["succeeded"])
        self.assertFalse(self.f("task/completeFriendTasks", mapId=0, buildingId="1")["succeeded"])

    def test_visit_projects_owner_map_and_counts_without_exposing_private_inventory(self):
        mapped = self.f("getFriendMapData2", mapId=0)
        self.assertEqual((mapped["completecount"], mapped["acceleratecount"]), (5, 5))
        self.assertIn("1", mapped["tasks"]["producings"])
        self.assertNotIn("resources", mapped)
        self.assertNotIn("items", mapped)
        visit = self.f("visitFriendMap")
        self.assertEqual(visit["navigator"]["id"], "navi8000101")
        # resetFriendMap forwards the visit response to the reward menu.
        self.assertIs(visit["isFirst"], False)
        self.assertEqual(visit["reward"], {})
        self.assertEqual(visit["toInbox"], {})
        products = self.f("building/getFriendProductsByBuilding", buildingId=1)
        self.assertIn("building200_032_01_01_1_1", products["products"])
        before = copy.deepcopy(self.states.rows)
        self.assertFalse(self.f("getFriendMapData2", friendPlayerId=self.actor["playerId"], mapId=0)["succeeded"])
        self.assertFalse(self.f("getFriendMapData2", mapId=1)["succeeded"])
        self.assertEqual(self.states.rows, before)

    def test_help_harvest_credits_both_players_once_and_costs_no_points(self):
        self.assertEqual(self.f("task/completeFriendTasks", mapId=0, buildingId="1")["errno"], 1)
        self.now += 7200
        result = self.f("task/completeFriendTasks", mapId=0, buildingId="1")
        self.assertTrue(result["succeeded"], result)
        self.assertNotIn("errno", result)
        self.assertEqual(result["completecount"], 4)
        for session in (self.actor, self.owner):
            player = self.states.load(session["playerId"])
            self.assertEqual(player["resources"]["food"]["amount"], 1000)
            self.assertEqual(player["actionPoints"]["politicPoint"]["point"], 25)
        before = copy.deepcopy(self.states.rows)
        self.assertEqual(self.f("task/completeFriendTasks", mapId=0, buildingId="1")["errno"], 1)
        self.assertEqual(self.states.rows, before)
        self.mount()
        self.register_friend()
        self.assertEqual(self.f("getFriendMapData2", mapId=0)["completecount"], 4)

    def test_daily_help_and_acceleration_quotas_are_persisted_and_reset(self):
        for remaining in range(4, -1, -1):
            result = self.f("task/accelerateFriendProduceTask", mapId=0, buildingId=1.0, id="friend_accel")
            self.assertTrue(result["succeeded"], result)
            self.assertEqual(result["acceleratecount"], remaining)
        self.assertEqual(self.f("task/accelerateFriendProduceTask", mapId=0, buildingId=1, id="friend_accel")["errno"], 1)
        for session in (self.actor, self.owner):
            self.assertEqual(self.states.load(session["playerId"])["resources"]["credit"]["amount"], 0)
        for remaining in range(4, -1, -1):
            self.now = self.states.load(self.owner["playerId"])["produce"]["1"]["dueTime"]
            result = self.f("task/completeFriendTasks", mapId=0, buildingId=1)
            self.assertEqual(result["completecount"], remaining)
        self.now = self.states.load(self.owner["playerId"])["produce"]["1"]["dueTime"]
        self.assertEqual(self.f("task/completeFriendTasks", mapId=0, buildingId=1)["errno"], 1)
        self.now += 86400
        counts = self.f("getFriendMapData2", mapId=0)
        self.assertEqual((counts["completecount"], counts["acceleratecount"]), (5, 5))

    def test_native_friend_acceleration_cannot_select_paid_long_intervals(self):
        before = copy.deepcopy(self.states.rows)
        for code in ("produce_accel_0001", "produce_accel_0005", "unknown"):
            result = self.f("task/accelerateFriendProduceTask", mapId=0, buildingId=1, id=code)
            self.assertFalse(result["succeeded"], result)
            self.assertEqual(self.states.rows, before)
        due = self.states.load(self.owner["playerId"])["produce"]["1"]["dueTime"]
        result = self.f("task/accelerateFriendProduceTask", mapId=0, buildingId=1, id="friend_accel")
        self.assertTrue(result["succeeded"], result)
        self.assertEqual(result["producings"]["1"]["dueTime"], due - 600)
        self.assertEqual(result["acceleratecount"], 4)

    def test_native_friend_acceleration_prefers_explicit_table_rule(self):
        self.tables["accelerate_produce_task"]["friend_accel"] = {"time": 300, "credit": 0}
        due = self.states.load(self.owner["playerId"])["produce"]["1"]["dueTime"]
        result = self.f("task/accelerateFriendProduceTask", mapId=0, buildingId=1, id="friend_accel")
        self.assertEqual(result["producings"]["1"]["dueTime"], due - 300)

    def test_visitor_capacity_or_commit_conflict_rolls_back_owner_and_visitor(self):
        self.now += 7200
        actor = self.states.load(self.actor["playerId"])
        actor["resources"]["food"]["amount"] = actor["resources"]["food"]["maxAmount"]
        self.states.save(actor, self.actor["playerId"])
        before = copy.deepcopy(self.states.rows)
        self.assertFalse(self.f("task/completeFriendTasks", mapId=0, buildingId=1)["succeeded"])
        self.assertEqual(self.states.rows, before)
        actor["resources"]["food"]["amount"] = 0
        self.states.save(actor, self.actor["playerId"])
        before = copy.deepcopy(self.states.rows)
        self.states.fail_commit = True
        self.assertFalse(self.f("task/completeFriendTasks", mapId=0, buildingId=1)["succeeded"])
        self.assertEqual(self.states.rows, before)
        self.states.fail_commit = False
        self.assertTrue(self.f("task/completeFriendTasks", mapId=0, buildingId=1)["succeeded"])

    def test_simultaneous_helpers_cannot_consume_or_credit_one_cycle_twice(self):
        self.now += 7200
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.f("task/completeFriendTasks", mapId=0, buildingId=1), range(8)))
        self.assertEqual(sum("producings" in result for result in results), 1)
        self.assertEqual(self.states.load(self.actor["playerId"])["resources"]["food"]["amount"], 1000)
        self.assertEqual(self.states.load(self.owner["playerId"])["buildings"]["1"]["exp"], 100)

    def test_friend_only_building_rejects_owner_but_visitor_can_harvest_and_renew(self):
        self.set_owner(CASES["friend"])
        status, rejected = self.registry.dispatch("politic/task/completeTasks", {"buildingIds": [1]}, self.owner)
        self.assertEqual(status, 200)
        self.assertFalse(rejected["succeeded"])
        self.now += 3600
        result = self.f("task/completeFriendTasks", mapId=0, buildingId=1)
        self.assertTrue(result["succeeded"], result)
        self.assertNotIn("errno", result)
        self.assertIn("1", result["autoProducings"])
        self.assertEqual(self.states.load(self.actor["playerId"])["resources"]["gold"]["amount"], 18000)

    def test_all_five_original_friend_grades_settle_and_renew(self):
        for bid, row in self.tables["building"].items():
            if row.get("produceType") != "friend":
                continue
            with self.subTest(building=bid):
                # Each grade is an independent visitor/owner pair, so a high
                # reward cannot overflow a preceding grade's resource stock.
                for session in (self.actor, self.owner):
                    player = self.states.load(session["playerId"])
                    player["entity"]["level"] = 100
                    for resource in ("gold", "wood", "food", "iron"):
                        player["resources"][resource]["amount"] = 0
                    player.pop("friendProductionV1", None)
                    self.states.save(player, session["playerId"])
                self.set_owner(bid)
                self.now = self.states.load(self.owner["playerId"])["produce"]["1"]["dueTime"]
                result = self.f("task/completeFriendTasks", mapId=0, buildingId=1)
                self.assertTrue(result["succeeded"], result)
                self.assertNotIn("errno", result)
                self.assertIn("1", result["autoProducings"])
                for resource in ("gold", "wood", "food", "iron"):
                    self.assertEqual(self.states.load(self.actor["playerId"])["resources"][resource],
                                     self.states.load(self.owner["playerId"])["resources"][resource])

    def test_nonfriend_or_foreign_building_request_cannot_mutate_either_account(self):
        before = copy.deepcopy(self.states.rows)
        self.assertEqual(self.f("task/completeFriendTasks", mapId=0, buildingId=999)["errno"], 2)
        self.assertEqual(self.states.rows, before)
        owner = self.states.load(self.owner["playerId"])
        owner["friends"] = {}
        self.states.save(owner, self.owner["playerId"])
        before = copy.deepcopy(self.states.rows)
        self.assertFalse(self.f("task/completeFriendTasks", mapId=0, buildingId=1)["succeeded"])
        self.assertEqual(self.states.rows, before)
