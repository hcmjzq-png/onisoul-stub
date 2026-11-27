"""Exclusive bounded leases, reconnect-before-use and failure cleanup."""
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, patch

from app import db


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
        with self.assertRaises(TimeoutError): self.pool.acquire("x", MagicMock)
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


if __name__ == "__main__": unittest.main()
