"""Offline checks of the installed launcher contract and opt-in mounts."""
from copy import deepcopy
from functools import partial
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from app.main import build_registry, main
from app.business.gigantic_raids import READ as GIGANTIC_READ
from app.transport.local_library_assets import LibraryOverlay
from app.transport.static import NO_STORE, OVERLAY_CACHE, StaticFiles, StaticPathError
from tools.local_library_overlay import edit_rows, enable_existing_rows, serve


RELEASE = "local-library-captured-r25-20261123"


class LibraryOverlayTest(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.assets = self.root / "assets/pc"
        self.directory = self.assets / RELEASE
        self.directory.mkdir(parents=True)
        self.manifest = {"bundles": {"scene/catalogue.unity3d": "fixture"},
                         "tableRevision": 25, "rootRevision": 5}
        self.write(self.directory / "scene/catalogue.unity3d", b"catalogue")
        self.save_manifest()
        self.role = self.enterContext(patch("app.environment.identity",
                                           return_value={"environment": "local-test"}))

    @staticmethod
    def write(path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)

    def save_manifest(self):
        (self.directory / "active.json").write_text(json.dumps(self.manifest), encoding="utf-8")

    def files(self, **kwargs):
        return StaticFiles(self.assets / "web", self.assets / "bundles", self.assets / "cache", **kwargs)

    def test_default_ignores_release_and_patrol_markers_even_in_local_profile(self):
        self.write(self.assets / "web/client/app.unity3d", b"original")
        self.write(self.assets / "patrol-first-two/active.json", b"{}")
        self.write(self.assets / "patrol-first-two/app.unity3d", b"patrol")
        files = self.files()
        self.assertIsNone(files.resolve("/client/pc/jp/assets/scene/catalogue.unity3d"))
        self.assertEqual(files.resolve("/client/app.unity3d").path.read_bytes(), b"original")

    def test_allowlist_mounts_both_asset_prefixes_and_preserves_inbox_fallback(self):
        overlay = LibraryOverlay.load(self.assets, RELEASE)
        files = self.files(library_overlay=overlay, local_patrol_assets=True)
        for prefix in ("assets", "assets2"):
            resource = files.resolve(f"/client/pc/jp/{prefix}/scene/catalogue.unity3d?r=25")
            self.assertEqual(resource.path.read_bytes(), b"catalogue")
            self.assertEqual(resource.cache_control, OVERLAY_CACHE)
        self.assertEqual(files.resolve("/client/pc/jp/assets/scene/catalogue.unity3d?rootRevision=25.0").cache_control,
                         "public, max-age=30, must-revalidate")
        self.assertEqual(files.resolve("/client/pc/jp/assets/scene/catalogue.unity3d").cache_control, NO_STORE)
        self.write(self.directory / "scene/not-published.unity3d", b"private")
        self.assertIsNone(files.resolve("/client/pc/jp/assets/scene/not-published.unity3d"))
        self.write(self.assets / "bundles/scene/base.unity3d", b"base")
        self.assertEqual(files.resolve("/client/pc/jp/assets/scene/base.unity3d").path.read_bytes(), b"base")
        self.write(self.assets / "web/client/inbox/inbox.html", b"inbox")
        self.assertEqual(files.resolve("/client/inbox/inbox_mid.html").path.read_bytes(), b"inbox")
        with self.assertRaises(StaticPathError):
            files.resolve("/client/pc/jp/assets/scene/%2e%2e/private.unity3d")

    def test_release_wins_over_patrol_then_patrol_wins_over_base(self):
        relative = "stq/story.unity3d"
        self.manifest["bundles"][relative] = "fixture"
        self.write(self.directory / relative, b"library")
        self.save_manifest()
        self.write(self.assets / "patrol-first-two/active.json", b"{}")
        self.write(self.assets / "patrol-first-two" / relative, b"patrol")
        self.write(self.assets / "patrol-first-two/cch/portrait.unity3d", b"portrait")
        self.write(self.assets / "patrol-first-two/app.unity3d", b"patrol-app")
        self.write(self.assets / "bundles" / relative, b"base")
        files = self.files(library_overlay=LibraryOverlay.load(self.assets, RELEASE), local_patrol_assets=True)
        self.assertEqual(files.resolve("/client/pc/jp/assets/" + relative).path.read_bytes(), b"library")
        self.assertEqual(files.resolve("/client/pc/jp/assets2/cch/portrait.unity3d").path.read_bytes(), b"portrait")
        self.assertEqual(files.resolve("/client/app.unity3d").path.read_bytes(), b"patrol-app")

    def test_cloud_cannot_load_or_mount_local_overlays(self):
        overlay = LibraryOverlay.load(self.assets, RELEASE)
        for role in ({}, {"environment": "cloud"}):
            self.role.return_value = role
            with self.assertRaises(ValueError):
                LibraryOverlay.load(self.assets, RELEASE)
            with self.assertRaises(ValueError):
                self.files(library_overlay=overlay)
            with self.assertRaises(ValueError):
                self.files(local_patrol_assets=True)
            with self.assertRaises(ValueError):
                overlay.register_revisions(build_registry())

    def test_invalid_release_paths_revisions_and_missing_assets_fail_before_start(self):
        for release in ("../outside", "local-original-event-v5", RELEASE + "/../other"):
            with self.subTest(release=release), self.assertRaises(ValueError):
                LibraryOverlay.load(self.assets, release)
        for invalid in ("../outside.unity3d", "scene/../../outside.unity3d", "C:/outside.unity3d", "scene\\other.unity3d"):
            self.manifest["bundles"] = [invalid]
            self.save_manifest()
            with self.subTest(path=invalid), self.assertRaises(ValueError):
                LibraryOverlay.load(self.assets, RELEASE)
        self.manifest["bundles"] = ["scene/missing.unity3d"]
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "incomplete"):
            LibraryOverlay.load(self.assets, RELEASE)
        self.manifest["bundles"] = ["scene/catalogue.unity3d"]
        self.manifest["tableRevision"] = True
        self.save_manifest()
        with self.assertRaisesRegex(ValueError, "revisions"):
            LibraryOverlay.load(self.assets, RELEASE)

    def test_r25_only_changes_revisions_preserving_all_main_handlers_and_order(self):
        base = build_registry()
        overlay = LibraryOverlay.load(self.assets, RELEASE)
        mounted = build_registry(library_overlay=overlay)
        self.assertEqual(list(base._handlers), list(mounted._handlers))
        def name(handler):
            while isinstance(handler, partial):
                handler = handler.func
            return handler.__qualname__
        for route, handler in base._handlers.items():
            if route != "common/getRevisions":
                self.assertEqual(name(handler), name(mounted._handlers[route]), route)
        before = base.dispatch("common/getRevisions", {}, None)[1]
        after = mounted.dispatch("common/getRevisions", {}, None)[1]
        self.assertEqual({k: v for k, v in after.items() if k not in ("table", "root", "now")},
                         {k: v for k, v in before.items() if k not in ("table", "root", "now")})
        self.assertEqual((after["table"], after["root"]), (25, 25))
        for route in ("battle/getRaidBossEntries", "battle/executeBattle", "auction/auctionResourceBrowse",
                      GIGANTIC_READ):
            self.assertIn(route, mounted._handlers)

    def test_launcher_serve_entry_needs_no_original_event_or_quest_access_module(self):
        with patch("app.main.main", return_value=0) as entry:
            self.assertEqual(serve(self.root, RELEASE, init_schema=True), 0)
        args, kwargs = entry.call_args
        self.assertEqual(args[0], ["--host", "127.0.0.1", "--port", "18081", "--init-schema"])
        self.assertEqual(kwargs["library_overlay"].directory, self.directory.resolve())
        self.assertFalse(kwargs["local_patrol_assets"])
        self.write(self.assets / "patrol-first-two/active.json", b"{}")
        with patch("app.main.main", return_value=0) as entry:
            serve(self.root, RELEASE)
        self.assertTrue(entry.call_args.kwargs["local_patrol_assets"])

    def test_main_connects_overlay_registry_and_static_files_without_starting_services(self):
        overlay = LibraryOverlay.load(self.assets, RELEASE)
        with patch("app.main.config.load_config") as cfg, patch("app.main.db.init_schema") as schema, \
                patch("app.main.http_server.serve") as server:
            cfg.return_value.host, cfg.return_value.port = "127.0.0.1", 18081
            server.return_value.serve_forever.side_effect = KeyboardInterrupt
            self.assertEqual(main([], library_overlay=overlay), 0)
            schema.assert_not_called()
            self.assertIs(server.call_args.kwargs["static_files"].library_overlay, overlay)
            registry = server.call_args.args[2]
            self.assertEqual(registry.dispatch("common/getRevisions", {}, None)[1]["root"], 25)


