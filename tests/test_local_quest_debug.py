from copy import deepcopy
import unittest
from unittest.mock import patch

from app import auth
from app.business.local_quest_debug import (
    NORMAL_FLAGS, NORMAL_OPEN, PATROL_STATE, QUEST_FLAGS, QUEST_OPEN, SET_QUEST_STEP,
    advance_patrol_step, register,
)
from app.business.registry import Registry


class LocalQuestDebugTest(unittest.TestCase):
    def setUp(self):
        self.area = {"step": 0, "complete": False, "receipts": {}, "battle": None}
        self.player = {
            PATROL_STATE: {"areas": {"1_4": self.area}},
            "actionPoints": {"missionPoint": {"point": 40}},
        }
        self.params = {"questType": "story", "questId": 1, "chapterId": 1, "areaId": 4, "step": 29}

    def test_jump_clamps_before_encounter_and_retry_is_stable(self):
        self.assertEqual(advance_patrol_step(self.player, self.params), {"step": 14.0})
        self.assertEqual(self.area, {"step": 14, "complete": False, "receipts": {}, "battle": None})
        self.assertEqual(self.player[PATROL_STATE]["current"], {"quest": 1, "chapter": 1, "area": 4, "step": 14})
        self.assertEqual(self.player["actionPoints"]["missionPoint"]["point"], 40)
        saved = deepcopy(self.player)
        advance_patrol_step(self.player, self.params)
        advance_patrol_step(self.player, {**self.params, "step": 0})
        self.assertEqual(self.player, saved)

    def test_missing_or_ineligible_area_leaves_save_unchanged(self):
        saved = deepcopy(self.player)
        for change in ({"questType": "event"}, {"areaId": 5}, {"step": 1.5}):
            with self.assertRaises(ValueError):
                advance_patrol_step(self.player, {**self.params, **change})
        self.assertEqual(self.player, saved)
        self.area.update(step=15, complete=True, battle={"result": "recorded"})
        saved = deepcopy(self.player)
        self.assertEqual(advance_patrol_step(self.player, self.params), {"step": 15.0})
        self.assertEqual(self.player, saved)

    def test_requires_local_feature_and_resolved_session_at_both_entry_points(self):
        registry = Registry()
        registry.register(SET_QUEST_STEP, lambda params, session: advance_patrol_step(self.player, params))
        for enabled, session in ((False, {"playerId": "test"}), (True, None), (True, {})):
            with patch("app.business.local_quest_debug.enabled", return_value=enabled):
                self.assertFalse(auth.check(SET_QUEST_STEP, session)["succeeded"])
                self.assertFalse(registry.dispatch(SET_QUEST_STEP, self.params, session)[1]["succeeded"])
        self.assertEqual(self.area["step"], 0)
        with patch("app.business.local_quest_debug.enabled", return_value=True):
            session = {"playerId": "test"}
            self.assertIsNone(auth.check(SET_QUEST_STEP, session))
            self.assertFalse(auth.check("debug/resetQuest", session)["succeeded"])
            self.assertEqual(registry.dispatch(SET_QUEST_STEP, self.params, session), (200, {"step": 14.0}))

    def test_debug_flags_reuse_original_quest_registry_without_envelope(self):
        registry = Registry()
        session = {"playerId": "test"}
        params = {"questType": "story"}
        flags = {"quest_1_0001": {"chapter1": 1.0, "chapter2": 0.0}}
        registry.register(NORMAL_FLAGS, lambda forwarded, owner: flags if (forwarded, owner) == (params, session) else {})
        with patch("app.business.local_quest_debug.enabled", return_value=True), patch.object(
                self, "_guard", create=True, side_effect=lambda api, handler: handler):
            register(registry, self)
            self.assertEqual(registry.dispatch(QUEST_FLAGS, params, session), (200, flags))
            self.assertFalse(registry.dispatch(QUEST_FLAGS, params, None)[1]["succeeded"])

    def test_debug_open_reuses_original_quest_response_and_checks_session(self):
        registry = Registry()
        session = {"playerId": "test"}
        params = {"questType": "story"}
        response = {"succeeded": True, "addWork": False}
        calls = []

        def open_quest(forwarded, owner):
            calls.append((forwarded, owner))
            return response

        registry.register(NORMAL_OPEN, open_quest)
        with patch("app.business.local_quest_debug.enabled", return_value=True), patch.object(
                self, "_guard", create=True, side_effect=lambda api, handler: handler):
            register(registry, self)
            self.assertIsNone(auth.check(QUEST_OPEN, session))
            self.assertEqual(registry.dispatch(QUEST_OPEN, params, session), (200, response))
            self.assertFalse(registry.dispatch(QUEST_OPEN, params, None)[1]["succeeded"])
        self.assertEqual(calls, [(params, session)])
