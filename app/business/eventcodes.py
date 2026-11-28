"""Installable compatibility batches and transactional serial-code redemptions."""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass
from functools import lru_cache, update_wrapper
from pathlib import Path

from app import paths, state
from app.business import response_shapes
from app.business.social_inbox_services import SocialInboxServices

USE = "politic/mypage/useEventcode"
LOGS = "politic/mypage/getEventcodeLogs"
ACCOUNT = "eventcode-account-v1"
CODE = "eventcode-code-v1"
# Original mypageSerialCodeWindow.checkTrim accepts this alphabet exactly.
CODE_PATTERN = re.compile(r"[ACEFGHJKLNPQRTUWXY0-9]{4}(?:-[ACEFGHJKLNPQRTUWXY0-9]{4}){3}")
OPERATION_PATTERN = re.compile(r"[A-Za-z0-9_-]{16,128}")
MAX_EPOCH = 253402271999


@dataclass(frozen=True)
class Batch:
    id: str
    name: str
    opens_at: int
    expires_at: int
    code_limit: int
    account_limit: int
    rewards: dict[str, int]
    local_only: bool


@lru_cache(maxsize=1)
def batches() -> dict[str, Batch]:
    rowset = json.loads((Path(paths.CONFIG_DIR) / "eventcodes.json").read_text(encoding="utf-8"))
    result = {}
    ids = set()
    for row in rowset["batches"]:
        batch = Batch(row["id"], row["name"], row["opensAt"], row["expiresAt"], row["codeLimit"],
                      row["accountLimit"], row["rewards"], row["localOnly"])
        if (row["source"] != "compat" or not re.fullmatch(r"[a-z0-9-]{1,64}", batch.id) or batch.id in ids
                or not isinstance(batch.name, str) or not batch.name.strip()
                or type(batch.local_only) is not bool
                or any(type(n) is not int for n in (batch.opens_at, batch.expires_at, batch.code_limit, batch.account_limit))
                or not 0 <= batch.opens_at < batch.expires_at <= MAX_EPOCH
                or min(batch.code_limit, batch.account_limit) < 1
                or not batch.rewards or any(type(n) is not int or n < 1 for n in batch.rewards.values())):
            raise ValueError("invalid eventcode compatibility batch")
        ids.add(batch.id)
        for code in row["codes"]:
            if not CODE_PATTERN.fullmatch(code) or code in result:
                raise ValueError("invalid or duplicate configured eventcode")
            result[code] = batch
    return result


class Refused(Exception):
    """Roll back the transaction on a native business refusal."""


def bounded_integer(value: object, low: int, high: int) -> int:
    if type(value) is int or isinstance(value, str) and re.fullmatch(r"-?[0-9]{1,12}", value):
        number = int(value)
        if low <= number <= high:
            return number
    raise ValueError("invalid eventcode log range")


def reply(error: str = "", claim: dict | None = None) -> dict:
    return response_shapes.success(USE, {"error": error, "name": claim["name"] if claim else "",
                                         "itemIds": claim["itemIds"] if claim else {}})


