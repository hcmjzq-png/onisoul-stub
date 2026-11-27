"""Batch 1-B: actual wire refusals, capped mission delivery and PC predicates."""
from __future__ import annotations

import base64
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from app import state
from app.business import mission_validation, response_shapes
from app.business.gameplay import GameplayService, TUTORIAL_FINALE
from app.business.social_inbox_services import SocialInboxServices
from app.tables import TableCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState
from tools.patch_recoverable_error_client import MISSION_ORIGINAL, ORIGINAL, RECOVERABLE, transform

FIXTURES = Path(__file__).parent / "fixtures/gameplay/tables"
REAL_TABLES = Path(os.environ["ONISOUL_REAL_TABLE_DIR"]) if os.environ.get("ONISOUL_REAL_TABLE_DIR") else None
PC_SOURCE = Path(os.environ["ONISOUL_PC_SOURCE"]) if os.environ.get("ONISOUL_PC_SOURCE") else None


def assert_failure(test: unittest.TestCase, body: dict, msg=None) -> dict:
    """Shared migration of the old generic 'errorReason exists' assertion.

    Fatal bare maps retain their exact contract. Every recoverable refusal must
    explicitly say False, omit errorReason and carry usable diagnostics.
    """
    if body.get("recoverable") is True:
        test.assertIs(body.get("succeeded"), False, body)
        test.assertNotIn("errorReason", body)
        test.assertTrue(body.get("errorCode"), body)
        test.assertTrue(body.get("message"), body)
    else:
        test.assertTrue(body.get("errorReason"), body)
        if set(body) != {"errorReason"}:
            test.assertIs(body.get("succeeded"), False, body)
    return body


def failure_message(test: unittest.TestCase, body: dict) -> str:
    assert_failure(test, body)
    return body.get("message", body.get("errorReason"))


