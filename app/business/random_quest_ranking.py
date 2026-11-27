"""Weekly/lifetime real step totals; queries issue SELECT only, with no 128-player cap.

UTC ISO weeks, one point per paid step and player-id ties are local policy.
The native QuestDataCache consumes numeric `score` and `rank` at the root.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from typing import Callable

from app import db

NAMESPACE = "random-quest-ranking-v1"


def period_at(now: float) -> str:
    year, week, _ = datetime.fromtimestamp(now, timezone.utc).isocalendar()
    return f"{year}-W{week:02}"


def ranking_key(period: str) -> tuple[str, str]:
    return NAMESPACE, period


def read_record(key: tuple[str, str]) -> dict | None:
    # Existing state.atomic reserves absent keys with INSERT. This deliberately
    # read-only adapter is needed within the task's isolated-file boundary.
    with db.connection() as con, con.cursor() as cur:
        cur.execute("SELECT state_json FROM shared_records WHERE namespace = %s AND record_key = %s", key)
        row = cur.fetchone()
    raw = row["state_json"] if row else None
    return json.loads(raw) if isinstance(raw, (str, bytes)) else deepcopy(raw)


class RandomQuestRanking:
    def __init__(self, *, read: Callable[[tuple[str, str]], dict | None] = read_record) -> None:
        self.read = read

    @staticmethod
    def advance(records: dict, player: dict, now: int) -> None:
        actor = player["entity"]["playerId"]
        for period in (period_at(now), "lifetime"):
            key = ranking_key(period)
            board = records[key]
            if board is None:
                board = records[key] = dict(period=period, entries={})
            entries = board["entries"]
            entries[actor] = dict(playerId=actor, name=player["entity"]["username"],
                                  score=entries.get(actor, {}).get("score", 0) + 1)

    def query(self, actor: str, now: int, period: str | None = None) -> dict:
        selected = period or period_at(now)
        if selected != "lifetime":
            try:
                year, week = selected.split("-W")
                datetime.fromisocalendar(int(year), int(week), 1)
            except (ValueError, TypeError, AttributeError):
                raise ValueError("invalid random ranking period") from None
        board = self.read(ranking_key(selected)) or {}
        entries = sorted(board.get("entries", {}).values(), key=lambda e: (-e["score"], e["playerId"]))
        rows = {str(i): dict(e, rank=float(i + 1), score=float(e["score"])) for i, e in enumerate(entries)}
        own = next((r for r in rows.values() if r["playerId"] == actor), {})
        return dict(score=float(own.get("score", 0)), rank=float(own.get("rank", -1)),
                    period=selected, ranking=rows)
