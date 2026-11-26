"""Portable offline tests; real media is opt-in through environment variables."""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import io
import json
import os
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import build_gacha_raid_media_assets as media


class MediaBuilderSyntheticTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write_json(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value), encoding="utf-8")

    def synthetic_tables(self):
        tables, cfg = self.root / "tables", media.load_config()
        data = {
            "character": {"chara1_00001_01": {"images": "chara1_00001"}},
            "item01": {"item01_0000101": {"enable": True, "category": "character",
                "parameterId": "chara1_00001_01", "nameId": "name"},
                "item01_0000201": {"enable": True, "category": "jewel"}},
            "raidBoss": {"boss1": {"images": "cch2_00001", "name": "boss_name"},
                         "boss2": {"images": "cch2_00001", "name": "boss_name"}},
            "onoff_table": {name: {"enable1": True} for name in
                ["Onikuji_V", "Onikuji_R", "Onikuji_G", "Onikuji_Y", "Onikuji_D"]},
        }
        for name, value in data.items():
            self.write_json(tables / (name + ".json"), {name: value})
        for pool in cfg["pools"]:
            self.write_json(tables / (pool + ".json"), {pool: {
                "prize": {"id": "item01_0000101", "weight": 1},
                "jewel": {"id": "item01_0000201", "weight": 1},
                "disabled": {"id": "item01_0000101", "weight": 0}}})
        self.write_json(tables / "item01Message.json", {"message": {"name": {"tw": "TEST NAME"}}})
        self.write_json(tables / "monsterMessage.json", {"message": {"boss_name": {"tw": "TEST BOSS"}}})
        return tables, cfg

    def test_config_validates_all_categories_and_required_names(self):
        cfg = media.load_config()
        self.assertEqual(set(cfg["categories"]), media.CATEGORIES)
        for key, value in [("schema_version", 2), ("fallback_label", ""),
                           ("gacha_suffixes", ["_3_01"]), ("pools", ["../escape"] * 5)]:
            broken = dict(cfg, **{key: value})
            path = self.root / "bad.json"
            self.write_json(path, broken)
            with self.assertRaises(ValueError):
                media.load_config(path)

    def test_request_names_match_distinct_pc_accessors(self):
        self.assertEqual(media.request_hash("mm_02"), "5b7ebaae6b9ea0a8e79c014237bb83cd")
        self.assertEqual(media.request_hash("mm_03"), "59e9ae6514c76974d2a354b0b6cb580e")
        self.assertEqual(media.relative_asset("raid_boss", "cch2_00148_01"),
            "bundles/cch/" + media.request_hash("cch2_00148_01_3_01") + ".unity3d")
        self.assertEqual(media.relative_asset("gacha_chara", "chara1_00001_01"),
            "bundles/chara/" + media.request_hash("chara1_00001_01") + ".unity3d")
        self.assertEqual(media.source_alias("chara1_00001_01_3_01"), "cch1_00001_01_3_01")
        self.assertIsNone(media.source_alias("chara1_00001_02_3_01"))
        self.assertIsNone(media.source_alias("chara1_00001_01_1_03"))

    def test_real_table_shape_resolves_names_and_deduplicates_slots(self):
        tables, cfg = self.synthetic_tables()
        rows, pools = media.targets(tables, cfg, media.CATEGORIES)
        self.assertEqual(len(rows), 4)
        self.assertEqual(sum(map(len, pools.values())), 5)
        chara, = [r for r in rows if r["category"] == "gacha_chara"]
        self.assertEqual(chara["name"], "TEST NAME")
        self.assertEqual(len(chara["required"]), 3)
        raid, = [r for r in rows if r["category"] == "raid_boss"]
        self.assertEqual(raid["ids"], ["boss1", "boss2"])
        selected, empty_pools = media.targets(tables, cfg, {"battle_bgm"})
        self.assertEqual([r["logical"] for r in selected], ["mm_14", "mm_15"])
        self.assertEqual(empty_pools, {})
        with self.assertRaises(ValueError):
            media.targets(tables, cfg, set())

    def test_closed_pool_is_an_error_not_silent_scope_reduction(self):
        tables, cfg = self.synthetic_tables()
        self.write_json(tables / "onoff_table.json", {"onoff_table": {}})
        with self.assertRaisesRegex(ValueError, "not open"):
            media.targets(tables, cfg, {"gacha_chara"})

    def test_output_never_overwrites_or_overlaps_inputs(self):
        protected = self.root / "live" / "assets"
        for output in [protected, protected / "review", self.root]:
            with self.assertRaisesRegex(ValueError, "overlaps"):
                media.validate_output(output, [protected])
        output = self.root / "offline"
        output.mkdir()
        (output / "keep").write_bytes(b"untouched")
        with self.assertRaisesRegex(ValueError, "new or empty"):
            media.validate_output(output, [])
        self.assertEqual((output / "keep").read_bytes(), b"untouched")

    def byte_manifest(self):
        logical = "mm_14"
        rel = media.relative_asset("battle_bgm", logical)
        data = b"synthetic fixture, not a Unity asset"
        output = self.root / rel
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes(data)
        rows = [dict(category="battle_bgm", logical=logical, status="audio_fallback")]
        manifest = dict(schema_version=1, reversible=True, targets=rows, pools={},
            summary=media.summarize(rows, {}), files=[dict(relative=rel, logical=logical,
                category="battle_bgm", request_hash=media.request_hash(logical),
                provenance="audio_fallback", reversible=True, source_bundle={"object": "mm_02"},
                required=[logical], bytes=len(data), sha256=media.sha(data))])
        path = self.root / media.MANIFEST
        self.write_json(path, manifest)
        return path, manifest, output

    def test_byte_checks_detect_corruption_and_unlisted_outputs(self):
        path, manifest, output = self.byte_manifest()
        self.assertTrue(media.verify_manifest(path, containers=False)["verified"])
        output.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "SHA256"):
            media.verify_manifest(path, containers=False)
        output.write_bytes(b"synthetic fixture, not a Unity asset")
        extra = output.with_name("unexpected.unity3d")
        extra.write_bytes(b"unlisted")
        with self.assertRaisesRegex(ValueError, "unlisted"):
            media.verify_manifest(path, containers=False)

    def test_corrupt_manifest_cli_reports_error_without_traceback(self):
        path = self.root / media.MANIFEST
        for content in ['{"schema_version": 1, "reversible": true}',
                        '{"schema_version": 1, "reversible": true, "files": null}', '{broken JSON']:
            path.write_text(content, encoding="utf-8")
            with self.subTest(content=content), patch("sys.stderr", new_callable=io.StringIO) as stderr:
                self.assertEqual(media.main(["--verify-manifest", str(path)]), 1)
                self.assertTrue(stderr.getvalue().strip())
                self.assertNotIn("Traceback", stderr.getvalue())

    def test_avatar_uses_config_size_center_crop_and_lanczos_without_changing_source(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("avatar raster checks require optional Pillow")
        cfg = media.load_config()
        image = Image.new("RGBA", (512, 768), "green")
        image.paste("red", (0, 0, 512, 128))
        image.paste("blue", (0, 640, 512, 768))
        original = image.tobytes()
        avatar = media.avatar_image(image, cfg)
        self.assertEqual(avatar.size, (128, 128))
        self.assertEqual(avatar.getpixel((64, 64)), (0, 128, 0, 255))
        for corner in [(0, 0), (127, 127)]:
            red, green, blue, alpha = avatar.getpixel(corner)
            # LANCZOS may sample just outside the crop at its boundary; it
            # must still crop away the red/blue bands rather than stretch them.
            self.assertGreater(green, 100)
            self.assertLess(max(red, blue), 32)
            self.assertEqual(alpha, 255)
        self.assertEqual(image.tobytes(), original)
        square = Image.new("RGBA", (1024, 1024), "navy")
        square.paste("gold", (300, 300, 700, 700))
        expected = square.resize((128, 128), Image.Resampling.LANCZOS)
        self.assertEqual(media.avatar_image(square, cfg).tobytes(), expected.tobytes())
        custom = deepcopy(cfg)
        custom["fallback_sizes"]["_1_01"] = [64, 96]
        self.assertEqual(media.avatar_image(image, custom).size, (64, 96))

    def test_manifest_rejects_path_escape_wrong_hash_and_false_provenance(self):
        path, manifest, _output = self.byte_manifest()
        for update in [{"relative": "../escape"}, {"relative": "C:/escape"},
                       {"relative": "bundles\\escape"}, {"request_hash": "0" * 32},
                       {"provenance": "original"}, {"reversible": False}, {"source_bundle": None}]:
            broken = deepcopy(manifest)
            broken["files"][0].update(update)
            self.write_json(path, broken)
            with self.assertRaises(ValueError):
                media.verify_manifest(path, containers=False)

    def test_source_digest_rechecked_before_read(self):
        source = self.root / "original"
        source.write_bytes(b"original bytes")
        record = dict(media.fingerprint(source), payload_sha256=media.sha(b"original bytes"))
        self.assertEqual(media.load_source(record), b"original bytes")
        source.write_bytes(b"changed bytes!")
        with self.assertRaisesRegex(ValueError, "changed"):
            media.load_source(record)

    def test_original_ape_preserves_pcm_and_rejects_lossy_or_truncated_decode(self):
        source = bytearray(100)
        source[:4] = b"MAC "
        struct.pack_into("<H", source, 4, 3990)
        struct.pack_into("<I", source, 8, 52)
        struct.pack_into("<IIIHHI", source, 56, 4, 4, 1, 16, 2, 44100)
        pcm = struct.pack("<8h", *range(8))
        with patch.object(media.subprocess, "run", return_value=SimpleNamespace(stdout=pcm)):
            wav, proof = media.decode_original_ape(bytes(source), Path("decoder"))
        self.assertEqual(proof["pcm_sha256"], media.sha(pcm))
        self.assertEqual((proof["frames"], proof["channels"], proof["sample_width"]), (4, 2, 2))
        self.assertEqual(media.pcm_proof(wav), proof)
        with patch.object(media.subprocess, "run", return_value=SimpleNamespace(stdout=pcm)) as process:
            media.decode_original_ape(bytes(source), Path("decoder"), Path("original.ape"))
            self.assertIn("original.ape", process.call_args.args[0])
            self.assertIsNone(process.call_args.kwargs["input"])
        with patch.object(media.subprocess, "run", return_value=SimpleNamespace(stdout=pcm[:-2])):
            with self.assertRaisesRegex(ValueError, "truncated"):
                media.decode_original_ape(bytes(source), Path("decoder"))
        struct.pack_into("<H", source, 68, 24)
        with self.assertRaisesRegex(ValueError, "PCM16"):
            media.decode_original_ape(bytes(source), Path("decoder"))

    def test_named_original_ost_is_inventoried_without_guessing_other_tracks(self):
        cfg = media.load_config()
        album = self.root / "album"
        album.mkdir()
        for name in [cfg["original_ost"]["mm_14"]["filename"], "13. unrelated.ape"]:
            (album / name).write_bytes(b"fixture")
        with patch.dict("sys.modules", {"UnityPy": SimpleNamespace()}):
            sources, inventory = media.scan_sources([album], [], {"mm_14", "mm_15"}, cfg["original_ost"])
        self.assertEqual(set(sources), {"mm_14"})
        self.assertEqual(sources["mm_14"][0]["kind"], "OriginalOST")
        self.assertEqual(len(inventory["files"]), 2)

    def test_transparent_and_flat_textures_fail_without_optional_packages(self):
        image = SimpleNamespace(getchannel=lambda _: SimpleNamespace(histogram=lambda: [20] + [0]*255))
        item = SimpleNamespace(m_Name="test", image=SimpleNamespace(convert=lambda _: image))
        texture = SimpleNamespace(path_id=2, platform=7, type=SimpleNamespace(name="Texture2D"), read=lambda: item)
        bundle = SimpleNamespace(path_id=1, type=SimpleNamespace(name="AssetBundle"), read_typetree=lambda: {
            "m_Container": [("test", {"asset": {"m_FileID": 0, "m_PathID": 2}})]})
        fake_unity = SimpleNamespace(load=lambda _: SimpleNamespace(objects=[bundle, texture]))
        image.convert = lambda _: SimpleNamespace(getextrema=lambda: [(0, 0)]*3)
        with patch.dict("sys.modules", {"UnityPy": fake_unity}), patch(
                "tools.port_legacy_media.unpack_pc", return_value=(b"", "archive", b"")):
            with self.assertRaisesRegex(ValueError, "transparent or flat"):
                media.inspect_bundle(b"fake", ["test"])
            image.getchannel = lambda _: SimpleNamespace(histogram=lambda: [0, 20] + [0]*254)
            with self.assertRaisesRegex(ValueError, "transparent or flat"):
                media.inspect_bundle(b"fake", ["test"])
            with self.assertRaisesRegex(ValueError, "missing"):
                media.inspect_bundle(b"fake", ["wrong"])

    def test_original_only_never_calls_fallback_generator(self):
        tables, _cfg = self.synthetic_tables()
        args = SimpleNamespace(config=media.CONFIG, category=["gacha_chara"], disable_category=[],
            tables=tables, bundles=self.root / "inputs", source_root=[], survey_root=[],
            output=self.root / "review", font=None, original_only=True, inventory=None)
        with patch.dict("sys.modules", {"UnityPy": SimpleNamespace()}), patch.object(
                media, "scan_sources", return_value=({}, {"roots": [], "files": []})), patch.object(
                media, "fallback_image", side_effect=AssertionError("fallback called")):
            result = media.build(args)
        self.assertEqual(result["verification"]["files"], 0)
        self.assertEqual(result["summary"]["gacha_chara"], {"unresolved": 1})
        self.assertFalse((args.output / "bundles").exists())
        self.assertEqual(media.read_json(args.output / media.MANIFEST)["audio_scope"], media.AUDIO_SCOPE)

    def test_no_environment_has_no_implicit_real_disk_dependency(self):
        with patch.dict(os.environ, {}, clear=True):
            case = MediaBuilderRealReviewTest("test_opt_in_review_full_manifest")
            result = unittest.TestResult()
            case.run(result)
        self.assertEqual(len(result.skipped), 1)
        self.assertEqual(result.errors + result.failures, [])


class MediaBuilderRealReviewTest(unittest.TestCase):
    def test_opt_in_review_full_manifest(self):
        review = os.environ.get("ONISOUL_MEDIA_REVIEW_DIR")
        tables = os.environ.get("ONISOUL_REAL_TABLE_DIR")
        if not review or not tables:
            self.skipTest("set ONISOUL_MEDIA_REVIEW_DIR and ONISOUL_REAL_TABLE_DIR for real media")
        if not all(importlib.util.find_spec(name) for name in ["UnityPy", "PIL"]):
            self.skipTest("real container checks require optional UnityPy/Pillow")
        path = Path(review) / media.MANIFEST
        manifest = media.read_json(path)
        result = media.verify_manifest(path)
        self.assertTrue(result["verified"])
        self.assertGreater(result["files"], 0)
        expected, pools = media.targets(Path(tables), media.load_config(), media.CATEGORIES)
        self.assertEqual([(r["category"], r["logical"]) for r in expected],
                         [(r["category"], r["logical"]) for r in manifest["targets"]])
        self.assertEqual(manifest["pools"], pools)
        self.assertEqual(sum(map(len, pools.values())), 233)
        self.assertEqual(sum(len(r["ids"]) for r in expected if r["category"] == "raid_boss"), 147)
        self.assertEqual(sum(r["category"] == "raid_boss" for r in expected), 137)
        self.assertFalse(any(r["status"] == "unresolved" for r in manifest["targets"]))
        self.assertEqual(manifest["audio_scope"], media.AUDIO_SCOPE)
        cfg = media.load_config()
        for row in manifest["files"]:
            if row["category"] == "gacha_chara":
                self.assertEqual(row["avatar_size"], cfg["fallback_sizes"]["_1_01"])
                avatar, = row["auxiliary_verification"]["objects"]
                self.assertEqual(avatar["name"], row["logical"] + "_1_01")
                self.assertEqual((avatar["width"], avatar["height"]), (128, 128))
                self.assertGreater(avatar["visible_pixels"], 0)
        for row in manifest["table_inputs"]:
            self.assertEqual(media.fingerprint(Path(row["path"])), row)
        for row in manifest["targets"]:
            if row["status"] == "existing_valid":
                existing = row["existing"]
                self.assertEqual(media.fingerprint(Path(existing["path"])),
                    {k: existing[k] for k in ["path", "bytes", "sha256"]})


if __name__ == "__main__":
    unittest.main()
