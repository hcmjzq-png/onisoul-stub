"""Patrol compiler and bounded media compatibility, without a game instance."""
from contextlib import contextmanager
from copy import deepcopy
import json
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import xml.etree.ElementTree as ET

from app.business.combat_rules import Fighter
from tools.build_patrol_story import ROLES, compile_chapter, key, refresh_script
from tools.native_story_battle import NativeStoryBattle
from tools.port_ps3_battle_scene import adapt_managed


class PatrolCompilerTest(TestCase):
    def test_zero_mp_control_flow_blocks_after_one_dialog_in_all_auto_modes(self):
        config = json.loads((Path(__file__).resolve().parents[1]/"config/patrol-story.json").read_bytes())
        actors = {role: "cch_"+role for role in ROLES.values() if role != "player"}
        for chapter in config["chapters"]:
            name, xml, *_ = compile_chapter(chapter, actors, set(actors.values()), "qbg_fixture")
            instructions = list(ET.fromstring(xml).find(name))
            labels = {node.get("id"): i for i, node in enumerate(instructions) if node.tag == "label"}
            for mode in ("manual", "simple", "full"):
                with self.subTest(chapter=name, mode=mode):
                    pc, clicks, auto = labels["explore"], int(mode == "manual"), mode != "manual"
                    dialogs, stops, waits, steps, valid = 0, 0, 0, 0, False
                    visited = set()
                    # Interpret the actual generated XML, cutting only on the
                    # native fresh-input wait. Do not rely on CanStep itself
                    # clearing auto, or on a dialog consuming another click.
                    while True:
                        state = (pc, clicks, auto)
                        self.assertNotIn(state, visited, "unblocked zero-MP cycle")
                        visited.add(state)
                        node = instructions[pc]
                        if node.tag == "goto":
                            pc = labels[node.findtext("id")]
                            continue
                        if node.tag == "if":
                            self.assertEqual(node.find("eq/call").get("id"), "quest_localCanStep")
                            self.assertEqual(node.findtext("eq/integer"), "0")
                            pc = labels[node.findtext("goto/id")]
                            continue
                        command = node if node.tag == "call" else node.find("call")
                        if command is not None:
                            action = command.get("id")
                            if action == "quest_QuestButtonWait":
                                waits += 1
                                if not auto and not clicks:
                                    break
                                clicks = 0
                            elif action == "quest_localStopAuto":
                                auto = False
                                stops += 1
                            elif action == "quest_checkQuestActionPoint":
                                self.assertFalse(auto, "full-auto must not consume a potion")
                                dialogs += 1
                            elif action == "quest_stepNext":
                                steps += 1
                            elif action == "quest_setValidButtons":
                                valid = command.findtext("value_list/boolean") == "true"
                        pc += 1
                    self.assertEqual((dialogs, stops, waits, steps), (1, 1, 2, 0))
                    self.assertFalse(auto)
                    self.assertTrue(valid, "back/select navigation must remain enabled")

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
                                 "quest_processQuestResult", "quest_playItemGainResult"} <= commands)
                # Native IEnumerator calls are sequential statements, so the
                # reward dialog closes before transitionQuestSelect can run.
                tail = [node for node in list(root.find(name))[-4:] if node.tag == "call"]
                self.assertEqual([(node.tag, node.get("id"), len(node)) for node in tail], [
                    ("call", "quest_processQuestResult", 0),
                    ("call", "quest_playItemGainResult", 0),
                    ("call", "quest_transitionQuestSelect", 0)])
                labels = [node.get("id") for node in root.iter("label")]
                self.assertEqual(len(labels), len(set(labels)))
                self.assertTrue({"explore", "resume", "battle", "post"} <= set(labels))
                self.assertEqual({node.get("id") for node in root.iter("message")}, set(messages))
                self.assertFalse(missing)
                self.assertNotIn(None, used)
                names.add(name)
        self.assertEqual(len(names), 20)

    def test_refresh_rebuilds_only_existing_selected_script_bundle(self):
        source = json.loads((Path(__file__).resolve().parents[1]/"config/patrol-story.json").read_text(encoding="utf-8"))
        with TemporaryDirectory() as directory:
            assets = Path(directory)
            (assets/"tables").mkdir()
            (assets/"tables/questCharacter.json").write_text('{"questCharacter": {}}', encoding="utf-8")
            (assets/"tables/quest_1_0001.json").write_text(
                '{"quest_1_0001": {"1_1_1": {"bgImage": "qbg_fixture", "stepCount": 15}}}', encoding="utf-8")
            target = assets/"patrol-first-two/stq"/key("stq1_patrol0101")
            target.parent.mkdir(parents=True)
            target.write_bytes(b"old-script")
            other = target.with_name(key("stq1_patrol0102"))
            other.write_bytes(b"other-script")
            app = assets/"patrol-first-two/app.unity3d"
            app.write_bytes(b"client")
            before = {path.relative_to(assets): path.read_bytes() for path in assets.rglob("*") if path.is_file()}
            with patch("tools.build_patrol_story.bundle", return_value=b"new-script") as rebuild:
                self.assertEqual(refresh_script(assets, source, "stq1_patrol0101_01"), target)
            template, name, xml, messages = rebuild.call_args.args
            self.assertEqual((template, name), (target, "stq1_patrol0101_01"))
            commands = [node.get("id") for node in ET.fromstring(xml).find(name) if node.tag == "call"][-3:]
            self.assertEqual(commands, ["quest_processQuestResult", "quest_playItemGainResult", "quest_transitionQuestSelect"])
            self.assertTrue(messages)
            after = {path.relative_to(assets): path.read_bytes() for path in assets.rglob("*") if path.is_file()}
            self.assertEqual(after, before | {target.relative_to(assets): b"new-script"})
            for script in ("../other", "stq1_patrol0103_01"):
                with self.subTest(script=script), self.assertRaises(ValueError):
                    refresh_script(assets, source, script)

    def test_failed_bundle_validation_preserves_installed_script(self):
        source = dict(chapters=[dict(episode=1, chapter=1)])
        with TemporaryDirectory() as directory:
            assets = Path(directory)
            target = assets/"patrol-first-two/stq"/key("stq1_patrol0101")
            target.parent.mkdir(parents=True)
            target.write_bytes(b"old-script")
            with patch("tools.build_patrol_story.actor_images", return_value={}), patch(
                    "pathlib.Path.read_text", return_value='{"quest_1_0001": {"1_1_1": {"bgImage": "bg", "stepCount": 15}}}'), patch(
                    "tools.build_patrol_story.compile_chapter", return_value=("name", "xml", {}, set(), set())), patch(
                    "tools.build_patrol_story.bundle", side_effect=ValueError("invalid template")):
                with self.assertRaisesRegex(ValueError, "invalid template"):
                    refresh_script(assets, source, "stq1_patrol0101_01")
            self.assertEqual(target.read_bytes(), b"old-script")

    def test_failed_refresh_write_or_replace_preserves_original_and_cleans_temporary(self):
        source = dict(chapters=[dict(episode=1, chapter=1)])
        for stage in ("write", "replace"):
            with self.subTest(stage=stage), TemporaryDirectory() as directory:
                assets = Path(directory)
                target = assets/"patrol-first-two/stq"/key("stq1_patrol0101")
                target.parent.mkdir(parents=True)
                target.write_bytes(b"old-script")

                @contextmanager
                def temporary_file(**kwargs):
                    with NamedTemporaryFile(**kwargs) as output:
                        write = output.write
                        def fail_write(blob):
                            write(blob[:3])
                            raise OSError("partial write")
                        with patch.object(output, "write", side_effect=fail_write if stage == "write" else write):
                            yield output

                def fail_replace(temporary, destination):
                    self.assertEqual(Path(temporary).parent, target.parent)
                    self.assertEqual(Path(temporary).read_bytes(), b"new-script")
                    self.assertEqual(destination, target)
                    self.assertEqual(target.read_bytes(), b"old-script")
                    raise OSError("replace failed")

                with patch("tools.build_patrol_story.actor_images", return_value={}), patch(
                        "pathlib.Path.read_text", return_value='{"quest_1_0001": {"1_1_1": {"bgImage": "bg", "stepCount": 15}}}'), patch(
                        "tools.build_patrol_story.compile_chapter", return_value=("name", "xml", {}, set(), set())), patch(
                        "tools.build_patrol_story.bundle", return_value=b"new-script"), patch(
                        "tools.build_patrol_story.NamedTemporaryFile", side_effect=temporary_file), patch(
                        "tools.build_patrol_story.os.replace", side_effect=fail_replace) as replace:
                    with self.assertRaisesRegex(OSError, "partial write" if stage == "write" else "replace failed"):
                        refresh_script(assets, source, "stq1_patrol0101_01")
                    self.assertEqual(replace.call_count, int(stage == "replace"))
                self.assertEqual(target.read_bytes(), b"old-script")
                self.assertEqual(list(target.parent.iterdir()), [target])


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
