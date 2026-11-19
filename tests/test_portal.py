"""Optional portal security and publication checks: install requirements-portal-test.txt."""
from dataclasses import replace
from pathlib import Path
import tempfile
import unittest
from unittest.mock import MagicMock, patch

try:
    from fastapi.testclient import TestClient
    from portal.server import PortalConfig, create_app, password_hash
    from portal.metrics import game_summary, player_page
except ModuleNotFoundError:
    create_app = None


@unittest.skipIf(create_app is None, "Install requirements-portal-test.txt to test the optional portal")
class PortalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin_hash = password_hash("test-password-at-least-12")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = PortalConfig(preview=True, content_path=Path(self.tmp.name) / "preview.sqlite3",
                                static_dir=Path(self.tmp.name) / "dist")
        self.app = create_app(self.cfg)
        self.client = TestClient(self.app, base_url="http://localhost", client=("127.0.0.1", 55000))
        self.origin = {"Origin": "http://localhost"}

    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()

    def login(self):
        response = self.client.post("/portal-api/auth/preview", headers=self.origin)
        self.assertEqual(response.status_code, 200)
        self.headers = {**self.origin, "X-CSRF-Token": response.json()["csrf"]}

    def test_admin_requires_session_and_mutations_require_csrf(self):
        self.assertEqual(self.client.get("/portal-api/admin/announcements").status_code, 401)
        self.login()
        self.assertIn("HttpOnly", self.client.cookies.jar._cookies['localhost.local']['/']['oni_portal_session']._rest)
        self.assertEqual(self.client.post("/portal-api/admin/announcements", json=self.news(), headers=self.origin).status_code, 403)
        response = self.client.post("/portal-api/admin/announcements", json=self.news(), headers=self.headers)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(self.client.post("/portal-api/auth/logout", headers=self.headers).status_code, 200)
        self.assertEqual(self.client.get("/portal-api/admin/announcements").status_code, 401)

    @staticmethod
    def news(status="draft"):
        return {"title": "测试公告 <script>alert(1)</script>", "excerpt": "摘要", "body": "第一段\n\n第二段",
                "category": "更新公告", "status": status, "pinned": False}

    def test_draft_publish_archive_and_persistence(self):
        self.login()
        created = self.client.post("/portal-api/admin/announcements", json=self.news(), headers=self.headers).json()
        public_url = f"/portal-api/public/announcements/{created['id']}"
        self.assertEqual(self.client.get(public_url).status_code, 404)
        saved = self.client.put(f"/portal-api/admin/announcements/{created['id']}", json=self.news("published"), headers=self.headers)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(self.client.get(public_url).json()["body"], "第一段\n\n第二段")
        listing = self.client.get("/portal-api/public/announcements?category=更新公告").json()
        self.assertEqual(listing["total"], 1)
        self.assertEqual(listing["items"][0]["id"], created["id"])
        fresh = create_app(self.cfg)
        with TestClient(fresh, base_url="http://localhost") as client:
            self.assertEqual(client.get(public_url).status_code, 200)
        self.client.put(f"/portal-api/admin/announcements/{created['id']}", json=self.news("archived"), headers=self.headers)
        self.assertEqual(self.client.get(public_url).status_code, 404)

    def test_cross_origin_and_nonlocal_preview_are_rejected(self):
        self.assertEqual(self.client.post("/portal-api/auth/preview", headers={"Origin": "https://other.example"}).status_code, 403)
        self.assertEqual(self.client.post("/portal-api/auth/preview", headers={**self.origin, "X-Forwarded-For": "203.0.113.5"}).status_code, 403)
        with TestClient(self.app, base_url="http://localhost", client=("203.0.113.5", 55000)) as remote:
            self.assertEqual(remote.post("/portal-api/auth/preview", headers=self.origin).status_code, 403)
        self.assertEqual(self.client.get("/portal-api/public/config", headers={"Host": "other.example"}).status_code, 400)

    def test_production_auth_has_no_preview_or_default_password(self):
        with self.assertRaises(RuntimeError):
            create_app(replace(self.cfg, preview=False))
        cfg = replace(self.cfg, preview=False, admin_hash=self.admin_hash,
                      content_path=Path(self.tmp.name) / "production.sqlite3")
        with TestClient(create_app(cfg), base_url="https://localhost") as client:
            headers = {"Origin": "https://localhost"}
            self.assertEqual(client.get("/portal-api/public/announcements").json()["total"], 0)
            self.assertEqual(client.post("/portal-api/auth/preview", headers=headers).status_code, 403)
            self.assertEqual(client.post("/portal-api/auth/login", json={"username": "admin", "password": "bad"}, headers=headers).status_code, 401)
            response = client.post("/portal-api/auth/login", json={"username": "admin", "password": "test-password-at-least-12"}, headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertIn("Secure", response.headers["set-cookie"])
            self.assertEqual(client.get("/portal-api/auth/session").status_code, 200)

    def test_unavailable_database_is_unknown_not_zero(self):
        with patch("portal.metrics.game_connection", side_effect=ConnectionError("secret")):
            result = game_summary()
        self.assertFalse(result["connected"])
        self.assertIsNone(result["registered_accounts"])
        self.assertIsNone(result["players"])
        self.assertIsNone(result["active_players"])
        self.assertNotIn("secret", str(result))

    def test_game_queries_are_readonly_and_player_search_is_parameterized(self):
        connection = MagicMock()
        connection.__enter__.return_value = connection
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = {"n": 3}
        cursor.fetchall.return_value = []
        with patch("portal.metrics.game_connection", return_value=connection):
            self.assertEqual(game_summary()["active_players"], 3)
            player_page("name%_'", 1)
        calls = cursor.execute.call_args_list
        statements = [call.args[0].strip() for call in calls]
        self.assertTrue(all(sql.startswith(("SELECT", "SET SESSION MAX_EXECUTION_TIME", "START TRANSACTION READ ONLY")) for sql in statements))
        self.assertEqual(statements.count("START TRANSACTION READ ONLY"), 2)
        self.assertTrue(all("name" not in sql for sql in statements))
        self.assertIn("%name!%!_'%", calls[-1].args[1])
        self.assertEqual(connection.rollback.call_count, 2)

    def test_unknown_api_and_invalid_content_are_rejected(self):
        self.assertEqual(self.client.get("/portal-api/missing").status_code, 404)
        self.login()
        self.assertEqual(self.client.post("/portal-api/admin/announcements", json={**self.news(), "title": "   "}, headers=self.headers).status_code, 422)
        self.assertEqual(self.client.post("/portal-api/admin/announcements", json={**self.news(), "body": "x" * 20001}, headers=self.headers).status_code, 422)

    def test_chunked_request_body_is_bounded(self):
        self.login()
        chunks = iter([b'{"title":"', b'x' * (129 * 1024), b'"}'])
        response = self.client.post("/portal-api/admin/announcements", content=chunks,
                                    headers={**self.headers, "Content-Type": "application/json"})
        self.assertEqual(response.status_code, 413)


if __name__ == "__main__":
    unittest.main()
