from tests.test_audit_batch1_errors_missions import failure_message
import json
import os
import unittest
from unittest.mock import Mock, patch

from app.business.local_compat.local_quest_menu import LocalQuestMenu, register_closed_mode_open_quest
from app.business.registry import Registry
from app.main import build_registry
from tests import test_research331_b_story as story_fixture
from tests import test_story_quest_mvp as mvp_fixture
from tools.native_story_preview import NativeStoryPreview


class LocalQuestMenuTest(unittest.TestCase):
    def setUp(self):
        self.story = story_fixture.StoryPrefixTest()
        self.story.setUp()
        self.session = self.story.session
        table_patch = patch.object(LocalQuestMenu, "table", side_effect=self.story.events.table)
        table_patch.start()
        self.addCleanup(table_patch.stop)

    def registry(self, menu_type=LocalQuestMenu):
        with patch("app.main.GameplayService", return_value=self.story.service):
            registry = build_registry()
        if menu_type is not None:
            menu_type(self.story.service).register(registry)
        return registry

    def test_closed_activity_checks_do_not_block_menu_or_touch_save(self):
        registry = self.registry()
        before = self.story.saved()
        for kind in ("random", "random2", "event", "event2", "event3"):
            with self.subTest(kind=kind):
                params = {"questType": kind}
                if kind.startswith("event"):
                    status, body = registry.dispatch("quest/openQuest", params, self.session)
                    self.assertEqual(status, 200)
                    self.assertEqual({k: v for k, v in body.items() if k != "now"}, {
                        "succeeded": True, "questType": kind, "questIds": {}, "addWork": False,
                    })
                self.assertEqual(registry.dispatch("quest/getQuestCompleteFlags", params, self.session), (200, {}))
        self.assertEqual(self.story.saved(), before)

    def test_read_then_open_story_with_original_chapter_and_no_grants(self):
        registry = self.registry()
        before = self.story.saved()
        params = {"questType": "story", "questId": 0, "chapterId": 1}

        def query(name, params=params):
            status, body = registry.dispatch("quest/" + name, params, self.session)
            self.assertEqual(status, 200)
            self.assertNotIn("errorReason", body)
            return body

        start = {"quest": 0, "chapter": 1, "area": 1, "step": 0}
        self.assertEqual(query("getQuestProgress", {}), {"story": {"last": start, "current": start}})
        self.assertEqual(query("getQuestCompleteFlags"), {"quest_1_0000": {f"chapter{i}": 0 for i in range(1, 6)}})
        self.assertEqual(self.story.saved(), before)
        self.assertTrue(query("openQuest")["addWork"])
        self.assertEqual(query("getChapterData")["area1"]["maxStep"], 10)
        self.assertIs(query("getQuestRewardOpenFlags")["chapter1"], False)
        self.assertFalse(query("openQuest")["addWork"])
        after = self.story.saved()
        self.assertEqual({k: v for k, v in after.items() if k != "adventureV1"}, before)
        self.assertEqual(after["adventureV1"]["storyLifecycle"]["events"], {})
        _, step = registry.dispatch("quest/executeQuestEx", params, self.session)
        self.assertIn("no stub response", failure_message(self, step))
        self.assertEqual(self.story.saved(), after)

    def test_other_types_keep_failure_and_normal_story_requires_unlock(self):
        local = self.registry()
        status, body = local.dispatch("quest/openQuest", {"questType": "event"}, None)
        self.assertEqual(status, 200)
        self.assertFalse(body["succeeded"])
        self.assertEqual(body["errorReason"], "authentication required")
        cases = [(local, kind) for kind in ("random", "random2", "event4", [])]
        for registry, kind in cases:
            with self.subTest(kind=kind):
                status, body = registry.dispatch("quest/openQuest", {"questType": kind}, self.session)
                self.assertEqual(status, 200)
                self.assertFalse(body["succeeded"])
                self.assertIn("no stub response", body["errorReason"])
        body = self.registry(None).dispatch("quest/openQuest", {"questType": "story"}, self.session)[1]
        self.assertFalse(body["succeeded"])
        self.assertIn("unlock prerequisites", failure_message(self, body))

    def test_preview_projects_unplayed_areas_and_keeps_saved_tutorial(self):
        self.story.open()
        self.story.advance(5)
        before = self.story.saved()
        index = self.story.catalog.load("quest_1_index")
        self.story.overrides["quest_1_index"] = {
            "0_1": index["0_1"],
            "1_2": {"questNo": 1, "chapterNo": 2, "enable": True, "clientEnable": True,
                    "areaCount": 2, "areaStep1": 15, "areaStep2": 12},
            "2_1": {"questNo": 2, "chapterNo": 1, "enable": True, "clientEnable": False},
        }
        self.story.overrides["quest_1_0001"] = {"2_1_1": {"item1": "item08_0102702"}, "2_2_1": {"item1": "none"}}
        registry = self.registry(NativeStoryPreview)

        def query(name, **params):
            return registry.dispatch("quest/" + name, {"questType": "story", **params}, self.session)[1]

        flags = query("getQuestCompleteFlags")
        self.assertEqual(set(flags), {"quest_1_0000", "quest_1_0001"})
        self.assertFalse(any(flags["quest_1_0001"].values()))
        tutorial = query("getChapterData", questId=0, chapterId=1)["area1"]
        self.assertEqual((tutorial["step"], tutorial["item2"]["open"]), (5, 1))
        preview = query("getChapterData", questId=1, chapterId=2)
        self.assertEqual((preview["area1"]["maxStep"], preview["area2"]["maxStep"]), (15, 12))
        self.assertEqual(preview["area1"]["item1"], {"open": 0})
        self.assertNotIn("item1", preview["area2"])
        self.assertFalse(query("getChapterData", questId=2, chapterId=1)["succeeded"])
        self.assertIn("integer parameter required", failure_message(self, query("executeQuestEx", questId=1, chapterId=2)))
        self.assertEqual(self.story.saved(), before)


