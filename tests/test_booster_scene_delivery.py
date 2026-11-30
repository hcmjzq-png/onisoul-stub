from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools import local_debug_surface as surface
from tools import manage_booster_scene as booster


class BoosterSceneDeliveryTest(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.settings = {"runtime_root": str(root), "local_instance": "local-fixture"}
        (root / "assets/pc/bundles/scene").mkdir(parents=True)
        self.paths = booster.bundle_paths(self.settings)
        self.candidate = root / "candidate"
        self.candidate.mkdir()
        manifest = {}
        for name, original in booster.FILENAMES.items():
            content = name.encode("ascii")
            (self.candidate / name).write_bytes(content)
            manifest[name] = {"source_sha256": original, "sha256": sha256(content).hexdigest()}
        (self.candidate / "manifest.json").write_text(json.dumps(manifest), encoding="utf8")

        self.app = surface.target_path(self.settings)
        self.app.parent.mkdir(parents=True)
        self.app.write_bytes(b"compat app")
        app = self.candidate / "app.unity3d"
        app.write_bytes(b"native app")
        app.with_suffix(".manifest.json").write_text(json.dumps({
            "source_sha256": surface.digest(self.app), "sha256": surface.digest(app),
            "local_instance": "local-fixture", "native_booster": True,
        }), encoding="utf8")
        for guard in (patch.object(surface, "health"),
                      patch.object(surface, "served_digest", side_effect=lambda: surface.digest(self.app))):
            guard.start()
            self.addCleanup(guard.stop)

    def test_native_app_and_scenes_are_published_and_reverted_together(self):
        def read_scene(name, instance):
            self.assertEqual(instance, self.settings["local_instance"])
            self.assertEqual(self.app.read_bytes(), b"compat app")
            return surface.digest(self.paths[name])

        with patch.object(booster, "served_digest", side_effect=read_scene):
            self.assertTrue(booster.install(self.settings, self.candidate)["installed"])
        self.assertEqual(self.app.read_bytes(), b"native app")
        self.assertTrue(all(path.is_file() for path in self.paths.values()))
        self.assertFalse(booster.rollback(self.settings)["installed"])
        self.assertEqual(self.app.read_bytes(), b"compat app")
        self.assertFalse(any(path.exists() for path in self.paths.values()))

    def test_bad_scene_response_removes_only_the_new_bundle_and_keeps_the_compat_app(self):
        with patch.object(booster, "served_digest", return_value="wrong hash"):
            with self.assertRaisesRegex(ValueError, "摘要"):
                booster.install(self.settings, self.candidate)
        self.assertEqual(self.app.read_bytes(), b"compat app")
        self.assertFalse(any(path.exists() for path in self.paths.values()))
        self.assertFalse(surface.state_path(self.settings, layer=booster.LAYER).with_name("scenes.local.json").exists())

    def test_in_place_app_update_and_rollback_preserve_the_scene_pair(self):
        with patch.object(booster, "served_digest", side_effect=lambda name, _: surface.digest(self.paths[name])):
            booster.install(self.settings, self.candidate)
            original = self.app.read_bytes()
            app = self.candidate / "app.unity3d"
            app.write_bytes(b"updated native app")
            app.with_suffix(".manifest.json").write_text(json.dumps({
                "source_sha256": sha256(original).hexdigest(), "sha256": surface.digest(app),
                "local_instance": "local-fixture", "native_booster": True,
            }), encoding="utf8")
            assert booster.update(self.settings, self.candidate)["installed"]
            assert self.app.read_bytes() == app.read_bytes()
            surface.rollback(self.settings, layer=booster.UPDATE_LAYER)
        assert self.app.read_bytes() == original
        assert all(path.exists() for path in self.paths.values())
