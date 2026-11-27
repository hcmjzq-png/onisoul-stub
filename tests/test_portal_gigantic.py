"""Separate write-route and adapter gates for normal gigantic schedule control."""
from dataclasses import replace
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

try:
    from fastapi.testclient import TestClient
    from portal.server import PortalConfig, create_app, password_hash
except ModuleNotFoundError:
    create_app = None

from unittest import skipIf


@skipIf(create_app is None, "requires requirements-portal-test.txt")
class PortalGiganticTests(TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.cfg = PortalConfig(preview=True, local_gigantic=True,
            content_path=Path(self.tmp.name)/"portal.sqlite3", static_dir=Path(self.tmp.name)/"dist")
        self.target = MagicMock()
        self.target.read.return_value = {"eventId": None, "status": "idle", "source": "schedule"}
        self.target.execute.return_value = {"eventId": "local-example", "status": "open"}
        self.env = patch.dict(os.environ, ONI_ENVIRONMENT="local-test")
        self.env.start()
        self.addCleanup(self.env.stop)
        with patch("portal.server.LocalGiganticAdmin.from_profile", return_value=self.target):
            self.app = create_app(self.cfg)
        self.client = TestClient(self.app, base_url="http://localhost", client=("127.0.0.1", 55000))
        self.addCleanup(self.client.close)
        self.origin = {"Origin": "http://localhost"}
        self.path = "/portal-api/admin/gigantic"
        self.command = dict(action="start", operationId="a"*32, expectedEventId=None,
                            boss="giganticRaidBoss_00016_01", durationSeconds=1800)

    def login(self):
        auth = self.client.post("/portal-api/auth/preview", headers=self.origin)
        self.assertEqual(auth.status_code, 200)
        return {**self.origin, "X-CSRF-Token": auth.json()["csrf"]}

    def test_admin_login_csrf_origin_and_typed_intent_are_required(self):
        self.assertEqual(self.client.get(self.path).status_code, 401)
        self.assertEqual(self.client.post(self.path, json=self.command, headers=self.origin).status_code, 401)
        headers = self.login()
        self.assertEqual(self.client.get(self.path).status_code, 200)
        self.assertEqual(self.client.post(self.path, json=self.command, headers=self.origin).status_code, 403)
        for bad in ({**self.command, "durationSeconds": True}, {**self.command, "force": True},
                    {k: v for k, v in self.command.items() if k != "expectedEventId"}):
            self.assertEqual(self.client.post(self.path, json=bad, headers=headers).status_code, 422)
        self.assertEqual(self.client.post(self.path, json=self.command,
            headers={**headers, "Origin": "http://other.example"}).status_code, 403)
        self.target.execute.assert_not_called()
        self.assertEqual(self.client.post(self.path, json=self.command, headers=headers).status_code, 200)
        self.target.execute.assert_called_once_with(self.command, "admin")

    def test_direct_loopback_only_even_with_valid_admin_cookie(self):
        headers = self.login()
        for forwarded in ("Forwarded", "X-Forwarded-For", "X-Real-IP", "X-Forwarded-Host", "X-Forwarded-Proto"):
            self.assertEqual(self.client.post(self.path, json=self.command,
                headers={**headers, forwarded: "127.0.0.1"}).status_code, 403)
        with TestClient(self.app, base_url="http://localhost", client=("203.0.113.9", 1234)) as remote:
            remote.cookies.update(self.client.cookies)
            self.assertEqual(remote.get(self.path).status_code, 403)
            self.assertEqual(remote.post(self.path, json=self.command, headers=headers).status_code, 403)
        self.target.execute.assert_not_called()

    def test_non_local_mode_has_no_routes_or_fails_closed_if_flag_forced(self):
        with patch.dict(os.environ, ONI_ENVIRONMENT="cloud"):
            with self.assertRaisesRegex(RuntimeError, "非 local-test"):
                create_app(self.cfg)
            cfg = replace(self.cfg, preview=False, local_gigantic=False,
                          admin_hash=password_hash("test-password-at-least-12"))
            app = create_app(cfg)
            self.assertFalse(any(r.path == self.path for r in app.routes))
            with TestClient(app, base_url="http://localhost") as client:
                self.assertIn(client.post(self.path, json=self.command, headers=self.origin).status_code, (404, 405))
                self.assertFalse(client.get("/portal-api/public/config").json()["local_gigantic"])
        with self.assertRaisesRegex(RuntimeError, "本机"):
            create_app(replace(self.cfg, preview=False))

    def test_unconfirmed_outcome_is_503_and_conflicting_intent_is_409(self):
        headers = self.login()
        self.target.execute.side_effect = ValueError("gigantic activity changed; refresh")
        self.assertEqual(self.client.post(self.path, json=self.command, headers=headers).status_code, 409)
        self.target.execute.side_effect = ConnectionError("private database detail")
        response = self.client.post(self.path, json=self.command, headers=headers)
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private", response.text)

    def test_adapter_rechecks_database_role_instance_and_health_before_writes(self):
        from portal.gigantic_admin import LocalGiganticAdmin
        controller, manager = MagicMock(), MagicMock()
        admin = LocalGiganticAdmin(manager, controller)
        good = SimpleNamespace(host="127.0.0.1", port=3307, name="onisoul_local_test")
        with (patch("app.config.load_config", return_value=SimpleNamespace(db=good)),
              patch("portal.gigantic_admin.validate_local_target") as health):
            admin.execute(self.command, "admin")
            health.assert_called_once_with(manager)
            controller.validate_target.assert_called_once()
            controller.execute.assert_called_once_with(self.command, operator="admin")
            controller.execute.reset_mock()
            health.side_effect = RuntimeError("wrong live instance")
            with self.assertRaises(RuntimeError):
                admin.execute(self.command, "admin")
            controller.execute.assert_not_called()
            with patch.dict(os.environ, ONI_ENVIRONMENT="cloud"):
                with self.assertRaises(ValueError):
                    admin.execute(self.command, "admin")
            good.name = "onisoul_live"
            with self.assertRaises(ValueError):
                admin.execute(self.command, "admin")
            controller.execute.assert_not_called()
