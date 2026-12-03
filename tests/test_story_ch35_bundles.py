import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from tools.audit_story_ch35_references import Inventory, options
from tools.build_story_ch35_bundles import CHAPTERS, SOURCE, compile_story, digest, verify_story, write_json
from tools.install_story_ch35_overlay import SCRIPT_FILES, install, rollback, verify_compat


class Ch35ScriptsTest(unittest.TestCase):
    def test_all_chapters_keep_timing_and_recovery_entries(self):
        pack = json.loads(SOURCE.read_bytes())
        self.assertEqual([(row["episode"], row["chapter"]) for row in pack["chapters"]], list(CHAPTERS))
        for chapter in pack["chapters"]:
            with self.subTest(chapter=chapter["id"]):
                name, xml, messages, _ = compile_story(pack, chapter)
                verify_story(chapter, name, xml, json.dumps({"message": messages}))
                seq = list(ET.fromstring(xml)[0])
                labels = {node.get("id"): i for i, node in enumerate(seq) if node.tag == "label"}
                by_phase = {row["phase"]: labels[row["id"]] for row in chapter["pages"]
                            if row["render_mode"] == "message"}
                self.assertLess(by_phase["opening"], labels["explore_init"])
                step = next(i for i, n in enumerate(seq) if n.get("id") == "quest_stepNext")
                self.assertLess(step, by_phase["progression"])
                self.assertLess(by_phase["progression"], labels["step_event"])
                self.assertEqual(seq[step + 3].findtext("ne/integer"), "8")
                self.assertEqual(seq[step + 3].findtext("goto/id"), "step_event")
                self.assertIn("boss_intro", [n.findtext("goto/id") for n in seq if n.findtext("eq/integer") == "7"])
                self.assertLess(labels["boss_intro"], by_phase["before_battle"])
                self.assertLess(by_phase["before_battle"], labels["battle"])
                self.assertLess(labels["post"], by_phase["after_battle"])
                self.assertLess(by_phase["ending"], labels["finished"])
                self.assertTrue(any(n.findtext("gl/integer") == "0" and n.findtext("goto/id") == "explore_init"
                                    for n in seq))

    def test_changed_page_chain_is_rejected(self):
        pack = json.loads(SOURCE.read_bytes())
        chapter = pack["chapters"][0]
        chapter["pages"][0]["next"] = "bad"
        with self.assertRaisesRegex(ValueError, "invalid page link"):
            compile_story(pack, chapter)


class Ch35ReferencesTest(unittest.TestCase):
    def test_variant_prefers_same_icon_then_reviewed_fallback_object(self):
        row = dict(category="item", bundle="item01_a", object="item01_a_91")
        icons = {"icons": {"item01_a": {
            "selected_asset": "item01_b", "object_aliases": {"item01_a_91": "item01_b_01"},
        }}}
        self.assertEqual(options(row, [], icons),
                         [("item", "item01_a", "item01_a_01"), ("item", "item01_b", "item01_b_01")])

    def test_namespace_hit_does_not_prove_exact_object(self):
        from tools.build_patrol_story import key

        with TemporaryDirectory() as scratch:
            first, second = (Path(scratch) / name for name in ("first", "second"))
            for root in (first, second):
                (root / "item").mkdir(parents=True)
                (root / "item" / key("base")).write_bytes(root.name.encode())
            with patch("tools.audit_story_ch35_references.inspect_objects", return_value={"base_01": "pixels"}) as inspect:
                inventory = Inventory([first, second])
                self.assertIsNone(inventory.object("item", "base", "base_91"))
                self.assertEqual(inventory.object("item", "base", "base_01")["root"], "input_1")
                inspect.assert_called_once_with(b"first", "Texture2D")

    def test_compat_requires_requested_alias_and_preserves_existing_objects(self):
        plan = dict(category="item", provenance="COMPAT", file="item/example",
                    aliases={"icon_91": {}}, preserve_objects={"icon_01": "original"})
        with patch("tools.install_story_ch35_overlay.inspect_objects", return_value={"icon_01": "original"}):
            with self.assertRaisesRegex(ValueError, "missing requested objects"):
                verify_compat(b"", plan)
        with patch("tools.install_story_ch35_overlay.inspect_objects",
                   return_value={"icon_01": "overwritten", "icon_91": "replacement"}):
            with self.assertRaisesRegex(ValueError, "existing usable object changed"):
                verify_compat(b"", plan)
        with patch("tools.install_story_ch35_overlay.inspect_objects",
                   return_value={"icon_01": "original", "icon_91": "replacement"}):
            verify_compat(b"", plan)


class Ch35OfflineOverlayTest(unittest.TestCase):
    def test_atomic_install_and_precise_rollback(self):
        with TemporaryDirectory() as scratch:
            root = Path(scratch)
            package = root / "package"
            target = root / "overlay"
            (package / "author_completed/stq").mkdir(parents=True)
            rows = []
            for file in sorted(SCRIPT_FILES):
                blob = file.encode()
                (package / "author_completed" / file).write_bytes(blob)
                rows.append(dict(file=file, bytes=len(blob), sha256=digest(blob), provenance="author_completed"))
            write_json(package / "script-manifest.json", dict(schema="story-ch35-script-bundles-v1",
                       files=rows, client_parser={"scripts": 30, "messages": 300}))
            write_json(package / "reference-audit.json",
                       dict(schema="story-ch35-reference-audit-v1", compatibility=[]))
            bad = package / "author_completed" / rows[0]["file"]
            bad.write_bytes(b"corrupt")
            with self.assertRaisesRegex(ValueError, "hash or provenance differs"):
                install(package, target)
            self.assertFalse(target.exists())
            bad.write_bytes(rows[0]["file"].encode())
            receipt = install(package, target)
            self.assertEqual(len(receipt["files"]), 32)
            with self.assertRaisesRegex(ValueError, "a new overlay"):
                install(package, target)
            outsider = target / "unexpected"
            outsider.write_bytes(b"keep")
            with self.assertRaisesRegex(ValueError, "content changed"):
                rollback(target)
            self.assertTrue(outsider.is_file())
            outsider.unlink()
            rollback(target)
            self.assertFalse(target.exists())
            self.assertTrue(bad.is_file())
