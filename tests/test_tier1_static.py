"""No local service: cache protocol and full presentation gate using file fixtures."""
import io
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from app.transport.http_server import _static_response
from app.transport.static import NO_STORE, OVERLAY_CACHE, StaticFiles
from app.transport import patrol_assets
from tools.benchmark_tier1 import presentation_fixture


class Handler:
    def __init__(self, headers=None):
        self.headers = headers or {}
        self.response_headers = {}
        self.wfile = io.BytesIO()

    def send_response(self, code): self.status = code
    def send_header(self, key, value): self.response_headers[key] = value
    def end_headers(self): pass


class Tier1StaticTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.enterContext(patch("app.environment.identity", return_value={"environment": "local-test"}))
        self.stage = self.root / "patrol-first-two"
        self.relative = presentation_fixture(self.stage)
        (self.stage / "active.json").write_text("{}")
        self.files = StaticFiles(self.root / "web", self.root / "bundles", local_patrol_assets=True)
        self.url = "/client/pc/jp/assets/" + self.relative

    def test_versioned_overlay_reuses_cached_bytes_and_refreshes_on_ns_mtime_or_revision(self):
        resource = self.files.resolve(self.url + "?r=25")
        self.assertEqual(resource.cache_control, OVERLAY_CACHE)
        first = Handler(); _static_response(first, resource)
        self.assertEqual(first.status, 200)
        self.assertEqual(first.response_headers["Cache-Control"], "public, max-age=30, must-revalidate")
        self.assertIn("Last-Modified", first.response_headers)
        etag = first.response_headers["ETag"]
        second = Handler({"If-None-Match": etag})
        _static_response(second, self.files.resolve(self.url + "?r=25"))
        self.assertEqual(second.status, 304)
        self.assertEqual(second.wfile.getvalue(), b"")
        self.assertEqual(second.response_headers["Cache-Control"], first.response_headers["Cache-Control"])
        # Revision has its own validator even when file content is unchanged.
        revised = Handler({"If-None-Match": etag})
        _static_response(revised, self.files.resolve(self.url + "?r=26"))
        self.assertEqual(revised.status, 200)
        # Same-second file update must override the lower-resolution IMS header.
        path = resource.path
        info = path.stat()
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns + 1))
        changed = Handler({"If-None-Match": etag, "If-Modified-Since": first.response_headers["Last-Modified"]})
        _static_response(changed, self.files.resolve(self.url + "?r=25"))
        self.assertEqual(changed.status, 200)
        self.assertNotEqual(changed.response_headers["ETag"], etag)

    def test_unversioned_bundle_and_launcher_remain_no_store(self):
        for query in ("", "?r=", "?r=+", "?rootRevision=latest", "?r=25&r=25", "?r=25&rootRevision=25"):
            with self.subTest(query=query):
                response = Handler()
                _static_response(response, self.files.resolve(self.url + query))
                self.assertEqual(response.response_headers["Cache-Control"], NO_STORE)
        self.assertTrue(self.files.resolve("/client/app.unity3d?r=25").cache_control.startswith("no-store"))
        for name in ("app.html", "app.css", "app.js"):
            path = self.root / "web/client" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture")
            self.assertEqual(self.files.resolve("/client/" + name + "?r=25").cache_control, NO_STORE)

    def test_all_124_files_are_gated_after_cache_warmup(self):
        self.assertIsNotNone(patrol_assets.presentation_file(self.stage, self.relative))
        other = next(p for p in (self.stage / "presentation/stq").iterdir() if p.name != Path(self.relative).name)
        original = other.read_bytes()
        other.write_bytes(b"x" * len(original))
        self.assertIsNone(patrol_assets.presentation_file(self.stage, self.relative))
        other.write_bytes(original)
        self.assertIsNotNone(patrol_assets.presentation_file(self.stage, self.relative))
        other.unlink()
        self.assertIsNone(patrol_assets.presentation_file(self.stage, self.relative))

    def test_changed_directory_symlink_cannot_escape_a_warmed_index(self):
        self.assertIsNotNone(patrol_assets.presentation_file(self.stage, self.relative))
        original = self.stage / "presentation/stq"
        moved = self.root / "outside"
        original.rename(moved)
        try:
            original.symlink_to(moved, target_is_directory=True)
        except OSError:
            if os.name != "nt": raise
            # Junctions need no symlink privilege and exercise the real Windows
            # reparse-point guard without changing any path outside this fixture.
            result = subprocess.run(["cmd.exe", "/c", "mklink", "/J", str(original), str(moved)],
                capture_output=True, check=False)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIsNone(patrol_assets.presentation_file(self.stage, self.relative))


if __name__ == "__main__": unittest.main()
