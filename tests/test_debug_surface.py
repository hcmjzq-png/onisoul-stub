"""Local bundle deployment guards, recovery and preservation of other changes."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.transport.patrol_assets import presentation_file
from tools import local_debug_surface as surface


class DebugSurfaceTest(unittest.TestCase):
    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.settings = {"runtime_root": str(self.root), "local_instance": "local-test-instance"}
        self.target = surface.target_path(self.settings)
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"existing local app")
        self.bundle = self.root / "candidate.unity3d"
        self.bundle.write_bytes(b"f8 local app")
        self.manifest = {"source_sha256": surface.digest(self.target), "sha256": surface.digest(self.bundle),
                         "local_instance": self.settings["local_instance"]}
        self.write_manifest()
        self.guard = patch.object(surface, "health")
        self.health = self.guard.start()
        self.addCleanup(self.guard.stop)
        self.served_guard = patch.object(surface, "served_digest", side_effect=lambda: surface.digest(self.target))
        self.served = self.served_guard.start()
        self.addCleanup(self.served_guard.stop)

    def write_manifest(self):
        self.bundle.with_suffix(".manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def test_install_then_restore_preserves_original_and_keeps_backup(self):
        original = self.target.read_bytes()
        result = surface.install(self.settings, self.bundle)
        self.assertTrue(result["installed"])
        record = json.loads(surface.state_path(self.settings).read_text(encoding="utf-8"))
        self.assertEqual(Path(record["backup"]).read_bytes(), original)
        self.assertEqual(self.target.read_bytes(), self.bundle.read_bytes())
        self.assertFalse(surface.rollback(self.settings)["installed"])
        self.assertEqual(self.target.read_bytes(), original)
        self.assertTrue(Path(record["backup"]).exists())
        self.assertEqual(self.health.call_count, 2)

    def test_wrong_environment_never_writes_bundle_or_recovery_record(self):
        self.health.side_effect = ValueError("wrong environment")
        with self.assertRaises(ValueError):
            surface.install(self.settings, self.bundle)
        self.assertEqual(self.target.read_bytes(), b"existing local app")
        self.assertFalse(surface.state_path(self.settings).exists())

    def test_wrong_instance_candidate_is_rejected(self):
        self.manifest["local_instance"] = "local-another-instance"
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "实例"):
            surface.install(self.settings, self.bundle)
        self.assertFalse(surface.state_path(self.settings).exists())

    def test_changed_input_and_corrupt_candidate_are_rejected(self):
        for field in ("source_sha256", "sha256"):
            with self.subTest(field=field):
                old = self.manifest[field]
                self.manifest[field] = hashlib.sha256(b"different").hexdigest()
                self.write_manifest()
                with self.assertRaisesRegex(ValueError, "摘要"):
                    surface.install(self.settings, self.bundle)
                self.assertEqual(self.target.read_bytes(), b"existing local app")
                self.manifest[field] = old

    def test_restore_refuses_to_overwrite_subsequent_local_change(self):
        surface.install(self.settings, self.bundle)
        self.target.write_bytes(b"another local fix")
        with self.assertRaisesRegex(ValueError, "已改变"):
            surface.rollback(self.settings)
        self.assertEqual(self.target.read_bytes(), b"another local fix")
        self.assertTrue(surface.state_path(self.settings).exists())

    def test_restore_rejects_corrupt_backup(self):
        surface.install(self.settings, self.bundle)
        record = json.loads(surface.state_path(self.settings).read_text(encoding="utf-8"))
        Path(record["backup"]).write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "摘要"):
            surface.rollback(self.settings)
        self.assertEqual(self.target.read_bytes(), self.bundle.read_bytes())

    def test_failed_replace_keeps_original_and_recovery_record(self):
        with patch.object(surface.os, "replace", side_effect=OSError("locked")):
            with self.assertRaises(OSError):
                surface.install(self.settings, self.bundle)
        self.assertEqual(self.target.read_bytes(), b"existing local app")
        self.assertTrue(surface.state_path(self.settings).exists())
        self.assertFalse(self.target.with_name(self.target.name + ".debug.tmp").exists())

    def test_busy_staging_file_is_not_removed(self):
        staging = self.target.with_name(self.target.name + ".debug.tmp")
        staging.write_bytes(b"another installer")
        with self.assertRaises(FileExistsError):
            surface.replace(self.target, self.bundle)
        self.assertEqual(staging.read_bytes(), b"another installer")
        self.assertEqual(self.target.read_bytes(), b"existing local app")

    def test_existing_install_is_not_replaced(self):
        surface.install(self.settings, self.bundle)
        self.manifest["source_sha256"] = surface.digest(self.target)
        self.write_manifest()
        with self.assertRaisesRegex(ValueError, "已安装"):
            surface.install(self.settings, self.bundle)

    def test_actual_served_bundle_must_match_before_any_write(self):
        self.served.side_effect = None
        self.served.return_value = "another overlay"
        with self.assertRaisesRegex(ValueError, "实际下发"):
            surface.install(self.settings, self.bundle)
        self.assertEqual(self.target.read_bytes(), b"existing local app")
        self.assertFalse(surface.state_path(self.settings).exists())

    def test_failed_http_verification_restores_the_original(self):
        self.served.side_effect = [self.manifest["source_sha256"], "wrong new response"]
        with self.assertRaisesRegex(ValueError, "回包摘要"):
            surface.install(self.settings, self.bundle)
        self.assertEqual(self.target.read_bytes(), b"existing local app")

    def test_active_patrol_overlay_is_preferred(self):
        patrol = self.root / "assets/pc/patrol-first-two"
        patrol.mkdir()
        (patrol / "active.json").write_text("{}", encoding="utf-8")
        (patrol / "app.unity3d").write_bytes(b"active patrol")
        self.assertEqual(surface.target_path(self.settings), patrol / "app.unity3d")

    def verified_presentation(self):
        stage = self.root / "assets/pc/patrol-first-two"
        active = stage / "presentation"
        auxiliary_asset = Path("cch") / ("a" * 32 + ".unity3d")
        (active / auxiliary_asset.parent).mkdir(parents=True)
        (stage / "active.json").write_text("{}", encoding="utf-8")
        self.target = active / "app.unity3d"
        self.target.write_bytes(b"production presentation app")
        (active / auxiliary_asset).write_bytes(b"unrelated scene")
        overlay = active / "presentation-manifest.json"
        original = {"schema": "story-presentation-delivery-v1", "issues": [], "files": [
            {"file": path.as_posix(), "bytes": (active / path).stat().st_size, "sha256": surface.digest(active / path)}
            for path in (Path("app.unity3d"), auxiliary_asset)]}
        overlay.write_text(json.dumps(original), encoding="utf-8")
        self.manifest["source_sha256"] = surface.digest(self.target)
        self.write_manifest()
        self.served.side_effect = lambda: surface.digest(surface.target_path(self.settings))
        return stage, overlay, auxiliary_asset, original

    def test_upgrade_active_presentation_preserves_other_assets_and_rolls_back_both_files(self):
        stage, overlay, other, original = self.verified_presentation()
        self.assertEqual(surface.target_path(self.settings), self.target)
        app_before, manifest_before = self.target.read_bytes(), overlay.read_bytes()
        self.assertTrue(surface.install(self.settings, self.bundle)["installed"])
        manifest = json.loads(overlay.read_bytes())
        self.assertEqual(manifest["files"][1], original["files"][1])
        self.assertEqual(manifest["files"][0]["sha256"], surface.digest(self.bundle))
        self.assertIsNotNone(presentation_file(stage, other.as_posix()))
        surface.rollback(self.settings)
        self.assertEqual((self.target.read_bytes(), overlay.read_bytes()), (app_before, manifest_before))

    def test_castle_perk_install_has_separate_recovery_record(self):
        _, overlay, _, _ = self.verified_presentation()
        previous = self.target.read_bytes(), overlay.read_bytes()
        debug_record = surface.state_path(self.settings)
        debug_record.parent.mkdir(parents=True)
        debug_record.write_bytes(b"previous debug patch record")
        self.assertTrue(surface.install(self.settings, self.bundle, layer="castle-perk")["installed"])
        self.assertEqual(debug_record.read_bytes(), b"previous debug patch record")
        surface.rollback(self.settings, layer="castle-perk")
        self.assertEqual((self.target.read_bytes(), overlay.read_bytes()), previous)
        self.assertEqual(debug_record.read_bytes(), b"previous debug patch record")

    def test_presentation_http_failure_rolls_back_both_files(self):
        _, overlay, _, _ = self.verified_presentation()
        app_before, manifest_before = self.target.read_bytes(), overlay.read_bytes()
        self.served.side_effect = [surface.digest(self.target), "other response"]
        with self.assertRaisesRegex(ValueError, "回包摘要"):
            surface.install(self.settings, self.bundle)
        self.assertEqual((self.target.read_bytes(), overlay.read_bytes()), (app_before, manifest_before))


if __name__ == "__main__":
    unittest.main()
