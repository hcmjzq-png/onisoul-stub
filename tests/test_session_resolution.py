from contextlib import contextmanager
from unittest.mock import patch
import unittest

from pymysql.err import OperationalError
from app import auth
from app.sessions import sessions


class SessionResolutionTest(unittest.TestCase):
    def setUp(self):
        self.queries = []
        self.row = {"token": "test-token", "account_key": "test-account", "player_id": "local",
                    "created_at": 10, "last_seen": 20, "expires_at": 200}
        self.attempts = 0
        self.errors = []
        for mocked in (patch.object(sessions.db, "connection", self.connection),
                       patch.object(sessions.time, "time", return_value=100)):
            mocked.start(); self.addCleanup(mocked.stop)

    @contextmanager
    def connection(self):
        self.attempts += 1
        if self.errors:
            error = self.errors.pop(0)
            if error: raise error
        yield self

    @contextmanager
    def cursor(self): yield self
    def execute(self, sql, params): self.queries.append((sql, params))
    def fetchone(self): return self.row

    def test_touch_locks_one_unexpired_session_and_never_globally_deletes(self):
        body = sessions.resolve("test-token")
        self.assertEqual(body["playerId"], "local")
        self.assertEqual(body["expiresAt"], 100 + sessions.SESSION_TTL)
        self.assertNotIn("FOR UPDATE", self.queries[0][0])
        self.assertIn("FOR UPDATE", self.queries[1][0])
        self.assertIn("expires_at > %s", self.queries[0][0])
        self.assertEqual(self.queries[0][1], ("test-token",100))
        self.assertFalse(any("DELETE" in query for query,_ in self.queries))
        self.assertEqual(len(self.queries),4)

    def test_recent_activity_is_read_only_but_revocation_and_expiry_are_never_cached(self):
        self.row.update(last_seen=95, expires_at=100 + sessions.SESSION_TTL)
        body = sessions.resolve("test-token")
        self.assertEqual(body["lastSeen"], 95)
        self.assertEqual(body["expiresAt"], self.row["expires_at"])
        self.assertEqual(len(self.queries), 1)
        self.assertNotIn("FOR UPDATE", self.queries[0][0])
        self.row = None
        self.assertIsNone(sessions.resolve("test-token"))

    def test_revoke_between_read_and_touch_cannot_resurrect_a_session(self):
        with patch.object(self, "fetchone", side_effect=[self.row, None]):
            self.assertIsNone(sessions.resolve("test-token"))
        self.assertEqual(len(self.queries), 2)

    def test_simultaneous_touch_rechecks_latest_account_and_does_not_extend_twice(self):
        newer = dict(self.row, account_key="new-account", last_seen=100, expires_at=500)
        with patch.object(self, "fetchone", side_effect=[self.row, newer]):
            body = sessions.resolve("test-token")
        self.assertEqual(body["accountKey"], "new-account")
        self.assertEqual(body["expiresAt"], 500)
        self.assertEqual(len(self.queries), 2)

    def test_near_expiry_is_renewed_even_with_recent_last_seen(self):
        self.row.update(last_seen=99, expires_at=101)
        self.assertEqual(sessions.resolve("test-token")["expiresAt"], 100 + sessions.SESSION_TTL)
        self.assertEqual(len(self.queries), 4)

    def test_read_only_and_missing_or_expired_session_do_not_update(self):
        self.assertIsNotNone(sessions.resolve("test-token",touch=False))
        self.assertEqual(len(self.queries),1)
        self.assertNotIn("FOR UPDATE",self.queries[0][0])
        self.row = None; self.queries.clear()
        self.assertIsNone(sessions.resolve("expired"))
        self.assertEqual(len(self.queries),1)

    def test_known_deadlock_and_timeout_retry_rolled_back_transactions(self):
        self.errors = [OperationalError(1213,"deadlock"),OperationalError(1205,"timeout"),None]
        self.assertEqual(sessions.resolve("test-token")["playerId"],"local")
        self.assertEqual(self.attempts,3)

    def test_bounded_retry_raises_instead_of_claiming_invalid_token(self):
        self.errors = [OperationalError(1213,"deadlock") for _ in range(3)]
        with self.assertRaises(OperationalError): sessions.resolve("test-token")
        self.assertEqual(self.attempts,3)

    def test_unknown_connection_error_is_not_replayed(self):
        self.errors=[OperationalError(2013,"connection lost")]
        with self.assertRaises(OperationalError): sessions.resolve("test-token")
        self.assertEqual(self.attempts,1)

    def test_store_error_uses_service_failure_with_correct_response_shape(self):
        for api in ("common/getPlayerParams","politic/waterborneTrade/getStatus"):
            body=auth.unavailable_body(api)
            self.assertEqual(body["errorReason"],"session store temporarily unavailable")
            self.assertNotIn("invalid token",str(body))
        self.assertEqual(auth.unavailable_body("common/getPlayerParams")["error"],"INTERNAL")
        self.assertEqual(set(auth.unavailable_body("politic/waterborneTrade/getStatus")),{"errorReason"})
