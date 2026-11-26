from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app.business.adventure_events import AdventureEvents
from app.business.gameplay import GameplayService
from app.business.local_card_skills import COMMON_POOL, ENABLE_FILE, LEGACY_MARKER, LocalCardSkills
from app.business.registry import Registry
from app import paths
from app.tables import TableCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState


FIXTURES = Path(__file__).parent / "fixtures"
REWARD_ID = "quest_1_0000_03_002"
REWARD_ITEM = "item01_0032401"


class LocalCardSkillsTest(TestCase):
    def setUp(self):
        self.states, self.sessions = MemoryState(), MemorySessions()
        self.session = self.sessions.issue("local-test-skills")
        self.player_id = self.session["playerId"]
        temporary = self.enterContext(TemporaryDirectory())
        (Path(temporary) / ENABLE_FILE).touch()
        self.enterContext(patch("app.paths.DATA_DIR", temporary))
        self.identity = self.enterContext(patch("app.environment.identity",
                                               return_value={"environment": "local-test"}))

    def service(self):
        catalog = TableCatalog(FIXTURES / "gameplay" / "tables")
        load = catalog.load
        self.enterContext(patch.object(catalog, "load", side_effect=lambda name:
            dict.fromkeys(COMMON_POOL) if name == "skill" else load(name)))
        return GameplayService(catalog=catalog, load_state=self.states.load,
                               save_state=self.states.save, session_store=self.sessions)

    def create(self, registry):
        status, result = registry.dispatch("auth/createPlayer", {
            "username": "skill-test", "countryId": "country01",
            "navigatorId": "navi8000101", "colorIndex": "color1",
        }, self.session)
        self.assertEqual(status, 200)
        self.assertTrue(result["succeeded"])

    def read_cards(self, registry):
        status, cards = registry.dispatch("common/getCharacters", {}, self.session)
        self.assertEqual(status, 200)
        self.assertTrue(cards)
        return cards

    def test_starter_grant_is_saved_and_create_retry_does_not_roll_again(self):
        registry = self.service().register(Registry())
        self.create(registry)
        first = self.read_cards(registry)
        persisted = deepcopy(self.states.load(self.player_id)["characters"])
        self.assertEqual({card["skills"]["1"]["id"] for card in first.values()} - set(COMMON_POOL), set())
        for card in first.values():
            skill = card["skills"]["1"]
            self.assertEqual(skill, dict(id=skill["id"], learning=2, level=1, exp=0, visible=True))
        with patch("app.business.local_card_skills.choice", side_effect=AssertionError("rolled again")):
            restarted = self.service().register(Registry())
            self.create(restarted)
            self.assertEqual(self.read_cards(restarted), first)
        self.assertEqual(self.states.load(self.player_id)["characters"], persisted)

    def test_legacy_backfill_preserves_existing_skills_and_runs_once(self):
        self.identity.return_value = {"environment": "cloud"}
        registry = self.service().register(Registry())
        self.create(registry)
        old = self.states.load(self.player_id)
        self.assertTrue(all(card["skills"] == {} for card in old["characters"].values()))
        self.assertNotIn(LEGACY_MARKER, old)
        old["storedCharacters"] = {"100": deepcopy(old["characters"]["1"])}
        existing = {"2": dict(id=COMMON_POOL[0], learning=4, level=3, exp=17, visible=False)}
        old["characters"]["1"]["skills"] = existing
        self.states.save(old, self.player_id)

        self.identity.return_value = {"environment": "local-test"}
        registry = self.service().register(Registry())
        cards = self.read_cards(registry)
        migrated = self.states.load(self.player_id)
        self.assertEqual(cards["1"]["skills"]["2"], existing["2"])
        self.assertEqual(migrated["characters"]["1"]["skills"], existing)
        self.assertTrue(all(any(slot["id"] != "empty" for slot in card["skills"].values()) for card in cards.values()))
        self.assertIn(migrated["storedCharacters"]["100"]["skills"]["1"]["id"], COMMON_POOL)
        self.assertEqual(migrated["storedCharacters"]["100"]["skills"]["1"]["learning"], 2)
        self.assertTrue(migrated[LEGACY_MARKER])
        with patch("app.business.local_card_skills.choice", side_effect=AssertionError("rolled again")):
            self.assertEqual(self.read_cards(self.service().register(Registry())), cards)

    def test_reward_pool_is_scoped_to_exact_reward_and_item(self):
        service = self.service()
        catalog = TableCatalog(FIXTURES / "research331" / "b-adventure")
        events = AdventureEvents(service)
        events.table = catalog.load
        player = service._create_player(self.player_id)
        limited = COMMON_POOL[0]
        source = ("tutorial-reward", REWARD_ID, REWARD_ITEM)
        with patch.dict("app.business.local_card_skills.LIMITED_POOLS", {source: (limited,)}), patch(
            "app.business.local_card_skills.choice", side_effect=lambda candidates: candidates[-1]
        ) as choose:
            grants = events.grant_direct(player, {REWARD_ITEM: 1}, reward_id=REWARD_ID)
            reward_card = player["characters"][grants[REWARD_ITEM]["characterId"]]
            self.assertEqual(reward_card["skills"]["1"]["id"], limited)
            self.assertIn(limited, choose.call_args.args[0])
            policy = LocalCardSkills(dict.fromkeys(COMMON_POOL))
            for other in (("tutorial-reward", REWARD_ID, "other-item"), ("starter", "country01", REWARD_ITEM), ()):
                self.assertNotEqual(policy.roll(other)["1"]["id"], limited)
                self.assertNotIn(limited, choose.call_args.args[0])

    def test_default_without_marker_neither_assigns_nor_backfills(self):
        (Path(paths.DATA_DIR) / ENABLE_FILE).unlink()
        registry = self.service().register(Registry())
        self.create(registry)
        self.assertTrue(all(slot["id"] == "empty" for card in self.read_cards(registry).values()
                            for slot in card["skills"].values()))
        self.assertTrue(all(card["skills"] == {} for card in self.states.load(self.player_id)["characters"].values()))
        self.assertNotIn(LEGACY_MARKER, self.states.load(self.player_id))

    def test_cloud_and_unlabelled_profiles_ignore_marker_even_when_present(self):
        for role in ({"environment": "cloud"}, {}):
            with self.subTest(role=role):
                self.identity.return_value = role
                service = self.service()
                self.assertEqual(service.initial_card_skills("starter", "country01", "item"), {})
                self.assertIsNone(service._local_card_skills)

    def test_missing_skill_definitions_do_not_mark_unfilled_legacy_cards_complete(self):
        player = {"characters": {"1": {"baseId": "base", "skills": {}}}}
        LocalCardSkills({"unrelated": {}}).backfill(player)
        self.assertEqual(player["characters"]["1"]["skills"], {})
        self.assertNotIn(LEGACY_MARKER, player)