class CatalogueBuilderTest(TestCase):
    def test_enable_existing_changes_only_visibility_and_rejects_slot_collisions(self):
        items = {"card": {"parameterId": "base", "enable": False, "category": "character",
                          "value": 0, "nameId": "label"}}
        characters = {"base": {"characterNum": 12, "sex": "female"}}
        messages = {"label": {"tw": "Test"}}
        records = [dict(key="card", number=12, name="Test", sex="female", page=1, slot=1)]
        original = deepcopy((items, characters, messages))
        self.assertEqual(enable_existing_rows(items, characters, messages, records), {"enabled": [12]})
        original[0]["card"]["enable"] = True
        self.assertEqual((items, characters, messages), original)
        items["card"]["enable"] = False
        with self.assertRaises(ValueError):
            enable_existing_rows(items, characters, messages, records * 2)

    def test_new_catalogue_rows_are_display_placeholders_and_cannot_be_traded(self):
        items, characters, messages = {}, {}, {}
        proof = edit_rows(items, characters, messages,
                          [dict(number=12, name="Test", sex="female", attribute="human")])
        self.assertEqual(proof["inserted"], [12])
        row = items["item01_0001201"]
        self.assertTrue(row["enable"])
        self.assertFalse(row["isGift"] or row["isAuction"] or row["isCirculate"])
        self.assertEqual(characters[row["parameterId"]]["atk"], 0)
