"""Synthetic large-save workload; contains no live account or save data."""
from __future__ import annotations

import copy
import json
import threading

from app.state import StateConflictError


def large_history(player: dict) -> dict:
    player = copy.deepcopy(player)
    # Audit §5.3 reports 182 owned characters. Keep response projection costs
    # representative as well as total history size, without copying live cards.
    if player.get("characters"):
        sample = next(iter(player["characters"].values()))
        for index in range(1, 183):
            player["characters"].setdefault(str(index), copy.deepcopy(sample))
        player["counters"]["characterCount"] = len(player["characters"])
    for key, target in (("storyQuestMvpV1", 1080000), ("localRaidV1", 305000),
                        ("giganticRaidsV1", 264000), ("storyRewardIssuancesV1", 217000),
                        ("syntheticOtherHistory", 240000)):
        rows = {}
        size, i = 2, 0
        while size < target:
            row = {"issued": True, "operation": f"synthetic-{i:08d}",
                   "receipt": {"reward": {"fixture": i % 7}, "events": [
                       {"step": n, "balance": [n, n+1, n+2], "accepted": True} for n in range(3)]}}
            rows[str(i)] = row
            size += len(json.dumps({str(i): row})) - 2 + 2
            i += 1
        player[key] = {"schemaVersion": 1, "records": rows}
    return player


class JsonStore:
    def __init__(self, player: dict) -> None:
        self.raw = json.dumps({**player, "_revision": 1})
        self.rev, self.reads, self.writes = 1, 0, 0
        self.lock = threading.RLock()
        self.fail_save = False

    def version(self, pid: str) -> tuple[int, int]:
        with self.lock:
            return self.rev, self.rev

    def load(self, pid: str) -> dict:
        with self.lock:
            self.reads += 1
            return json.loads(self.raw)

    def save(self, player: dict, pid: str) -> None:
        with self.lock:
            if player.get("_revision", 0) != self.rev:
                raise StateConflictError("synthetic CAS conflict")
            if self.fail_save:
                raise RuntimeError("synthetic rollback")
            rev = self.rev + 1
            raw = json.dumps({**player, "_revision": rev})
            self.raw, self.rev = raw, rev
            self.writes += 1
            player["_revision"] = rev
