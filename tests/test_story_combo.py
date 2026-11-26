"""Chinese native script flow, exact visual replacements and reversible ZIP sync."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
import zipfile

from tools.build_patrol_story import ROOT, compile_chapter, load_story_source
from tools.story_s23_assets import runtime_visual_names, tinted_image, repack_visual, texture_objects, decode_texture
from tools.sync_story_combo import sync, verify_archive
from tools.verify_story_combo import zero_mp_trace, verify_scripts, verify_visuals
from tools.verify_story_s23_content import ABSOLUTE


def normalized(nodes):
    nodes = deepcopy(nodes)
    for node in nodes:
        for child in node.iter():
            child.attrib.pop("line", None)
            child.attrib.pop("prefix", None)
    return [ET.tostring(n) for n in nodes]


class StoryComboCompilerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = load_story_source()
        cls.legacy = json.loads((ROOT/"config/patrol-story.json").read_bytes())
        cls.actors = {sid: s["portrait"] for sid, s in cls.source["chapters"][0]["_speakers"].items() if s["portrait"]}

    def compiled(self, chapter):
        name, xml, table, used, missing = compile_chapter(chapter, self.actors, set(self.actors.values()), "qbg_fixture")
        return name, list(ET.fromstring(xml).find(name)), table, used, missing

    def test_twenty_scripts_keep_s22_recovery_exploration_reward_and_zero_mp_flow_exactly(self):
        for chapter, legacy in zip(self.source["chapters"], self.legacy["chapters"]):
            with self.subTest(chapter=chapter["id"]):
                name, seq, messages, _, missing = self.compiled(chapter)
                _, old, *_ = self.compiled(legacy)
                def runtime(seq):
                    labels = {n.get("id"): i for i,n in enumerate(seq) if n.tag == "label"}
                    # Recovery prelude ends at the last paid-step resume guard.
                    prefix = next(i for i,n in enumerate(seq) if n.tag == "if" and n.find("gt") is not None)+1
                    return seq[:prefix]+seq[labels["explore"]:labels["post"]+1]+seq[-5:]
                self.assertEqual(normalized(runtime(seq)), normalized(runtime(old)))
                self.assertEqual(name, chapter["script_name"])
                self.assertFalse(missing)
                for mode in ("manual", "simple", "full"):
                    zero_mp_trace(seq, mode)

    def test_all_428_page_ids_have_plain_chinese_and_native_suffix_once(self):
        total = 0
        for chapter in self.source["chapters"]:
            _, seq, table, used, _ = self.compiled(chapter)
            expected = {p["id"]: {"JP": p["text_cn"]+"@"} for p in chapter["pages"] if p["render_mode"] == "message"}
            self.assertEqual(table, expected)
            self.assertEqual([n.get("id") for n in seq if n.tag == "message"], list(expected))
            total += len(table)
            self.assertNotIn(None, used)
            for values in table.values():
                self.assertNotRegex(values["JP"][:-1], r"[A-Za-z@!]")
            for page in chapter["pages"]:
                if page["render_mode"] != "message":
                    continue
                begin = next(i for i,n in enumerate(seq) if n.tag == "label" and n.get("id") == page["id"])
                end = next(i for i in range(begin, len(seq)) if seq[i].tag == "message")
                names = [n.findtext("value_list/string") for n in seq[begin:end] if n.get("id") == "quest_setMessageName"]
                self.assertEqual(names, [page["display_name"]] if page["show_name"] else [])
        self.assertEqual(total, 428)

    def test_choices_use_one_recorded_target_without_duplicate_results_or_empty_dialogs(self):
        counts = dict(enabled=0, continued=0)
        for chapter in self.source["chapters"]:
            _, seq, table, *_ = self.compiled(chapter)
            for choice in chapter["choice_points"]:
                begin = next(i for i,n in enumerate(seq) if n.tag == "label" and n.get("id") == choice["id"])
                end = next(i for i in range(begin, len(seq)) if seq[i].tag == "goto")
                block = seq[begin:end+1]
                labels = [n.findtext("value_list/string") for n in block if n.get("id") == "addSelectCommand"]
                enabled = [b for b in chapter["_branches"] if b["choice_id"] == choice["id"] and b["state"] == "启用"]
                target = enabled[0]["target"] if enabled else choice["next"]
                self.assertEqual(labels, [enabled[0]["label_cn"] if enabled else "继续"])
                self.assertEqual(block[-1].findtext("id"), target)
                self.assertIn(target, table)
                self.assertEqual(sum(n.tag == "message" and n.get("id") == target for n in seq), 1)
                counts["enabled" if enabled else "continued"] += 1
        self.assertEqual(counts, dict(enabled=5, continued=2))

    def test_chapter_seven_ending_is_after_runtime_battle_and_black_page_removes_art(self):
        _, seq, *_ = self.compiled(self.source["chapters"][6])
        labels = {n.get("id"):i for i,n in enumerate(seq) if n.tag == "label"}
        self.assertGreater(labels["E01-C07-P013"], labels["post"])
        _, seq, *_ = self.compiled(self.source["chapters"][-1])
        begin = next(i for i,n in enumerate(seq) if n.tag == "label" and n.get("id") == "E02-C10-P020")
        end = next(i for i in range(begin, len(seq)) if seq[i].tag == "message")
        calls = [n.get("id") for n in seq[begin:end] if n.tag == "call"]
        self.assertIn("removeObject", calls)
        self.assertNotIn("loadObject", calls)

    def test_portraits_use_ids_when_chinese_display_name_changes(self):
        chapter = deepcopy(self.source["chapters"][0])
        before = self.compiled(chapter)[3]
        for page in chapter["pages"]:
            if page["show_name"]:
                page["display_name"] = "新中文名"
        self.assertEqual(self.compiled(chapter)[3], before)

    def test_zero_mp_verifier_rejects_old_nonblocking_loop(self):
        _, seq, *_ = self.compiled(self.source["chapters"][0])
        begin = next(i for i,n in enumerate(seq) if n.tag == "label" and n.get("id") == "no_points")
        seq[begin+3].find("id").text = "no_points"
        with self.assertRaisesRegex(ValueError, "cycle"):
            zero_mp_trace(seq, "full")

    def test_posix_absolute_paths_rejected_without_flagging_web_evidence_or_relative_inputs(self):
        for name in ("tmp", "opt", "srv", "var", "mnt", "root", "etc", "Users", "home"):
            self.assertRegex("/"+name+"/private/file", ABSOLUTE)
        for text in ("https://example.test/path", "config/story.json", "地下遗迹/建筑残垣"):
            self.assertIsNone(ABSOLUTE.search(text))


class StoryComboVisualTests(unittest.TestCase):
    def test_all_thirteen_tints_preserve_eleven_originals_through_one_exact_alias(self):
        visual = load_story_source()["visuals"]
        names = runtime_visual_names(visual)
        self.assertEqual({k:v for k,v in names.items() if k != v}, {"qbg4_0339_01": "qbg3_0118_01"})
        altered = deepcopy(visual)
        altered["mappings"] = [m for m in altered["mappings"] if m["source_asset"] != "qbg4_0339_01" or m["apply"] == "use_original_bundle"]
        with self.assertRaisesRegex(ValueError, "identical"):
            runtime_visual_names(altered)

    def test_rgba_tint_exact_channels_and_neutral_character_pixels(self):
        from PIL import Image
        image = Image.new("RGBA", (64, 64), (101, 203, 77, 51))
        self.assertEqual(tinted_image(image, [1,1,1,1]).tobytes(), image.tobytes())
        self.assertEqual(tinted_image(image, [.55,.58,.65,1]).getpixel((0,0)), (56,118,50,51))

    @unittest.skipUnless(os.environ.get("ONI_STORY_REVIEW_ASSETS"), "explicit real local review asset root required")
    def test_native_texture_repack_keeps_all_nontexture_objects_and_exact_source_pixels(self):
        import UnityPy
        assets = Path(os.environ["ONI_STORY_REVIEW_ASSETS"])
        visual = load_story_source()["visuals"]
        catalog = {c["id"]:c for c in visual["catalog"]}
        from tools.build_patrol_story import key
        for category in ("cch", "qbg"):
            row = next(m for m in visual["mappings"] if m["category"] == category and m["apply"].startswith("repack"))
            name = row["requested_asset"]
            original = (assets/"patrol-first-two"/category/key(name)).read_bytes()
            source = catalog[row["source_asset"]]
            texture = next(t for t in texture_objects((assets/source["path"]).read_bytes()) if t[0] == source["texture_name"])
            image = tinted_image(decode_texture(texture), row["tint_rgba"])
            result = repack_visual(original, name, image)
            self.assertEqual(decode_texture(texture_objects(result)[0]).tobytes(), image.tobytes())
            before = {o.path_id:o.get_raw_data() for o in UnityPy.load(original).objects if o.type.name != "Texture2D"}
            after = {o.path_id:o.get_raw_data() for o in UnityPy.load(result).objects if o.type.name != "Texture2D"}
            self.assertEqual(before, after)


def fixture_archive(root, *, bad_path=False):
    content = b"new"
    name = "server/../escape" if bad_path else "server/app/example.py"
    record = dict(runtimePath=name, bytes=len(content), sha256=hashlib.sha256(content).hexdigest())
    manifest = dict(runtimeFiles=1, runtimeBytes=len(content), files=[record], sourceCommit="a"*40)
    archive = root/"candidate.zip"
    with zipfile.ZipFile(archive,"w") as stream:
        stream.writestr(name, content)
        stream.writestr("deployment-manifest.json", json.dumps(manifest))
        stream.writestr("sync-story-combo.py", "# fixture")
    return archive


class StoryComboSyncTests(unittest.TestCase):
    def test_verify_checks_paths_hashes_lengths_and_writes_nothing(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = fixture_archive(root, bad_path=True)
            with self.assertRaisesRegex(ValueError, "unsafe"):
                verify_archive(archive)
            archive.unlink()
            archive = fixture_archive(root)
            self.assertEqual(verify_archive(archive)["runtimeFiles"], 1)
            self.assertEqual(list(root.iterdir()), [archive])
            with zipfile.ZipFile(archive, "a") as stream:
                stream.writestr("unexpected", b"bad")
            with self.assertRaisesRegex(ValueError, "allowlist"):
                verify_archive(archive)

    def setup_runtime(self, root):
        runtime = root/"existing"
        target = runtime/"server/app/example.py"
        target.parent.mkdir(parents=True)
        target.write_bytes(b"old")
        patrol = runtime/"assets/pc/patrol-first-two/active.json"
        patrol.parent.mkdir(parents=True)
        patrol.write_text("{}")
        active = "assets/pc/local-library-captured-r25-20261123/active.json"
        (runtime/active).parent.mkdir(parents=True)
        (runtime/active).write_text('{"rootRevision":26,"tableRevision":25}')
        return runtime, active, target

    def test_merge_rejection_prevents_any_runtime_or_backup_write(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = fixture_archive(root)
            runtime, active, target = self.setup_runtime(root)
            with patch("tools.sync_story_combo.require_merged", side_effect=ValueError("not merged")):
                with self.assertRaisesRegex(ValueError, "not merged"):
                    sync(archive, runtime, active, root/"backup", root)
            self.assertEqual(target.read_bytes(), b"old")
            self.assertFalse((root/"backup").exists())

    def test_failed_activation_restores_file_and_success_records_backup_and_revision(self):
        from tools.sync_story_combo import atomic_write
        with TemporaryDirectory() as directory:
            root = Path(directory)
            archive = fixture_archive(root)
            runtime, active, target = self.setup_runtime(root)
            def failure(path, content):
                if path == (runtime/active).resolve():
                    raise OSError("activation failure")
                atomic_write(path, content)
            with patch("tools.sync_story_combo.require_merged"), patch("tools.sync_story_combo.atomic_write", side_effect=failure):
                with self.assertRaisesRegex(OSError, "activation failure"):
                    sync(archive, runtime, active, root/"failed-backup", root)
            self.assertEqual(target.read_bytes(), b"old")
            with patch("tools.sync_story_combo.require_merged"):
                result = sync(archive, runtime, active, root/"success-backup", root)
            self.assertEqual(result["rootRevision"], 27)
            self.assertEqual(target.read_bytes(), b"new")
            self.assertEqual((root/"success-backup/server/app/example.py").read_bytes(), b"old")
            self.assertEqual(json.loads((runtime/active).read_bytes())["tableRevision"], 25)
