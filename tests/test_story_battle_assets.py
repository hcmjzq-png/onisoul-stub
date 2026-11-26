"""Asset evidence, unsafe-output guards and optional pixel QA; no game/DB IO."""
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from tools import verify_story_battle_assets as verify
from tools import build_story_battle_visuals as build

try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None
try:
    import UnityPy
except ImportError:
    UnityPy = None


class StoryBattleAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.doc = json.loads(verify.DEFAULT_CONFIG.read_text(encoding="utf-8"))

    def test_complete_snapshot_does_not_claim_playable_or_installed(self):
        stats = verify.validate_manifest(self.doc)
        self.assertEqual(stats["sections"], 760)
        self.assertEqual(stats["monsters"], 82)
        self.assertTrue(stats["snapshot_only"])
        self.assertFalse(stats["client_verified"])
        self.assertFalse(self.doc["observed"]["zero_missing"])

    def test_client_hash_is_utf16le_without_extension(self):
        self.assertEqual(verify.bundle_key("vsBattle"), "ec7eb72b0c3a6d0d07f2445ffe4645e9.unity3d")
        self.assertEqual(verify.bundle_key("vsBattleAssets"), "56f270161dfd00d357c585cd7c9f4407.unity3d")

    def test_bad_paths_rejected_before_filesystem_access(self):
        for name in ("../x", "/root", "C:/x", "a\\x", "a/../../x", "x\0y", "x\ny"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                verify.safe_relative(name)

    def test_missing_scope_is_not_success(self):
        doc = deepcopy(self.doc)
        del doc["scopes"]["quest_1_0000/1_1_10"]
        with self.assertRaisesRegex(ValueError, "scope"):
            verify.validate_manifest(doc)

    def test_known_missing_assets_cannot_be_reported_as_zero_missing(self):
        doc = deepcopy(self.doc)
        doc["observed"]["zero_missing"] = True
        with self.assertRaisesRegex(ValueError, "false zero-missing"):
            verify.validate_manifest(doc)

    def test_hash_drift_and_unlabelled_fallback_rejected(self):
        for mutation in ("path", "label"):
            doc = deepcopy(self.doc)
            row = next(x for x in doc["assets"].values()
                       if x.get("remediation", {}).get("classification") == "visual_fallback")
            if mutation == "path":
                row["path"] = "bundles/cch/incorrect.unity3d"
            else:
                row["remediation"]["label"] = ""
            with self.assertRaises(ValueError):
                verify.validate_manifest(doc)

    def test_review_output_cannot_overlap_runtime_or_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "runtime"
            assets = runtime / "assets/pc"
            assets.mkdir(parents=True)
            for out in (assets / "review", runtime / "server/review", runtime,
                        Path(tmp), assets / "../review"):
                with self.subTest(out=out), self.assertRaises(ValueError):
                    build.review_destination(out, [assets])
            good = build.review_destination(Path(tmp) / "candidate-review", [assets])
            self.assertFalse(good.exists())

    def test_existing_review_and_implicit_destination_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            for out in (Path(tmp), Path(tmp) / "output"):
                with self.assertRaises(ValueError):
                    build.review_destination(out, [])

    def test_read_only_audit_output_refuses_runtime_siblings(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = Path(tmp) / "installation"
            assets = runtime / "assets/pc"
            for target in (assets / "audit.json", runtime / "server/audit.json"):
                with self.assertRaises(ValueError):
                    verify.check_report_output(target, [assets])
            verify.check_report_output(Path(tmp) / "audit.json", [assets])

    def test_pin_detects_changed_source_before_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "source.bin").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "hash changed"):
                build.pinned(root, "source.bin", verify.sha(b"original"))

    def test_json_outputs_are_create_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "audit.json"
            verify.write_new_json(target, {"first": True})
            with self.assertRaises(FileExistsError):
                verify.write_new_json(target, {"second": True})
            self.assertEqual(json.loads(target.read_text(encoding="utf-8")), {"first": True})

    def test_default_cli_needs_no_optional_modules(self):
        import builtins
        real_import = builtins.__import__
        def guarded(name, *args, **kwargs):
            if name == "UnityPy" or name.startswith("PIL"):
                raise ImportError("analysis module intentionally unavailable")
            return real_import(name, *args, **kwargs)
        with patch("builtins.__import__", guarded):
            self.assertEqual(verify.main([]), 0)

    @unittest.skipIf(Image is None, "optional Pillow is not installed")
    def test_invisible_and_flat_images_fail_but_real_pixels_pass(self):
        transparent = Image.new("RGBA", (128, 128))
        self.assertFalse(verify.image_proof(transparent)["real_image"])
        flat = Image.new("RGBA", (128, 128), (100, 100, 100, 255))
        self.assertFalse(verify.image_proof(flat)["real_image"])
        ImageDraw.Draw(flat).rectangle((15, 15, 100, 100), fill=(220, 20, 20, 255))
        self.assertTrue(verify.image_proof(flat)["real_image"])

    @unittest.skipIf(Image is None, "optional Pillow is not installed")
    def test_fallback_label_changes_only_review_pixels(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            image = Image.new("RGBA", (128, 128), (0, 0, 0, 0))
            ImageDraw.Draw(image).rectangle((15, 15, 100, 100), fill=(220, 20, 20, 255))
            path = root / "portrait.png"
            image.save(path)
            raw = path.read_bytes()
            plan = {"root": "art", "path": path.name, "format": "image",
                    "sha256": verify.sha(raw), "pixel_sha256": verify.sha(image.tobytes()),
                    "classification": "visual_fallback", "label": "COMPAT"}
            result = build.load_source(plan, {"art": root})
            self.assertNotEqual(verify.sha(result.tobytes()), plan["pixel_sha256"])
            self.assertEqual(path.read_bytes(), raw)

    @unittest.skipIf(UnityPy is None or Image is None, "optional UnityPy/Pillow is not installed")
    def test_corrupt_bundle_never_becomes_asset_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            rel = "bundles/cch/" + verify.bundle_key("cch_test")
            path = root / rel
            path.parent.mkdir(parents=True)
            path.write_bytes(b"broken UnityWeb file")
            doc = {"assets": {"cch/cch_test": {"path": rel,
                   "requests": [{"name": "cch_test", "type": "Texture2D"}]}}, "music": {}}
            result = verify.audit(doc, root)
            self.assertFalse(result["zero_missing"])
            self.assertNotEqual(result["assets"]["cch/cch_test"]["status"], "present")


if __name__ == "__main__":
    unittest.main()
