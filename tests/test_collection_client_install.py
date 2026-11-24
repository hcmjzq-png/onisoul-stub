import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import local_collection_client as installer


class CollectionClientInstallTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.settings = {"runtime_root": str(root)}
        self.target = root / "assets/pc/web/client/app.unity3d"
        self.target.parent.mkdir(parents=True)
        self.target.write_bytes(b"existing F8 client")
        self.bundle = root / "candidate.unity3d"
        self.bundle.write_bytes(b"existing F8 client + stable collection nonce")
        self.manifest = {"source_sha256": installer.digest(self.target), "sha256": installer.digest(self.bundle)}
        self.bundle.with_suffix(".manifest.json").write_text(json.dumps(self.manifest), encoding="utf-8")
        for mocked in (patch.object(installer, "health"),
                       patch.object(installer, "served_digest", side_effect=lambda: installer.digest(self.target))):
            mocked.start()
            self.addCleanup(mocked.stop)

    def test_install_and_undo_keep_existing_f8_backup(self):
        original = self.target.read_bytes()
        f8 = Path(self.settings["runtime_root"]) / "backups/debug-surface/installed.local.json"
        f8.parent.mkdir(parents=True)
        f8.write_text("prior rollback record")
        self.assertTrue(installer.install(self.settings, self.bundle)["installed"])
        self.assertEqual(self.target.read_bytes(), self.bundle.read_bytes())
        self.assertFalse(installer.rollback(self.settings)["installed"])
        self.assertEqual(self.target.read_bytes(), original)
        self.assertEqual(f8.read_text(), "prior rollback record")

    def test_current_bundle_drift_cannot_be_installed_or_undone(self):
        with patch.object(installer, "served_digest", return_value="different"):
            with self.assertRaises(ValueError):
                installer.install(self.settings, self.bundle)
        self.assertFalse(installer.record_path(self.settings).exists())
        installer.install(self.settings, self.bundle)
        self.target.write_bytes(b"later unrelated fix")
        with self.assertRaises(ValueError):
            installer.rollback(self.settings)
        self.assertEqual(self.target.read_bytes(), b"later unrelated fix")

    def test_failed_serving_check_restores_original_and_keeps_recovery_record(self):
        original = self.target.read_bytes()
        with patch.object(installer, "served_digest", side_effect=[self.manifest["source_sha256"], "bad"]):
            with self.assertRaises(ValueError):
                installer.install(self.settings, self.bundle)
        self.assertEqual(self.target.read_bytes(), original)
        self.assertFalse(installer.record_path(self.settings).exists())
        self.assertEqual(len(list(installer.record_path(self.settings).parent.glob("failed-*.local.json"))), 1)

    def test_paid_addon_keeps_collection_record_and_rolls_back_to_collection_bundle(self):
        collection = installer.record_path(self.settings)
        collection.parent.mkdir(parents=True)
        collection.write_text("existing collection rollback")
        original = self.target.read_bytes()
        installer.install(self.settings, self.bundle, extension="paid-pack-client")
        self.assertEqual(collection.read_text(), "existing collection rollback")
        installer.rollback(self.settings, extension="paid-pack-client")
        self.assertEqual(self.target.read_bytes(), original)
        self.assertEqual(collection.read_text(), "existing collection rollback")

    def test_national_addon_keeps_paid_and_collection_records(self):
        for kind in ("collection-client","paid-pack-client"):
            record=installer.record_path(self.settings,kind)
            record.parent.mkdir(parents=True)
            record.write_text("existing "+kind)
        original=self.target.read_bytes()
        installer.install(self.settings,self.bundle,extension="national-power-client")
        installer.rollback(self.settings,extension="national-power-client")
        self.assertEqual(self.target.read_bytes(),original)
        for kind in ("collection-client","paid-pack-client"):
            self.assertEqual(installer.record_path(self.settings,kind).read_text(),"existing "+kind)

    def test_gigantic_addon_rolls_back_without_overwriting_national_backup(self):
        record=installer.record_path(self.settings,"national-power-client")
        record.parent.mkdir(parents=True);record.write_text("national backup")
        original=self.target.read_bytes()
        installer.install(self.settings,self.bundle,extension="gigantic-client")
        installer.rollback(self.settings,extension="gigantic-client")
        self.assertEqual(self.target.read_bytes(),original)
        self.assertEqual(record.read_text(),"national backup")

    def test_cog_addon_rolls_back_preserving_gigantic_record(self):
        record=installer.record_path(self.settings,"gigantic-client")
        record.parent.mkdir(parents=True);record.write_text("gigantic backup")
        original=self.target.read_bytes()
        installer.install(self.settings,self.bundle,extension="cog-client")
        installer.rollback(self.settings,extension="cog-client")
        self.assertEqual(self.target.read_bytes(),original)
        self.assertEqual(record.read_text(),"gigantic backup")
