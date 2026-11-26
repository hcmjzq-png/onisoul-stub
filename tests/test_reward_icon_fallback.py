"""Local-only routing, genuine replacement precedence and reversible withdrawals."""
from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.transport.static import StaticFiles
from tools.build_patrol_story import key
from tools.build_story_reward_fallback import source_for


class RewardIconFallbackTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.fallback = self.root/"fallback"
        (self.fallback/"item").mkdir(parents=True)
        self.icon = "item01_fixture"
        self.file = "item/"+key(self.icon)
        (self.fallback/self.file).write_bytes(b"labelled-review-icon")
        self.policy = self.root/"policy.json"
        self.policy.write_text(json.dumps(dict(enabled=True, policyVersion="test-v1", directory="fallback")))
        self.manifest = dict(enabled=True, policyVersion="test-v1", items=[dict(icon=self.icon,
            file=self.file, assetClass="visual_fallback", bundleSha256="fixture-digest")])
        self.save_manifest()
        self.files = StaticFiles(self.root/"web", self.root/"bundles", self.root/"cache",
            reward_icon_policy_path=self.policy, reward_icon_fallback_dir=self.fallback)
        local = patch("app.environment.identity", return_value={"environment":"local-test"})
        local.start()
        self.addCleanup(local.stop)

    def save_manifest(self):
        (self.fallback/"manifest.json").write_text(json.dumps(self.manifest))

    def url(self, namespace="assets"):
        return "/client/pc/jp/"+namespace+"/"+self.file

    def test_scoped_manifest_serves_both_original_namespaces_without_caching(self):
        for namespace in ("assets", "assets2"):
            resource = self.files.resolve(self.url(namespace))
            self.assertEqual(resource.path.read_bytes(), b"labelled-review-icon")
            self.assertEqual(resource.cache_control, "no-store")
        self.assertIsNone(self.files.resolve("/client/pc/jp/assets/item/unlisted.unity3d"))
        self.assertIsNone(self.files.resolve("/client/pc/jp/assets/scene/"+key(self.icon)))

    def test_genuine_original_wins_immediately_without_changing_the_manifest(self):
        self.assertEqual(self.files.resolve(self.url()).path, (self.fallback/self.file).resolve())
        original = self.root/"bundles"/self.file
        original.parent.mkdir(parents=True)
        original.write_bytes(b"recovered-genuine-original")
        self.assertEqual(self.files.resolve(self.url()).path, original.resolve())
        self.assertEqual(json.loads((self.fallback/"manifest.json").read_bytes()), self.manifest)

    def test_policy_manifest_and_individual_entry_can_each_withdraw_the_fallback(self):
        self.files.resolve(self.url())
        original = self.policy.read_bytes()
        self.policy.write_text(json.dumps(dict(enabled=False)))
        self.assertIsNone(self.files.resolve(self.url()))
        self.policy.write_bytes(original)
        self.manifest["enabled"] = False
        self.save_manifest()
        self.assertIsNone(self.files.resolve(self.url()))
        self.manifest.update(enabled=True, items=[])
        self.save_manifest()
        self.assertIsNone(self.files.resolve(self.url()))

    def test_cloud_never_reads_or_serves_the_local_fallback(self):
        (self.fallback/"manifest.json").write_text("invalid-json")
        with patch("app.environment.identity", return_value={"environment":"cloud"}):
            self.assertIsNone(self.files.resolve(self.url()))

    def test_configured_manifest_filename_is_honored_and_part_of_cache_identity(self):
        self.assertIsNotNone(self.files.resolve(self.url()))  # Warm default cache.
        custom = self.fallback/"review-index.json"
        replacement = deepcopy(self.manifest)
        replacement["items"][0]["icon"] = "item01_retired"
        replacement["items"][0]["file"] = "item/"+key("item01_retired")
        custom.write_text(json.dumps(replacement))
        # Match timestamp and size to exercise filename, not incidental mtime.
        self.assertEqual(custom.stat().st_size, (self.fallback/"manifest.json").stat().st_size)
        stamp = (self.fallback/"manifest.json").stat().st_mtime_ns
        os.utime(custom, ns=(stamp, stamp))
        policy = json.loads(self.policy.read_bytes())
        policy["manifest"] = custom.name
        self.policy.write_text(json.dumps(policy))
        self.assertIsNone(self.files.resolve(self.url()))
        custom.write_text(json.dumps(self.manifest))
        (self.fallback/"manifest.json").write_text("invalid-default-must-not-be-read")
        self.assertIsNotNone(self.files.resolve(self.url()))

    def test_manifest_filename_cannot_escape_overlay(self):
        policy = json.loads(self.policy.read_bytes())
        for name in ("../outside.json", "sub/index.json", "..\\outside.json", "", ".", "..", None):
            with self.subTest(name=name):
                policy["manifest"] = name
                self.policy.write_text(json.dumps(policy))
                with self.assertRaisesRegex(ValueError, "manifest"):
                    self.files.resolve(self.url())

    def test_untrusted_manifest_cannot_escape_the_published_icon_directory(self):
        self.manifest["items"][0]["file"] = "../outside.unity3d"
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "binding"):
            self.files.resolve(self.url())

    def test_faction_and_consumable_function_mismatches_are_rejected(self):
        class Catalog:
            rows = dict(item01={"item01_target":dict(category="character", parameterId="target"),
                "item01_source":dict(category="character", parameterId="source", iconName="source-icon")},
                character=dict(target=dict(attribute="oni"), source=dict(attribute="human")))
            def load(self, name):
                return deepcopy(self.rows[name])
        with self.assertRaisesRegex(ValueError, "faction"):
            source_for(Catalog(), dict(sources=dict(character=dict(oni="item01_source"))), "item01_target")
        class Potions:
            rows = dict(item07={"item07_target":dict(category="consumable", parameterId="target"),
                "item07_source":dict(category="consumable", parameterId="source", iconName="source-icon")},
                potion=dict(target=dict(category="doping", uses=["atk"]), source=dict(category="doping", uses=["def"])))
            def load(self, name):
                return deepcopy(self.rows[name])
        with self.assertRaisesRegex(ValueError, "function"):
            source_for(Potions(), dict(sources=dict(consumable={"doping:atk":"item07_source"})), "item07_target")
