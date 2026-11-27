"""Optimistic player-state revision tests."""
from __future__ import annotations

import json
import copy
import unittest
from unittest.mock import patch

from app.state import player as player_state


class FakeCursor:
    def __init__(self, row):
        self.row = row
        self.queries: list[tuple[str, tuple]] = []

    def execute(self, sql, params=()):
        self.queries.append((sql, params))

    def fetchone(self):
        return self.row

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class FakeConnection:
    def __init__(self, row):
        self.cursor_obj = FakeCursor(row)

    def cursor(self):
        return self.cursor_obj

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


class StateRevisionTest(unittest.TestCase):
    def test_read_version_is_a_small_validated_durable_probe(self):
        con = FakeConnection({"revision": "4", "updated_at": 123.5})
        with patch.object(player_state.db, "connection", return_value=con):
            self.assertEqual(player_state.read_version("p"), (4, 123.5))
        sql, params = con.cursor_obj.queries[0]
        self.assertIn("JSON_EXTRACT", sql)
        self.assertNotIn("SELECT state_json", sql)
        self.assertNotIn("FOR UPDATE", sql)
        self.assertEqual(params, ("p",))
        for revision in ("true", '"3"', "null", "-1", "1.5"):
            con = FakeConnection({"revision": revision, "updated_at": 123.5})
            with patch.object(player_state.db, "connection", return_value=con):
                with self.assertRaises(ValueError): player_state.read_version("p")

    def test_missing_row_cannot_resurrect_a_stale_snapshot(self):
        with patch.object(player_state.db, "connection", return_value=FakeConnection(None)):
            with self.assertRaises(player_state.StateConflictError):
                player_state.save({"_revision": 4, "entity": {}}, "p")

    def test_corrupt_persisted_revision_is_not_reset_to_zero(self):
        for value in (True, -1, "bad", "3", None, 1.5):
            row = {"state_json": json.dumps({"entity": {}, "_revision": value})}
            with self.subTest(value=value), patch.object(
                player_state.db, "connection", return_value=FakeConnection(row)
            ):
                with self.assertRaises(ValueError):
                    player_state.save({"_revision": 0, "entity": {}}, "p")

    def test_failed_write_or_commit_preserves_snapshot_for_retry(self):
        row = {"state_json": json.dumps({"entity": {}, "_revision": 3})}
        for fail_on_commit in (False, True):
            with self.subTest(fail_on_commit=fail_on_commit):
                state = {"_revision": 3, "entity": {"playerId": "p"}}
                before = copy.deepcopy(state)

                class FailingConnection(FakeConnection):
                    def __exit__(self, exc_type, exc, tb):
                        if fail_on_commit and exc_type is None:
                            raise RuntimeError("commit failed")
                        return False

                connection = FailingConnection(row)
                original_execute = connection.cursor_obj.execute

                def execute(sql, params=()):
                    if not fail_on_commit and sql.startswith("UPDATE players"):
                        raise RuntimeError("write failed")
                    original_execute(sql, params)

                connection.cursor_obj.execute = execute
                with patch.object(player_state.db, "connection", return_value=connection):
                    with self.assertRaises(RuntimeError):
                        player_state.save(state, "p")
                self.assertEqual(state, before)

                retry = FakeConnection(row)
                with patch.object(player_state.db, "connection", return_value=retry):
                    player_state.save(state, "p")
                self.assertEqual(state["_revision"], 4)
                payload = retry.cursor_obj.queries[-1][1][0]
                self.assertEqual(json.loads(payload)["_revision"], 4)

    def test_serialization_failure_does_not_advance_revision(self):
        row = {"state_json": json.dumps({"entity": {}, "_revision": 3})}
        connection = FakeConnection(row)
        state = {"_revision": 3, "unsupported": object()}
        with patch.object(player_state.db, "connection", return_value=connection):
            with self.assertRaises(TypeError):
                player_state.save(state, "p")
        self.assertEqual(state["_revision"], 3)
        self.assertEqual(len(connection.cursor_obj.queries), 1)

    def test_stale_snapshot_is_rejected(self):
        row = {"state_json": json.dumps({"entity": {}, "_revision": 3})}
        connection = FakeConnection(row)
        with patch.object(player_state.db, "connection", return_value=connection):
            with self.assertRaises(player_state.StateConflictError):
                player_state.save({"_revision": 2, "entity": {}}, "p")

    def test_save_increments_revision(self):
        row = {"state_json": json.dumps({"entity": {}, "_revision": 3})}
        connection = FakeConnection(row)
        state = {"_revision": 3, "entity": {"playerId": "p"}}
        with patch.object(player_state.db, "connection", return_value=connection):
            player_state.save(state, "p")
        self.assertEqual(state["_revision"], 4)
        self.assertTrue(
            any(query[0].startswith("UPDATE players") for query in connection.cursor_obj.queries)
        )

    def test_new_player_starts_at_revision_one(self):
        connection = FakeConnection(None)
        state = {"_revision": 0, "entity": {"playerId": "p"}}
        with patch.object(player_state.db, "connection", return_value=connection):
            player_state.save(state, "p")
        self.assertEqual(state["_revision"], 1)
        self.assertTrue(
            any(query[0].startswith("INSERT INTO players") for query in connection.cursor_obj.queries)
        )


if __name__ == "__main__":
    unittest.main()
