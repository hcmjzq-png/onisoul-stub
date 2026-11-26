"""Patrol compiler and bounded media compatibility, without a game instance."""
from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch
import xml.etree.ElementTree as ET

from app.business.combat_rules import Fighter
from tools.build_patrol_story import ROLES, compile_chapter
from tools.native_story_battle import NativeStoryBattle
from tools.port_ps3_battle_scene import adapt_managed


class PatrolCompilerTest(TestCase):
    def test_all_twenty_sections_compile_with_owned_step_and_battle_resume_commands(self):
        config = json.loads((Path(__file__).resolve().parents[1] / "config/patrol-story.json").read_text(encoding="utf-8"))
        actors = {role: "cch_" + role for role in ROLES.values() if role != "player"}
        names = set()
        for chapter in config["chapters"]:
            name, xml, messages, used, missing = compile_chapter(chapter, actors, set(actors.values()), "qbg_fixture")
            with self.subTest(chapter=name):
                root = ET.fromstring(xml)
                commands = {node.get("id") for node in root.iter("call")}
                self.assertTrue({"quest_localCurrentStep", "quest_stepNext", "quest_transitionBattle",
                                 "quest_processQuestResult"} <= commands)
                labels = [node.get("id") for node in root.iter("label")]
                self.assertEqual(len(labels), len(set(labels)))
                self.assertTrue({"explore", "resume", "battle", "post"} <= set(labels))
                self.assertEqual({node.get("id") for node in root.iter("message")}, set(messages))
                self.assertFalse(missing)
                self.assertNotIn(None, used)
                names.add(name)
        self.assertEqual(len(names), 20)


class NativePatrolReplayTest(TestCase):
    def test_patrol_resolver_produces_deterministic_feed_without_touching_player_or_tutorial_settlement(self):
        player = {"entity": {"country": "country01", "username": "fixture", "level": 1}}
        inputs = {"ownerId": "owner", "formation": [{"position": 0, "characterId": "1"}],
                  "encounter": {"monsterId": "boss", "monster": {"name": "boss_label", "maxHp": 100,
                                                                      "voice": "none"}}}
        resolver = NativeStoryBattle(None, {"monsterMessage": {"boss_label": {"tw": "Fixture"}}})
        before = deepcopy(player)

        def formation(_):
            fighter = Fighter("attacker", "1st", {"atk": 300, "def": 100, "int": 20}, "human")
            return [fighter], {"1st": {"atk": 300, "def": 100, "int": 20}}

        with patch("tools.native_story_battle.QuestBattleFormation.formation", side_effect=formation), \
                patch.object(resolver, "settle_tutorial_win", side_effect=AssertionError("normal settlement called")):
            first = resolver.resolve_tutorial(player, inputs, "oni", {}, {"createdAt": 1, "combatSeed": "fixture"})
            second = resolver.resolve_tutorial(player, inputs, "oni", {}, {"createdAt": 1, "combatSeed": "fixture"})
        self.assertEqual(first, second)
        self.assertEqual(player, before)
        hits, hp, feed = first
        self.assertLessEqual(hp, 0)
        self.assertEqual(len(hits), 1)
        self.assertEqual(feed["log"]["winner"], "attacker")
        self.assertEqual(feed["result"]["payment"], {})
        self.assertEqual(list(feed["process"].values())[-1]["event"], "endBattle")


class ManagedSceneCompatibilityTest(TestCase):
    def test_known_raid_field_omission_does_not_apply_to_other_scenes(self):
        source = [("keep", "int"), ("attackLevelButtonRoot_", "pointer")]
        target = source[:1]
        data = {"keep": 4, "attackLevelButtonRoot_": {"m_PathID": 1}}
        original = deepcopy(data)
        with self.assertRaises(ValueError):
            adapt_managed("scene", "RaidBossScene", data, source, target, None)
        self.assertEqual(data, original)
        adapt_managed("raid-scene", "RaidBossScene", data, source, target, None)
        self.assertEqual(data, {"keep": 4})

    def test_sprite_text_compatibility_and_async_defaults_are_bounded_and_copied(self):
        data = {"keep": 4, "endlineWhiteSpace": False}
        adapt_managed("scene", "SpriteText", data, [("keep", "int"), ("endlineWhiteSpace", "bool")], [("keep", "int")], None)
        self.assertEqual(data, {"keep": 4})
        defaults = {"target": {"m_PathID": 0, "m_FileID": 0}}
        data = {}
        adapt_managed("raid-prefabs", "AsyncLoadSprite", data, [], [("target", "pointer")], defaults)
        data["target"]["m_PathID"] = 1
        self.assertEqual(defaults["target"]["m_PathID"], 0)
        with self.assertRaises(ValueError):
            adapt_managed("prefabs", "AsyncLoadSprite", {}, [], [("target", "pointer")], defaults)
