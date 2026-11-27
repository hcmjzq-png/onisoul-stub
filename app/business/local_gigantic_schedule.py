"""Local-test only hot control of NORMAL giant raids; unrelated to F11 simulation.

One command locks the same shared record as attacks and commits an identity-bound
receipt with its event snapshot. Receipts and historical rights are retained (no
expiry in this first local-only tool). Reusing an ID with another intent fails.
"""
from copy import deepcopy
from dataclasses import replace
import hashlib
import json
import os
from time import time
from typing import Any, Callable
from uuid import uuid4

from app import state
from app.business.gigantic_raids import GiganticRaids, KEY
from app.business.gigantic_schedule import Window, event_window
from app.business.player_services import integer
from app.business.rpc_identity import operation_id


class LocalGiganticSchedule:
    def __init__(self, raids: GiganticRaids, *, instance: str, atomic: Callable[..., Any]=state.atomic,
                 clock: Callable[[], float]=time) -> None:
        self.raids, self.instance, self.atomic, self.clock = raids, instance, atomic, clock

    def validate_target(self) -> None:
        if (os.environ.get("ONI_ENVIRONMENT") != "local-test" or not self.instance
                or os.environ.get("ONI_INSTANCE_ID") != self.instance):
            raise ValueError("gigantic control requires the matching local-test instance")

    def describe(self, store: dict, now: int) -> dict:
        w = self.raids.current_window(store, now)
        control = store.get("localControl", {})
        overridden = bool(control.get("active") and control.get("instanceId") == self.instance)
        event = store["events"].get(w.id) if w else None
        return dict(now=now, source="local-test" if overridden else "schedule",
            eventId=w.id if w else None, status=w.status(now) if w else "idle",
            boss=w.boss if w else None, start=w.start if w else None,
            end=w.end if w else None, close=w.close if w else None,
            resultClose=w.result_close if w else None,
            remaining=max(0, (w.end if w.status(now) == "open" else
                w.close if w.status(now) == "pause" else w.result_close)-now) if w else 0,
            tableVersion=event.get("tableVersion") if event else None,
            override=overridden)

    def read(self) -> dict:
        self.validate_target()
        with self.atomic(shared_keys=(KEY,)) as unit:
            store = unit.records[KEY] or {"_revision": 0, "events": {}}
            return self.describe(store, int(self.clock()))

    def seal(self, store: dict, w: Window | None, now: int, operator: str, operation: str, reason: str) -> None:
        if not w:
            return
        event = self.raids.event(store, w, create=True)
        if event.get("sealed"):
            return
        # Keep original start, boss, countries, receipts and earned rights intact.
        event.update(end=min(w.end, now), close=min(w.close, now),
                     resultClose=now+self.raids.schedule.retention,
                     sealed=dict(at=now, operator=operator, operationId=operation, reason=reason,
                         originalWindow=dict(start=w.start, end=w.end, close=w.close,
                                             resultClose=w.result_close)))

    def execute(self, command: dict, *, operator: str) -> dict:
        result = self._execute(command, operator=operator)
        # Close/switch first commits its immutable control receipt. Settlement
        # then locks one actor + event at a time; a failure is visible and the
        # SAME end command retries settlement after replaying that receipt.
        # Also recovers naturally closed/history events before a fresh start.
        self.raids.settle_due(atomic=self.atomic)
        return result

    def _execute(self, command: dict, *, operator: str) -> dict:
        self.validate_target()
        operation = operation_id(command.get("operationId"))
        action = command.get("action")
        if action not in ("start", "end", "switch", "clear") or not operator:
            raise ValueError("invalid gigantic control action or operator")
        if set(command) - {"operationId", "action", "boss", "durationSeconds", "expectedEventId"}:
            raise ValueError("unknown gigantic control parameter")
        if "expectedEventId" not in command:
            raise ValueError("gigantic control requires expectedEventId; refresh")
        if command["expectedEventId"] is not None and not isinstance(command["expectedEventId"], str):
            raise ValueError("invalid expectedEventId")
        fingerprint = hashlib.sha256(json.dumps([operator, command], sort_keys=True,
                                               separators=(",", ":")).encode()).hexdigest()
        now = int(self.clock())
        with self.atomic(shared_keys=(KEY,)) as unit:
            store = unit.records[KEY] or {"_revision": 0, "events": {}}
            receipts = store.setdefault("localScheduleOperations", {})
            saved = receipts.get(operation)
            if saved:
                if saved["fingerprint"] != fingerprint or saved["instanceId"] != self.instance:
                    raise ValueError("gigantic control operation conflict")
                return deepcopy(saved["result"])
            w = self.raids.current_window(store, now)
            if command["expectedEventId"] != (w.id if w else None):
                raise ValueError("gigantic activity changed; refresh before controlling")
            if action in ("start", "switch"):
                duration = integer(command.get("durationSeconds", 1800), 11, 86400)
                boss = command.get("boss")
                if not isinstance(boss, str) or boss not in self.raids.table("giganticRaidBoss"):
                    raise ValueError("invalid gigantic boss")
                row = self.raids.definition("giganticRaidBoss", boss)
                if row.get("phase") == -1:
                    raise ValueError("gigantic phase=-1 (row 25) is not supported")
                integer(row.get("phase"), 1)
                if action == "start" and w and w.status(now) in ("open", "pause"):
                    raise ValueError("gigantic activity already active; use switch")
                prior = w
                control = store.get("localControl", {})
                if not prior and control.get("active") and control.get("instanceId") == self.instance:
                    old = store["events"].get(control.get("eventId"))
                    prior = event_window(old) if old else None
                self.seal(store, prior, now, operator, operation, action)
                identity = "local-" + uuid4().hex
                if identity in store["events"]:
                    raise ValueError("gigantic event identity already exists")
                fresh = self.raids.schedule.window(now, now+duration)
                fresh = replace(fresh, boss=boss, event_id=identity, source="local-test")
                event = self.raids.event(store, fresh, create=True)
                event.update(tableVersion=hashlib.sha256(json.dumps(
                    self.raids.table("giganticRaidBoss"), sort_keys=True,
                    separators=(",", ":")).encode()).hexdigest(),
                    createdBy=dict(operator=operator, operationId=operation, instanceId=self.instance))
                store["localControl"] = dict(active=True, eventId=identity, instanceId=self.instance)
            elif action == "end":
                if not w:
                    raise ValueError("no current gigantic activity")
                self.seal(store, w, now, operator, operation, action)
                store["localControl"] = dict(active=True, eventId=w.id, instanceId=self.instance)
            else:
                control = store.get("localControl", {})
                # Clearing an absent override must not end a normal daily raid.
                if control.get("active") and control.get("instanceId") == self.instance:
                    old = store["events"].get(control.get("eventId"))
                    self.seal(store, event_window(old) if old else w, now, operator, operation, action)
                store["localControl"] = dict(active=False, instanceId=self.instance)
            result = dict(self.describe(store, now), operationId=operation, action=action)
            receipts[operation] = dict(fingerprint=fingerprint, instanceId=self.instance,
                operator=operator, at=now, intent=deepcopy(command), result=deepcopy(result))
            unit.records[KEY] = store
            return result
