from tests.test_audit_batch1_errors_missions import failure_message
from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.auth import check
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER, character_wire
from app.business.gameplay import GameplayService
from app.business.local_compat.local_character_debug import API, NAMESPACE, LocalCharacterDebug, register
from app.business.registry import Registry


class LocalCharacterDebugTest(unittest.TestCase):
    def setUp(self):
        self.key = (NAMESPACE, "test")
        self.base = "chara1_00324_01"
        self.skill = "skill1_01001_01"
        self.player = {"entity": {"created": True}, "characters": {"5": {"baseId": "existing"}},
                       "storedCharacters": {"11": {"baseId": "stored"}}, "counters": {"characterCount": 1}}
        self.receipt = None
        catalogue = {"character": {self.base: {"atk": 100, "def": 110, "int": 120, "voice": "original"}},
                     "item01": {"item01_0032401": {"category": "character", "enable": True, "parameterId": self.base}},
                     "characterGrade": {str(grade): {"levelCap": 3} for grade in range(1, 11)},
                     "characterLevel": {f"{grade}_{level}": {"exp": exp, "cap": 1000}
                                        for grade in range(1, 11) for level, exp in enumerate((0, 31, 60), 1)},
                     "skill": {code: {} for code in (self.skill, "skill1_01002_01", "skill1_01003_01")}}
        self.game = SimpleNamespace(catalog=SimpleNamespace(load=catalogue.__getitem__),
                                    _possession_limits=lambda _: {"character": {"result": 2}})
        self.game._new_character = GameplayService._new_character.__get__(self.game)
        self.debug = LocalCharacterDebug(self.game)
        self.params = {"baseId": self.base, "status": {"grade": "4", "level": "2", "atk": "888", "atkAdd": "40"},
                       "skills": {str(slot): {"id": code, "learning": str(slot * 2)}
                                  for slot, code in enumerate(catalogue["skill"], 1)}}
        transaction = patch("app.business.local_compat.local_card_debug.state.atomic", self.atomic)
        transaction.start()
        self.addCleanup(transaction.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys, expected_players=None, expected_records=None):
        self.assertEqual(player_ids, ("test",))
        self.assertEqual(shared_keys, (self.key,))
        player_rev = self.player.get("_revision", 0)
        record_rev = (self.receipt or {}).get("_revision", 0)
        if expected_players is not None and expected_players != {"test": player_rev}:
            raise state.StateConflictError("player revision changed")
        if expected_records is not None and expected_records != {self.key: record_rev}:
            raise state.StateConflictError("receipt revision changed")
        unit = SimpleNamespace(players={"test": deepcopy(self.player)}, records={self.key: deepcopy(self.receipt)})
        yield unit
        self.player, self.receipt = unit.players["test"], unit.records[self.key]

    @contextmanager
    def snapshot(self, *, player_ids, shared_keys):
        self.assertEqual(player_ids, ("test",))
        self.assertEqual(shared_keys, (self.key,))
        yield SimpleNamespace(players={"test": deepcopy(self.player)}, records={self.key: deepcopy(self.receipt)})

    @contextmanager
    def routes(self):
        """Exercise real registration, guards and the normal character projection."""
        game = GameplayService(catalog=self.game.catalog, load_state=lambda _: {})

        def load(player_id):
            self.assertEqual(player_id, "test")
            return deepcopy(self.player), False

        with (patch("app.business.local_compat.local_card_debug.environment.identity", return_value={"environment": "local-test"}),
              patch.object(game, "_load", side_effect=load),
              patch.object(game, "_save", side_effect=AssertionError("inventory read must not write")),
              patch.object(game, "_possession_limits", side_effect=self.game._possession_limits)):
            registry = Registry()
            register(registry, game)
            registry.register("common/getCharacters", game._guard("common/getCharacters", game.get_characters))
            yield registry

    def test_native_default_request_commits_and_recall_restores_the_normal_inventory(self):
        # PC DebugMakeCharacterMenu table button, captured 2026-11-24.
        params = {"baseId": self.base, "status": {}, "skills": {}}
        original = deepcopy(self.player)
        session = {"playerId": "test"}
        with self.routes() as registry:
            status, ack = registry.dispatch(API, params, session)
            self.assertEqual(status, 200)
            self.assertEqual(set(ack), {"succeeded", "now"})
            self.assertIs(ack["succeeded"], True)
            self.assertIsInstance(ack["now"], float)
            status, inventory = registry.dispatch("common/getCharacters", {}, session)
            self.assertEqual(status, 200)
            self.assertEqual(inventory, {key: character_wire(card) for key, card in
                             {**original["characters"], "12": self.receipt["character"]}.items()})
            card = inventory["12"]
            self.assertEqual((card["grade"], card["level"], card["exp"], card["atk"], card["def"], card["int"]),
                             (1, 1, 0, 100, 110, 120))
            self.assertEqual((card["voice"], card["purchasedVoiceId"], card["skills"]),
                             ("original", "", {str(i): {"id": "empty"} for i in range(3)}))
            self.assertEqual(self.player["counters"]["characterCount"], 2)
            self.debug.finish("test", remove=True)
            self.assertEqual(registry.dispatch("common/getCharacters", {}, session),
                             (200, {key: character_wire(card) for key, card in original["characters"].items()}))
        self.assertEqual(self.player, {**original, CHARACTER_DEBUG_HIGH_WATER: 12})
        self.assertFalse(self.receipt["active"])
        self.assertEqual(self.receipt["lastId"], 12)

    def test_registered_native_request_rejects_missing_session_and_nonlocal_environment(self):
        original = deepcopy(self.player)
        with self.routes() as registry:
            _, denied = registry.dispatch(API, self.params, None)
            self.assertIs(denied["succeeded"], False)
            with patch("app.business.local_compat.local_card_debug.environment.identity", return_value={"environment": "cloud"}):
                _, denied = registry.dispatch(API, self.params, {"playerId": "test"})
                self.assertIs(denied["succeeded"], False)
        self.assertEqual(self.player, original)
        self.assertIsNone(self.receipt)

    def test_commit_conflict_leaves_no_character_receipt_or_reserved_number(self):
        original = deepcopy(self.player)

        @contextmanager
        def conflict(**keys):
            with self.atomic(**keys) as unit:
                yield unit
                raise state.StateConflictError("concurrent save")

        with self.routes() as registry, patch("app.business.local_compat.local_card_debug.state.atomic", conflict):
            status, body = registry.dispatch(API, self.params, {"playerId": "test"})
        self.assertEqual(status, 200)
        self.assertIs(body["succeeded"], False)
        self.assertIn("retry", failure_message(self, body))
        self.assertEqual(self.player, original)
        self.assertIsNone(self.receipt)

    def test_recall_preserves_later_changes_to_other_characters_storage_resources_and_decks(self):
        self.debug.create("test", self.params)
        instance = str(self.receipt["lastId"])
        self.player["characters"]["5"]["level"] = 3
        self.player["characters"]["19"] = {"baseId": "another-request"}
        self.player["storedCharacters"]["20"] = {"baseId": "newly-stored"}
        self.player["counters"].update(characterCount=3, equipCount=7)
        self.player["resources"] = {"gold": {"amount": 1234}}
        self.player["protectedCards"] = {"characters": ["19"]}
        self.player["decks"] = {"avatar": {"id": "19"}}
        expected = deepcopy(self.player)
        expected["characters"].pop(instance)
        expected["counters"]["characterCount"] = 2
        self.debug.finish("test", remove=True)
        self.assertEqual(self.player, expected)
        self.assertFalse(self.receipt["active"])

    def test_a_fresh_handler_respects_the_persisted_high_water_after_recall(self):
        self.player[CHARACTER_DEBUG_HIGH_WATER] = 20
        self.receipt = {"_revision": 2, "active": False, "lastId": 18}
        self.debug.create("test", self.params)
        self.assertEqual(self.receipt["lastId"], 21)
        self.debug.finish("test", remove=True)
        fresh = LocalCharacterDebug(self.game)
        fresh.create("test", self.params)
        self.assertEqual(set(self.player["characters"]), {"5", "22"})
        self.assertEqual(self.player[CHARACTER_DEBUG_HIGH_WATER], 22)
        self.assertEqual(self.receipt["lastId"], 22)
        self.assertEqual(self.player["counters"]["characterCount"], 2)

    def test_native_status_and_skills_use_the_normal_card_shape(self):
        card = self.debug.blueprint(self.base, {}, {})
        self.assertEqual((card["voice"], card["purchasedVoiceId"], card["atk"]), ("original", "", 100))
        with self.routes() as registry:
            session = {"playerId": "test"}
            self.assertTrue(registry.dispatch(API, self.params, session)[1]["succeeded"])
            card = registry.dispatch("common/getCharacters", {}, session)[1]["12"]
        self.assertEqual((card["level"], card["exp"], card["atk"]), (2, 31, 888))
        self.assertEqual(card["atkAdd"], 40)
        self.assertEqual(card["skills"], {
            str(index - 1): {"id": skill["id"], "learning": index * 2, "level": 1, "exp": 0, "visible": True}
            for index, skill in enumerate(self.params["skills"].values(), 1)})
        self.assertEqual(self.player["characters"]["12"]["skills"], card["skills"])
        with self.assertRaisesRegex(ValueError, "1 到 3"):
            self.debug.create("test", {**self.params, "skills": {"4": {}}})
        self.debug.create("test", self.params)
        self.assertEqual(set(self.player["characters"]), {"5", "12"})

    def test_preview_is_read_only_and_confirmation_revalidates_session_versions_and_capacity(self):
        session = {"playerId": "test"}
        self.player["_revision"] = 10
        self.receipt = {"_revision": 5, "active": False, "lastId": 10}
        original = deepcopy((self.player, self.receipt))
        with self.routes() as registry, patch("app.business.local_compat.local_character_debug.state.snapshot", self.snapshot):
            request = {**self.params, "preview": True}
            self.assertFalse(registry.dispatch(API, request, None)[1]["succeeded"])
            preview = registry.dispatch(API, request, session)[1]["preview"]
            self.assertEqual(preview["versions"], [10, 5])
            self.assertEqual((preview["count"], preview["limit"]), (1, 2))
            self.assertEqual(preview["character"], character_wire(self.debug.blueprint(
                self.base, self.params["status"], self.params["skills"])))
            self.assertEqual((self.player, self.receipt), original)
            confirm = {**self.params, "versions": preview["versions"]}
            self.assertFalse(registry.dispatch(API, confirm, None)[1]["succeeded"])
            for stale in ([9, 5], [10, 4], [True, 5], None):
                self.assertFalse(registry.dispatch(API, {**confirm, "versions": stale}, session)[1]["succeeded"])
                self.assertEqual((self.player, self.receipt), original)
            self.player["characters"]["6"] = {"baseId": "capacity changed"}
            self.assertFalse(registry.dispatch(API, confirm, session)[1]["succeeded"])
            self.assertEqual(set(self.player["characters"]), {"5", "6"})
            self.assertEqual(self.receipt, original[1])
            del self.player["characters"]["6"]
            self.assertTrue(registry.dispatch(API, confirm, session)[1]["succeeded"])
            self.assertEqual(self.player["characters"]["12"], preview["character"])

    def test_stat_validation_and_grade_level_boundaries_leave_save_untouched(self):
        original = deepcopy(self.player)
        for status in ({"atk": 12, "atkAdd": 13}, {"def": 1001}, {"intAdd": -1}, {"int": 4.5},
                       {"grade": 11}, {"level": 4}):
            with self.subTest(status=status), self.assertRaises(ValueError):
                self.debug.create("test", {**self.params, "status": status})
        self.assertEqual(self.player, original)
        self.assertIsNone(self.receipt)
        card = self.debug.blueprint(self.base, {"grade": 10, "level": 3, "int": 1000, "intAdd": 1000}, {})
        self.assertEqual((card["grade"], card["level"], card["exp"], card["int"], card["intAdd"]),
                         (10, 3, 0, 1000, 1000))

    def test_old_one_based_active_receipt_remains_retryable_and_recallable(self):
        self.debug.create("test", self.params)
        previous = self.receipt["character"]
        previous["skills"] = {str(int(slot) + 1): skill for slot, skill in previous["skills"].items()}
        self.player["characters"]["12"] = deepcopy(previous)
        del self.receipt["slotBase"]
        self.debug.create("test", self.params)
        self.assertEqual(self.player["characters"]["12"], previous)
        self.debug.finish("test", remove=True)
        self.assertEqual(set(self.player["characters"]), {"5"})

    def test_recall_respects_formation_and_keeps_the_instance_number_reserved(self):
        self.debug.create("test", self.params)
        self.player["decks"] = {"avatar": {"id": "12"}}
        with self.assertRaisesRegex(ValueError, "正在编队"):
            self.debug.finish("test", remove=True)
        self.assertTrue(self.receipt["active"])
        del self.player["decks"]
        self.debug.finish("test", remove=True)
        self.assertEqual(self.player["counters"]["characterCount"], 1)
        self.assertEqual(self.player[CHARACTER_DEBUG_HIGH_WATER], 12)
        self.assertEqual(set(self.player["storedCharacters"]), {"11"})
        self.debug.create("test", self.params)
        self.assertEqual(self.receipt["lastId"], 13)

    def test_requires_local_environment_and_resolved_session(self):
        with patch("app.business.local_compat.local_character_debug.enabled", return_value=True):
            self.assertIsNone(check(API, {"playerId": "test"}))
            self.assertFalse(check(API, None)["succeeded"])
        with patch("app.business.local_compat.local_character_debug.enabled", return_value=False):
            self.assertFalse(check(API, {"playerId": "test"})["succeeded"])
