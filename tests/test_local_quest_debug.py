from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import auth
from app.business.local_quest_debug import (
    DEBUG_FRONT, FORCE_PROGRESS, NORMAL_CHAPTER, NORMAL_FLAGS, NORMAL_OPEN,
    PATROL_STATE, QUEST_FLAGS, QUEST_OPEN, SET_QUEST_STEP,
    advance_patrol_step, force_progress, project_front, register, revoke_front,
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
        flags = {"quest_1_0001": {"chapter1": 0.0, "chapter2": 0.0}}
        self.player[DEBUG_FRONT] = {"chapter": 2, "area": 3}
        registry.register(NORMAL_FLAGS, lambda forwarded, owner: flags if (forwarded, owner) == (params, session) else {})
        with patch("app.business.local_quest_debug.enabled", return_value=True), patch(
                "app.business.local_quest_debug.state.load", return_value=self.player), patch.object(
                self, "_guard", create=True, side_effect=lambda api, handler: handler):
            register(registry, self)
            self.assertEqual(registry.dispatch(NORMAL_FLAGS, params, session), (200, flags))
            self.assertEqual(registry.dispatch(QUEST_FLAGS, params, session),
                             (200, {"quest_1_0001": {"chapter1": 1.0, "chapter2": 0.0}}))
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

    def test_force_progress_only_persists_a_reversible_front(self):
        self.player["entity"] = {"created": True}
        original = deepcopy(self.player)
        game = SimpleNamespace(_player_id=lambda session: (session or {}).get("playerId"),
                               _failure=lambda api, message: {"succeeded": False, "message": message})

        @contextmanager
        def atomic(*, player_ids):
            self.assertEqual(player_ids, ("test",))
            yield SimpleNamespace(players={"test": self.player})

        valid = {"questType": "story", "questId": 1, "chapter": 2, "area": 3}
        session = {"playerId": "test"}
        with patch("app.business.local_quest_debug.enabled", return_value=True), patch(
                "app.business.local_quest_debug.state.atomic", atomic):
            self.assertIsNone(auth.check(FORCE_PROGRESS, session))
            self.assertFalse(auth.check(FORCE_PROGRESS, None)["succeeded"])
            for bad in ({"questType": "event"}, {"questId": True}, {"chapter": 3}, {"area": 11}):
                self.assertFalse(force_progress(game, {**valid, **bad}, session)["succeeded"])
            self.assertEqual(self.player, original)
            for _ in range(2):
                self.assertTrue(force_progress(game, valid, session)["succeeded"])
                self.assertEqual(self.player, {**original, DEBUG_FRONT: {"chapter": 2, "area": 3}})
            self.area["step"] = 3  # preserve exploration that uses the normal path
            revoke_front("test")
            original[PATROL_STATE]["areas"]["1_4"]["step"] = 3
            self.assertEqual(self.player, original)

    def test_reads_project_prerequisites_but_keep_target_progress_and_rewards(self):
        self.player[DEBUG_FRONT] = {"chapter": 2, "area": 3}
        self.player[PATROL_STATE]["areas"]["2_3"] = {"step": 7}
        flags = {"quest_1_0000": {"chapter1": 1.0}, "quest_1_0001": {"chapter1": 0.0, "chapter2": 0.0}}
        opened_flags = project_front(NORMAL_FLAGS, {"questType": "story"}, flags, self.player)
        self.assertEqual(opened_flags["quest_1_0000"], flags["quest_1_0000"])
        self.assertEqual(opened_flags["quest_1_0001"], {"chapter1": 1.0, "chapter2": 0.0})

        chapter = {"complete": 0.0, "clearCount": 0.0, "area1": {"step": 3.0, "complete": 0.0},
                   "area2": {"step": 0.0, "complete": 0.0, "item1": {"open": 0.0}},
                   "area3": {"step": 7.0, "complete": 0.0}}
        view = project_front(NORMAL_CHAPTER, {"questId": 1, "chapterId": 2}, chapter, self.player)
        self.assertEqual(view, {**chapter, "area1": {"step": 3.0, "complete": 1.0},
                                "area2": {**chapter["area2"], "complete": 1.0}})
        self.assertEqual(chapter["area1"]["complete"], 0.0)

        self.assertEqual(project_front(NORMAL_CHAPTER, {"questId": 1, "chapterId": 1}, chapter, self.player), chapter)
