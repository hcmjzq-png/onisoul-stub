"""Exclusive bounded leases, reconnect-before-use and failure cleanup."""
import threading
import io
import json
import os
from pathlib import Path
from types import ModuleType, SimpleNamespace
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, patch

from app import db
from app.business.registry import Registry
from app.transport import http_server


class PoolTest(unittest.TestCase):
    def setUp(self):
        self.pool = db.ConnectionPool(maximum=2, timeout=0.05)
        self.enterContext(patch.object(db, "_pool", self.pool))
        self.addCleanup(self.pool.close_idle)

    def test_success_reuses_exclusively_and_resets_transaction_and_database(self):
        con = MagicMock()
        with patch.object(db, "_connect", return_value=con) as connect:
            for _ in range(3):
                with db.connection() as lease:
                    self.assertIs(lease, con)
            connect.assert_called_once()
        self.assertEqual(con.commit.call_count, 3)
        self.assertEqual(con.rollback.call_count, 3)
        self.assertEqual(con.select_db.call_count, 3)
        self.assertEqual(con.autocommit.call_count, 3)
        self.assertEqual(con.ping.call_count, 2)
        con.ping.assert_called_with(reconnect=False)
        con.close.assert_not_called()

    def test_bound_and_waiter_release_never_share_a_connection(self):
        gate = threading.Barrier(2)
        active, peak = set(), []
        lock = threading.Lock()
        def work():
            with db.connection() as con:
                with lock:
                    self.assertNotIn(id(con), active)
                    active.add(id(con)); peak.append(len(active))
                gate.wait(timeout=2)
                with lock:
                    active.remove(id(con))
        with patch.object(db, "_connect", side_effect=lambda **kw: MagicMock()) as connect:
            with ThreadPoolExecutor(max_workers=2) as executor:
                futures = [executor.submit(work) for _ in range(2)]
                for f in futures: f.result()
            self.assertEqual(connect.call_count, 2)
        self.assertEqual(max(peak), 2)
        first = self.pool.acquire("x", MagicMock)
        second = self.pool.acquire("x", MagicMock)
        with self.assertRaises(db.ConnectionPoolTimeout): self.pool.acquire("x", MagicMock)
        self.pool.release("x", first)
        self.assertIs(self.pool.acquire("x", MagicMock), first)
        self.pool.discard(first); self.pool.discard(second)

    def test_broken_idle_connection_is_replaced_before_transaction(self):
        first, second = MagicMock(), MagicMock()
        with patch.object(db, "_connect", side_effect=[first, second]) as connect:
            with db.connection(): pass
            first.ping.side_effect = OSError("disconnected")
            with db.connection() as con: self.assertIs(con, second)
            self.assertEqual(connect.call_count, 2)
        first.close.assert_called_once()

    def test_failed_commit_or_cleanup_discards_and_never_replays(self):
        for method in ("commit", "select_db"):
            con = MagicMock()
            getattr(con, method).side_effect = OSError("lost connection")
            with patch.object(db, "_connect", return_value=con) as connect:
                if method == "commit":
                    with self.assertRaises(OSError):
                        with db.connection(): pass
                else:
                    with db.connection(): pass
                connect.assert_called_once()
            con.close.assert_called_once()
            self.assertEqual(self.pool.total, 0)

    def test_failed_connect_returns_capacity_to_waiters(self):
        with self.assertRaises(OSError):
            self.pool.acquire("x", MagicMock(side_effect=OSError("offline")))
        self.assertEqual(self.pool.total, 0)

    def test_invalid_environment_falls_back_at_module_import(self):
        source = Path(db.__file__).read_text(encoding="utf-8")
        for raw, expected in (("oops", 16), ("", 16), ("0", 16), ("-1", 16),
                              ("1.5", 16), ("129", 16), ("999999999", 16),
                              ("1", 1), ("32", 32), ("128", 128)):
            with self.subTest(raw=raw), patch.dict(os.environ, {"ONI_DB_POOL_SIZE": raw}):
                module = ModuleType("pool_config_probe")
                exec(compile(source, db.__file__, "exec"), module.__dict__)
                self.assertEqual(module._pool.maximum, expected)

    def test_reconnect_deadline_has_the_same_explicit_timeout_type(self):
        con = self.pool.acquire("x", MagicMock)
        self.pool.release("x", con)
        con.ping.side_effect = OSError("offline")
        with patch("app.db.time.monotonic", side_effect=[0.0, 1.0]):
            with self.assertRaises(db.ConnectionPoolTimeout):
                self.pool.acquire("x", MagicMock())
        self.assertEqual(self.pool.total, 0)

    @staticmethod
    def http_request(registry, api, resolver):
        # Exercise the actual shared GET/POST API entry without binding a port.
        result = SimpleNamespace(headers={}, wfile=io.BytesIO(), response_headers={})
        result.send_response = lambda code: setattr(result, "status", code)
        result.send_header = lambda key, value: result.response_headers.update({key: value})
        result.end_headers = lambda: None
        with patch.object(http_server.sessions, "resolve", resolver):
            http_server.make_handler(registry)._serve_api(result, "/api/" + api, {"token": "synthetic"})
        return result.status, json.loads(result.wfile.getvalue()), result.response_headers

    def assert_retryable(self, status, body):
        self.assertEqual(status, 503)
        self.assertEqual(body["error"], "SERVICE_UNAVAILABLE")
        self.assertIs(body["retryable"], True)
        self.assertIs(body["recoverable"], True)
        self.assertEqual(body["retryAfter"], 1)
        self.assertNotIn("errorReason", body)
        self.assertNotIn("invalid token", str(body))

    def test_real_exhaustion_is_503_with_retry_after_and_never_runs_sql(self):
        self.pool.maximum, self.pool.timeout = 1, 0.001
        held = self.pool.acquire("held", MagicMock)
        self.addCleanup(self.pool.discard, held)
        attempts = []
        def query(params, session):
            attempts.append(1)
            with db.connection() as con:
                con.cursor().execute("SELECT 1")
            return {}
        registry = Registry()
        registry.register("common/getPlayerParams", query)
        with patch.object(db, "_connect") as connect:
            status, body, headers = self.http_request(registry, "common/getPlayerParams",
                MagicMock(return_value={"playerId": "p"}))
        self.assert_retryable(status, body)
        self.assertEqual(headers["Retry-After"], "1")
        self.assertEqual(attempts, [1])  # no transparent operation replay
        connect.assert_not_called()
        held.cursor.assert_not_called()

    def test_session_pool_exhaustion_is_not_an_authentication_failure(self):
        for api in ("common/getPlayerParams", "common/getCharacters"):
            with self.subTest(api=api):
                registry = Registry()
                action = MagicMock()
                registry.register(api, action)
                status, body, headers = self.http_request(registry, api,
                    MagicMock(side_effect=db.ConnectionPoolTimeout("busy")))
                self.assert_retryable(status, body)
                self.assertEqual(headers["Retry-After"], "1")
                action.assert_not_called()

    def test_direct_login_handlers_do_not_convert_pool_timeout_to_invalid_token(self):
        from app.business.gameplay import GameplayService

        store = SimpleNamespace(resolve=MagicMock(side_effect=db.ConnectionPoolTimeout("busy")))
        service = GameplayService(load_state=lambda pid: {}, session_store=store)
        registry = service.register(Registry())
        for api in ("auth/gameLogin", "auth/refreshToken"):
            self.assert_retryable(*registry.dispatch(api, {"token": "synthetic"}, None))

    def test_unrelated_timeout_is_not_declared_safe_to_retry(self):
        registry = Registry()
        def unknown_outcome(params, session):
            raise TimeoutError("unknown transaction outcome")
        registry.register("common/getPlayerParams", unknown_outcome)
        status, body = registry.dispatch("common/getPlayerParams", {}, {"playerId": "p"})
        self.assertEqual(status, 500)
        self.assertNotIn("retryable", body)


if __name__ == "__main__": unittest.main()
