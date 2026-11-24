"""Read completed PC requests from the local client's gateway, not the tool's proxy."""
from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple


class Reply(NamedTuple):
    api: str
    status: int
    body: dict

    @property
    def ok(self) -> bool:
        return self.status == 200 and self.body.get("succeeded") is True


WATCHED = frozenset({"politic/lottery/lot", "common/getEventStatuses", "turfWar/entryWar"})
CHUNK_SIZE = 1024 * 1024


class ClientEvidence:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.file: Path | None = None
        self.offset = 0

    def files(self) -> list[Path]:
        return sorted(self.directory.glob("capture-????????.jsonl"))

    def mark(self) -> None:
        files = self.files()
        self.file = files[-1] if files else None
        self.offset = self.file.stat().st_size if self.file else 0

    def read(self) -> list[Reply]:
        files = self.files()
        if not files:
            return []
        if self.file is None:
            self.file = files[-1]
        replies = []
        for path in files:
            if path < self.file:
                continue
            if path != self.file:
                self.file, self.offset = path, 0
            with path.open("rb") as stream:
                size = stream.seek(0, 2)
                if size < self.offset:
                    self.offset = 0
                stream.seek(self.offset)
                block = stream.read(CHUNK_SIZE)
            end = block.rfind(b"\n") + 1
            self.offset += end
            for line in block[:end].splitlines():
                reply = parse_reply(line)
                if reply is not None:
                    replies.append(reply)
            if len(block) == CHUNK_SIZE:
                break  # Drain earlier records before advancing to the next day.
        return replies


def parse_reply(line: bytes) -> Reply | None:
    try:
        row = json.loads(line)
    except (ValueError, TypeError):
        return None
    if not isinstance(row, dict) or not isinstance(row.get("api"), str) or row["api"] not in WATCHED:
        return None
    try:
        body = json.loads(row.get("resp_body") or "{}")
    except (ValueError, TypeError):
        body = {}
    return Reply(row["api"], row.get("status", 0), body if isinstance(body, dict) else {})


def lottery_evidence(replies: list[Reply], receipt: dict) -> bool:
    settlement = receipt.get("response", {}).get("id")
    return bool(settlement) and any(reply.ok and reply.api == "politic/lottery/lot"
                                    and reply.body.get("id") == settlement for reply in replies)


def withdrawal_evidence(replies: list[Reply]) -> bool:
    return (any(reply.ok and reply.api == "common/getEventStatuses" and "turfWar" not in reply.body
                for reply in replies)
            and not any(reply.api == "turfWar/entryWar" for reply in replies))
