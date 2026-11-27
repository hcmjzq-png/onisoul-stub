"""Behavior regressions backed by original client callbacks and tutorial table rows."""
from tests.test_audit_batch1_errors_missions import assert_failure, failure_message
import copy
import unittest
from unittest.mock import patch

from app.business import decks, mission_validation
from app.business.gameplay import GameplayService, TUTORIAL_CARD_MISSION, TUTORIAL_FINALE
from app.business.registry import Registry
from app.tables import TableCatalog
from tools.gameplay_smoke import MemoryState, MemorySessions
from tools.repair_starter_rosters import candidate, repaired

from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures" / "gameplay" / "tables"


class CoreGameplayTest(unittest.TestCase):
    def setUp(self):
        self.states = MemoryState()
        self.sessions = MemorySessions()
        self.service = self.new_service()
        self.session, _ = self.service._issue_login("core-gameplay")
        created = self.service.create_player({"username": "core-gameplay", "countryId": "country01",
                                              "navigatorId": "navi8000101", "colorIndex": "color1"}, self.session)
        self.assertTrue(created["succeeded"])

    def new_service(self):
        return GameplayService(catalog=TableCatalog(FIXTURES, FIXTURES / "table_list.tsv"),
                               load_state=self.states.load, save_state=self.states.save,
                               session_store=self.sessions)

    def saved(self):
        return self.states.load(self.session["playerId"])

    def change(self, number, target):
        return self.service.change_mission_state({"missionIds": [f"po_mission_{number:05d}"],
                                                  "states": [target]}, self.session)

    def deck_value(self):
        result = self.service.get_decks({}, self.session)
        return {key: result[key] for key in (*decks.KINDS, "avatar")}

    def test_inactive_events_and_normal_shop_do_not_fabricate_presence_keys(self):
        registry = self.service.register(Registry()).register_contract_defaults()
        for api in ("common/getEventStatuses", "common/getShopsale"):
            status, body = registry.dispatch(api, {}, self.session)
            self.assertEqual(status, 200)
            self.assertEqual(set(body), {"succeeded", "now"})
            self.assertTrue(body["succeeded"])

    def test_initial_decks_resolve_to_owned_characters_and_original_table(self):
        value = self.deck_value()
        chars = self.service.get_characters({}, self.session)
        self.assertEqual(len(chars), 4)
        for kind in decks.KINDS:
            self.assertIsInstance(value[kind]["0"]["ids"], dict)
            for row in value[kind].values():
                for key in row["ids"].values():
                    self.assertIn(str(int(key)), chars)
        self.assertEqual(set(value["strategy"]), {"0", "1"})
        self.assertEqual(set(value["siege"]), {"0", "1"})
        self.assertEqual(len(value["attack"]["0"]["ids"]), 1)
        self.assertIn("4", value["attack"]["0"]["ids"])
        self.assertEqual(len(value["defense"]["0"]["ids"]), 2)
        self.assertTrue(value["quest"]["0"]["ids"])

    def test_deck_initialization_has_required_boolean_siege_status_without_changing_formation(self):
        # Original DeckMake.setDeckCard: (bool)deckTable["isEntrySiege"].
        # Missing/null/numeric values throw before setQuestPanel and card loading.
        registry = self.service.register(Registry()).register_contract_defaults()
        before = self.saved()
        for params in ({}, {"isEntrySiege": True}):
            status, body = registry.dispatch("deck/getDecks", params, self.session)
            self.assertEqual(status, 200)
            self.assertTrue(body["succeeded"])
            self.assertIs(body["isEntrySiege"], False)
            self.assertEqual({key: body[key] for key in (*decks.KINDS, "avatar")}, before["decks"])
            self.assertEqual(self.saved(), before)
        self.assertNotIn("isEntrySiege", before["decks"])
        self.service = self.new_service()
        self.assertIs(self.service.get_decks({}, self.session)["isEntrySiege"], False)

    def test_deck_save_survives_service_reload_and_updates_avatar(self):
        value = self.deck_value()
        value["avatar"]["id"] = 2
        value["attack"]["0"]["ids"] = {"0": 1, "4": 2, "2": "empty"}
        self.assertEqual(self.service.set_decks({"decks": value}, self.session), {})
        self.service = self.new_service()
        self.assertEqual(self.deck_value(), value)
        self.assertEqual(set(self.service.get_avatar_characters({}, self.session)), {"2"})
        self.assertEqual(set(self.service.get_select_characters({"ids": [1, 2.0, "2"]}, self.session)), {"1", "2"})

    def test_deck_mutations_validate_atomically(self):
        original = self.deck_value()
        bad_values = []
        for slots in ({"0": 9999}, {"0": 1, "1": 1}, {"-1": 1}, {"5": 1},
                      {"0": True}, {"0": 1.5}, {"0": float("nan")}, {"0": 10 ** 400}, {"0": []}):
            bad = copy.deepcopy(original)
            bad["attack"]["0"]["ids"] = slots
            bad_values.append(bad)
        bad = copy.deepcopy(original)
        bad["quest"]["0"]["equip"] = {"0": "fake-weapon"}
        bad_values.extend([bad, {}, None])
        before = self.saved()
        for value in bad_values:
            with self.subTest(value=value):
                assert_failure(self, self.service.set_decks({"decks": value}, self.session))
                self.assertEqual(self.saved(), before)

    def test_new_handlers_require_session_and_selected_characters_do_not_leak(self):
        for handler in (self.service.get_characters, self.service.get_select_characters,
                        self.service.get_decks, self.service.set_decks):
            self.assertIn("errorReason", handler({}, None))
        for ids in ([999], [True], [1.5], "1", [None]):
            assert_failure(self, self.service.get_select_characters({"ids": ids}, self.session))
        self.assertEqual(self.service.get_select_characters({"ids": []}, self.session), {})

    def test_legacy_empty_decks_migrate_once_without_resetting_inventory(self):
        player = self.saved()
        player["decks"] = {}
        player["resources"]["gold"]["amount"] = 123
        self.states.save(player, self.session["playerId"])
        first = self.deck_value()
        self.assertEqual(first, self.deck_value())
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], 123)
        self.assertEqual(self.saved()["characters"], player["characters"])

    def test_premature_mission_close_and_prerequisite_bypass_are_rejected(self):
        before = self.saved()
        self.assertFalse(self.change(1, "closed")["succeeded"])
        self.assertFalse(self.change(2, "accepted")["succeeded"])
        self.assertEqual(self.saved(), before)
        self.assertTrue(self.change(1, "accepted")["succeeded"])
        self.assertTrue(self.change(1, "closed")["succeeded"])
        self.assertTrue(self.change(2, "accepted")["succeeded"])
        before = self.saved()
        self.assertFalse(self.change(2, "closed")["succeeded"])
        self.assertEqual(self.saved(), before)

    def test_mission_batches_rollback_and_reject_ambiguous_input(self):
        self.assertTrue(self.change(1, "accepted")["succeeded"])
        before = self.saved()
        for params in (
            {"missionIds": ["po_mission_00001", "missing"], "states": ["closed", "accepted"]},
            {"missionIds": ["po_mission_00001"], "states": []},
            {"missionIds": ["po_mission_00001"] * 2, "states": ["closed"] * 2},
            {"missionIds": ["po_mission_00000"], "states": ["accepted"]},
        ):
            self.assertFalse(self.service.change_mission_state(params, self.session)["succeeded"])
            self.assertEqual(self.saved(), before)

    def test_mission_reward_is_once_only_and_closed_cannot_be_reopened(self):
        self.change(1, "accepted")
        self.change(1, "finished")
        self.service = self.new_service()
        self.assertTrue(self.change(1, "closed")["succeeded"])
        before = self.saved()["resources"]
        self.assertEqual(self.change(1, "closed")["reward"], {})
        self.assertFalse(self.change(1, "accepted")["succeeded"])
        self.assertEqual(self.saved()["resources"], before)

    def prepare_tutorial_card_reward(self, legacy=False, mission_id=TUTORIAL_CARD_MISSION):
        load = self.service.catalog.load
        base, source = next(iter(load("character").items()))
        index = 13 if mission_id == TUTORIAL_FINALE else 24
        items = {f"item01_{i:07}": 1 for i in range(9000001, 9000002 if index == 13 else 9000006)}
        other = ({"item11_0000101": 10000, "item11_0000501": 50, "item07_0010008": 3,
                  "item07_0010002": 3, "item07_0010004": 3, "item07_0010006": 3} if index == 13 else {})
        definitions = {
            item: {"enable": True, "category": "character", "parameterId": base}
            for item in items
        }
        template = next(iter(load("politicMission").values()))
        mission = {**template, "id": mission_id, "index": index, "bootCheckFunc": "none",
                   "needClearCount": 1, "conditionCount1": 1, "conditionCount2": 0, "conditionCount3": 0,
                   "conditionTypes1": ["missionStatus"], "conditionGrades1": ["any"],
                   "conditionLevels1": ["accepted"], "conditionTargets1": [mission_id],
                   "conditionCheckers1": ["eq_greater_than"], "conditionArgs1": [1],
                   "clearReward": "tutorial_cards"}
        reward = {}
        for i, (item, amount) in enumerate((items | other).items(), 1):
            reward.update({f"itemId{i}": item, f"group{i}": chr(64 + i), f"ratio{i}min": 1,
                           f"ratio{i}max": 1, f"count{i}min": amount, f"count{i}max": amount})
        extra = {"politicMission": {mission_id: mission},
                 "reward01_politic": {"tutorial_cards": reward}, "item01": definitions,
                 "character": {base: {**source, "id": base}}}
        self.service.catalog.load = lambda name: {**load(name), **extra.get(name, {})}
        state = self.saved()
        state["storedCharacters"] = {"40": copy.deepcopy(next(iter(state["characters"].values())))}
        state["missions"][str(index)] = "C" if legacy else "F"
        state["missionProgress"][mission_id] = {"state": "closed" if legacy else "finished"}
        if legacy:
            state["missionRewards"][mission_id] = {"items": items | other}
            state["items"].update(items)
            state["items"][next(iter(items))] += 1
        self.states.save(state, self.session["playerId"])
        return items, base

    def test_tutorial_card_reward_creates_instances_once(self):
        items, base = self.prepare_tutorial_card_reward()
        self.assertEqual(self.change(24, "closed")["reward"], items)
        chars = self.service.get_characters({}, self.session)
        self.assertEqual({chars[str(i)]["baseId"] for i in range(41, 46)}, {base})
        self.assertTrue(items.keys().isdisjoint(self.saved()["items"]))
        self.assertEqual(self.change(24, "closed")["reward"], {})
        self.assertEqual(self.service.get_characters({}, self.session), chars)

    def test_tutorial_card_reward_converts_old_receipt_without_replaying_it(self):
        items, base = self.prepare_tutorial_card_reward(legacy=True)
        chars = self.service.get_characters({}, self.session)
        self.assertEqual({chars[str(i)]["baseId"] for i in range(41, 46)}, {base})
        self.assertEqual(self.saved()["items"][next(iter(items))], 1)
        self.assertTrue(self.saved()["missionRewards"][TUTORIAL_CARD_MISSION]["charactersDelivered"])
        self.assertEqual(self.service.get_characters({}, self.session), chars)
        self.assertEqual(self.change(24, "closed")["reward"], {})

    def test_tutorial_card_reward_capacity_overflow_closes_and_parcels_once(self):
        items, _ = self.prepare_tutorial_card_reward()
        before = self.saved()
        with patch.object(self.service, "_possession_limits", return_value={"character": {"result": 4}}):
            response = self.change(24, "closed")
        self.assertTrue(response["succeeded"], response)
        self.assertEqual(self.saved()["missions"]["24"], "C")
        self.assertEqual(self.saved()["characters"], before["characters"])
        self.assertEqual(response["toInbox"], items)
        parcels = self.saved()["socialInbox"]["pending"]
        self.assertEqual(len(parcels), 1)
        self.assertEqual(next(iter(parcels.values()))["rewards"], items)
        retry = self.change(24, "closed")
        self.assertEqual(retry["reward"], {})
        self.assertEqual(retry["toInbox"], {})
        self.assertEqual(self.saved()["socialInbox"]["pending"], parcels)

    def test_tutorial_finale_grants_mixed_reward_once(self):
        items, base = self.prepare_tutorial_card_reward(mission_id=TUTORIAL_FINALE)
        before = self.saved()
        claim = self.change(13, "closed")
        self.assertTrue(claim["succeeded"], claim)
        self.assertEqual(claim["reward"], items | {"item11_0000101": 10000, "item11_0000501": 50,
                         "item07_0010008": 3, "item07_0010002": 3, "item07_0010004": 3, "item07_0010006": 3})
        player = self.saved()
        self.assertEqual(player["characters"]["41"]["baseId"], base)
        self.assertTrue(items.keys().isdisjoint(player["items"]))
        self.assertEqual(player["resources"]["gold"]["amount"], before["resources"]["gold"]["amount"] + 10000)
        self.assertEqual(player["entity"]["exp"], before["entity"]["exp"] + 50)
        self.assertEqual(player["items"]["item07_0010008"], 3)
        self.assertEqual(self.change(13, "closed")["reward"], {})
        from app.business.decks import character_wire
        self.assertEqual(self.service.get_characters({}, self.session),
                         {key: character_wire(card) for key, card in player["characters"].items()})

    def test_unknown_completion_predicate_never_grants_reward(self):
        initial_gold = self.saved()["resources"]["gold"]["amount"]
        rows = copy.deepcopy(self.service.missions.rows())
        rows["po_mission_00001"]["conditionTypes1"] = ["unverified"]
        with patch.object(self.service.missions, "rows", return_value=rows):
            self.assertTrue(self.change(1, "accepted")["succeeded"])
            result = self.change(1, "closed")
        self.assertFalse(result["succeeded"])
        self.assertIn("unsupported", failure_message(self, result))
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], initial_gold)

    def test_castle_condition_ignores_unfinished_and_other_map_buildings(self):
        player = self.saved()
        player["buildings"]["1"] = {"buildingTypeId": "building200_002_01_01_1_1",
                                      "status": "building", "deployedMapKey": "map001",
                                      "remainedClickCount": 0}
        rows = self.service.missions.rows()
        table = self.service._table("building")
        self.assertFalse(mission_validation.completed(player, rows, table, "po_mission_00002"))
        player["buildings"]["1"].update(status="none", deployedMapKey="map002")
        self.assertFalse(mission_validation.completed(player, rows, table, "po_mission_00002"))
        player["buildings"]["1"]["deployedMapKey"] = "map001"
        self.assertTrue(mission_validation.completed(player, rows, table, "po_mission_00002"))

    def test_mission_four_accepts_each_country_variant(self):
        rows = self.service.missions.rows()
        for target in rows["po_mission_00004"]["conditionTargets1"]:
            for status in ("none", "building"):
                with self.subTest(target=target, status=status):
                    player = self.saved()
                    player["buildings"]["1"] = {"buildingTypeId": target, "status": status,
                                                  "remainedClickCount": 0}
                    self.assertTrue(mission_validation.completed(player, rows, self.service._table("building"), "po_mission_00004"))

    def test_total_building_condition_rejects_unready_or_unrelated_buildings(self):
        rows = self.service.missions.rows()
        table = self.service._table("building")
        target = rows["po_mission_00004"]["conditionTargets1"][0]
        for remaining in (None, 1, -1, "0", False, [], float("nan")):
            with self.subTest(remaining=remaining):
                player = self.saved()
                record = {"buildingTypeId": target, "status": "building"}
                if remaining is not None:
                    record["remainedClickCount"] = remaining
                player["buildings"]["1"] = record
                self.assertFalse(mission_validation.completed(player, rows, table, "po_mission_00004"))
        player = self.saved()
        player["buildings"]["1"] = {"buildingTypeId": "building200_002_01_01_1_1",
                                      "status": "building", "remainedClickCount": 0}
        self.assertFalse(mission_validation.completed(player, rows, table, "po_mission_00004"))

    def test_legacy_finished_self_acceptance_can_close_but_build_check_is_not_bypassed(self):
        player = self.saved()
        player["missions"].update({"1": "F"})
        self.states.save(player, self.session["playerId"])
        self.assertTrue(self.change(1, "closed")["succeeded"])
        player = self.saved()
        player["missions"]["2"] = "F"
        self.states.save(player, self.session["playerId"])
        self.assertFalse(self.change(2, "closed")["succeeded"])

    def test_missing_reward_table_does_not_close_mission_or_consume_receipt(self):
        self.change(1, "accepted")
        before = self.saved()
        original = self.service._table
        with patch.object(self.service, "_table", side_effect=lambda name: {} if name == "reward01_politic" else original(name)):
            self.assertFalse(self.change(1, "closed")["succeeded"])
        self.assertEqual(self.saved(), before)

    def test_starter_roster_repair_is_narrow_and_idempotent(self):
        player = self.saved()
        player.update(characters={}, decks={})
        player["counters"]["characterCount"] = 0
        player["resources"]["gold"]["amount"] = 123
        original = copy.deepcopy(player)
        result = repaired(self.service, player, self.session["playerId"])
        self.assertEqual(len(result["characters"]), 4)
        self.assertTrue(result["decks"]["attack"]["0"]["ids"])
        for key in original.keys() - {"characters", "decks", "counters"}:
            self.assertEqual(result[key], original[key])
        self.assertEqual(player, original)
        self.assertIsNone(repaired(self.service, result, self.session["playerId"]))
        for field, value in (("missionRewards", {"x": {}}), ("missions", {"0": "C", "1": "C"}),
                             ("buildings", {"1": {}}), ("characters", {"1": {}})):
            changed = copy.deepcopy(original)
            changed[field] = value
            self.assertFalse(candidate(changed))


if __name__ == "__main__":
    unittest.main()
