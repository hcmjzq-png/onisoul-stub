"""VS ticket recovery/admission and unsafe placeholders, in-memory only."""
from copy import deepcopy
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from app.business import placeholders
from app.business.gameplay import GameplayService
from app.business.mission_chain import UNLOCK_BITS
from app.business.normal_vs import EXECUTE
from app.business.registry import Registry
from app.main import build_registry
from tests import test_normal_vs as fixtures

MISSIONS = json.loads((Path(__file__).parent / "fixtures/daily_polish/mission-predicates.json").read_bytes())["missions"]


class VsRecoveryAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.NormalVsTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.f.service._failure = lambda api, message: GameplayService._failure(self.f.service, api, message)

    def assert_refresh(self, result):
        self.assertIs(result["succeeded"], False, result)
        self.assertIs(result["recoverable"], True)
        self.assertEqual(result["errorCode"], "vs_match_refresh_required")
        self.assertIn("刷新对手列表", result["message"])
        # Native GameRestarter.isError checks presence of errorReason. The
        # existing compatibility dispatcher adds its alias only in a clone.
        self.assertNotIn("errorReason", result)
        self.assertNotIn("result", result)
        self.assertNotIn("log", result)

    def test_missing_expired_and_consumed_tickets_reject_without_any_side_effect(self):
        baseline = deepcopy((self.f.rows, self.f.records))
        for kind in ("missing", "expired", "consumed"):
            with self.subTest(kind=kind):
                self.f.rows, self.f.records = deepcopy(baseline)
                matching = self.f.rows["actor"]["localVsV1"]["matching"]
                if kind == "missing":
                    matching.clear()
                elif kind == "expired":
                    matching["rival"]["expires"] = self.f.now
                else:
                    matching["rival"]["consumed"] = "previous_intent"
                before = deepcopy((self.f.rows, self.f.records))
                self.assert_refresh(self.f.call(self.f.vs.execute, self.f.request()))
                self.assertEqual((self.f.rows, self.f.records), before)

    def test_changed_or_removed_rival_and_empty_defense_are_recoverable(self):
        baseline = deepcopy((self.f.rows, self.f.records))
        for kind in ("removed", "not_created", "country", "defense"):
            with self.subTest(kind=kind):
                self.f.rows, self.f.records = deepcopy(baseline)
                if kind == "removed":
                    self.f.rows.pop("rival")
                elif kind == "not_created":
                    self.f.rows["rival"]["entity"]["created"] = False
                elif kind == "country":
                    self.f.rows["rival"]["entity"]["country"] = "country47"
                else:
                    self.f.rows["rival"]["decks"]["defense"]["0"]["ids"] = {}
                before = deepcopy((self.f.rows, self.f.records))
                self.assert_refresh(self.f.call(self.f.vs.execute, self.f.request()))
                # Atomic fixture includes a queried absent rival as an empty
                # draft; the failed request must not commit that draft.
                self.assertEqual((self.f.rows, self.f.records), before)

    def test_refresh_can_issue_a_new_match_and_successful_receipt_replays_after_expiry(self):
        self.f.now += 601
        self.assert_refresh(self.f.call(self.f.vs.execute, self.f.request()))
        listed = self.f.call(self.f.vs.rivals)
        self.assertIn("rival", listed["rivals"])
        feed = self.f.call(self.f.vs.execute, self.f.request())
        self.assertEqual(feed["log"]["winner"], "attacker")
        self.f.now += 601
        before = deepcopy((self.f.rows, self.f.records))
        replay = self.f.call(self.f.vs.execute, self.f.request())
        self.assertEqual(replay["process"], feed["process"])
        self.assertEqual((self.f.rows, self.f.records), before)
        self.assert_refresh(self.f.call(self.f.vs.execute, self.f.request("different_intent_0001")))

    def test_authentication_errors_remain_native_fatal_errors(self):
        for action in (self.f.vs.execute, self.f.vs.rivals, self.f.vs.self_record):
            reply = self.f.vs.call(EXECUTE, action, self.f.request(), None)
            self.assertEqual(reply["errorReason"], "authentication required")
            self.assertFalse(reply["succeeded"])
            self.assertNotIn("recoverable", reply)

    def test_real_mission_13_unlock_is_derived_and_forged_raw_bits_do_not_help(self):
        self.f.tables["politicMission"] = MISSIONS
        self.f.rows["actor"].update(missions={"0": "C"}, unlockBits=UNLOCK_BITS["unlockFull"],
                                    unlocks={"unlockVsBattle": True})
        for action, params in ((self.f.vs.rivals, {}), (self.f.vs.self_record, {}),
                               (self.f.vs.execute, self.f.request())):
            before = deepcopy((self.f.rows, self.f.records))
            reply = self.f.call(action, params)
            self.assertFalse(reply["succeeded"])
            self.assertTrue(reply["recoverable"])
            self.assertIn("unlockVsBattle", reply["message"])
            self.assertEqual((self.f.rows, self.f.records), before)
        row = MISSIONS["po_mission_00013"]
        self.assertIn("unlockVsBattle", row["clearUnlocks"])
        for letter in ("O", "A", "F"):
            self.f.rows["actor"]["missions"][str(row["index"])] = letter
            self.assertFalse(self.f.call(self.f.vs.rivals)["succeeded"])
        self.f.rows["actor"]["missions"][str(row["index"])] = "C"
        self.assertIn("rival", self.f.call(self.f.vs.rivals)["rivals"])
        self.assertEqual(self.f.call(self.f.vs.execute, self.f.request())["log"]["winner"], "attacker")

    def test_permission_model_compatibility_and_derived_bits_take_precedence(self):
        player = self.f.rows["actor"]
        self.f.vs.require_unlocked(player)  # historical model-less TEST fixture
        for key, rejected, accepted in (("unlockBits", 0, UNLOCK_BITS["unlockVsBattle"]),
                                        ("unlocks", {"unlockVsBattle": False}, {"unlockVsBattle": True})):
            player[key] = rejected
            with self.assertRaisesRegex(ValueError, "unlockVsBattle"):
                self.f.vs.require_unlocked(player)
            player[key] = accepted
            self.f.vs.require_unlocked(player)
            del player[key]
        player["missions"] = {"0": "C"}
        self.f.service._unlock_bits = lambda p: UNLOCK_BITS["unlockVsBattle"]
        self.f.vs.require_unlocked(player)
        self.f.service._unlock_bits = lambda p: 0
        with self.assertRaisesRegex(ValueError, "unlockVsBattle"):
            self.f.vs.require_unlocked(player)

    def test_locked_accounts_can_read_rankings_and_history_and_other_modes_delegate(self):
        self.f.rows["actor"]["missions"] = {"0": "C"}
        self.f.service._unlock_bits = lambda p: 0
        self.assertIn("logs", self.f.call(self.f.vs.logs, {"force": "attacker"}))
        self.assertIn("rankers", self.f.ranking())
        registry = Registry()
        registry.register(EXECUTE, lambda p, s: {"otherMode": True})
        self.f.vs.register(registry)
        self.assertEqual(registry.dispatch(EXECUTE, {"battleInformation": {"battleType": "RAID_BOSS"}},
                                           {"playerId": "actor"})[1], {"otherMode": True})