class Batch1Fixture(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions = MemoryState(), MemorySessions()
        self.catalog = TableCatalog(FIXTURES, FIXTURES / "table_list.tsv")
        self.base_load = self.catalog.load
        self.extra = {"defines": {"soul_limit": {"value": 60000}},
                      "country_setting": {"country01": {"defaultMapName": "城"}}}

        def load(name):
            if name in self.extra:
                try:
                    baseline = self.base_load(name)
                except Exception:
                    baseline = {}
                return {**baseline, **self.extra[name]}
            return self.base_load(name)

        self.catalog.load = load
        self.service = GameplayService(catalog=self.catalog, load_state=self.states.load,
                                       save_state=self.states.save, session_store=self.sessions)
        self.session, _ = self.service._issue_login("audit-batch1-b")
        self.service.create_player(dict(username="audit-batch1-b", countryId="country01",
                                       navigatorId="navi8000101", colorIndex="color1"), self.session)

    def saved(self):
        return self.states.load(self.session["playerId"])

    def save(self, player):
        self.states.save(player, self.session["playerId"])

    def prepare_reward(self, rewards):
        code = "po_mission_09000"
        self.extra["politicMission"] = {code: {
            "index": 9000, "bootCheckFunc": "none", "needClearCount": 1,
            "conditionCount1": 1, "conditionTypes1": ["missionStatus"],
            "conditionGrades1": ["any"], "conditionLevels1": ["accepted"],
            "conditionTargets1": [code], "conditionCheckers1": ["eq_greater_than"],
            "conditionArgs1": [1], "clearReward": "audit-reward"}}
        row = {}
        for index, (item, amount) in enumerate(rewards.items(), 1):
            row.update({f"itemId{index}": item, f"ratio{index}max": 1, f"count{index}min": amount})
        self.extra["reward01_politic"] = {"audit-reward": row}
        player = self.saved()
        player["missions"]["9000"] = "F"
        player["missionProgress"][code] = {"state": "finished"}
        self.save(player)
        return code

    def claim(self, code):
        return self.service._guard("politic/mission/changeState", self.service.change_mission_state)(
            {"missionIds": [code], "states": ["closed"]}, self.session)


class RecoverableErrorTests(Batch1Fixture):
    def test_business_refusals_are_nonfatal_on_supported_envelope_callbacks(self):
        for api in ("politic/shop/buyShopItem", "politic/mission/changeState"):
            for reason in ("insufficient gold", "resource capacity is insufficient", "character not owned",
                           "material already consumed", "state changed concurrently; retry",
                           "unsupported feature", "invalid deck parameters", "obstacle location mismatch"):
                with self.subTest(api=api, reason=reason):
                    body = self.service._failure(api, reason)
                    self.assertIs(body["succeeded"], False)
                    self.assertIs(body["recoverable"], True)
                    self.assertNotIn("errorReason", body)
                    self.assertIn(reason, body["message"])
                    self.assertEqual(json.loads(json.dumps(body))["succeeded"], False)

    def test_bare_map_refusals_keep_only_error_reason_including_deck_save(self):
        self.assertEqual(len(response_shapes.BARE_MAP_ENDPOINTS), 31)
        self.assertIn("deck/setDecks", response_shapes.BARE_MAP_ENDPOINTS)
        for api in sorted(response_shapes.BARE_MAP_ENDPOINTS):
            for reason in ("invalid deck parameters", "insufficient gold", "state changed concurrently; retry"):
                with self.subTest(api=api, reason=reason):
                    self.assertEqual(self.service._failure(api, reason, fatal=False), {"errorReason": reason})

    def test_create_player_validation_and_duplicate_name_keep_native_fatal_filter(self):
        session, _ = self.service._issue_login("audit-create-refusal")
        before = self.states.load(session["playerId"])
        request = dict(username="new-player", countryId="country01", navigatorId="navi8000101", colorIndex="color1")
        for change in ({"username": ""}, {"countryId": "invalid"}, {"navigatorId": "invalid"}, {"colorIndex": "invalid"}):
            with self.subTest(change=change):
                body = self.service.create_player(request | change, session)
                self.assertIs(body["succeeded"], False)
                self.assertTrue(body["errorReason"])
                self.assertNotIn("recoverable", body)
        with patch.object(self.service, "save_state", side_effect=RuntimeError("duplicate")), patch(
                "app.business.gameplay.db.duplicate_player_name", return_value=True):
            body = self.service.create_player(request, session)
        self.assertIs(body["succeeded"], False)
        self.assertEqual(body["errorReason"], "player name is already in use")
        self.assertNotIn("recoverable", body)
        self.assertEqual(self.states.load(session["playerId"]), before)
        self.assertIn("errorReason", self.service._failure("auth/createPlayer", "business rejection", fatal=False))

    def test_auth_and_corrupt_state_still_trigger_the_native_filter(self):
        for reason in ("authentication required", "invalid token", "no stub response: active mission summary/progress mismatch; audit the saved mission"):
            for api in ("deck/setDecks", "politic/mission/changeState"):
                body = self.service._failure(api, reason)
                self.assertEqual(body["errorReason"], reason)
                self.assertNotIn("recoverable", body)
        self.assertEqual(self.service.get_characters({}, None), {"errorReason": "authentication required"})

    def test_cas_conflict_returns_recoverable_without_persisting_a_grant(self):
        code = self.prepare_reward({"item11_0000101": 10})
        before = self.saved()
        with patch.object(self.service, "save_state", side_effect=state.StateConflictError("conflict")):
            body = self.claim(code)
        self.assertEqual(body["errorCode"], "state_conflict")
        self.assertNotIn("errorReason", body)
        self.assertEqual(body["mission"][code]["state"], "finished")
        self.assertEqual(body["mission"][code]["reward"], {})
        self.assertEqual(self.saved(), before)


class MissionOverflowTests(Batch1Fixture):
    def test_tutorial_card_identity_voice_and_integer_stats_stay_strict_even_for_parcels(self):
        item, definition = next(iter(self.base_load("item01").items()))
        base = definition["parameterId"]
        source = self.base_load("character")[base]
        self.extra["item01"] = {item: {**definition, "enable": True, "category": "character"}}
        for change in ({"id": "wrong-character"}, {"voice": None}, {"voice": 123}, {"atk": 1.5}):
            for limit in (0, 400):
                with self.subTest(change=change, capacity=limit):
                    self.extra["character"] = {base: {**source, **change}}
                    player = self.saved()
                    before = copy.deepcopy(player)
                    with patch.object(self.service, "_mission_reward_items", return_value={item: 1}), patch.object(
                            self.service, "_possession_limits", return_value={"character": {"result": limit}}):
                        with self.assertRaisesRegex(ValueError, "missing tutorial character data"):
                            self.service._mission_reward(player, TUTORIAL_FINALE)
                    self.assertEqual(player, before)

    def test_literal_99_of_100_grant_10_persists_only_100_and_parcels_9(self):
        player = self.saved()
        player["resources"]["gold"] = {"amount": 99, "maxAmount": 100}
        overflow = self.service._grant_items(player, {"item11_0000101": 10},
                                             issuance_id="test:99-of-100", reference="test")
        self.assertEqual(player["resources"]["gold"]["amount"], 100)
        self.assertEqual(overflow, {"item11_0000101": 9})
        self.assertEqual(next(iter(player["socialInbox"]["pending"].values()))["rewards"], overflow)

    def test_exact_resource_headroom_overflow_and_retry_never_double_grant(self):
        code = self.prepare_reward({"item11_0000101": 10})
        player = self.saved()
        maximum = self.service._level_row()["maxGold"]
        player["resources"]["gold"]["amount"] = maximum - 1
        self.save(player)
        body = self.claim(code)
        self.assertTrue(body["succeeded"], body)
        self.assertEqual(self.saved()["resources"]["gold"]["amount"], maximum)
        self.assertEqual(body["toInbox"], {"item11_0000101": 9.0})
        self.assertEqual(body["mission"][code]["reward"], {"item11_0000101": 10.0})
        before = self.saved()
        retry = self.claim(code)
        self.assertEqual(retry["reward"], {})
        self.assertEqual(retry["mission"][code]["reward"], {})
        self.assertEqual(retry["toInbox"], {})
        self.assertEqual(self.saved()["socialInbox"], before["socialInbox"])
        self.assertEqual(self.saved()["resources"], before["resources"])
        inbox = SocialInboxServices(self.service)
        parcel_id, parcel = next(iter(inbox.parcels(self.saved(), {"start": 0, "end": -1})["parcels"].items()))
        self.assertEqual(parcel["rewards"], {"item11_0000101": 9.0})
        player = self.saved()
        player["resources"]["gold"]["amount"] -= 9
        received = inbox.resolve(player, {"responses": {parcel_id: "accept"}})
        self.assertEqual(received["successful"][parcel_id]["rewards"], {"item11_0000101": 9.0})
        self.assertEqual(player["resources"]["gold"]["amount"], maximum)
        self.assertEqual(inbox.resolve(player, {"responses": {parcel_id: "accept"}})["successful"][parcel_id]["rewards"], {})

    def test_four_resources_and_seven_souls_fit_independently(self):
        from app.business.production_inventory import RESOURCES, SOULS

        # Reward rows have ten slots, so split this test across two real requests.
        initial = self.saved()
        for mapping in (RESOURCES, SOULS):
            with self.subTest(mapping=mapping):
                self.save(initial)
                rewards = {item: 10 for item in mapping}
                code = self.prepare_reward(rewards)
                player = self.saved()
                player["missionRewards"].pop(code, None)
                for item, key in mapping.items():
                    if mapping is SOULS:
                        player.setdefault("souls", {})[key] = 59999
                    else:
                        cap = self.service._level_row()["max" + key.title()]
                        player["resources"][key]["amount"] = cap - 1
                self.save(player)
                body = self.claim(code)
                self.assertTrue(body["succeeded"], body)
                self.assertEqual(body["toInbox"], {item: 9.0 for item in mapping})
                for item, key in mapping.items():
                    self.assertEqual(self.saved()["souls"][key] if mapping is SOULS else
                                     self.saved()["resources"][key]["amount"],
                                     60000 if mapping is SOULS else self.service._level_row()["max" + key.title()])

    def test_card_capacity_uses_existing_instances_and_partial_parcel(self):
        item, definition = next(iter(self.base_load("item01").items()))
        self.extra["item01"] = {item: {**definition, "enable": True, "category": "character"}}
        code = self.prepare_reward({item: 3})
        before = self.saved()
        limits = {"character": {"result": len(before["characters"]) + 1}}
        with patch.object(self.service, "_possession_limits", return_value=limits):
            body = self.claim(code)
        self.assertTrue(body["succeeded"], body)
        self.assertEqual(len(self.saved()["characters"]), len(before["characters"]) + 1)
        self.assertEqual(body["toInbox"], {item: 2.0})

    def test_simultaneous_close_requests_issue_one_parcel_and_one_reward_delta(self):
        code = self.prepare_reward({"item11_0000101": 10})
        player = self.saved()
        player["resources"]["gold"]["amount"] = self.service._level_row()["maxGold"] - 1
        self.save(player)
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.claim(code), range(2)))
        self.assertTrue(all(body["succeeded"] for body in results))
        self.assertEqual(sum(body["reward"].get("item11_0000101", 0) for body in results), 10)
        self.assertEqual(len(self.saved()["socialInbox"]["pending"]), 1)

    def test_batched_same_item_has_per_mission_overflow_for_native_hud_subtraction(self):
        code = self.prepare_reward({"item11_0000101": 10})
        second = "po_mission_09001"
        self.extra["politicMission"][second] = {**self.extra["politicMission"][code], "index": 9001,
            "conditionTargets1": [second]}
        player = self.saved()
        player["missions"]["9001"] = "F"
        player["missionProgress"][second] = {"state": "finished"}
        player["resources"]["gold"]["amount"] = self.service._level_row()["maxGold"] - 1
        self.save(player)
        body = self.service.change_mission_state({"missionIds": [code, second], "states": ["closed", "closed"]}, self.session)
        self.assertTrue(body["succeeded"], body)
        self.assertEqual(body["toInbox"], {"item11_0000101": 19.0})
        statuses = body["mission"]
        self.assertEqual([statuses[key]["toInbox"]["item11_0000101"] for key in (code, second)], [9, 10])
        self.assertEqual(sum(statuses[key]["reward"]["item11_0000101"] -
                             statuses[key]["toInbox"]["item11_0000101"] for key in (code, second)), 1)

    @unittest.skipUnless(REAL_TABLES is not None and REAL_TABLES.is_dir(), "set ONISOUL_REAL_TABLE_DIR to original PC tables")
    def test_full_equip_inventory_is_compatible_with_existing_parcel_reader(self):
        real = TableCatalog(REAL_TABLES)
        item = next(k for k, row in real.load("item16").items() if row.get("enable") is True and row.get("category") == "equip")
        for table in ("item16", "equip", "equipGrade", "equipLevel"):
            self.extra[table] = real.load(table)
        code = self.prepare_reward({item: 1})
        with patch.object(self.service, "_possession_limits", return_value={"equip": {"result": 0}}):
            body = self.claim(code)
        self.assertTrue(body["succeeded"], body)
        self.assertEqual(body["toInbox"], {item: 1.0})
        parcels = SocialInboxServices(self.service).parcels(self.saved(), {"start": 0, "end": -1})
        self.assertEqual(next(iter(parcels["parcels"].values()))["rewards"], {item: 1.0})

    def test_staging_failure_and_failed_batch_roll_back_direct_and_overflow(self):
        code = self.prepare_reward({"item11_0000101": 10})
        player = self.saved()
        player["resources"]["gold"]["amount"] = self.service._level_row()["maxGold"] - 1
        self.save(player)
        before = self.saved()
        with patch.object(SocialInboxServices, "stage_parcel", side_effect=ValueError("invalid parcel")):
            assert_failure(self, self.claim(code))
        self.assertEqual(self.saved(), before)
        body = self.service.change_mission_state({"missionIds": [code, "unknown"], "states": ["closed", "closed"]}, self.session)
        assert_failure(self, body)
        self.assertEqual(self.saved(), before)


