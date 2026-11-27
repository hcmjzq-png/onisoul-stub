"""Verify integrated quest failure gates through normal registration."""
import unittest
from unittest.mock import patch

from app.business.adventure_events import AdventureEvents
from app.business.registry import Registry
from app.business.placeholders import BLOCKED_WRITES
from app.main import build_registry
from tests import test_research331_b_story as story_tests


class IntegrationPatchTest(unittest.TestCase):
    def test_unsafe_writes_are_blocked_or_require_authentication_when_mounted(self):
        registry = build_registry()
        writes = [api for api in BLOCKED_WRITES if api.startswith(("quest/", "battle/", "giganticRaidBoss/"))]
        for api in writes:
            if api in ("battle/executeBattle", "battle/removeRaidBossWork", "battle/sendRescueRequest",
                       "giganticRaidBoss/entryGiganticRaidBoss", "giganticRaidBoss/getGiganticRaidBossBattleResult"):
                self.assertNotEqual(registry._handlers[api].__module__, "app.business.placeholders")
                params = {"battleInformation": {"battleType": "RAIDBOSS_BATTLE"}} if api == "battle/executeBattle" else {}
                with patch("app.db._connect", side_effect=AssertionError("unauthenticated DB access")) as connect:
                    status, body = registry.dispatch(api, params, None)
                connect.assert_not_called()
                self.assertEqual(status, 200)
                self.assertEqual(body["errorReason"], "authentication required")
                continue
            if api in {"quest/openQuest", "quest/executeQuestEx", "quest/checkCompleteQuestEx"}:
                self.assertNotEqual(registry._handlers[api].__module__, "app.business.placeholders")
                params = dict(questType="story", questId=1, chapterId=1, areaId=1)
                with patch("app.db._connect", side_effect=AssertionError("unauthenticated DB access")) as connect:
                    status, body = registry.dispatch(api, params, None)
                connect.assert_not_called()
                self.assertEqual(status, 200)
                self.assertEqual(body["errorReason"], "authentication required")
                # Later story episodes are mounted too; authentication precedes
                # their player/table access just as it does for the first one.
                with patch("app.db._connect", side_effect=AssertionError("unauthenticated DB access")) as connect:
                    later = registry.dispatch(api, dict(params, questId=2), None)[1]
                connect.assert_not_called()
                self.assertEqual(later["errorReason"], "authentication required")
                # Unknown quest modes retain the compatibility refusal.
                self.assertIn("no stub response", registry.dispatch(api, dict(params, questType="unimplemented"), None)[1]["errorReason"])
                continue
            if api in {"quest/executeQuestEx2", "quest/openTreasureBox", "quest/useSoulToStep"}:
                self.assertNotEqual(registry._handlers[api].__module__, "app.business.placeholders")
                with patch("app.db._connect", side_effect=AssertionError("unauthenticated DB access")) as connect:
                    status, body = registry.dispatch(api, {"questType": "random"}, None)
                connect.assert_not_called()
                self.assertEqual(status, 200)
                self.assertEqual(body["errorReason"], "authentication required")
                continue
            status, body = registry.dispatch(api, {}, {"playerId": "unavailable"})
            self.assertEqual(status, 200)
            self.assertFalse(body["succeeded"])
            self.assertIn("no stub response", body["errorReason"])
            self.assertEqual(registry._handlers[api].__module__, "app.business.placeholders")

    def test_registration_whitelist_does_not_open_execution_or_other_groups(self):
        # Reuse setup, not synthetic adventure snapshots; nothing is pre-opened.
        scenario = story_tests.StoryPrefixTest()
        scenario.setUp()
        registry = Registry()
        AdventureEvents(scenario.service).register(registry, apis=frozenset({"quest/openQuest"}))
        self.assertEqual(registry.known(), {"quest/openQuest"})


if __name__ == "__main__":
    unittest.main()
