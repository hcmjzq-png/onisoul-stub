"""Offline content/graph tests and real PC-image decoder fixtures; no game instance."""
from copy import deepcopy
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import unittest

from tools.port_legacy_media import pack_pc, unpack_pc
from tools.story_s23_assets import inspect_bundle, texture_objects
from tools.verify_story_s23_content import ROOT, load_inputs, relative_path, summary, validate, verify_assets

try:
    from PIL import Image
except ImportError:
    Image = None


def fixture_bundle(case: dict, *, platform: int = 7, fmt: int = 4) -> bytes:
    """A complete, small serialized v9/UnityWeb v3 bundle, with inline RGBA32."""
    name = b"cch_fixture"
    texture = struct.pack("<i", len(name)) + name
    texture += b"\0" * ((-len(texture)) % 4)
    width, height = case["width"], case["height"]
    pixels = b"".join(bytes(case["rgba"][i % 2]) for i in range(width * height))
    texture += struct.pack("<4i", width, height, len(pixels), fmt)
    texture += b"\0\1\1\0" + struct.pack("<8i", 1, 2, 1, 1, 0, 1, 0, 0)
    texture += struct.pack("<i", len(pixels)) + pixels
    metadata = b"3.5.7f6\0" + struct.pack("<2i", platform, 1)
    metadata += struct.pack("<i", 28) + b"Texture2D\0Base\0" + struct.pack("<6i", -1, 0, 0, 1, 0, 0)
    metadata += struct.pack("<2i", 0, 1)  # 32-bit ids, one object
    metadata += struct.pack("<iIIiHH", 1, 0, len(texture), 28, 28, 0)
    metadata += struct.pack("<2i", 0, 0) + b"\0"  # external/script counts, user info
    offset = (20 + len(metadata) + 15) & ~15
    serialized = (struct.pack(">4I", len(metadata), offset + len(texture), 9, offset)
                  + b"\0" * 4 + metadata).ljust(offset, b"\0") + texture
    header = b"UnityWeb\0" + struct.pack(">I", 3) + b"3.x.x\0" + b"3.5.7f6\0" + b"\0" * 32
    return pack_pc(header, "CustomAssetBundle-fixture", serialized)


class StoryS23ContentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = load_inputs()

    def setUp(self):
        self.data = deepcopy(self.original)
        self.dialogue, self.visual, self.inputs, self.inventory = self.data[:4]

    def errors(self):
        return validate(*self.data)

    def assertError(self, fragment):
        errors = self.errors()
        self.assertTrue(any(fragment in e for e in errors), errors)

    def test_twenty_chapters_all_474_ids_and_manuscript_are_complete(self):
        self.assertEqual(self.errors(), [])
        report = summary(self.dialogue, self.visual)
        self.assertEqual(report["body_sources"], {"author_completed": 474})
        self.assertEqual(report["render_modes"], {"message": 428, "choice": 7, "battle_annotation": 39})
        self.assertEqual(report["disabled_branches"], 10)
        self.assertEqual(report["remaining_transparent_overrides"], 0)

    def test_missing_chapter_fails(self):
        self.dialogue["chapters"].pop()
        self.assertError("chapter identity/order")

    def test_missing_page_fails(self):
        self.dialogue["chapters"][0]["pages"].pop()
        self.assertError("complete ordered page IDs")

    def test_duplicate_page_and_cross_chapter_jump_fail(self):
        page = self.dialogue["chapters"][0]["pages"][1]
        page["id"] = "E01-C01-P001"
        page["next"] = "E02-C01-P001"
        self.assertError("duplicate page")
        self.assertError("next link")

    def test_empty_body_and_native_control_fail(self):
        self.dialogue["chapters"][0]["pages"][0]["text_cn"] = " "
        self.dialogue["chapters"][0]["pages"][1]["text_cn"] = "不能提前分页@"
        self.assertError("empty/non-Chinese body")
        self.assertError("native controls")

    def test_source_label_and_unsubstantiated_video_claim_fail(self):
        self.dialogue["chapters"][0]["pages"][0]["source"] = "original"
        self.dialogue["chapters"][0]["pages"][1]["source"] = "video_verified"
        self.assertError("body source")
        self.assertError("manuscript provenance drift")

    def test_changing_to_another_valid_speaker_still_fails(self):
        page = self.dialogue["chapters"][0]["pages"][16]  # girl
        page.update(speaker_id="heishi", display_name="士兵")
        self.assertError("reference speaker mismatch")

    def test_display_name_must_match_speaker_identity(self):
        self.dialogue["chapters"][0]["pages"][6]["display_name"] = "枫"
        self.assertError("speaker/display mismatch")

    def test_choice_placeholders_and_lost_choice_modes_fail(self):
        choice = self.dialogue["chapters"][0]["choice_points"][0]
        choice["labels"][0] = "剧情生成中"
        self.dialogue["chapters"][0]["pages"][31]["render_mode"] = "message"
        self.assertError("placeholder text")
        self.assertError("render mode")

    def test_unrecorded_branch_cannot_be_enabled(self):
        self.dialogue["branches"][1].update(state="启用", target="E01-C01-P033")
        self.assertError("recorded branch state")

    def test_unrecorded_result_remains_disabled_and_honest(self):
        self.dialogue["branches"][1]["result_text_cn"] = "这里不能伪造另一条原版结局。"
        self.assertError("must not invent a result")

    def test_continuation_and_branch_count_cannot_drift(self):
        self.dialogue["branches"][0]["recorded_continuation"] = "E02-C01-P001"
        self.dialogue["branches"].pop()
        self.assertError("branches: count")
        self.assertError("recorded branch recorded_continuation")

    def test_visual_map_covers_speakers_bosses_and_section_backgrounds(self):
        self.visual["mappings"] = [m for m in self.visual["mappings"] if m["requested_asset"] != "qbg4_0360_01"]
        self.assertError("missing referenced assets")

    def test_fallback_cannot_claim_an_original_hit(self):
        row = next(m for m in self.visual["mappings"] if m["source"] == "visual_fallback")
        row["source"] = "original_asset"
        self.assertError("false original claim")

    def test_transparent_and_synthetic_catalog_images_fail(self):
        self.visual["catalog"][0]["evidence"]["real_image"] = False
        self.visual["catalog"][1]["id"] = "cch2_99015_01_3_01"
        self.assertError("non-image catalog entry")
        self.assertError("synthetic art in catalog")

    def test_catalog_snapshot_cannot_be_forged(self):
        self.visual["catalog"][0]["evidence"]["pixel_sha256"] = "0" * 64
        self.assertError("inventory evidence mismatch")

    def test_relative_paths_and_machine_path_privacy(self):
        self.visual["catalog"][0]["path"] = "../outside.unity3d"
        self.dialogue["speakers"]["mino"]["source_name"] = "Z:" + "/fixture/private"
        self.assertError("invalid asset path")
        self.assertError("absolute machine path")
        for value in ("../x", "a/../x", "/x", "a\\x", "https://example.test/x"):
            self.assertFalse(relative_path(value), value)

    def test_no_invisible_tint_or_unintended_black_page(self):
        self.visual["mappings"][0]["tint_rgba"] = [0, 0, 0, 0]
        self.dialogue["chapters"][0]["pages"][0].update(background=None, intentional_black=True)
        self.assertError("invisible tint")
        self.assertError("unintended empty background")

    def test_author_input_manifest_points_at_this_data(self):
        self.inputs["dialogue"] = "config/patrol-story.json"
        self.assertError("inputs: data files")