class UnsafePlaceholderTests(unittest.TestCase):
    def test_unsupported_compatibility_writes_are_nonfatal_honest_refusals(self):
        expected = {"politic/map/switchMap", "politic/boosterPack/buy", "politic/boosterPack/buyWithItem",
                    "politic/mypage/playNineGridGacha", "politic/mypage/claimReward"}
        self.assertEqual(set(placeholders.RECOVERABLE_WRITES), expected)
        registry = Registry().register_contract_defaults()
        for api in expected:
            with self.subTest(api=api):
                params, session = {"quantity": 10, "mapId": 1, "reward": 1}, {"playerId": "memory"}
                before = deepcopy((params, session))
                status, reply = registry.dispatch(api, params, session)
                self.assertEqual(status, 200)
                self.assertFalse(reply["succeeded"])
                self.assertTrue(reply["recoverable"])
                self.assertEqual(reply["errorCode"], "feature_unavailable")
                self.assertIn("尚未开放", reply["message"])
                self.assertNotIn("errorReason", reply)
                self.assertFalse({"resources", "items", "characters", "rewards", "nowMapId"} & reply.keys())
                self.assertEqual((params, session), before)

    def test_unsafe_placeholder_auth_denial_is_not_softened(self):
        for api in placeholders.RECOVERABLE_WRITES:
            reply = placeholders.make_handler(api)({}, None)
            self.assertFalse(reply["succeeded"])
            self.assertEqual(reply["errorReason"], "authentication required")
            self.assertNotIn("recoverable", reply)

    def test_read_only_probes_keep_safe_success_shapes(self):
        registry = Registry().register_contract_defaults()
        for api in ("politic/boosterPack/getRemains", "politic/mypage/getNineGridInfo",
                    "deck/getCharacterStoreInfo", "deck/getCharactersInStore", "politic/map/getBackgrounds"):
            reply = registry.dispatch(api, {}, {"playerId": "memory"})[1]
            self.assertNotIn("errorReason", reply)
            self.assertNotIn("recoverable", reply)
            self.assertIsNot(reply.get("succeeded"), False)

    def test_real_handlers_always_override_guards_including_parallel_item_45_routes(self):
        registry = Registry()
        apis = {*placeholders.RECOVERABLE_WRITES, "deck/gradeUpEquip", "deck/setSkillSlot", "deck/setSkillcoins"}
        self.assertFalse({"deck/gradeUpEquip", "deck/setSkillSlot", "deck/setSkillcoins"}
                         & placeholders.RECOVERABLE_WRITES.keys())
        for api in apis:
            registry.register(api, lambda p, s: {"realHandler": True})
        registry.register_contract_defaults()
        for api in apis:
            self.assertEqual(registry.dispatch(api, {}, {"playerId": "memory"})[1], {"realHandler": True})

    def test_real_registry_keeps_existing_business_handlers_and_refuses_only_missing_writes(self):
        with patch("app.db.connection", side_effect=AssertionError("unexpected database access")):
            registry = build_registry()
        for api in placeholders.RECOVERABLE_WRITES:
            self.assertEqual(registry._handlers[api].__module__, "app.business.placeholders")
        for api in ("politic/shop/buyShopItem", "politic/building/putInBuildings", "trophy/completeTrophy",
                    "deck/sellTactics", "deck/transferStoreCharacters", "deck/enlargeCharacterLimit",
                    "deck/extendCharacterStore"):
            self.assertNotEqual(registry._handlers[api].__module__, "app.business.placeholders")
