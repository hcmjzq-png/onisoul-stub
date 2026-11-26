"""Offline content gates and regression cases; no MySQL or game processes."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import xml.etree.ElementTree as ET

from tools import verify_story_s31_content as verify


class StoryS31ContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.pack = verify.load_pack()

    def setUp(self) -> None:
        self.dialogue, self.visual, self.icons = deepcopy(self.pack)

    def assert_rejected(self, reason: str) -> None:
        with self.assertRaisesRegex(verify.ContentError, reason):
            verify.validate_content(self.dialogue, self.visual, self.icons)

    def test_complete_pack_has_witnessed_scope_and_all_reward_branches(self) -> None:
        result = verify.validate_content(self.dialogue, self.visual, self.icons)
        self.assertEqual(result["dialogue"]["pages"], 300)
        self.assertEqual(result["visual"]["sections"], 450)
        self.assertEqual(result["visual"]["monster_event_references"], 918)
        self.assertEqual(result["icons"]["expanded_items"], 697)
        self.assertEqual(result["icons"]["unique_icons"], 689)
        self.assertEqual(result["icons"]["country_entries"], 752)

    def test_native_stringtable_pages_round_trip_through_xml_text_nodes(self) -> None:
        for chapter in self.dialogue["chapters"].values():
            root = ET.Element("root")
            for page in chapter["pages"]:
                ET.SubElement(root, "message", id=page["id"]).text = page["text_cn"]
            parsed = ET.fromstring(ET.tostring(root, encoding="utf-8"))
            self.assertEqual([n.text for n in parsed], [p["text_cn"] for p in chapter["pages"]])
            self.assertEqual(set(chapter["stringtable"]["message"]), {p["id"] for p in chapter["pages"]})

    def test_missing_chapter_is_rejected(self) -> None:
        del self.dialogue["chapters"]["story/1/5/10"]
        self.assert_rejected("chapter coverage")

    def test_missing_section_is_rejected(self) -> None:
        del self.visual["sections"]["4_5_6"]
        self.assert_rejected("section coverage")

    def test_early_boss_is_rejected(self) -> None:
        self.visual["sections"]["3_1_1"]["events"]["5"][1] = 7
        self.assert_rejected("boss location")

    def test_terminal_sentinel_cannot_be_counted_as_fifteen_steps(self) -> None:
        self.visual["sections"]["5_10_15"]["stepCount"] = 15
        self.assert_rejected("sentinel")

    def test_cost_inheritance_cannot_be_silently_zeroed(self) -> None:
        self.visual["sections"]["5_10_2"]["cost"] = 0
        self.assert_rejected("inherited cost")

    def test_extra_terminal_candidate_is_rejected(self) -> None:
        self.visual["sections"]["4_1_15"]["events"]["2"] = [50, 4, "stq0_400000_01", "none", "none", "none", "none"]
        self.assert_rejected("other candidates")

    def test_chest_or_obstacle_cannot_be_invented(self) -> None:
        self.visual["sections"]["3_1_1"]["events"]["1"][1] = 5
        self.assert_rejected("unsupported source event")

    def test_unknown_monster_reference_is_rejected(self) -> None:
        self.visual["sections"]["5_10_15"]["events"]["1"][3] = "q_boss_unread"
        self.assert_rejected("18 normal.*30 boss")

    def test_background_reference_cannot_be_dropped(self) -> None:
        self.visual["backgrounds"].pop(next(iter(self.visual["backgrounds"])))
        self.assert_rejected("background coverage")

    def test_author_completed_cannot_be_relabelled_as_original(self) -> None:
        self.dialogue["source_status"] = "bundle"
        self.assert_rejected("authored script")

    def test_unwitnessed_area_title_cannot_be_claimed_original(self) -> None:
        self.dialogue["chapters"]["story/1/3/1"]["original_area_title"] = "invented"
        self.assert_rejected("false original")

    def test_boss_hp_disagreement_is_rejected(self) -> None:
        self.dialogue["chapters"]["story/1/5/10"]["boss_hp"] += 1
        self.assert_rejected("boss name/HP")

    def test_empty_body_is_rejected(self) -> None:
        self.dialogue["chapters"]["story/1/3/1"]["pages"][0]["text_cn"] = ""
        self.assert_rejected("invalid page")

    def test_placeholder_body_is_rejected(self) -> None:
        self.dialogue["chapters"]["story/1/3/1"]["pages"][0]["text_cn"] = "剧情生成中，请稍后再来查看剧情"
        self.assert_rejected("invalid page")

    def test_duplicate_body_is_rejected(self) -> None:
        pages = self.dialogue["chapters"]["story/1/3/1"]["pages"]
        pages[1]["text_cn"] = pages[0]["text_cn"]
        self.assert_rejected("invalid page")

    def test_missing_phase_is_rejected(self) -> None:
        chapter = self.dialogue["chapters"]["story/1/3/1"]
        chapter["pages"] = [p for p in chapter["pages"] if p["phase"] != "journey"]
        self.assert_rejected("five dialogue phases")

    def test_native_terminator_mismatch_is_rejected(self) -> None:
        message = self.dialogue["chapters"]["story/1/3/1"]["stringtable"]["message"]
        message[next(iter(message))]["JP"] += "@"
        self.assert_rejected("stringtable mismatch")

    def test_embedded_terminator_is_rejected(self) -> None:
        self.dialogue["chapters"]["story/1/3/1"]["pages"][0]["text_cn"] += "@意外的新页"
        self.assert_rejected("invalid page")

    def test_unmapped_portrait_is_rejected(self) -> None:
        self.dialogue["chapters"]["story/1/3/1"]["pages"][0]["portrait_role"] = "unread_actor"
        self.assert_rejected("unmapped speaker portrait")

    def test_missing_battle_reward_is_rejected(self) -> None:
        self.icons["chapter_rewards"]["story/1/3/1"]["event_reward_ids"].pop()
        self.assert_rejected("event reward closure")

    def test_missing_country_is_rejected(self) -> None:
        next(iter(self.icons["country_pools"].values()))["countries"].pop("country47")
        self.assert_rejected("47-country expansion")

    def test_unresolved_country_item_is_rejected(self) -> None:
        next(iter(self.icons["country_pools"].values()))["countries"]["country47"] = "item_unread"
        self.assert_rejected("expanded item closure")

    def test_missing_reward_icon_is_rejected(self) -> None:
        self.icons["icons"].pop("item01_0001308")
        self.assert_rejected("reward icon coverage")

    def test_arc_reward_cannot_unlock_after_only_last_thirty_chapters(self) -> None:
        self.icons["milestones"]["arc_reward"]["requires_all_chapters"] = sorted(verify.QUESTS)
        self.assert_rejected("all 50 chapters")

    def test_witnessed_arc_reward_quantities_and_grouping_are_retained(self) -> None:
        slots = self.icons["rewards"]["reward03_01_0001"]["slots"]
        self.assertEqual([(s["item_id"], s["count_min"], s["count_max"], s["group"]) for s in slots], [
            ("item01_0130801", 1, 1, "A"), ("item07_0040003", 5, 5, "B"),
            ("item07_0040008", 5, 5, "B"), ("item07_0040013", 5, 5, "B"),
            ("item07_0040018", 5, 5, "B"), ("item11_0000101", 70000, 70000, "C")])

    def test_icon_needs_all_native_suffixes(self) -> None:
        self.icons["icons"]["item07_0040001"]["object_aliases"].pop("item07_0040001_91")
        self.assert_rejected("native suffix coverage")

    def test_icon_alias_cannot_name_an_unavailable_source_object(self) -> None:
        self.icons["icons"]["item07_0040001"]["object_aliases"]["item07_0040001_91"] = "absent"
        self.assert_rejected("alias missing")

    def test_stone_fallback_must_keep_attribute(self) -> None:
        row = self.icons["icons"]["item07_0040001"]
        row["selected_asset"] = row["visual_fallback"] = "item07_0040010"
        row["asset_proof"] = "item/item07_0040010"
        row["fallback_item_id"] = "item07_0040010"
        row["object_aliases"] = {k: "item07_0040010_01" for k in row["object_aliases"]}
        self.assert_rejected("stone attribute differs")

    def test_transparent_proof_is_rejected(self) -> None:
        next(iter(self.visual["asset_proofs"].values()))["alpha_max"] = 0
        self.assert_rejected("transparent/black")

    def test_black_variant_is_rejected_even_when_primary_is_visible(self) -> None:
        proof = self.icons["asset_proofs"]["item/item07_0040005"]
        proof["textures"]["item07_0040005_91"]["rgb_max"] = 0
        self.assert_rejected("black texture")

    def test_synthetic_source_is_rejected(self) -> None:
        next(iter(self.icons["asset_proofs"].values()))["synthetic"] = True
        self.assert_rejected("synthetic source")

    def test_known_base_directory_compat_pixels_cannot_be_claimed_real(self) -> None:
        next(iter(self.icons["asset_proofs"].values()))["sha256"] = next(iter(verify.SYNTHETIC_HASHES))
        self.assert_rejected("known synthetic pixels")

    def test_local_path_is_rejected_before_audit(self) -> None:
        self.icons["notice"] = "Z:/private/forbidden"
        self.assert_rejected("local absolute path")

    def test_runtime_scope_cannot_be_claimed_without_acceptance(self) -> None:
        self.visual["client_verified"] = True
        self.assert_rejected("content-only scope")

    def test_duplicate_json_keys_are_rejected(self) -> None:
        with self.assertRaisesRegex(verify.ContentError, "duplicate JSON key"):
            json.loads('{"message":{"p":1,"p":2}}', object_pairs_hook=verify.unique_pairs)

    def test_asset_reader_blocks_traversal_without_unity_or_runtime(self) -> None:
        reader = verify.AssetReader.__new__(verify.AssetReader)
        with tempfile.TemporaryDirectory() as directory:
            reader.root = Path(directory).resolve()
            with self.assertRaisesRegex(verify.ContentError, "unsafe relative"):
                reader.bytes("../outside")

    def test_source_hash_change_is_rejected_before_parsing(self) -> None:
        reader = verify.AssetReader.__new__(verify.AssetReader)
        reader.bytes = Mock(return_value=b"tampered")
        with self.assertRaisesRegex(verify.ContentError, "source table hash differs"):
            reader.table("example", {"path": "tables/example.json", "text_asset": None, "sha256": "0" * 64})

    def test_unused_malformed_description_does_not_hide_valid_native_name(self) -> None:
        reader = verify.AssetReader.__new__(verify.AssetReader)
        reader.tables = {}
        raw = b'{"message":{"NAME":{"id":"NAME","tw":"name",},"DESC":{"tw":"bad\\q"}}}'
        reader.bytes = Mock(return_value=raw)
        document = reader.table("item08Message", {"path": "tables/item08Message.json", "text_asset": None,
                                                 "sha256": hashlib.sha256(raw).hexdigest()})
        self.assertEqual(document["NAME"]["tw"], "name")

    def test_cli_does_not_print_private_os_error_path(self) -> None:
        output = io.StringIO()
        with patch.object(verify, "load_pack", side_effect=FileNotFoundError("Z:/private/secret")), patch("sys.stdout", output):
            self.assertEqual(verify.main([]), 1)
        self.assertNotIn("Z:/", output.getvalue())
        self.assertEqual(json.loads(output.getvalue())["issues"], 1)


if __name__ == "__main__":
    unittest.main()
