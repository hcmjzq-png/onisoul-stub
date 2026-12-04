from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app.business.adventure_events import AdventureEvents
from app.business.gameplay import GameplayService
from app.business.card_issuance import CARD_ISSUANCE
from app.business.local_compat.local_card_skills import COMMON_POOL, ENABLE_FILE, LEGACY_MARKER, LocalCardSkills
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
        generation = json.loads((FIXTURES / "character_skill_generation.json").read_text(encoding="utf8"))
        generation["skill"].update(dict.fromkeys(COMMON_POOL, {}))
        self.enterContext(patch.object(catalog, "load", side_effect=lambda name:
            generation[name] if name in ("skill", "skillMessage.json", "skillRefreshG2", "skillRefreshG4", "skillRefreshG6")
            else load(name)))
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
        for card in first.values():
            self.assertEqual({slot: skill["learning"] for slot, skill in card["skills"].items()}, {"0": 2, "1": 4, "2": 6})
            self.assertTrue(all(skill["visible"] and skill["level"] == 1 and skill["exp"] == 0
                                for skill in card["skills"].values()))
        with patch("app.business.character_skill_policy.choice", side_effect=AssertionError("rolled again")):
            restarted = self.service().register(Registry())
            self.create(restarted)
            self.assertEqual(self.read_cards(restarted), first)
        self.assertEqual(self.states.load(self.player_id)["characters"], persisted)

    def test_legacy_backfill_preserves_existing_skills_and_runs_once(self):
        self.identity.return_value = {"environment": "cloud"}
        registry = self.service().register(Registry())
        self.create(registry)
        old = self.states.load(self.player_id)
        for card in old["characters"].values():
            card["skills"] = {}  # Historical pre-policy save, not a new card.
            card.pop(CARD_ISSUANCE, None)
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
        with patch("app.business.local_compat.local_card_skills.choice", side_effect=AssertionError("rolled again")):
            self.assertEqual(self.read_cards(self.service().register(Registry())), cards)

    def test_new_tutorial_rewards_use_shared_presets_instead_of_legacy_marker_pool(self):
        service = self.service()
        catalog = TableCatalog(FIXTURES / "research331" / "b-adventure")
        events = AdventureEvents(service)
        events.table = catalog.load
        player = service._create_player(self.player_id)
        limited = COMMON_POOL[0]
        source = ("tutorial-reward", REWARD_ID, REWARD_ITEM)
        with patch.dict("app.business.local_compat.local_card_skills.LIMITED_POOLS", {source: (limited,)}), patch(
            "app.business.local_compat.local_card_skills.choice", side_effect=AssertionError("legacy pool used for new card")
        ):
            grants = events.grant_direct(player, {REWARD_ITEM: 1}, reward_id=REWARD_ID)
            reward_card = player["characters"][grants[REWARD_ITEM]["characterId"]]
            self.assertEqual({slot: row["learning"] for slot, row in reward_card["skills"].items()},
                             {"0": 2, "1": 4, "2": 6})
            self.assertNotIn(limited, {row["id"] for row in reward_card["skills"].values()})
        with patch.dict("app.business.local_compat.local_card_skills.LIMITED_POOLS", {source: (limited,)}), patch(
            "app.business.local_compat.local_card_skills.choice", side_effect=lambda candidates: candidates[-1]
        ) as choose:
            policy = LocalCardSkills(dict.fromkeys(COMMON_POOL))
            self.assertEqual(policy.roll(source)["1"]["id"], limited)
            for other in (("tutorial-reward", REWARD_ID, "other-item"), ("starter", "country01", REWARD_ITEM), ()):
                self.assertNotEqual(policy.roll(other)["1"]["id"], limited)
                self.assertNotIn(limited, choose.call_args.args[0])

    def test_default_without_marker_assigns_three_presets_without_legacy_backfill(self):
        (Path(paths.DATA_DIR) / ENABLE_FILE).unlink()
        registry = self.service().register(Registry())
        self.create(registry)
        self.assertTrue(all(slot["id"] != "empty" for card in self.read_cards(registry).values()
                            for slot in card["skills"].values()))
        self.assertTrue(all(len(card["skills"]) == 3 for card in self.states.load(self.player_id)["characters"].values()))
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