class Eventcodes:
    def __init__(self, service) -> None:
        self.service = service
        self.inbox = SocialInboxServices(service)

    def register(self, registry) -> None:
        registry.register(USE, update_wrapper(self.service._guard(USE, self.use), self.use))
        registry.register(LOGS, self.logs)

    @staticmethod
    def previous(ledger: dict, code: str, operation: str | None) -> dict | None:
        if operation is not None and operation in ledger["operations"]:
            if ledger["operations"][operation] != code:
                raise Refused("invalid")
            return ledger["claims"][code]
        if code in ledger["claims"]:
            raise Refused("used")
        return None

    @staticmethod
    def read_ledger(account: state.transactions.SharedKey) -> dict:
        with state.snapshot(shared_keys=(account,)) as unit:
            return unit.records[account] or {"claims": {}, "operations": {}, "batches": {}}

    def use(self, params: dict, session: dict | None) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(USE, "authentication required")
        value, operation = params.get("eventcode"), params.get("operationId")
        if not isinstance(value, str) or not value.isascii() or len(value) > 32:
            return reply("invalid")
        code = value.strip().upper()
        if not CODE_PATTERN.fullmatch(code) or (operation is not None and
                (not isinstance(operation, str) or not OPERATION_PATTERN.fullmatch(operation))):
            return reply("invalid")
        if not self.service.load_state(actor)["entity"].get("created"):
            return reply("ban")
        account = (ACCOUNT, actor)
        batch = batches().get(code)
        try:
            if batch is None or (batch.local_only and os.environ.get("ONI_ENVIRONMENT") != "local-test"):
                if old := self.previous(self.read_ledger(account), code, operation):
                    return reply(claim=old)
                return reply("invalid")
            return reply(claim=self.redeem(actor, account, code, batch, operation))
        except Refused as exc:
            return reply(str(exc))
        except state.RetryableTransactionError:
            return reply("ban")

    def redeem(self, actor: str, account: state.transactions.SharedKey, code: str,
               batch: Batch, operation: str | None) -> dict:
        digest = hashlib.sha256(code.encode("ascii")).hexdigest()
        key = (CODE, digest)
        with state.atomic(player_ids=(actor,), shared_keys=(account, key)) as unit:
            player = unit.players[actor]
            if not player["entity"].get("created"):
                raise Refused("ban")
            ledger = unit.records[account] or {"claims": {}, "operations": {}, "batches": {}}
            if old := self.previous(ledger, code, operation):
                return old
            now = int(time.time())
            if now >= batch.expires_at:
                raise Refused("expire")
            if now < batch.opens_at:
                raise Refused("invalid")
            quota = unit.records[key] or {"batch": batch.id, "count": 0}
            if quota["batch"] != batch.id:
                raise ValueError("issued eventcode cannot be moved to a different batch")
            account_count = ledger["batches"].get(batch.id, 0)
            if quota["count"] >= batch.code_limit or account_count >= batch.account_limit:
                raise Refused("used")
            parcel = self.inbox.stage_parcel(player, issuance_id=f"eventcode:{digest}",
                                           source={"kind": "gameplay", "authority": "compat:eventcode", "reference": batch.id},
                                           rewards=batch.rewards, created_time=now)
            claim = {"name": batch.name, "itemIds": dict(batch.rewards), "createdTime": now,
                     "sequence": len(ledger["claims"]), "parcelId": parcel}
            ledger["claims"][code] = claim
            ledger["batches"][batch.id] = account_count + 1
            if operation is not None:
                ledger["operations"][operation] = code
            quota["count"] += 1
            unit.records[account] = ledger
            unit.records[key] = quota
        return claim

    def logs(self, params: dict, session: dict | None) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(LOGS, "authentication required")
        try:
            start = bounded_integer(params.get("start", 0), 0, 2147483647)
            end = bounded_integer(params.get("end", -1), -1, 2147483647)
            after = bounded_integer(params.get("fromTime", 0), 0, MAX_EPOCH)
            before = bounded_integer(params.get("toTime", MAX_EPOCH), after, MAX_EPOCH)
            if end != -1 and end < start:
                raise ValueError("invalid eventcode log range")
        except ValueError as exc:
            return self.service._failure(LOGS, str(exc))
        ledger = self.read_ledger((ACCOUNT, actor))
        logs = {str(row["sequence"]): {"eventcode": code, "name": row["name"],
                                        "createdTime": float(row["createdTime"])}
                for code, row in sorted(ledger["claims"].items(), key=lambda item: item[1]["sequence"])
                if after <= row["createdTime"] <= before and start <= row["sequence"]
                and (end == -1 or row["sequence"] <= end)}
        return response_shapes.success(LOGS, {"logs": logs})
