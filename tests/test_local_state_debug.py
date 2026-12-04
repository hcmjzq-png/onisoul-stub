from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import auth, environment, state
from app.business.local_compat import local_state_debug as debug
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from app.business.social_services import SocialServices


class LocalStateDebugTest(unittest.TestCase):
    def setUp(self):
        self.key = (debug.NAMESPACE, "local")
        self.record = None
        self.tables = {
            "building": {
                "castle": {"category": "castle", "size": [1, 1]},
                "farm": {"category": "farm", "size": [1, 1], "grade": 1,
                         "levelUpTypeId": "p", "itemId": "draft"},
                "farm2": {"category": "farm", "grade": 2, "levelUpTypeId": "p",
                          "itemId": "draft", "durability": 10},
            },
            "building_level": {"p1001": {"needExp": 10}, "p2001": {"needExp": 20}},
            "monster_story_1": {"q_boss_0001_12": {}},
            "defines": {"friendoffer_expire_time": {"value": 100}, "friend_max": {"value": 99}},
            "jewelSeries": {
                "series08_01001": {"category": 1, "needAmount": 2, "items": ["item08_0100101", "none", "item08_0100103"]},
                "series08_02001": {"category": 2, "needAmount": 1, "items": ["item08_0200101"]},
            },
        }
        self.gameplay = GameplayService(catalog=SimpleNamespace(load=lambda name: self.tables.get(name, {})))
        self.service = debug.LocalStateDebug(self.gameplay, SocialServices(self.gameplay, clock=lambda: 100))
        self.players = {"local": {
            "entity": {"created": True, "playerId": "local", "currentMapKey": "map001"},
            "buildings": {key: {"buildingTypeId": kind, "deployedMapKey": location, "status": status,
                                "level": 1, "exp": 3, "x": int(key), "y": 0}
                          for key, kind, location, status in (
                              ("1", "castle", "map001", "waiting"), ("2", "farm", "map001", "waiting"),
                              ("3", "farm", "map001", "producing"), ("4", "farm", "none", "waiting"))},
            "occupiedGrids": {"1,0": "1", "2,0": "2", "3,0": "3"}, "produce": {"3": {}},
            "counters": {"buildingCount": 4, "characterCount": 4, "equipCount": 3},
            "characters": {key: {} for key in ("1", "2", "3", "4")},
            "equips": {key: {} for key in ("1", "2", "3")},
            "protectedCards": {"characters": ["2"], "equips": ["2"]},
            "decks": {"avatar": {"id": 1}, "quest": {"0": {"ids": {"1": 3}, "equip": {"1": "1"}}}},
            "actionPoints": {"politicPoint": {"confirmTime": 0}},
        }}
        for patcher in (
            patch.object(state, "atomic", self.atomic),
            patch.object(state, "load", lambda pid: deepcopy(self.players[pid])),
            patch.object(environment, "identity", return_value={"environment": "local-test"}),
            patch.object(debug.local_quest_debug, "enabled", return_value=True),
            patch.object(self.gameplay, "_refresh_kokudaka", lambda player: None),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys, expected_records=None):
        self.assertEqual(shared_keys, (self.key,))
        record = deepcopy(self.record)
        if expected_records and expected_records[self.key] != record["_revision"]:
            raise state.StateConflictError("checkpoint changed")
        drafts = {pid: deepcopy(self.players[pid]) for pid in player_ids}
        unit = SimpleNamespace(players=drafts, records={self.key: record})
        yield unit
        self.players.update(unit.players)
        self.record = unit.records[self.key]
        self.record["_revision"] += 1

    def request(self, api, **params):
        return self.service.request(api, params, {"playerId": "local"})

    def undo(self):
        self.service.finish("local", deepcopy(self.record), restore=True)

    def test_gate_and_registration_are_local_and_auth_required(self):
        registry = Registry()
        debug.register(registry, self.gameplay, self.service.social)
        for api in debug.APIS:
            self.assertIn(api, registry.known())
            self.assertIsNone(auth.check(api, {"playerId": "local"}))
            self.assertFalse(auth.check(api, None)["succeeded"])
        with patch.object(environment, "identity", return_value={"environment": "cloud"}):
            remote = Registry()
            debug.register(remote, self.gameplay, self.service.social)
            self.assertFalse(remote.known())
            self.assertFalse(auth.check(debug.ADD_EXP, {"playerId": "local"})["succeeded"])

    def test_building_exp_retry_and_restore_preserve_unrelated_change(self):
        before = deepcopy(self.players["local"])
        for _ in range(2):
            self.assertTrue(self.request(debug.ADD_EXP, buildingExp=5)["succeeded"])
        self.assertEqual(self.players["local"]["buildings"]["2"]["exp"], 8)
        self.assertFalse(self.request(debug.CLEAR)["succeeded"])
        self.players["local"]["actionPoints"]["politicPoint"]["confirmTime"] = 20
        before["actionPoints"]["politicPoint"]["confirmTime"] = 20
        self.undo()
        self.assertEqual(self.players["local"], before)

    def test_restore_refuses_overwriting_client_changes(self):
        self.request(debug.ADD_EXP, buildingExp=5)
        self.players["local"]["buildings"]["2"]["exp"] += 1
        before = deepcopy(self.players)
        with self.assertRaisesRegex(ValueError, "存档已改变"):
            self.undo()
        self.assertEqual(self.players, before)
        self.assertTrue(self.record["active"])

    def test_clear_keeps_castle_and_active_task_and_restore_layout(self):
        before = deepcopy(self.players["local"])
        self.assertTrue(self.request(debug.CLEAR)["succeeded"])
        self.assertEqual(set(self.players["local"]["buildings"]), {"1", "3", "4"})
        self.assertEqual(self.players["local"]["produce"], before["produce"])
        self.undo()
        self.assertEqual(self.players["local"], before)

    def test_grade_changes_stored_instances_that_have_a_real_successor(self):
        self.assertTrue(self.request(debug.GRADE)["succeeded"])
        buildings = self.players["local"]["buildings"]
        self.assertEqual(buildings["4"]["buildingTypeId"], "farm2")
        self.assertEqual(buildings["4"]["exp"], 0)
        self.assertEqual(buildings["2"]["buildingTypeId"], "farm")
        self.undo()
        self.assertEqual(self.players["local"]["buildings"]["4"]["buildingTypeId"], "farm")

    def test_level_increase_reuses_normal_mission_gate_and_capacity(self):
        caps = dict(PP=10, MP=10, BP=10, maxGold=100, maxWood=100, maxFood=100, maxIron=100)
        self.tables["playerLevel"] = {
            "1": {**caps, "exp": 10, "requirementForNext": "gate"},
            "2": {**caps, "maxGold": 200, "PP": 15},
        }
        self.tables["politicMission"] = {"gate": {"index": 1}}
        self.tables["defines"]["level_limit"] = {"value": 2}
        player = self.players["local"]
        player["entity"].update(level=1, exp=0, cap=1, maxMapCount=1)
        player["actionPoints"] = self.gameplay._default_state("local")["actionPoints"]
        player["resources"] = self.gameplay._default_state("local")["resources"]
        self.assertFalse(self.request(debug.LEVEL)["succeeded"])
        player["missions"] = {"1": "C"}
        before = deepcopy(player)
        self.assertTrue(self.request(debug.LEVEL)["succeeded"])
        self.assertEqual(self.players["local"]["entity"]["level"], 2)
        self.assertEqual(self.players["local"]["resources"]["gold"]["maxAmount"], 200)
        self.assertEqual(self.players["local"]["actionPoints"]["politicPoint"]["maxPoint"], 15)
        self.undo()
        self.assertEqual(self.players["local"], before)

    def test_card_cleanup_protects_formation_and_avatar(self):
        before = deepcopy(self.players["local"])
        for api, key in ((debug.DELETE_CHARACTERS, "characters"), (debug.DELETE_EQUIPS, "equips")):
            response = self.request(api)
            self.assertTrue(response["succeeded"])
            if api == debug.DELETE_CHARACTERS:
                self.assertTrue(response["enable"])
            self.assertEqual(len(self.players["local"][key]), len(before[key]) - 1)
            self.undo()
            self.assertEqual(self.players["local"], before)

    def test_level_undo_includes_new_attack_pages_and_accepts_the_cached_pc_prefix(self):
        from app.business import decks

        caps = dict(PP=10, MP=10, BP=10, maxGold=100, maxWood=100, maxFood=100, maxIron=100)
        self.tables["playerLevel"] = {
            "1": {**caps, "exp": 10, "requirementForNext": "gate", "attackDeckCount": 1},
            "2": {**caps, "attackDeckCount": 2},
        }
        self.tables["politicMission"] = {"gate": {"index": 1}}
        self.tables["defines"]["level_limit"] = {"value": 2}
        player = self.players["local"]
        player["entity"].update(level=1, exp=0, cap=1, maxMapCount=1)
        player["missions"] = {"1": "C"}
        player["actionPoints"] = self.gameplay._default_state("local")["actionPoints"]
        player["resources"] = self.gameplay._default_state("local")["resources"]
        player["decks"] = decks.initialize(player, self.tables["playerLevel"]["1"], {}, {})
        player["decks"]["avatar"] = {"id": 1.0, "grade": 1.0}
        for kind in decks.KINDS:
            for deck in player["decks"][kind].values():
                deck.setdefault("tactics", {})
        before = deepcopy(player)
        cached = deepcopy(player["decks"])
        self.assertTrue(self.request(debug.LEVEL)["succeeded"])
        current = self.players["local"]
        self.assertEqual(set(current["decks"]["attack"]), {"0", "1"})
        current["decks"] = decks.validate(cached, current, self.tables["playerLevel"]["2"])
        self.undo()
        self.assertEqual(self.players["local"], before)

    def test_quest_reset_completion_and_owned_encounter(self):
        params = {"playerId": "local", "questType": "story", "info": {"monsterId": "q_boss_0001_12"}}
        self.assertFalse(self.request(debug.ENCOUNTER, **{**params, "playerId": "other"})["succeeded"])
        self.assertEqual(self.request(debug.ENCOUNTER, **params)["encountId"], 2000012)
        key = debug.local_quest_debug.PATROL_STATE
        self.assertEqual(self.players["local"][key]["current"], {"quest": 1, "chapter": 2, "area": 2, "step": 15})
        self.undo()
        self.assertTrue(self.request(debug.COMPLETE_QUEST, questType="story", questId=1)["succeeded"])
        self.assertTrue(all(area["complete"] for area in self.players["local"][key]["areas"].values()))
        self.service.finish("local", deepcopy(self.record), restore=False)
        self.assertTrue(self.request(debug.RESET_QUEST)["succeeded"])
        self.assertNotIn(key, self.players["local"])
        self.players["local"][key] = {"version": 1, "areas": {
            "1_1": {"step": 0, "complete": False, "receipts": {}, "battle": None},
        }}
        self.undo()
        self.assertEqual(len(self.players["local"][key]["areas"]), 20)

    def test_collection_addition_uses_slot_numbers_and_native_read(self):
        params = {"type": "jewel", "seriesId": "series08_01001"}
        self.assertFalse(self.request(debug.COLLECTION, **params, ids={"2": 6})["succeeded"])
        self.assertTrue(self.request(debug.COLLECTION, **params, ids={"1": 4, "3": 2})["succeeded"])
        query = {"category": 0, "page": 1, "seriesMax": 1600}
        response = self.service.read_collections("jewel", query, {"playerId": "local"})
        self.assertEqual(response["series"]["series08_01001"]["items"],
                         {"item08_0100101": 2, "item08_0100103": 0})
        self.assertEqual(response["series"]["series08_01001"]["payableCount"], 2)
        self.assertEqual(len(response["series"]), 2)
        self.undo()
        result = self.service.read_collections("jewel", query, {"playerId": "local"})
        self.assertEqual(sum(result["series"]["series08_01001"]["items"].values()), 0)

    def test_collection_read_combines_regular_item_delivery_and_legacy_debug_stock(self):
        player = self.players["local"]
        player["items"] = {"item08_0100101": 3}
        player[debug.COLLECTION_STATE] = {"jewel": {"series08_01001": {"item08_0100101": 2}}}
        result = self.service.read_collections("jewel", {"category": 1, "page": 1, "seriesMax": 10},
                                               {"playerId": "local"})
        self.assertEqual(result["series"]["series08_01001"]["items"]["item08_0100101"], 5.0)
        self.assertEqual(player["items"]["item08_0100101"], 3)

    def test_artifact_counts_stay_individual_and_undo_preserves_other_collections(self):
        self.tables["artifactSeries"] = {
            "series09_30001": {"category": 30, "items": ["item09_3000101", "item09_3000102"]},
            "series09_01001": {"category": 1, "items": ["item09_0100101"]},
        }
        player = self.players["local"]
        player[debug.COLLECTION_STATE] = {"jewel": {"series08_01001": {"item08_0100101": 8}},
                                          "artifact": {"series09_01001": {"item09_0100101": 2}}}
        before = deepcopy(player)
        params = {"type": "artifact", "seriesId": "series09_30001", "ids": {"1": 3, "2": 7}}
        for _ in range(2):
            self.assertTrue(self.request(debug.COLLECTION, **params)["succeeded"])
        query = {"category": 30, "page": 1, "seriesMax": 1600}
        response = self.service.read_collections("artifact", query, {"playerId": "local"})
        self.assertEqual(response["series"], {"series09_30001": {
            "items": {"item09_3000101": 0.0, "item09_3000102": 4.0},
            "payableCount": 3.0, "receiveCount": 0.0}})
        projected = response["series"]["series09_30001"]
        self.assertEqual({item: count + projected["payableCount"] for item, count in projected["items"].items()},
                         {"item09_3000101": 3, "item09_3000102": 7})
        player = self.players["local"]
        player[debug.COLLECTION_STATE]["jewel"]["series08_01001"]["item08_0100101"] += 1
        before[debug.COLLECTION_STATE]["jewel"]["series08_01001"]["item08_0100101"] += 1
        self.undo()
        self.assertEqual(self.players["local"], before)

    def test_collection_mixed_invalid_slot_is_rejected_without_partial_grant(self):
        before = deepcopy(self.players)
        result = self.request(debug.COLLECTION, type="jewel", seriesId="series08_01001", ids={"1": 3, "2": 7})
        self.assertFalse(result["succeeded"])
        self.assertEqual(self.players, before)
        self.assertIsNone(self.record)

    def test_encounter_undo_preserves_native_battle_and_retry_receipt(self):
        key = debug.local_quest_debug.PATROL_STATE
        area = {"step": 0, "complete": False, "receipts": {}, "battle": None}
        self.players["local"][key] = {"version": 1, "areas": {"2_2": deepcopy(area)},
                                      "current": {"quest": 1, "chapter": 1, "area": 4, "step": 15}}
        original = deepcopy(self.players["local"])
        self.request(debug.ENCOUNTER, playerId="local", questType="story",
                     info={"monsterId": "q_boss_0001_12"})
        generated = deepcopy(self.players["local"][key]["areas"]["2_2"])
        for addition in ({"battle": {"result": "won"}}, {"receipts": {"operation": {"step": 15}}},
                         {"complete": True}):
            with self.subTest(addition=addition):
                self.players["local"][key]["areas"]["2_2"] = {**generated, **addition}
                current, receipt = deepcopy(self.players), deepcopy(self.record)
                with self.assertRaisesRegex(ValueError, "客户端推进"):
                    self.undo()
                self.assertEqual(self.players, current)
                self.assertEqual(self.record, receipt)
        self.players["local"][key]["areas"]["2_2"] = generated
        self.undo()
        self.assertEqual(self.players["local"], original)

    def test_old_encounter_receipt_without_area_guard_cannot_erase_progress(self):
        self.request(debug.ENCOUNTER, playerId="local", questType="story",
                     info={"monsterId": "q_boss_0001_12"})
        self.record.pop("encounterArea")
        before = deepcopy(self.players)
        with self.assertRaisesRegex(ValueError, "客户端推进"):
            self.undo()
        self.assertEqual(self.players, before)
        self.assertTrue(self.record["active"])

    def test_friend_reject_updates_both_players_and_undo_restores_offer(self):
        self.players["other"] = {"entity": {"created": True, "playerId": "other"},
                                 "socialOffers": {"local": {"createdAt": 50, "status": "send"}}}
        self.players["local"]["socialOffers"] = {"other": {"createdAt": 50, "status": "receive"}}
        before = deepcopy(self.players)
        params = {"sendPlayerId": "other", "receivePlayerId": "local", "reply": "excuse"}
        self.assertFalse(self.request(debug.FRIEND, **{**params, "receivePlayerId": "other"})["succeeded"])
        self.assertTrue(self.request(debug.FRIEND, **params)["succeeded"])
        self.assertNotIn("local", self.players["other"]["socialOffers"])
        self.assertNotIn("other", self.players["local"]["socialOffers"])
        self.undo()
        self.assertEqual(self.players, before)

    def incoming_friend(self):
        self.tables["playerLevel"]={"1":{"friend":2}}
        self.players["local"]["entity"]["level"]=1
        self.players["other"]={"entity":{"playerId":"other","created":True,"level":1},
                               "socialOffers":{"local":{"createdAt":50,"status":"send"}}}
        self.players["local"]["socialOffers"]={"other":{"createdAt":50,"status":"receive"}}
        return {"sendPlayerId":"other","receivePlayerId":"local","reply":"ok"}

    def test_friend_accept_retry_updates_both_sides_once_and_undo_restores_incoming(self):
        params=self.incoming_friend();before=deepcopy(self.players)
        self.assertTrue(self.request(debug.FRIEND,**params)["succeeded"])
        self.assertIn("other",self.players["local"]["friends"])
        self.assertIn("local",self.players["other"]["friends"])
        after=deepcopy(self.players)
        self.assertTrue(self.request(debug.FRIEND,**params)["succeeded"])
        self.assertEqual(self.players,after)
        self.undo();self.assertEqual(self.players,before)

    def test_friend_expired_or_full_peer_rejects_without_partial_acceptance(self):
        params=self.incoming_friend()
        self.players["other"]["friends"]={"a":{},"b":{}}
        before=deepcopy(self.players)
        self.assertFalse(self.request(debug.FRIEND,**params)["succeeded"])
        self.assertEqual(self.players,before)
        self.players["other"].pop("friends")
        for pid,target in (("local","other"),("other","local")):
            self.players[pid]["socialOffers"][target]["createdAt"]=0
        before=deepcopy(self.players)
        self.assertFalse(self.request(debug.FRIEND,**params)["succeeded"])
        self.assertEqual(self.players,before)


if __name__ == "__main__":
    unittest.main()