class PaymentGroupSelectionTests(unittest.TestCase):
    def test_cleared_payment_group_outside_selected_groups_cannot_close_without_debit(self):
        code = "payment-selection-fixture"
        row = {"index": 9001, "bootCheckFunc": "none", "needClearCount": 1,
               "conditionCount1": 1, "conditionTypes1": ["missionStatus"],
               "conditionGrades1": ["any"], "conditionLevels1": ["accepted"],
               "conditionTargets1": [code], "conditionCheckers1": ["eq_greater_than"], "conditionArgs1": [1],
               "conditionCount2": 1, "conditionTypes2": ["payoutResource"],
               "conditionGrades2": ["any"], "conditionLevels2": ["any"],
               "conditionTargets2": ["item11_0000301"], "conditionCheckers2": ["greater_than"], "conditionArgs2": [100]}
        player = {"missions": {"9001": "F"}, "resources": {"food": {"amount": 101}}}
        with self.assertRaisesRegex(ValueError, "resource payment group selection"):
            mission_validation.transition(player, {code: row}, {}, code, "closed")
        self.assertEqual(player["missions"]["9001"], "F")
        self.assertEqual(player["resources"]["food"]["amount"], 101)


@unittest.skipUnless(REAL_TABLES is not None and REAL_TABLES.is_dir(), "set ONISOUL_REAL_TABLE_DIR to original PC tables")
class OriginalMissionPredicateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = TableCatalog(REAL_TABLES)
        cls.rows = cls.catalog.load("politicMission")
        cls.default = cls.catalog.load("country_setting")["country01"]["defaultMapName"]

    def player(self):
        return {"entity": {"country": "country01", "level": 30}, "missions": {}, "missionProgress": {},
                "mapNames": {}, "resources": {"food": {"amount": 0}}, "buildings": {}}

    def check(self, player, code):
        return mission_validation.completed(player, self.rows, {}, code, default_map_name=self.default)

    def test_task_28_requires_real_nondefault_town_name(self):
        player = self.player()
        self.assertFalse(self.check(player, "po_mission_00028"))
        player["mapNames"]["0"] = self.default
        self.assertFalse(self.check(player, "po_mission_00028"))
        player["mapNames"]["0"] = "新城"
        self.assertTrue(self.check(player, "po_mission_00028"))
        player["missions"][str(self.rows["po_mission_00125"]["index"])] = "C"
        mission_validation.transition(player, self.rows, {}, "po_mission_00028", "opened", default_map_name=self.default)
        mission_validation.transition(player, self.rows, {}, "po_mission_00028", "finished", default_map_name=self.default)

    def test_task_171_predicate_uses_saved_profile_and_keeps_original_disable(self):
        player = self.player()
        self.assertFalse(self.check(player, "po_mission_00146"))
        player["selfIntroduction"] = {"message": "已填写的简介"}
        self.assertTrue(self.check(player, "po_mission_00146"))
        self.assertFalse(mission_validation.eligible(player, self.rows, "po_mission_00146"))
        self.assertFalse(mission_validation.eligible(player, self.rows, "po_mission_00029"))
        with self.assertRaisesRegex(ValueError, "prerequisites"):
            mission_validation.transition(player, self.rows, {}, "po_mission_00146", "opened")

    def test_task_70_uses_strict_current_balance_and_never_trusts_cached_payment(self):
        player = self.player()
        player["counters"] = {"spentFood": 999999}
        for amount, expected in ((0, False), (100, False), (101, True), (0, False)):
            player["resources"]["food"]["amount"] = amount
            self.assertEqual(self.check(player, "po_mission_06000"), expected)
            self.assertEqual(player["resources"]["food"]["amount"], amount)
        self.assertEqual(self.rows["po_mission_06000"]["bootCheckFunc"], "disable")
        self.assertFalse(mission_validation.eligible(player, self.rows, "po_mission_06000", level_limit=99))
        with self.assertRaisesRegex(ValueError, "prerequisites"):
            mission_validation.transition(player, self.rows, {}, "po_mission_06000", "opened", level_limit=99)

    def test_future_enabled_payment_is_once_only_and_rechecks_balance_before_closing(self):
        # Only a copied test row is enabled; the original/runtime table is untouched.
        rows = copy.deepcopy(self.rows)
        code = "po_mission_06000"
        rows[code]["bootCheckFunc"] = "none"
        player = self.player()
        player["missions"]["70"] = "A"
        player["resources"]["food"]["amount"] = 101
        mission_validation.transition(player, rows, {}, code, "finished")
        player["resources"]["food"]["amount"] = 100
        with self.assertRaisesRegex(ValueError, "conditions"):
            mission_validation.transition(player, rows, {}, code, "closed")
        player["resources"]["food"]["amount"] = 101
        mission_validation.transition(player, rows, {}, code, "closed")
        self.assertEqual(player["resources"]["food"]["amount"], 1)
        mission_validation.transition(player, rows, {}, code, "closed")
        self.assertEqual(player["resources"]["food"]["amount"], 1)


