"""Owned production cancellation and credit acceleration from PC callbacks."""
from __future__ import annotations

import copy
from functools import partial
import hashlib
import json

from app.business.city_services import CityServices, building_id
from app.business.player_services import integer
from app.business.rpc_identity import operation_id

# Server-internal receipts, committed with the credit debit by the player CAS.
RECEIPTS = "productionAccelerationReceiptsV1"
LEGACY_RETRY_SECONDS = 120  # PC sends up to ten identical bodies, 3s apart.
MAX_EXPLICIT_RECEIPTS = 512  # Retained intents replay exactly; oldest leave FIFO.
MAX_LEGACY_RECEIPTS = 256


class ProductionTaskActions(CityServices):
    def register(self, registry) -> None:
        for api, action in (("politic/task/cancelTasks", self.cancel),
                            ("politic/task/accelerateProduceTask", self.accelerate)):
            registry.register(api, self.service._guard(api, partial(self.call, api, action)))

    def cancel(self, player: dict, params: dict) -> dict:
        keys = self.ids(params.get("buildingIds"))
        candidate = copy.deepcopy(player)
        for key in keys:
            engine = self.service._production_for(candidate, key)
            record, row, _, _ = engine.active(candidate, key)
            if row.get("produceType") not in ("manual", "single"):
                raise ValueError("automatic timers stop when the building is put into storage")
            # The original callback only clears production. It neither restores
            # materials/PP nor grants experience or decrements durability.
            del candidate["produce"][key]
            del engine.plans(candidate)[key]
            record["status"] = "waiting"
        player.clear()
        player.update(candidate)
        return {}

    def accelerate(self, player: dict, params: dict) -> dict:
        count = params.get("count", 1)
        # WebApiClient.accelerateProduceTask serializes count with ToString().
        if isinstance(count, str) and 1 <= len(count) <= 10 and count.isascii() and count.isdecimal():
            count = int(count)
        count = integer(count, 1)
        key, code = building_id(params.get("buildingId")), params.get("id")
        if not isinstance(code, str):
            raise ValueError("no stub response: unknown production acceleration")
        expected_due = params.get("expectedDueTime")
        if "expectedDueTime" in params:
            expected_due = integer(expected_due, 0, 9007199254740991)
        request = [key, code, count, expected_due]
        explicit = operation_id(params["operationId"]) if "operationId" in params else None
        ledger = copy.deepcopy(player.get(RECEIPTS, {"explicit": {}, "legacy": {}}))
        if (not isinstance(ledger, dict) or not {"explicit", "legacy"} <= set(ledger)
                or set(ledger) - {"explicit", "legacy", "explicitOrder"}
                or any(not isinstance(ledger[k], dict) for k in ("explicit", "legacy"))):
            raise ValueError("production acceleration receipts need repair")
        order = ledger.get("explicitOrder")
        if order is None:
            # Old saves have no order list. Explicit lastSeen is the original
            # insertion time (replays never update it); ties keep saved order.
            order = sorted(ledger["explicit"], key=lambda op:
                           integer(ledger["explicit"][op]["lastSeen"], 0, 9007199254740991))
        if (not isinstance(order, list) or any(not isinstance(op, str) for op in order)
                or len(order) != len(set(order)) or set(order) != set(ledger["explicit"])):
            raise ValueError("production acceleration receipt order needs repair")
        ledger["explicitOrder"] = order
        if explicit in ledger["explicit"]:
            receipt = ledger["explicit"][explicit]
            if receipt["request"] != request:
                raise ValueError("operationId was already used for a different acceleration")
            player[RECEIPTS] = ledger
            return copy.deepcopy(receipt["response"])

        key, _, _ = self.owned(player, key)
        engine = self.service._production_for(player, key)
        now = engine.now()
        _, _, plan, task = engine.active(player, key)
        fingerprint = hashlib.sha256(json.dumps(request, separators=(",", ":")).encode()).hexdigest()
        # Keep every intent in the retry window, including earlier clicks after
        # another acceleration. A changed task must never turn an old retry into
        # a debit against a new production cycle.
        ledger["legacy"] = {k: r for k, r in ledger["legacy"].items()
                            if now - r["lastSeen"] <= LEGACY_RETRY_SECONDS}
        if explicit is None and fingerprint in ledger["legacy"]:
            receipt = ledger["legacy"][fingerprint]
            if receipt["generation"] != plan["generation"] or receipt["dueTime"] != task["dueTime"]:
                raise ValueError("生产任务已改变，请刷新后再加速；本次未扣费。")
            receipt["lastSeen"] = now
            player[RECEIPTS] = ledger
            return copy.deepcopy(receipt["response"])
        if expected_due is not None and expected_due != task["dueTime"]:
            raise ValueError("生产目标时间已改变，请刷新后再加速；本次未扣费。")
        bucket = ledger["explicit"] if explicit is not None else ledger["legacy"]
        if explicit is None and len(bucket) >= MAX_LEGACY_RECEIPTS:
            raise ValueError("加速收据已达安全上限，本次未扣费。")
        row = self.table("accelerate_produce_task").get(code)
        if not isinstance(row, dict):
            raise ValueError("no stub response: unknown production acceleration")
        credit = integer(integer(row.get("credit"), 1) * count)
        seconds = integer(integer(row.get("time"), 1) * count)
        due = integer(task.get("dueTime"), 0, 9007199254740991)
        if now >= due:
            raise ValueError("production is already ready for harvest")
        box = player["resources"]["credit"]
        if integer(box.get("amount")) < credit:
            raise ValueError("insufficient credits for production acceleration")
        due = float(max(now, due - seconds))
        box["amount"] -= credit
        task["dueTime"] = plan["dueTime"] = due
        response = {"producings": {key: copy.deepcopy(task)}, "now": float(now)}
        bucket[explicit if explicit is not None else fingerprint] = {
            "request": request, "generation": plan["generation"], "dueTime": due,
            "lastSeen": now, "response": copy.deepcopy(response),
        }
        if explicit is not None:
            order.append(explicit)
            for expired in order[:-MAX_EXPLICIT_RECEIPTS]:
                del bucket[expired]
            ledger["explicitOrder"] = order[-MAX_EXPLICIT_RECEIPTS:]
        player[RECEIPTS] = ledger
        return response
