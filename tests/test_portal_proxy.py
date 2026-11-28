"""Real loopback HTTP checks, without game state or a privileged port."""
from __future__ import annotations

import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import unittest
from unittest.mock import patch

from portal.proxy_gateway import WebsiteProxyHandler, redirect_target, validate_origin
from tools import proxy80


class RedirectTargetTests(unittest.TestCase):
    origin = "https://portal.example"

    def test_domain_navigation_preserves_public_paths(self):
        self.assertEqual(redirect_target("portal.example", "/", self.origin), self.origin + "/")
        self.assertEqual(redirect_target("PORTAL.EXAMPLE:80", "/admin", self.origin), self.origin + "/admin")
        self.assertEqual(redirect_target("portal.example.", "/news/3?page=2", self.origin), self.origin + "/news/3?page=2")

    def test_old_login_and_game_credentials_return_to_home(self):
        for target in ("/index.php/gwz/client/login/?page=login", "/client/app.html?token=private&id=secret"):
            self.assertEqual(redirect_target("portal.example", target, self.origin), self.origin + "/")

    def test_game_hosts_and_absent_configuration_keep_forwarding(self):
        for host in ("passport.86joy.com", "static.86joy.com", "127.0.0.1", "portal.example.evil.test", "user@portal.example", "portal.example/path", "portal.example:81", "portal.example:bad"):
            with self.subTest(host=host):
                self.assertIsNone(redirect_target(host, "/", self.origin))
        self.assertIsNone(redirect_target("portal.example", "/", ""))

    def test_request_target_cannot_change_redirect_authority(self):
        for target in ("//other.example/", "http://other.example/", "/client/app.html?next=https://other.example"):
            self.assertEqual(redirect_target("portal.example", target, self.origin), self.origin + "/")

    def test_invalid_origins_are_rejected(self):
        for value in ("http://portal.example", "https://user:password@portal.example", "https://portal.example/path", "https://portal.example?key=secret", "https://portal.example#part", "https://portal.example:bad", "https://portal.example\n"):
            with self.subTest(origin=value), self.assertRaises(ValueError):
                validate_origin(value)
        self.assertEqual(validate_origin("https://PORTAL.EXAMPLE/"), self.origin)
        self.assertEqual(validate_origin(""), "")


class EchoHandler(BaseHTTPRequestHandler):
    requests: list[tuple[str, str, bytes]] = []

    def log_message(self, *args):
        pass

    def respond(self):
        body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.requests.append((self.command, self.path, body))
        result = b"original-game-upstream"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(result)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(result)

    do_GET = respond
    do_HEAD = respond
    do_POST = respond


class ProxyNavigationTests(unittest.TestCase):
    def setUp(self):
        EchoHandler.requests = []
        self.upstream = ThreadingHTTPServer(("127.0.0.1", 0), EchoHandler)
        handler = type("ConfiguredProxy", (WebsiteProxyHandler,), {
            "website_origin": "https://portal.example",
            "upstream_host": "127.0.0.1", "upstream_port": self.upstream.server_port,
        })
        self.proxy = proxy80.Server(("127.0.0.1", 0), handler)
        self.capture = patch.object(proxy80, "write_rec")
        self.capture.start()
        self.threads = [threading.Thread(target=server.serve_forever, daemon=True) for server in (self.upstream, self.proxy)]
        for thread in self.threads:
            thread.start()

    def tearDown(self):
        for server in (self.proxy, self.upstream):
            server.shutdown()
            server.server_close()
        for thread in self.threads:
            thread.join(timeout=2)
        self.capture.stop()

    def request(self, method, path, host, body=None):
        connection = http.client.HTTPConnection("127.0.0.1", self.proxy.server_port, timeout=3)
        connection.request(method, path, body=body, headers={"Host": host})
        response = connection.getresponse()
        result = response.status, dict(response.getheaders()), response.read()
        connection.close()
        return result

    def test_http_and_head_redirect_without_calling_game_upstream(self):
        for method in ("GET", "HEAD"):
            status, headers, body = self.request(method, "/admin", "portal.example")
            self.assertEqual(status, 308)
            self.assertEqual(headers["Location"], "https://portal.example/admin")
            self.assertEqual(body, b"")
        self.assertEqual(EchoHandler.requests, [])

    def test_original_hosts_and_post_requests_retain_upstream_behavior(self):
        for method, path, host, body in (("GET", "/client/status", "passport.86joy.com", None),
                                       ("HEAD", "/client/app.html", "static.86joy.com", None),
                                       ("POST", "/api/example", "portal.example", b"params=test")):
            status, headers, result = self.request(method, path, host, body)
            self.assertEqual(status, 200)
            self.assertNotIn("Location", headers)
            self.assertEqual(result, b"" if method == "HEAD" else b"original-game-upstream")
        self.assertEqual(EchoHandler.requests[-1], ("POST", "/api/example", b"params=test"))

    def test_mailbox_capture_omits_all_content_but_still_forwards_rpc(self):
        ready = threading.Event()
        logs = []

        def record(row):
            logs.append(row)
            ready.set()

        path = "/api//mailbox/sendMails?sample=private-query"
        data = b'{"subject":"private-subject","body":"private-letter"}'
        with patch.object(proxy80, "write_rec", side_effect=record):
            status, _, body = self.request("POST", path, "static.86joy.com", data)
            self.assertTrue(ready.wait(2))
        self.assertEqual((status, body), (200, b"original-game-upstream"))
        self.assertEqual(EchoHandler.requests[-1], ("POST", path, data))
        self.assertEqual({logs[0][key] for key in ("req_body", "req_query", "resp_body")}, {"<private mail>"})

    def test_reward_code_capture_redacts_preview_and_character_creation(self):
        path = "/api/invitation/getPlayer?code=invite-query"
        data = b'{"code":"invite-body"}'
        ready = threading.Event()
        logs = []

        def record(row):
            logs.append(row)
            ready.set()

        with patch.object(proxy80, "write_rec", side_effect=record):
            status, _, _ = self.request("POST", path, "static.86joy.com", data)
            self.assertTrue(ready.wait(2))
        self.assertEqual(status, 200)
        self.assertEqual(EchoHandler.requests[-1], ("POST", path, data))
        self.assertEqual({logs[0][key] for key in ("req_body", "req_query", "resp_body")}, {"<private reward code>"})
        self.assertEqual(proxy80.redact({"invitationCode": "raw-code", "countryId": "country01"}),
                         {"invitationCode": "<redacted>", "countryId": "country01"})


if __name__ == "__main__":
    unittest.main()
