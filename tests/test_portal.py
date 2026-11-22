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

    def test_local_parcel_confirmation_uses_its_session_preview(self):
        target = MagicMock()
        target.catalog.return_value = [{"itemId": "item11_0000101", "name": "金钱"}]
        preview_id = "a" * 32
        target.preview.return_value = {"id": preview_id, "recipient": {"id": "p_local", "name": "测试角色"},
                                       "items": [{"itemId": "item11_0000101", "quantity": 2}]}
        target.send.return_value = {"parcelId": "social-test", "status": "待领取"}
        base = "/portal-api/admin/parcels"
        self.assertEqual(self.client.get(base + "/catalog").status_code, 404)
        with patch("portal.server.LocalParcelAdmin.from_profile", return_value=target):
            local_app = create_app(replace(self.cfg, local_parcels=True))
        with (TestClient(local_app, base_url="http://localhost", client=("127.0.0.1", 55000)) as first,
              TestClient(local_app, base_url="http://localhost", client=("127.0.0.1", 55001)) as second):
            self.assertEqual(first.get(base + "/catalog").status_code, 401)
            first_auth = first.post("/portal-api/auth/preview", headers=self.origin).json()
            second_auth = second.post("/portal-api/auth/preview", headers=self.origin).json()
            first_headers = {**self.origin, "X-CSRF-Token": first_auth["csrf"]}
            second_headers = {**self.origin, "X-CSRF-Token": second_auth["csrf"]}
            self.assertEqual(first.get(base + "/catalog").status_code, 200)
            self.assertEqual(first.get(base + "/catalog", headers={"X-Forwarded-For": "127.0.0.1"}).status_code, 403)
            self.assertEqual(first.post(base + "/send", json={"previewId": preview_id},
                                        headers=first_headers).status_code, 409)
            draft = {"playerId": "p_local", "items": [{"itemId": "item11_0000101", "quantity": 2}]}
            self.assertEqual(first.post(base + "/preview", json=draft, headers=self.origin).status_code, 403)
            self.assertEqual(first.post(base + "/preview", json={**draft, "items": [
                {"itemId": "item11_0000101", "quantity": True}]}, headers=first_headers).status_code, 422)
            result = first.post(base + "/preview", json=draft, headers=first_headers)
            self.assertEqual(result.json()["id"], preview_id)
            self.assertEqual(second.post(base + "/send", json={"previewId": preview_id},
                                         headers=second_headers).status_code, 409)
            target.send.assert_not_called()
            sent = first.post(base + "/send", json={"previewId": preview_id}, headers=first_headers)
            self.assertEqual(sent.status_code, 201)
            target.send.assert_called_once_with(target.preview.return_value, "admin")

    def test_parcel_catalog_tracks_web_icon_file_availability(self):
        from portal.parcel_admin import LocalParcelAdmin

        admin = LocalParcelAdmin.__new__(LocalParcelAdmin)
        item = "item07_0040002"
        path = Path(self.tmp.name) / "sample.png"
        admin.rewards = {item: {"itemId": item}}
        admin.icons = {item: path}
        self.assertNotIn("iconUrl", admin.catalog()[0])
        path.write_bytes(b"\x89PNG\r\n\x1a\n")
        self.assertEqual(admin.catalog()[0]["iconUrl"], "/portal-api/admin/parcels/icons/" + item)

    def test_production_parcel_uses_cloud_adapter_and_admin_session(self):
        instance = "cloud-test-instance"
        cfg = replace(self.cfg, preview=False, admin_hash=self.admin_hash, parcel_cloud_instance=instance)
        draft = {"playerId": "p_cloud", "items": [{"itemId": "item11_0000101", "quantity": 2}]}
        preview_id = "c" * 32
        base = "/portal-api/admin/parcels"
        with self.assertRaises(RuntimeError):
            create_app(replace(self.cfg, parcel_cloud_instance=instance))
        with (patch("portal.server.CloudParcelAdmin") as cloud,
              patch("portal.server.LocalParcelAdmin.from_profile") as local):
            target = cloud.return_value
            target.preview.return_value = {"id": preview_id, "recipient": {"id": "p_cloud", "name": "正式角色"}}
            target.send.return_value = {"parcelId": "social-cloud"}
            app = create_app(cfg)
        local.assert_not_called()
        cloud.assert_called_once_with(instance)
        with TestClient(app, base_url="https://localhost", client=("203.0.113.5", 55000)) as client:
            origin = {"Origin": "https://localhost"}
            self.assertTrue(client.get("/portal-api/public/config").json()["cloud_parcels"])
            self.assertEqual(client.post("/portal-api/auth/preview", headers=origin).status_code, 403)
            self.assertEqual(client.get(base + "/catalog").status_code, 401)
            login = client.post("/portal-api/auth/login", headers=origin,
                                json={"username": "admin", "password": "test-password-at-least-12"})
            headers = {**origin, "X-CSRF-Token": login.json()["csrf"]}
            self.assertEqual(client.post(base + "/preview", json=draft, headers=origin).status_code, 403)
            self.assertEqual(client.post(base + "/preview", json=draft, headers=headers).status_code, 200)
            self.assertEqual(client.post(base + "/send", json={"previewId": preview_id},
                                         headers={**headers, "Origin": "https://other.example"}).status_code, 403)
            self.assertEqual(client.post(base + "/send", json={"previewId": preview_id}, headers=headers).status_code, 201)
            target.send.assert_called_once_with(target.preview.return_value, "admin")


if __name__ == "__main__":
    unittest.main()
