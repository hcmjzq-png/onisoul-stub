"""Presentation flow, safe opt-in overlay and optional real-bundle readback."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from app.transport import patrol_assets
from app.transport.static import StaticFiles
from tools.build_patrol_story import ROOT, compile_chapter, load_story_source
from tools.build_story_presentation_assets import CONFIG, key, portrait_image, repack_audio, required_texture, review_destination
from tools.package_story_s22_s23_combo import merge_gate_paths
from tools.package_story_stage22 import BACKEND
from tools.port_ps3_quest_prefabs import ROOTS
from tools.sync_story_combo import require_merged
from tools.verify_story_combo import verify_presentation, zero_mp_trace


class PresentationScriptTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scripts = []
        for chapter in load_story_source()["chapters"]:
            actors = {sid: s["portrait"] for sid, s in chapter["_speakers"].items() if s["portrait"]}
            name, xml, messages, *_ = compile_chapter(chapter, actors, set(actors.values()), "qbg_fixture")
            seq = list(ET.fromstring(xml).find(name))
            cls.scripts.append((chapter, seq, messages))

    def block(self, seq, begin, end):
        labels = {n.get("id"): i for i, n in enumerate(seq) if n.tag == "label"}
        return seq[labels[begin]:labels[end]]

    def commands(self, nodes):
        return [n for node in nodes for n in node.iter("call")]

    def test_twenty_real_handle_transitions_and_sixty_shortage_paths(self):
        self.assertIn("eff1_100006_01", ROOTS)
        for chapter, seq, _ in self.scripts:
            with self.subTest(chapter=chapter["id"]):
                init = self.block(seq, "explore_init", "explore")
                assigns = {n.get("id"): n for n in init if n.tag == "assign"}
                self.assertEqual(assigns["exploreBG"].find("call").get("id"), "loadObject")
                self.assertEqual(assigns["exploreAvatar"].find("call").get("id"), "loadChara")
                calls = self.commands(init)
                self.assertEqual([n.get("id") for n in calls][-2:], ["game_playBGM", "quest_getBGMName"])
                step, = [n for n in self.commands(seq) if n.get("id") == "quest_stepNext"]
                self.assertEqual([(v.tag, v.text) for v in step.find("value_list")], [("var", "exploreBG"), ("var", "nextBG")])
                transition = next(i for i,n in enumerate(seq) if n is step)
                self.assertEqual(seq[transition-1].get("id"), "waitLoad")
                self.assertEqual(seq[transition+1].get("id"), "removeObject")
                self.assertEqual(seq[transition+2].findtext("var"), "nextBG")
                for mode in ("manual", "simple", "full"):
                    zero_mp_trace(seq, mode)

    def test_gain_has_voice_slide_named_visible_art_one_reward_and_visible_auto_hold(self):
        for _, seq, _ in self.scripts:
            gain = self.block(seq, "gained", "mob")
            calls = self.commands(gain)
            names = [n.get("id") for n in calls]
            self.assertEqual(names.count("quest_playItemGainDemo"), 1)
            self.assertLess(names.index("quest_playGetCharacterVoice"), names.index("quest_playItemGainDemo"))
            self.assertLess(names.index("waitLoad"), names.index("setVisible"))
            effect = next(n for n in calls if n.get("id") == "playEffect")
            self.assertEqual(effect.findtext("value_list/var[2]"), "SlideInR")
            title = next(n for n in calls if n.get("id") == "setSelectTitle")
            self.assertEqual(title.find("value_list/call").get("id"), "quest_getTargetName")
            wait = next(n for n in calls if n.get("id") == "waitSec")
            self.assertGreater(float(wait.findtext("value_list/float")), 0)
            self.assertLess(names.index("quest_playGetCharacterVoice"), calls.index(wait))
            self.assertLess(calls.index(wait), names.index("showSelectCommandSkip"))
            self.assertNotIn("quest_localStopAuto", names)
            self.assertEqual(gain[-1].findtext("id"), "explore")
            self.assertEqual(names[-1], "removeObject")

    def test_mob_native_manual_choices_bypass_modal_for_auto_and_pending_never_pays(self):
        for _, seq, _ in self.scripts:
            mob = self.block(seq, "mob", "raid_found")
            commands = self.commands(mob)
            self.assertEqual([n.findtext("value_list/string") for n in commands if n.get("id") == "addSelectCommand"],
                             ["直接获得战斗结果", "看战斗动画"])
            self.assertEqual(mob[1].find("eq/call").get("id"), "isAutoSkipAll")
            auto = self.block(seq, "mob_auto", "mob_present")
            self.assertFalse(any(n.get("id") == "showSelectCommand" for n in self.commands(auto)))
            self.assertEqual(auto[1].findtext("integer"), "0")
            self.assertEqual(sum(n.get("id") == "quest_localSetBattlePresentation" for n in commands), 1)
            battle = self.block(seq, "battle", "post")
            self.assertEqual([n.get("id") for n in self.commands(battle)], ["quest_localStopAuto", "quest_transitionBattle"])
            recover = next(n for n in seq if n.tag == "if" and "_pending" in ET.tostring(n, encoding="unicode"))
            self.assertEqual(recover.findtext("goto/id"), "battle")

    def test_raid_stops_auto_preserves_same_cell_reward_and_offers_return(self):
        for _, seq, _ in self.scripts:
            raid = self.block(seq, "raid_found", "resume")
            commands = self.commands(raid)
            self.assertEqual([n.get("id") for n in commands][:4], ["quest_localStopAuto", "quest_playItemGainDemo", "quest_setActiveRaidBossButton", "quest_playRaidBossVoice"])
            self.assertEqual(sum(n.get("id") == "quest_playItemGainDemo" for n in commands), 1)
            self.assertIn("quest_getRaidBossMessage", [n.get("id") for n in commands])
            self.assertEqual([n.findtext("value_list/string") for n in commands if n.get("id") == "addSelectCommand"],
                             ["前往恶鬼罗刹列表讨伐", "稍后再打，继续探索"])
            self.assertEqual(next(n for n in raid if n.tag == "if").findtext("goto/id"), "explore")

    def test_all_428_author_pages_survive_and_intentional_black_is_outside_exploration(self):
        self.assertEqual(sum(len(m) for _, _, m in self.scripts), 428)
        for chapter, seq, messages in self.scripts:
            self.assertEqual(messages, {p["id"]: {"JP": p["text_cn"]+"@"} for p in chapter["pages"] if p["render_mode"] == "message"})
            for page in chapter["pages"]:
                if not page["intentional_black"] or page["render_mode"] != "message":
                    continue
                start = next(i for i,n in enumerate(seq) if n.tag == "label" and n.get("id") == page["id"])
                end = next(i for i in range(start, len(seq)) if seq[i].tag == "message")
                self.assertNotIn("loadObject", [n.get("id") for n in self.commands(seq[start:end])])


class PresentationOverlayTests(unittest.TestCase):
    def test_overlay_requires_local_activation_allowlist_and_can_be_withdrawn(self):
        with TemporaryDirectory() as directory:
            assets = Path(directory)
            stage = assets/"patrol-first-two"
            root = stage/"presentation"
            root.mkdir(parents=True)
            (stage/"active.json").write_text("{}")
            manifest = dict(schema="story-presentation-delivery-v1", issues=[], files=[])
            (root/"app.unity3d").write_bytes(b"new-app")
            manifest["files"].append(dict(file="app.unity3d", bytes=7, sha256=hashlib.sha256(b"new-app").hexdigest()))
            files = StaticFiles(assets/"web", assets/"bundles")
            for category, name in (("bgm", "mm_12"), ("cch", "cch_fixture"), ("scene", "questAssets")):
                relative = category+"/"+key(name)
                (root/relative).parent.mkdir(exist_ok=True)
                (root/relative).write_bytes(category.encode())
                manifest["files"].append(dict(file=relative, bytes=len(category), sha256=hashlib.sha256(category.encode()).hexdigest()))
            path = root/"presentation-manifest.json"
            path.write_text(json.dumps(manifest))
            request = ["client", "pc", "jp", "assets", "bgm", key("mm_12")]
            with patch("app.transport.patrol_assets.environment.identity", return_value={"environment": "production"}):
                self.assertIsNone(patrol_assets.resolve(files, request))
            with patch("app.transport.patrol_assets.environment.identity", return_value={"environment": "local-test"}):
                self.assertEqual(patrol_assets.resolve(files, request).path, root/"bgm"/key("mm_12"))
                self.assertIsNone(patrol_assets.resolve(files, request[:-1]+[key("unlisted")]))
                self.assertIsNone(patrol_assets.presentation_file(stage, "../secret"))
                self.assertIsNone(patrol_assets.presentation_file(stage, "scene/"+key("other")))
                manifest["disabled_categories"] = ["bgm"]
                path.write_text(json.dumps(manifest))
                self.assertIsNone(patrol_assets.resolve(files, request))
                path.unlink()
                self.assertIsNone(patrol_assets.resolve(files, request))

    def test_declared_app_missing_or_corrupt_falls_back_all_scripts_portraits_and_music(self):
        with TemporaryDirectory() as directory, patch("app.transport.patrol_assets.environment.identity", return_value={"environment": "local-test"}):
            assets = Path(directory)
            stage = assets/"patrol-first-two"
            root = stage/"presentation"
            root.mkdir(parents=True)
            (stage/"active.json").write_text("{}")
            (stage/"app.unity3d").write_bytes(b"old-app")
            records, requests = [], []
            for category in ("stq", "cch", "bgm"):
                relative = category+"/"+key("fixture-"+category)
                (root/relative).parent.mkdir(exist_ok=True)
                (root/relative).write_bytes(b"new-"+category.encode())
                records.append(dict(file=relative, bytes=7, sha256=hashlib.sha256(b"new-"+category.encode()).hexdigest()))
                legacy = (assets/"bundles" if category == "bgm" else stage)/relative
                legacy.parent.mkdir(parents=True, exist_ok=True)
                legacy.write_bytes(b"old-"+category.encode())
                requests.append(("/client/pc/jp/assets/"+relative, root/relative, legacy))
            app = root/"app.unity3d"
            records.append(dict(file="app.unity3d", bytes=7, sha256=hashlib.sha256(b"new-app").hexdigest()))
            (root/"presentation-manifest.json").write_text(json.dumps(dict(schema="story-presentation-delivery-v1", issues=[], files=records)))
            files = StaticFiles(assets/"web", assets/"bundles", local_patrol_assets=True)
            app.write_bytes(b"new-app")
            for request, new, _ in requests:
                self.assertEqual(files.resolve(request).path, new)
            # Verify missing app after warming the manifest cache, wrong size,
            # and same-size wrong SHA: all new assets must fall back together.
            for bad in (None, b"x", b"bad-app"):
                with self.subTest(app=bad):
                    if bad is None:
                        app.unlink()
                    else:
                        app.write_bytes(bad)
                    for request, new, legacy in requests:
                        actual = files.resolve(request)
                        self.assertEqual(actual.path, legacy)
                        self.assertNotEqual(actual.path, new)
                        self.assertTrue(actual.path.read_bytes().startswith(b"old-"))
                    self.assertEqual(files.resolve("/client/app.unity3d").path, stage/"app.unity3d")
            app.write_bytes(b"new-app")
            self.assertEqual(files.resolve(requests[0][0]).path, requests[0][1])

    def test_manifest_revision_is_cached_but_file_integrity_and_manifest_changes_are_observed(self):
        with TemporaryDirectory() as directory:
            stage = Path(directory)
            root = stage/"presentation"
            root.mkdir()
            content = b"new-app"
            app = root/"app.unity3d"
            app.write_bytes(content)
            manifest = dict(schema="story-presentation-delivery-v1", issues=[],
                            files=[dict(file="app.unity3d", bytes=len(content), sha256=hashlib.sha256(content).hexdigest())])
            path = root/"presentation-manifest.json"
            path.write_text(json.dumps(manifest))
            with patch("app.transport.patrol_assets.json.loads", wraps=json.loads) as decode:
                for _ in range(3):
                    self.assertIsNotNone(patrol_assets.presentation_file(stage, "app.unity3d"))
                self.assertEqual(decode.call_count, 1)
                app.unlink()
                self.assertIsNone(patrol_assets.presentation_file(stage, "app.unity3d"))
                app.write_bytes(content)
                self.assertIsNotNone(patrol_assets.presentation_file(stage, "app.unity3d"))
                self.assertEqual(decode.call_count, 1)
                manifest["disabled_categories"] = ["app.unity3d"]
                path.write_text(json.dumps(manifest))
                self.assertIsNone(patrol_assets.presentation_file(stage, "app.unity3d"))
                self.assertEqual(decode.call_count, 2)

    def test_create_only_build_guard_and_explicit_fallback_provenance(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                review_destination(root/"assets/review", [root/"assets"])
            with self.assertRaises(ValueError):
                review_destination(root/"OniSoul-Local/review", [])
            review_destination(root/"candidate-review", [root/"assets"])
        policy = json.loads(CONFIG.read_bytes())
        self.assertEqual(len(policy["bgm"]), 10)
        self.assertEqual(len(set(policy["footsteps"])), 12)
        self.assertTrue(all(r["restored_original"] is False and r["source_status"] == "audio_fallback" for r in policy["bgm"]))

    def test_pure_compiler_and_port_module_import_without_unitypy(self):
        code = "import sys; sys.modules['UnityPy']=None; import tools.build_story_presentation_assets; import tools.build_patrol_story; import tools.port_ps3_quest_prefabs"
        subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True, capture_output=True)

    @unittest.skipUnless(importlib.util.find_spec("PIL"), "optional Pillow required")
    def test_only_fallback_portraits_receive_a_visible_compat_label(self):
        from PIL import Image
        source = Image.new("RGBA", (1024, 1024), (180, 90, 40, 255))
        self.assertIs(portrait_image(source, "repacked_original"), source)
        labelled = portrait_image(source, "visual_fallback")
        self.assertNotEqual(labelled.tobytes(), source.tobytes())
        self.assertEqual(labelled.getpixel((0, 0)), source.getpixel((0, 0)))
        self.assertEqual(labelled.getpixel((0, 1023)), (30, 0, 0, 240))

    @unittest.skipUnless(os.environ.get("ONI_PRESENTATION_REVIEW"), "explicit staged presentation review required")
    def test_real_staged_delivery_hashes_and_complete_native_readback_gate(self):
        report = verify_presentation(Path(os.environ["ONI_PRESENTATION_REVIEW"]))
        self.assertEqual(report["issues"], [])
        self.assertGreaterEqual(report["sounds"]["appearance_clips"], 116)
        self.assertEqual(report["scripts"]["bundles"], 20)
        self.assertGreaterEqual(report["client_il"]["existing_methods_preserved"], 229)

    @unittest.skipUnless(importlib.util.find_spec("UnityPy") and importlib.util.find_spec("PIL") and os.environ.get("ONI_STORY_REVIEW_ASSETS"), "optional UnityPy/Pillow and explicit original assets required")
    def test_bgm_repack_retains_exact_audio_bytes_under_requested_name(self):
        import UnityPy
        assets = Path(os.environ["ONI_STORY_REVIEW_ASSETS"])
        blob = (assets/"bundles/bgm"/key("mm_01")).read_bytes()
        result = repack_audio(blob, "mm_01", "mm_12")
        before = UnityPy.load(blob).container["mm_01"].read_typetree()
        after = UnityPy.load(result).container["mm_12"].read_typetree()
        self.assertEqual(bytes(before["m_AudioData"]), bytes(after["m_AudioData"]))
        self.assertEqual(after["m_Name"], "mm_12")
        with self.assertRaises(ValueError):
            repack_audio(blob, "wrong", "mm_12")


class PresentationDeliveryGuardTests(unittest.TestCase):
    def test_every_shipped_server_source_is_gated_even_if_unchanged_or_docs(self):
        sources = {"server/"+name: ROOT/name for name in BACKEND}
        sources["server/app/transport/patrol_assets.py"] = ROOT/"app/transport/patrol_assets.py"
        sources["assets/pc/patrol-first-two/app.unity3d"] = Path("fixture-app")
        gates = merge_gate_paths(["tools/build_patrol_story.py", "docs/analysis/notes.md"], sources)
        self.assertTrue(set(BACKEND) <= set(gates))
        self.assertIn("app/business/story_quest.py", gates)
        self.assertIn("app/transport/patrol_assets.py", gates)
        self.assertIn("docs/analysis/server_tables.tsv", gates)
        self.assertNotIn("docs/analysis/notes.md", gates)
        self.assertNotIn("assets/pc/patrol-first-two/app.unity3d", gates)

    def test_old_zip_without_all_server_gates_and_old_source_after_main_changes_are_rejected(self):
        path = "app/business/story_quest.py"
        manifest = dict(files=[dict(runtimePath="server/"+path)],
                        mergeGateFiles=[dict(path="tools/build_patrol_story.py", sha256="a"*64)])
        with patch("tools.sync_story_combo.subprocess.run") as fetch:
            with self.assertRaisesRegex(ValueError, "server payload missing merge proof"):
                require_merged(Path("fixture-repo"), manifest)
            fetch.assert_not_called()
        manifest["mergeGateFiles"] = [dict(path=path, sha256=hashlib.sha256(b"old-zip-code").hexdigest())]
        with patch("tools.sync_story_combo.subprocess.run"), patch("tools.sync_story_combo.subprocess.check_output", return_value=b"new-main-code"):
            with self.assertRaisesRegex(ValueError, "main changed; rebuild"):
                require_merged(Path("fixture-repo"), manifest)

    def test_missing_or_duplicate_texture_has_character_bundle_and_requested_name_context(self):
        name = "chara_fixture_3_01"
        context = "character chara_fixture, requested cch_fixture, bundle fixture.unity3d"
        for textures in ([], [(name,)], [(name,), (name,)]):
            if len(textures) == 1:
                self.assertEqual(required_texture(textures, name, context), textures[0])
            else:
                with self.assertRaisesRegex(ValueError, "Texture2D chara_fixture_3_01.*character chara_fixture.*fixture.unity3d"):
                    required_texture(textures, name, context)


@unittest.skipUnless(os.environ.get("ONI_PRESENTATION_REVIEW") and importlib.util.find_spec("dnfile") and importlib.util.find_spec("dncil"), "explicit patched review and optional IL reader required")
class PresentationBridgeILTests(unittest.TestCase):
    """Execute the actual emitted bridge IL with only native service calls stubbed."""
    @classmethod
    def setUpClass(cls):
        from tools.oni_il import AssemblyModel
        cls.model = AssemblyModel(Path(os.environ["ONI_PRESENTATION_REVIEW"])/"Assembly-CSharp.dll")
        cls.methods = {str(row.Name): cls.model.body_for_rid(rid).body.instructions
                       for rid, owner, row in cls.model.iter_method_rows() if owner == "OniNativeStory" and
                       str(row.Name) in {"SetPatrolBattlePresentation", "MarkPatrolBattleReport", "ConsumePatrolBattlePresentation"}}

    def setUp(self):
        self.fields = {}
        self.encounter, self.event, self.kind, self.replay, self.skips = 31, 6, "story", False, 0

    def execute(self, method, arg=None):
        instructions = self.methods[method]
        offsets = {n.offset:i for i,n in enumerate(instructions)}
        stack, locals_, pc = [], {}, 0
        for _ in range(300):
            instruction = instructions[pc]
            op = instruction.opcode.name
            operand = getattr(instruction.operand, "value", instruction.operand)
            target = self.model.instruction_target(instruction)
            pc += 1
            if op == "ldarg.0": stack.append(arg)
            elif op.startswith("ldc.i4."): stack.append(int(op.rsplit(".",1)[1].replace("m1", "-1")))
            elif op == "ldc.i4": stack.append(operand)
            elif op == "ldstr": stack.append(self.model.instruction_string(instruction))
            elif op == "ldsfld": stack.append(self.fields.get(self.model.resolve_field_token(operand), 0))
            elif op == "stsfld": self.fields[self.model.resolve_field_token(operand)] = stack.pop()
            elif op == "stloc": locals_[operand.index] = stack.pop()
            elif op == "ldloc": stack.append(locals_.get(operand.index, 0))
            elif op == "add": stack.append(stack.pop()+stack.pop())
            elif op in {"call", "callvirt"}:
                name = target.name
                if name == "get_Instance": stack.append("instance")
                elif name == "op_Equality": stack.append(stack.pop() == stack.pop())
                else:
                    stack.pop()  # native instance / FlowManager receiver
                    if name == "get_QuestParameter": stack.append("parameter")
                    elif name == "getType": stack.append(self.kind)
                    elif name == "isInnerReplayMode": stack.append(self.replay)
                    elif name == "get_lastEventId_": stack.append(self.event)
                    elif name == "get_EncountId": stack.append(self.encounter)
                    elif name == "skipToResult": self.skips += 1
                    else: self.fail("unexpected native call: " + name)
            elif op in {"brfalse", "brtrue"}:
                take = bool(stack.pop()) == (op == "brtrue")
                if take: pc = offsets[operand]
            elif op in {"bgt.un", "ble", "bne.un"}:
                right, left = stack.pop(), stack.pop()
                take = (left & 0xffffffff) > (right & 0xffffffff) if op == "bgt.un" else left <= right if op == "ble" else left != right
                if take: pc = offsets[operand]
            elif op == "ret": return stack.pop() if stack else None
            else: self.fail("unsupported emitted bridge opcode: " + op)
        self.fail("bridge IL did not terminate")

    def test_result_choice_waits_for_authoritative_report_and_consumes_exactly_once(self):
        self.assertEqual(self.execute("SetPatrolBattlePresentation", 0), 0)
        self.execute("ConsumePatrolBattlePresentation", "flow")
        self.assertEqual(self.skips, 0)
        self.execute("MarkPatrolBattleReport")
        self.execute("ConsumePatrolBattlePresentation", "flow")
        self.execute("ConsumePatrolBattlePresentation", "flow")
        self.assertEqual(self.skips, 1)
        self.assertFalse(any(self.fields.values()))

    def test_full_animation_and_replay_mismatch_do_not_inherit_result_skip(self):
        for choice, mutation in ((1, "none"), (0, "replay"), (0, "encounter")):
            with self.subTest(choice=choice, mutation=mutation):
                self.setUp()
                self.execute("SetPatrolBattlePresentation", choice)
                self.execute("MarkPatrolBattleReport")
                if mutation == "replay": self.replay = True
                if mutation == "encounter": self.encounter += 1
                self.execute("ConsumePatrolBattlePresentation", "flow")
                self.assertEqual(self.skips, 0)
                self.assertFalse(any(self.fields.values()))

    def test_invalid_choice_boss_other_mode_and_replay_never_arm_preference(self):
        for choice, event, kind, replay in ((-1,6,"story",False), (2,6,"story",False), (0,7,"story",False),
                                          (0,6,"random",False), (0,6,"story",True)):
            with self.subTest(choice=choice, event=event, kind=kind, replay=replay):
                self.setUp()
                self.event, self.kind, self.replay = event, kind, replay
                self.execute("SetPatrolBattlePresentation", choice)
                self.assertFalse(any(self.fields.values()))


if __name__ == "__main__":
    unittest.main()