class ClosedModeMenuRegistryTest(unittest.TestCase):
    def setUp(self):
        self.story = mvp_fixture.StoryMvpTests()
        self.story.setUp()
        self.service, self.session = self.story.service, self.story.session

    def registry(self, role):
        self.enterContext(patch.dict(os.environ, dict(ONI_ENVIRONMENT=role, ONI_INSTANCE_ID="menu-fixture",
                                                      ONI_BUILD_ID="test")))
        with patch("app.main.GameplayService", return_value=self.service), patch(
                "app.business.local_compat.local_quest_debug.enabled", return_value=False):
            return build_registry()

    def snapshot(self):
        return json.dumps(self.story.states.rows, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def test_new_player_city_snapshots_do_not_unlock_ordinary_story(self):
        fresh, _ = self.service._issue_login("fresh-city-snapshot")
        self.assertTrue(self.service.create_player(dict(username="fresh-city", countryId="country01",
            navigatorId="navi8000101", colorIndex="color1"), fresh)["succeeded"])
        with patch("app.state.atomic", self.story.atomic):
            registry = self.registry("local-test")

        before = self.snapshot()
        self.assertEqual(self.story.states.load(fresh["playerId"])["missions"], {"0": "C"})
        calls = [("getQuestProgress", {"token": "fixture"}),
                 ("getQuestCompleteFlags", {"token": "fixture", "questType": "story"})]
        for name, params in calls:
            with self.subTest(name=name):
                api = "quest/" + name
                self.assertEqual(registry.dispatch(api, params, fresh), (200, {}))
                self.assertIn("authentication", registry.dispatch(api, params, None)[1]["errorReason"])
                status, explicit = registry.dispatch(api, dict(params, questType="story", questId=1), fresh)
                self.assertEqual(status, 200)
                self.assertIn("unlock", explicit["errorReason"])

        for name, params in [("openQuest", {"questType": "story"}),
                             ("executeQuestEx", dict(mvp_fixture.PARAMS, expectedStep=0, operationId="a" * 32))]:
            with self.subTest(name=name):
                status, body = registry.dispatch("quest/" + name, params, fresh)
                self.assertEqual(status, 200)
                self.assertIn("unlock", failure_message(self, body))

        status, progress = registry.dispatch("quest/getQuestProgress", calls[0][1], self.session)
        self.assertEqual(status, 200)
        self.assertEqual(progress["story"]["current"], dict(quest=1, chapter=1, area=1, step=0))
        self.assertIn("random", progress)
        status, flags = registry.dispatch("quest/getQuestCompleteFlags", calls[1][1], self.session)
        self.assertEqual(status, 200)
        self.assertEqual(flags[mvp_fixture.QUEST], {f"chapter{i}": 0 for i in range(1, 6)})
        self.assertEqual(self.snapshot(), before)

    def test_real_menu_sequence_is_read_only_in_local_and_cloud_registry(self):
        for role in ("local-test", "cloud", ""):
            with self.subTest(role=role):
                registry = self.registry(role)
                before = self.snapshot()
                calls = [("getQuestProgress", {}),
                         ("getQuestCompleteFlags", {"questType": "story"}),
                         ("getQuestRewardOpenFlags", {"questType": "story", "questId": 1}),
                         ("getChapterData", {"questType": "story", "questId": 1, "chapterId": 1})]
                calls += [("openQuest", {"questType": kind})
                          for kind in ("event2", "event", "event3", "random", "random2")]
                with patch.object(self.service, "save_state") as save, patch(
                        "app.state.atomic") as atomic, patch("app.db._connect", side_effect=AssertionError("DB access")):
                    for name, params in calls:
                        status, body = registry.dispatch("quest/" + name, params, self.session)
                        self.assertEqual(status, 200, body)
                        self.assertNotIn("errorReason", body, body)
                        if name == "openQuest":
                            quest_ids = ({f"quest_2_{quest:04}": {} for quest in range(1, 6)}
                                         if params["questType"] == "random" else {})
                            self.assertEqual(body, dict(succeeded=True, now=body["now"],
                                questType=params["questType"], questIds=quest_ids, addWork=False))
                            self.assertIs(type(body["now"]), float)
                            self.assertIs(body["succeeded"], True)
                            self.assertIs(body["addWork"], False)
                        self.assertEqual(self.snapshot(), before)
                    save.assert_not_called()
                    atomic.assert_not_called()

    def test_closed_probes_require_login_and_never_load_player_or_database(self):
        for role in ("local-test", "cloud", ""):
            registry = self.registry(role)
            with patch.object(self.service, "load_state") as load, patch.object(
                    self.service, "save_state") as save, patch("app.state.atomic") as atomic, patch(
                    "app.db._connect", side_effect=AssertionError("DB access")):
                for kind in ("event", "event2", "event3", "random", "random2"):
                    for session in (None, {}, {"playerId": ""}, self.session):
                        with self.subTest(role=role, kind=kind, logged_in=bool(session and session.get("playerId"))):
                            status, body = registry.dispatch("quest/openQuest", {"questType": kind}, session)
                            self.assertEqual(status, 200)
                            if session and session.get("playerId"):
                                self.assertIs(body["succeeded"], True)
                                self.assertNotIn("errorReason", body)
                            else:
                                self.assertIs(body["succeeded"], False)
                                self.assertEqual(body["errorReason"], "authentication required")
                load.assert_not_called()
                save.assert_not_called()
                atomic.assert_not_called()

    def test_unknown_or_write_shaped_requests_keep_original_rejection(self):
        registry = self.registry("cloud")
        before = self.snapshot()
        cases = [{"questType": kind} for kind in ("unknown", "", None, [], "event4")] + [{}]
        cases += [{"questType": kind, **extra} for kind in ("event", "random")
                  for extra in ({"operationId": "a" * 32}, {"addWork": True}, {"questId": 1})]
        for params in cases:
            with self.subTest(params=params):
                status, body = registry.dispatch("quest/openQuest", params, self.session)
                self.assertEqual(status, 200)
                self.assertIs(body["succeeded"], False)
                self.assertIn("no stub response", body["errorReason"])
        self.assertEqual(self.snapshot(), before)

    def test_wrapper_changes_only_open_and_delegates_original_objects(self):
        registry = Registry()
        previous = Mock(return_value={"previous": True})
        for api in ("quest/openQuest", "quest/getChapterData", "quest/getQuestProgress",
                    "quest/getQuestCompleteFlags", "quest/getQuestRewardOpenFlags"):
            registry.register(api, previous)
        before = dict(registry._handlers)
        register_closed_mode_open_quest(registry, self.service)
        self.assertEqual({api for api in before if before[api] is not registry._handlers[api]}, {"quest/openQuest"})
        for params in ({"questType": "story"}, {"questType": "unknown"}, {},
                       {"questType": "event", "operationId": "a" * 32}):
            status, body = registry.dispatch("quest/openQuest", params, self.session)
            self.assertEqual(status, 200)
            self.assertIs(body, previous.return_value)
            self.assertIs(previous.call_args.args[0], params)
            self.assertIs(previous.call_args.args[1], self.session)
        registry.dispatch("quest/openQuest", {"questType": "random2", "token": "fixture"}, self.session)
        self.assertEqual(previous.call_count, 4)