class StoryS23DecoderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = json.loads((ROOT / "tests/fixtures/story_s23/images.json").read_text(encoding="utf-8"))["cases"]

    def test_real_serialized_texture_name_and_bytes_are_read_offline(self):
        texture = texture_objects(fixture_bundle(self.cases[0]))
        self.assertEqual(len(texture), 1)
        self.assertEqual(texture[0][:4], ("cch_fixture", 64, 64, 4))
        self.assertEqual(len(texture[0][4]), 64 * 64 * 4)

    def test_decoder_rejects_non_pc_or_invalid_bundle(self):
        with self.assertRaisesRegex(ValueError, "platform"):
            texture_objects(fixture_bundle(self.cases[0], platform=13))
        with self.assertRaises((ValueError, IndexError, struct.error)):
            texture_objects(b"broken")

    @unittest.skipIf(Image is None, "optional Pillow is required for image decode fixtures")
    def test_visible_transparent_flat_and_tiny_fixture_images(self):
        with TemporaryDirectory() as directory:
            for case in self.cases:
                with self.subTest(case=case["name"]):
                    path = Path(directory) / "fixture.unity3d"
                    path.write_bytes(fixture_bundle(case))
                    evidence = inspect_bundle(path)[0]
                    self.assertEqual(evidence["real_image"], case["real_image"])
                    self.assertEqual(evidence["width"], case["width"])

    @unittest.skipIf(Image is None, "optional Pillow is required for image decode fixtures")
    def test_live_check_fixture_accepts_real_image_and_rejects_replacement(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "fixture.unity3d"
            path.write_bytes(fixture_bundle(self.cases[0]))
            evidence = inspect_bundle(path)[0]
            visual = {"catalog": [{"id": "cch_fixture", "path": "fixture.unity3d", "texture_name": "cch_fixture",
                                   "evidence": {k: v for k, v in evidence.items() if k != "asset_name"}}]}
            self.assertEqual(verify_assets(root, visual), [])
            path.write_bytes(fixture_bundle(self.cases[1]))
            self.assertIn("transparent", verify_assets(root, visual)[0])
            path.write_bytes(fixture_bundle(self.cases[0]))
            visual["catalog"][0]["evidence"]["bundle_sha256"] = "0" * 64
            self.assertIn("digest", verify_assets(root, visual)[0])
            visual["catalog"][0]["path"] = "../outside.unity3d"
            self.assertIn("unsafe source path", verify_assets(root, visual)[0])


if __name__ == "__main__":
    unittest.main()
