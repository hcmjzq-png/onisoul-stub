"""Portable quest/0 content checks; no client, database, or local asset paths."""
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import xml.etree.ElementTree as ET

from tools.build_tutorial_q0_assets import (
    CONTENT, MANIFEST, bundle_name, compile_entry, entry_name, load_originals,
    relative_path, review_destination, source_file, stage,
)
from tools.verify_story_s24_tutorial_content import validate_content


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

    def test_conflicting_exact_name_art_fails_without_resizing(self):
        from PIL import Image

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