class RecoverableClientPatchTests(unittest.TestCase):
    def test_offline_cli_round_trips_both_callbacks_without_original_client_sources(self):
        # Minimal source fixtures exercise the CLI only; no runtime client is read.
        sources = {
            "WebApiClient": ('public class WebApiClient {\n'
                'private IEnumerator _httpCall(Parameter param) {\n'
                'if (errorFilter_(result)) { yield break; }\n' + ORIGINAL +
                '\n}\npublic bool CheckExceedTimes(object result) { return false; }\n}\n'),
            "PoliticMissionProgressList": ('public class PoliticMissionProgressList {\n' +
                MISSION_ORIGINAL + '\n}\n'),
        }
        tool = Path(__file__).resolve().parents[1] / "tools/patch_recoverable_error_client.py"
        with tempfile.TemporaryDirectory() as folder:
            for name, source in sources.items():
                for newline in ("\n", "\r\n"):
                    with self.subTest(callback=name, newline=repr(newline)):
                        original = source.replace("\n", newline).encode("utf-8")
                        prefix = Path(folder) / (name + ("-crlf" if newline == "\r\n" else "-lf"))
                        input_path, patched, restored = (prefix.with_suffix(suffix)
                            for suffix in (".cs", ".patched.cs", ".restored.cs"))
                        input_path.write_bytes(original)
                        result = subprocess.run([sys.executable, str(tool), str(input_path), str(patched)],
                                                capture_output=True, text=True)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertNotEqual(patched.read_bytes(), original)
                        result = subprocess.run([sys.executable, str(tool), str(patched), str(restored), "--revert"],
                                                capture_output=True, text=True)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(restored.read_bytes(), original)
                        self.assertEqual(input_path.read_bytes(), original)
                        output_before = patched.read_bytes()
                        result = subprocess.run([sys.executable, str(tool), str(input_path), str(patched)],
                                                capture_output=True, text=True)
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn("output must be a new source file", result.stderr)
                        self.assertEqual(patched.read_bytes(), output_before)
                        with self.assertRaises(ValueError):
                            transform(output_before.decode("utf-8"))

    @unittest.skipUnless(PC_SOURCE is not None and (PC_SOURCE / "PoliticMissionProgressList.cs").is_file(), "set ONISOUL_PC_SOURCE to original PC source")
    def test_batch_callback_uses_each_missions_overflow_and_patch_reverts(self):
        with (PC_SOURCE / "PoliticMissionProgressList.cs").open(encoding="utf-8", newline="") as handle:
            source = handle.read()
        updated = transform(source)
        self.assertIn('hashtable3.ContainsKey("toInbox") ? (Hashtable)hashtable3["toInbox"] : toInboxHash', updated)
        self.assertEqual(transform(updated, revert=True), source)
        with self.assertRaises(ValueError):
            transform(updated)

    @unittest.skipUnless(PC_SOURCE is not None and (PC_SOURCE / "WebApiClient.cs").is_file(), "set ONISOUL_PC_SOURCE to original PC source")
    def test_original_source_patch_reverts_exactly_and_preserves_filter_and_teardown(self):
        with (PC_SOURCE / "WebApiClient.cs").open(encoding="utf-8", newline="") as handle:
            source = handle.read()
        updated = transform(source)
        self.assertEqual(transform(updated, revert=True), source)
        self.assertEqual(updated.replace("\r\n", "\n").split(RECOVERABLE)[0],
                         source.replace("\r\n", "\n").split(ORIGINAL)[0])
        self.assertIn("httpCallCount_--;", updated)
        self.assertIn("ForceWaitAPI = false;", updated)
        self.assertLess(updated.index("errorFilter_(result)"), updated.index("ONI_RECOVERABLE_BEGIN"))
        for bad in (source.replace("param.responder_(result);", "unknown();"), updated, source + ORIGINAL):
            with self.assertRaises(ValueError):
                transform(bad)

    @unittest.skipUnless(shutil.which("powershell"), "C# compiler host unavailable")
    def test_emitted_dispatch_executes_native_cleanup_without_global_error_or_wire_mutation(self):
        # Compile and execute the actual emitted C# dispatch in memory. Stubs
        # capture the native window/log APIs; no Unity/runtime file is written.
        source = '''using System; using System.Collections;
public static class Debug { public static void LogWarning(object x) {} }
public static class ServiceLocator<T> where T:new() { public static T Instance=new T(); }
public class MessageWindow { public enum MessageWindowSize{s} public enum MessageWindowType{c} }
public class WindowController { public int Count; public void createMessageWindow(MessageWindow.MessageWindowSize s, MessageWindow.MessageWindowType t, Hashtable h, bool a,bool b,bool c,object d) { if(!h.ContainsKey("DirectMessage")) throw new Exception(); Count++; } }
public class Probe { class Parameter { public string api_="test"; public Action<object> responder_; } class WWW { public string text="reply"; }
int errors; void errorNotifer_(string api,string error) { errors++; }
void Dispatch(Parameter param,object result,WWW www3) { DISPATCH
}
public static string Run() { var p=new Probe(); int calls=0;
var reply=new Hashtable{{"succeeded",false},{"recoverable",true},{"message","拒绝"}};
p.Dispatch(new Parameter{responder_=o=>{calls++; if(!((Hashtable)o).ContainsKey("errorReason")) throw new Exception();}},reply,new WWW());
p.Dispatch(new Parameter{responder_=o=>{throw new Exception("native parser");}},reply,new WWW());
if(p.errors!=0||calls!=1||reply.ContainsKey("errorReason")||ServiceLocator<WindowController>.Instance.Count!=2) throw new Exception("recoverable dispatch failed");
p.Dispatch(new Parameter{responder_=o=>{throw new Exception();}},new Hashtable{{"succeeded",true}},new WWW());
if(p.errors!=1) throw new Exception("fatal callback changed"); return "verified"; } }'''.replace("DISPATCH", RECOVERABLE)
        encoded = base64.b64encode(source.encode("utf-8")).decode("ascii")
        command = "$ErrorActionPreference='Stop'; Add-Type -TypeDefinition ([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('" + encoded + "'))); [Probe]::Run()"
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", command], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("verified", result.stdout)


if __name__ == "__main__":
    unittest.main()
