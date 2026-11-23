from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.auth import check
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER
from app.business.gameplay import GameplayService
from app.business.local_character_debug import API, NAMESPACE, LocalCharacterDebug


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
                     "characterGrade": {"1": {"levelCap": 2}, "2": {"levelCap": 3}},
                     "characterLevel": {"1_1": {"exp": 0}, "1_2": {"exp": 31}},
                     "skill": {self.skill: {}}}
        game = SimpleNamespace(catalog=SimpleNamespace(load=catalogue.__getitem__),
                               _possession_limits=lambda _: {"character": {"result": 2}},
                               _new_character=GameplayService._new_character)
        self.debug = LocalCharacterDebug(game)
        self.params = {"baseId": self.base, "status": {"level": "2", "atk": "888"},
                       "skills": {"3": {"id": self.skill, "learning": "2"}}}
        transaction = patch("app.business.local_card_debug.state.atomic", self.atomic)
        transaction.start()
        self.addCleanup(transaction.stop)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        self.assertEqual(player_ids, ("test",))
        self.assertEqual(shared_keys, (self.key,))
        unit = SimpleNamespace(players={"test": deepcopy(self.player)}, records={self.key: deepcopy(self.receipt)})
        yield unit
        self.player, self.receipt = unit.players["test"], unit.records[self.key]

    def test_native_status_and_skills_use_the_normal_card_shape(self):
        card = self.debug.blueprint(self.base, {}, {})
        self.assertEqual((card["voice"], card["purchasedVoiceId"], card["atk"]), ("original", "", 100))
        self.debug.create("test", self.params)
        card = self.player["characters"]["12"]
        self.assertEqual((card["level"], card["exp"], card["atk"]), (2, 31, 888))
        self.assertEqual(card["skills"]["3"], {"id": self.skill, "learning": 2, "level": 1, "exp": 0, "visible": True})
        with self.assertRaisesRegex(ValueError, "1 到 3"):
            self.debug.create("test", {**self.params, "skills": {"4": {}}})
        self.debug.create("test", self.params)
        self.assertEqual(set(self.player["characters"]), {"5", "12"})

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
        with patch("app.business.local_character_debug.enabled", return_value=True):
            self.assertIsNone(check(API, {"playerId": "test"}))
            self.assertFalse(check(API, None)["succeeded"])
        with patch("app.business.local_character_debug.enabled", return_value=False):
            self.assertFalse(check(API, {"playerId": "test"})["succeeded"])
