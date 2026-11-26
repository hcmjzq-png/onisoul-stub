"""Portable quest/0 content checks; no client, database, or local asset paths."""
from copy import deepcopy
import builtins
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipIf
from unittest.mock import patch
import xml.etree.ElementTree as ET

from tools.build_tutorial_q0_assets import (
    CONTENT, MANIFEST, bundle_name, compile_entry, entry_name, load_originals,
    relative_path, review_destination, source_file, stage,
)
from tools.verify_story_s24_tutorial_content import (
    BINDING_FIELDS, validate_content, verify_completion_bindings, verify_templates,
)

try:
    from PIL import Image
except ImportError:
    Image = None


class TutorialS24ContentTest(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.content = json.loads(CONTENT.read_text(encoding="utf-8"))
        cls.manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))

    def test_ten_original_sections_rewards_and_all_native_pages_are_complete(self):
        self.assertEqual(validate_content(self.content, self.manifest), [])
        self.assertEqual(len(self.content["entries"]), 17)
        self.assertEqual(sum(len(e["pages"]) for e in self.content["entries"]), 55)
        primary = set()
        for entry in self.content["entries"]:
            name = entry_name(entry)
            with self.subTest(name=name):
                xml, messages = compile_entry(entry, self.content["roles"])
                root = ET.fromstring(xml)
                self.assertEqual(root[0].tag, name)
                self.assertEqual([m.get("id") for m in root.iter("message")], list(messages))
                self.assertTrue(all(n.get("prefix") == name and n.get("line") for n in root[0].iter() if n is not root[0]))
                self.assertEqual([m["JP"] for m in messages.values()], [p["text"] + "@" for p in entry["pages"]])
                calls = {c.get("id") for c in root.iter("call")}
                self.assertFalse(calls & {"quest_stepNext", "quest_transitionBattle", "quest_processQuestResult", "quest_playItemGainDemo"})
                if entry["phase"] in {"opening", "event", "before_battle", "ending"}:
                    primary.add(name)
        self.assertEqual(len(primary), 12)

    def test_regressions_in_cost_terminal_event_and_rewards_are_rejected(self):
        for field, bad in (("stepCount", 1), ("cost", 0), ("effective_cost", 0), ("nextId", "1_1_11")):
            content = deepcopy(self.content)
            content["sections"][-1][field] = bad
            with self.subTest(field=field):
                self.assertTrue(validate_content(content, self.manifest))
        content = deepcopy(self.content)
        content["sections"][5]["event1"][2] = "stq0_100010_06"
        self.assertTrue(any("event contract: 6" in e for e in validate_content(content, self.manifest)))
        content["gain_presentations"][0]["item_id"] = "item01_0094201"
        self.assertTrue(any("gain presentations" in e for e in validate_content(content, self.manifest)))
        content["reward_rows"][0]["table"] = "quest_1_0001_reward"
        self.assertTrue(any("table qualification" in e for e in validate_content(content, self.manifest)))

    def test_missing_pages_controls_false_original_claim_and_unsafe_prefix_fail(self):
        for bad in ("", "剧情生成中", "领取奖励@", "HP恢复", "<color=red>提示</color>"):
            content = deepcopy(self.content)
            content["entries"][0]["pages"][0]["text"] = bad
            with self.subTest(text=bad):
                self.assertTrue(validate_content(content, self.manifest))
        content = deepcopy(self.content)
        content["source"]["original_xml_available"] = True
        self.assertTrue(validate_content(content, self.manifest))
        content = deepcopy(self.content)
        content["entries"][5]["script"] = "../../escape"
        self.assertTrue(any("unsafe/unknown" in e for e in validate_content(content, self.manifest)))

    def test_battle_loss_and_collection_are_separate_receipt_guarded_entries(self):
        for phase in ("after_win", "after_loss", "item_complete", "ending"):
            content = deepcopy(self.content)
            entry = next(e for e in content["entries"] if e["phase"] == phase)
            entry["trigger"] = "event_receipt"
            with self.subTest(phase=phase):
                self.assertTrue(any("specific guard" in e for e in validate_content(content, self.manifest)))
        content = deepcopy(self.content)
        content["entries"] = [e for e in content["entries"] if e["phase"] != "after_loss"]
        self.assertTrue(any("pre/win/loss" in e for e in validate_content(content, self.manifest)))

    def test_country_variants_mission12_and_fallback_provenance_are_required(self):
        self.assertEqual(len(self.manifest["country_random"]["resolved_item_ids"]), 9)
        self.assertEqual(len(self.manifest["reward_icons"]), 28)
        manifest = deepcopy(self.manifest)
        manifest["reward_icons"].pop()
        self.assertTrue(any("union" in e for e in validate_content(self.content, manifest)))
        manifest = deepcopy(self.manifest)
        fallback = next(r for r in manifest["reward_icons"] if r["action"] == "visual_fallback")
        fallback["visual_fallback"]["reversible"] = False
        self.assertTrue(any("disclosure" in e for e in validate_content(self.content, manifest)))
        manifest = deepcopy(self.manifest)
        manifest["visuals"][0]["action"] = "visual_fallback"
        self.assertTrue(any("forbidden" in e for e in validate_content(self.content, manifest)))
        manifest["visuals"][0]["bundle_path"] = "qbg/" + bundle_name("wrong")
        self.assertTrue(any("MD5" in e for e in validate_content(self.content, manifest)))

    def test_hashing_and_review_output_cannot_write_to_sources_or_runtime_siblings(self):
        self.assertEqual(bundle_name("stq0_100010"), "7791537fac4c803514f42a1fb4edf408.unity3d")
        self.assertEqual(bundle_name("cch1_90097_01_3_01"), "d04bbf55323eb4174e387c0de02409e7.unity3d")
        with TemporaryDirectory() as directory:
            root = Path(directory)
            assets, art = root / "runtime/assets/pc", root / "originals"
            assets.mkdir(parents=True)
            art.mkdir()
            for path in (assets, assets / "new", assets.parent.parent / "review", art / "new", root):
                with self.subTest(output=path.name), self.assertRaises(ValueError):
                    review_destination(assets, art, path)
            out = root / "review"
            self.assertEqual(review_destination(assets, art, out), out.resolve())
            self.assertFalse(out.exists())
            out.mkdir()
            with self.assertRaises(ValueError):
                review_destination(assets, art, out)

    def test_paths_and_failed_preflight_never_create_outputs(self):
        for path in ("../bad", "/absolute", "drive:/private", "a\\b", "a/../b", "", "./path"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                relative_path(path)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "assets").mkdir()
            (root / "art").mkdir()
            content = deepcopy(self.content)
            content["sections"].pop()
            with patch("tools.verify_story_s24_tutorial_content.verify_assets", return_value={"issues": []}):
                with self.assertRaisesRegex(ValueError, "validation failed"):
                    stage(root / "assets", root / "art", root / "review", content, self.manifest)
            self.assertFalse((root / "review").exists())
            self.assertEqual(source_file(root, "assets/example"), (root / "assets/example").resolve())

    def test_preflight_rejects_invalid_content_and_sources_without_media_imports(self):
        import_module = builtins.__import__
        def without_media(name, *args, **kwargs):
            if name.split(".")[0] in {"UnityPy", "PIL"} or name == "tools.build_navigator_compat":
                self.fail("preflight imported optional media dependency: " + name)
            return import_module(name, *args, **kwargs)
        with TemporaryDirectory() as directory:
            root = Path(directory)
            invalid = deepcopy(self.content)
            invalid["sections"].pop()
            with patch("builtins.__import__", side_effect=without_media):
                with self.assertRaisesRegex(ValueError, "exactly ten"):
                    stage(root / "assets", root / "art", root / "review", invalid, self.manifest)
                with patch("tools.verify_story_s24_tutorial_content.verify_assets", return_value={"issues": ["bad source"]}):
                    with self.assertRaisesRegex(ValueError, "bad source"):
                        stage(root / "assets", root / "art", root / "review", self.content, self.manifest)
            self.assertFalse((root / "review").exists())

    def test_first_section_and_mission_rewards_are_cross_checked_with_real_fields(self):
        fixture = CONTENT.parents[1] / "tests/fixtures/research331/b-adventure/quest_1_0000.json"
        first = json.loads(fixture.read_text(encoding="utf-8"))["quest_1_0000"]["1_1_1"]
        # Source-qualified mission12 row snapshot; deliberately separate from
        # content so item identity, group, weight and count drift are detected.
        mission = {"id": "reward01_04_00012_01"}
        for i, (item, count) in enumerate((
            ("item11_0000101", 5000), ("item11_0000501", 50), ("item07_0040005", 10), ("item07_0040010", 10),
            ("item07_0040015", 10), ("item07_0040020", 10), ("item07_0010002", 1), ("item07_0010004", 1)), 1):
            mission.update({f"group{i}": chr(64+i), f"itemId{i}": item, f"ratio{i}min": 1, f"ratio{i}max": 1,
                            f"count{i}min": count, f"count{i}max": count})
        self.assertEqual(verify_completion_bindings(self.content, first, mission), [])
        for field in BINDING_FIELDS:
            changed = first | {field: "none"}
            with self.subTest(binding=field):
                self.assertIn("live first-section binding differs: " + field, verify_completion_bindings(self.content, changed, mission))
        for field in ("id", "group1", "itemId1", "ratio1min", "ratio1max", "count1min", "count1max"):
            changed = mission | {field: "changed"}
            with self.subTest(mission_field=field):
                self.assertTrue(any("live mission12" in issue for issue in verify_completion_bindings(self.content, first, changed)))

    def test_template_bytes_and_missing_files_are_checked_before_unpacking(self):
        from tools.build_tutorial_q0_assets import digest

        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "template").write_bytes(b"expected template")
            manifest = dict(templates=dict(portrait="template"), template_sha256=dict(portrait=digest(b"expected template")))
            self.assertEqual(verify_templates(root, manifest), [])
            (root / "template").write_bytes(b"changed template")
            self.assertTrue(any("fingerprint changed" in issue for issue in verify_templates(root, manifest)))
            manifest["templates"]["portrait"] = "missing"
            self.assertTrue(any("missing build template" in issue for issue in verify_templates(root, manifest)))
        manifest = deepcopy(self.manifest)
        manifest["template_sha256"].pop("script")
        self.assertTrue(any("template fingerprint" in issue for issue in validate_content(self.content, manifest)))

    def test_visual_fallbacks_use_matching_cup_deer_and_boar_subtypes(self):
        expected = {"item01_0001545": "item01_0001561", "item01_0001547": "item01_0001568", "item01_0001548": "item01_0001564",
                    "item01_0001563": "item01_0001568", "item01_0001566": "item01_0001561", "item01_0001569": "item01_0001564"}
        actual = {row["logical_name"]: row["visual_fallback"]["source_logical_name"] for row in self.manifest["reward_icons"] if row["visual_fallback"]}
        self.assertEqual(actual, expected)
        manifest = deepcopy(self.manifest)
        row = next(r for r in manifest["reward_icons"] if r["logical_name"] == "item01_0001545")
        row["visual_fallback"].update(source_logical_name="item01_0001564", source_bundle_path="item/" + bundle_name("item01_0001564"))
        self.assertTrue(any("subtype differs" in issue for issue in validate_content(self.content, manifest)))

    @skipIf(Image is None, "optional Pillow is required for original-art image fixtures")
    def test_conflicting_exact_name_art_fails_without_resizing(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            a, b = root / "first.png", root / "second.png"
            Image.new("RGBA", (2, 3), (12, 34, 56, 78)).save(a)
            Image.new("RGBA", (2, 3), (12, 34, 57, 78)).save(b)
            record = dict(logical_name="cch_fixture_01", original_match=dict(members=[]))
            with self.assertRaisesRegex(ValueError, "conflicting"):
                load_originals(record, {"cch_fixture_01": [a, b]})
            result = load_originals(record, {"cch_fixture_01": [a]})
            self.assertEqual(result["cch_fixture_01"].size, (2, 3))
