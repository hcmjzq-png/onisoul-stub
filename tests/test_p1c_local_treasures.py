"""P1-C safety tests; real media is opt-in via environment variables only."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import p1c_local_treasures as audit
from tools import p1c_treasure_delivery as delivery


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source, self.baseline = self.root / "source", self.root / "baseline"
        self.source.mkdir()
        self.baseline.mkdir()
        self.destination, self.archive = self.root / "published", self.root / "withdrawn"
        self.relative = "bundles/item/" + audit.key("item01_0000001")
        target = self.source / self.relative
        target.parent.mkdir(parents=True)
        target.write_bytes(b"synthetic payload used only for installer transaction tests")
        self.original = self.baseline / "bundles/item/existing.unity3d"
        self.original.parent.mkdir(parents=True)
        self.original.write_bytes(b"original must remain unchanged")
        (self.source / "evidence.txt").write_bytes(b"synthetic provenance fixture")
        self.manifest = dict(schema="p1c-local-treasures-v1", records=[dict(
            category="item", logical="item01_0000001", file=self.relative,
            source="captured_original_pc", preimage=None,
            sha256=audit.sha(target.read_bytes()), bytes=target.stat().st_size)],
            evidence_sha256={"evidence.txt": audit.sha((self.source / "evidence.txt").read_bytes())},
            protected_preimages=[dict(file=self.original.relative_to(self.baseline).as_posix(),
                sha256=audit.sha(self.original.read_bytes()), bytes=self.original.stat().st_size)])
        self.save()

    def save(self):
        (self.source / delivery.MANIFEST).write_text(json.dumps(self.manifest), encoding="utf-8")

    def install(self):
        return delivery.install(self.source, self.baseline, self.destination)

    def test_publish_and_rollback_each_use_one_atomic_rename(self):
        original = self.original.read_bytes()
        real_rename = os.rename
        with patch.object(delivery.os, "rename", wraps=real_rename) as rename:
            result = self.install()
            self.assertEqual(rename.call_count, 1)
            self.assertTrue(result["atomic_directory_publication"])
        self.assertEqual((self.destination / self.relative).read_bytes(), (self.source / self.relative).read_bytes())
        with patch.object(delivery.os, "rename", wraps=real_rename) as rename:
            result = delivery.rollback(self.destination, self.archive)
            self.assertEqual(rename.call_count, 1)
            self.assertTrue(result["atomic_directory_withdrawal"])
        self.assertFalse(self.destination.exists())
        self.assertTrue((self.archive / self.relative).is_file())
        self.assertEqual(self.original.read_bytes(), original)

    def test_existing_release_refused_even_empty(self):
        self.destination.mkdir()
        with self.assertRaises(FileExistsError):
            self.install()
        self.assertEqual(list(self.destination.iterdir()), [])

    def test_existing_canonical_target_never_overwritten(self):
        target = self.baseline / self.relative
        target.write_bytes(b"new original arrived after audit")
        with self.assertRaises(FileExistsError):
            self.install()
        self.assertEqual(target.read_bytes(), b"new original arrived after audit")
        self.assertFalse(self.destination.exists())

    def test_preimage_drift_refused_before_publication(self):
        self.original.write_bytes(b"changed baseline")
        with self.assertRaisesRegex(ValueError, "file drift"):
            self.install()
        self.assertFalse(self.destination.exists())

    def test_payload_and_evidence_tampering_refused(self):
        for relative in [self.relative, "evidence.txt"]:
            with self.subTest(relative=relative):
                target = self.source / relative
                before = target.read_bytes()
                target.write_bytes(b"tampered")
                with self.assertRaisesRegex(ValueError, "file drift"):
                    self.install()
                target.write_bytes(before)
        self.assertFalse(self.destination.exists())

    def test_staging_failure_leaves_no_partial_release(self):
        with patch.object(delivery.os, "rename", side_effect=OSError("injected publication failure")):
            with self.assertRaisesRegex(OSError, "publication failure"):
                self.install()
        self.assertFalse(self.destination.exists())
        self.assertEqual(list(self.root.glob(".p1c-stage-*")), [])
        self.assertEqual(list(self.root.glob("*.p1c-lock")), [])

    def test_failed_rollback_rename_keeps_complete_release(self):
        self.install()
        with patch.object(delivery.os, "rename", side_effect=OSError("injected rollback failure")):
            with self.assertRaisesRegex(OSError, "rollback failure"):
                delivery.rollback(self.destination, self.archive)
        self.assertTrue((self.destination / self.relative).is_file())
        self.assertFalse(self.archive.exists())

    def test_rollback_refuses_changed_or_extra_files(self):
        self.install()
        extra = self.destination / "user-file.txt"
        extra.write_text("user data", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unexpected"):
            delivery.rollback(self.destination, self.archive)
        extra.unlink()
        (self.destination / self.relative).write_bytes(b"user changed asset")
        with self.assertRaisesRegex(ValueError, "file drift"):
            delivery.rollback(self.destination, self.archive)
        self.assertTrue(self.destination.exists())
        self.assertFalse(self.archive.exists())

    def test_rollback_refuses_existing_or_cross_parent_archive(self):
        self.install()
        self.archive.mkdir()
        with self.assertRaises(FileExistsError):
            delivery.rollback(self.destination, self.archive)
        with self.assertRaisesRegex(ValueError, "sibling"):
            delivery.rollback(self.destination, self.root / "elsewhere/archive")

    def test_duplicate_replacement_and_reserved_music_rejected(self):
        original = deepcopy(self.manifest)
        for mutation in ("duplicate", "replacement", "reserved"):
            with self.subTest(mutation=mutation):
                self.manifest = deepcopy(original)
                rec = self.manifest["records"][0]
                if mutation == "duplicate":
                    self.manifest["records"].append(deepcopy(rec))
                elif mutation == "replacement":
                    rec["preimage"] = "some hash"
                else:
                    rec.update(category="bgm", logical="mm_14", file="bundles/bgm/" + audit.key("mm_14"),
                               source="repacked_original_client_mp3")
                self.save()
                with self.assertRaises(ValueError):
                    delivery.load_manifest(self.source)

    def test_traversal_and_runtime_write_rejected(self):
        for name in ("../outside", "/absolute", "C:/absolute", "x\\outside", "a/./b", "a//b"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                delivery.safe_file(self.source, name)
        with self.assertRaisesRegex(ValueError, "runtime"):
            delivery.mutation_path(self.root / "OniSoul-Local/assets/release")

    def test_symlink_escape_refused(self):
        target = self.source / "escape"
        try:
            target.symlink_to(self.baseline, target_is_directory=True)
        except OSError:
            self.skipTest("symlink creation is unavailable")
        with self.assertRaises(ValueError):
            delivery.safe_file(self.source, "escape/file")


class MappingAndPixelsTests(unittest.TestCase):
    def test_original_icon_variants_and_wrong_names(self):
        logical = "item11_0001301"
        names = [logical + "_01", logical + "_91"]
        audit.validate_texture_names("item", logical, names, set(names))
        for wrong in ([logical + "_91"], [logical + "_01", logical + "_92"], ["other_01"]):
            with self.subTest(names=wrong), self.assertRaises(ValueError):
                audit.validate_texture_names("item", logical, wrong, set(wrong))

    def test_request_hash_is_utf16le(self):
        self.assertEqual(audit.key("mm_01"), "af2799ae4c9f2dfc4b19182582af84f7.unity3d")
        self.assertNotEqual(audit.key("武将"), hashlib.md5("武将".encode("utf-8")).hexdigest() + ".unity3d")

    def test_id3_repair_is_reversible_and_preserves_unicode(self):
        title = "鬼世太平"
        raw = title.encode("utf-8").decode("latin-1")
        self.assertEqual(audit.restored_tag(raw), title)
        self.assertEqual(audit.restored_tag(title), title)

    def test_mapping_uses_table_fields_and_never_item_row_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "character.json").write_text(json.dumps({"character": {
                "chara1_00001_02": {"images": "chara1_00001"}}}), encoding="utf-8")
            for number in range(1, 17):
                name = f"item{number:02}"
                rows = {"different_row_id": {"iconName": "item01_0000001"}} if number == 1 else {}
                (root / (name + ".json")).write_text(json.dumps({name: rows}), encoding="utf-8")
            result = audit.mappings(root)
            self.assertIn(audit.key("chara1_00001_01"), result["chara"])
            icon = result["item"][audit.key("item01_0000001")]
            self.assertEqual(icon["logical"], "item01_0000001")
            self.assertEqual(icon["refs"][0]["row"], "different_row_id")

    def test_transparent_flat_and_tiny_images_rejected(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("optional Pillow unavailable")
        for image in (Image.new("RGBA", (128, 128)), Image.new("RGBA", (128, 128), "white"),
                      Image.new("RGBA", (1, 1), "red")):
            with self.assertRaises(ValueError):
                audit.inspect_texture(image)
        image = Image.new("RGBA", (128, 128))
        image.putdata([(x % 256, x // 128, x % 251, 255) for x in range(128 * 128)])
        proof = audit.inspect_texture(image)
        self.assertEqual(proof["visible_pixels"], 128 * 128)
        self.assertEqual(proof["pixel_sha256"], audit.sha(image.tobytes()))

    def test_waveform_matching_rejects_unrelated_or_partial_signals(self):
        try:
            import numpy as np
        except ImportError:
            self.skipTest("optional numpy unavailable")
        rng = np.random.default_rng(23)
        a = rng.normal(size=400000).astype("<f4")
        shifted = np.concatenate((np.zeros(127, dtype="<f4"), a * 0.7))
        proof = audit.waveform_match(a.tobytes(), shifted.tobytes())
        self.assertTrue(proof["confirmed"])
        self.assertEqual(proof["lag_samples"], [127] * 3)
        self.assertFalse(audit.waveform_match(a.tobytes(), rng.normal(size=400000).astype("<f4").tobytes())["confirmed"])
        self.assertFalse(audit.waveform_match(a[:100].tobytes(), a.tobytes())["confirmed"])


class ExternalMediaTests(unittest.TestCase):
    def required(self, variable):
        value = os.environ.get(variable)
        if not value:
            self.skipTest(variable + " not set; no local media path defaults")
        path = Path(value)
        if not path.exists():
            self.skipTest(variable + " path unavailable")
        return path

    def test_real_delivery_inventory_and_music_accounting(self):
        root = self.required("P1C_TREASURE_DELIVERY")
        manifest = delivery.load_manifest(root)
        music = json.loads((root / "music-audit.json").read_bytes())
        self.assertEqual(music["table_rows"], 41)
        self.assertEqual(len(music["tracks"]), 20)
        self.assertTrue(all(not row["selected"] for row in music["tracks"]))
        self.assertTrue(all(row["rms"] > 0 for row in music["tracks"]))
        self.assertEqual(len({row["sha256"] for row in music["tracks"]}), 20)
        self.assertTrue(all(r["source_sha256"] == r["sha256"] for r in manifest["records"]))
        self.assertFalse(any(r["logical"] in audit.RESERVED_BGM for r in manifest["records"]))

    def test_real_mp3_repack_roundtrip_and_crc_failure(self):
        root = self.required("P1C_TREASURE_DELIVERY")
        baseline = self.required("P1C_BASELINE_ROOT")
        sound = self.required("P1C_SOUND_ROOT")
        ffmpeg = self.required("P1C_FFMPEG")
        music = json.loads((root / "music-audit.json").read_bytes())
        confirmed = [r for r in music["tracks"] if r["status"] == "confirmed_already_present"]
        self.assertTrue(confirmed, "need an actual authoritative original-PC match")
        row = confirmed[0]
        source = (sound / row["file"]).read_bytes()
        template = (baseline / "bundles/bgm" / audit.key(row["logical"])).read_bytes()
        blob, proof = audit.repack_mp3(source, template, row["logical"], ffmpeg)
        self.assertEqual(proof["source"], "repacked_original_client_mp3")
        self.assertGreaterEqual(proof["decoded_snr_db"], 24)
        # QA output is kept separate and never counted/installed as a missing BGM.
        qa = root / "qa"
        qa.mkdir(exist_ok=True)
        target = qa / "mp3-roundtrip.unity3d"
        if target.exists():
            self.assertEqual(audit.sha(target.read_bytes()), audit.sha(blob), "existing QA result drifted")
        else:
            with target.open("xb") as stream:
                stream.write(blob)
        import UnityPy
        clip, = [o for o in UnityPy.load(blob).objects if o.type.name == "AudioClip"]
        ogg = bytearray(clip.read_typetree()["m_AudioData"])
        ogg[-1] ^= 1
        with self.assertRaisesRegex(ValueError, "CRC"):
            audit.ogg_proof(bytes(ogg), ffmpeg)
        with self.assertRaisesRegex(ValueError, "reserved"):
            audit.repack_mp3(source, template, "mm_14", ffmpeg)


if __name__ == "__main__":
    unittest.main()
