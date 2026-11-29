"""Reversible local gigantic-raid phase/chain test, without battle settlement."""
from copy import deepcopy
from functools import partial
import hashlib
import json
import re
import time
from typing import Callable

from app import environment, state
from app.business import response_shapes
from app.business.card_growth_services import CardGrowthServices
from app.business.player_services import PlayerServices, integer

PHASE = "debug/forceProgressGiganticPhase"
CHAIN = "debug/forceProgressGiganticChain"
DEBUG_APIS = frozenset({PHASE, CHAIN})
ENTRY = "giganticRaidBoss/entryGiganticRaidBoss"
READ = "giganticRaidBoss/getGiganticRaidBossInformation"
NAMESPACE = "local_gigantic_v1"
GLOBAL = (NAMESPACE, "active")
BOSS = "giganticRaidBoss_00016_08"


def enabled():
    return environment.identity().get("environment") == "local-test"


def content(row):
    return {k: v for k, v in row.items() if k != "_revision"}


class LocalGigantic(PlayerServices):
    def __init__(self, service, *, clock=time.time):
        super().__init__(service)
        self.clock = clock

    def register(self, registry):
        if enabled():
            for api in (ENTRY, READ, *sorted(DEBUG_APIS)):
                previous = registry._handlers.get(api)
                request = self.service._guard(api, partial(self.request, api))
                if api in (ENTRY, READ) and previous:
                    registry.register(api, self.local_or_normal(request, previous))
                else:
                    registry.register(api, request)

    def local_or_normal(self, local: Callable, normal: Callable) -> Callable:
        def handler(params: dict, session: dict | None) -> dict:
            pid = self.service._player_id(session)
            if pid:
                with state.atomic(shared_keys=(GLOBAL,)) as unit:
                    scene = unit.records[GLOBAL] or {}
                    owns_scene = scene.get("active") and scene.get("owner") == pid
                if owns_scene and not params.get("eventId"):
                    return local(params, session)
            return normal(params, session)
        return handler

    def prepare(self, pid, *, restart=False):
        if not enabled(): raise ValueError("local-test required")
        boss = self.table("giganticRaidBoss")[BOSS]
        hp = integer(boss["minHp"], 1, 2**53-1)
        maximum = integer(boss["phase"], 2)
        ttl = integer(self.table("defines")["gigantic_chain_expire_time"]["value"], 1)
        key = (NAMESPACE, pid)
        with state.atomic(player_ids=(pid,), shared_keys=(GLOBAL, key)) as unit:
            CardGrowthServices.require_player(unit.players[pid])
            old, receipt = unit.records[GLOBAL] or {}, unit.records[key] or {}
            active = old.get("active") or receipt.get("active")
            if active and not (restart and old.get("owner") == pid and receipt.get("active")):
                raise ValueError("先撤回并结束现有大合战测试场。")
            now = int(self.clock())
            unit.records[GLOBAL] = {"_revision": old.get("_revision", 0), "active": True,
                "owner": pid, "start": now, "end": now+1800, "phase": 1, "chain": 0,
                "chainUntil": 0, "chainTTL": ttl, "maximum": maximum, "monsterId": BOSS,
                "hp": hp, "needPoint": {str(i): v for i, v in enumerate(boss["firstCost"])},
                "participants": [], "journal": []}
            operations = receipt.get("operations", {})
            if active:
                for record in operations.values():
                    record["status"] = "undone"
            unit.records[key] = {"_revision": receipt.get("_revision", 0), "active": True,
                "batches": [], "operations": operations}

    def view(self, pid):
        with state.atomic(player_ids=(pid,), shared_keys=(GLOBAL, (NAMESPACE, pid))) as unit:
            return deepcopy(unit.records[GLOBAL] or {}), deepcopy(unit.records[NAMESPACE, pid] or {})

    def projection(self, ledger):
        remaining = max(0, ledger["chainUntil"]-int(self.clock()))
        return {"monsterId": ledger["monsterId"], "phase": float(ledger["phase"]),
            "chain": float(ledger["chain"] if remaining else 0), "chainTimeLeft": float(remaining) if remaining else -1.0,
            "hp": float(ledger["hp"]), "damage": 0.0, "endTime": float(ledger["end"]),
            "attackList": {}, "needPoint": deepcopy(ledger["needPoint"]), "punishPoint": 0.0,
            "contributePoint": 0.0, "contributeRank": -1.0, "nextLuckyCount": 0.0,
            "newestLuckyPlayer": "", "giganticRaidBossPoint": {"status": "lock"}}

    def request(self, api, params, session):
        try:
            pid = self.service._player_id(session)
            if not pid or not enabled(): raise ValueError("需要登录本地测试服。")
            key = (NAMESPACE, pid)
            with state.atomic(player_ids=(pid,), shared_keys=(GLOBAL, key)) as unit:
                ledger, receipt = unit.records[GLOBAL], unit.records[key]
                if not ledger or not ledger.get("active") or ledger.get("owner") != pid or not receipt or not receipt.get("active"):
                    raise ValueError("请先开启本地大合战测试场。")
                if self.clock() >= ledger["end"]: raise ValueError("本场已结束；仍可撤回本轮操作。")
                if api != ENTRY and pid not in ledger["participants"]:
                    raise ValueError("请先通过正常报名接口进入本场。")
                if api == READ:
                    if params.get("buildingTypeId") not in (None, "") or params.get("difficulty") not in (None, 0, "0"):
                        raise ValueError("本地阶段测试仅支持普通出击，无大炮和难度奖励。")
                    result = self.projection(ledger)
                elif api == ENTRY and pid in ledger["participants"]:
                    result = {}
                else:
                    operation = params.get("operationId") if api in DEBUG_APIS else None
                    signature = hashlib.sha256(json.dumps([api, {k:v for k,v in params.items()
                        if k not in ("token", "operationId")}], sort_keys=True).encode()).hexdigest()
                    if api in DEBUG_APIS:
                        if not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", operation):
                            raise ValueError("阶段操作需要稳定的每次点击编号。")
                        previous = receipt["operations"].get(operation)
                        if previous:
                            if previous["signature"] != signature or previous["status"] != "applied":
                                raise ValueError("操作已撤回或请求冲突。")
                            return response_shapes.success(api, {})
                    before = deepcopy(ledger)
                    if api == ENTRY: ledger["participants"].append(pid)
                    elif api == PHASE:
                        if ledger["phase"] >= ledger["maximum"]: raise ValueError("已到本场首领阶段上限。")
                        ledger["phase"] += 1
                        ledger.update(chain=0, chainUntil=0)
                    elif api == CHAIN:
                        chain = ledger["chain"] if self.clock() < ledger["chainUntil"] else 0
                        ledger["chain"] = integer(chain+1, 1)
                        ledger["chainUntil"] = int(self.clock())+ledger["chainTTL"]
                    else: raise ValueError("unsupported gigantic operation")
                    ledger["journal"].append({"api": api, "at": int(self.clock()), "operation": operation})
                    receipt["batches"].append({"before": before, "after": deepcopy(ledger), "operation": operation})
                    if operation: receipt["operations"][operation] = {"signature": signature, "status": "applied"}
                    result = {}
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))
        return response_shapes.success(api, result)

    def undo(self, pid):
        if not enabled(): raise ValueError("local-test required")
        with state.atomic(player_ids=(pid,), shared_keys=(GLOBAL, (NAMESPACE, pid))) as unit:
            ledger, receipt = unit.records[GLOBAL], unit.records[NAMESPACE, pid]
            if not ledger or ledger.get("owner") != pid or not receipt or not receipt.get("active") or not receipt["batches"]:
                raise ValueError("没有可撤回的大合战操作。")
            batch = receipt["batches"][-1]
            if content(ledger) != content(batch["after"]): raise ValueError("共享场次已改变，拒绝覆盖。")
            restored = deepcopy(batch["before"])
            restored["_revision"] = ledger.get("_revision", 0)
            unit.records[GLOBAL] = restored
            if batch["operation"]: receipt["operations"][batch["operation"]]["status"] = "undone"
            receipt["batches"].pop()

    def finish(self, pid):
        if not enabled(): raise ValueError("local-test required")
        with state.atomic(player_ids=(pid,), shared_keys=(GLOBAL, (NAMESPACE, pid))) as unit:
            ledger, receipt = unit.records[GLOBAL], unit.records[NAMESPACE, pid]
            if not ledger or ledger.get("owner") != pid or not receipt or not receipt.get("active"):
                raise ValueError("没有本轮测试场。")
            if receipt["batches"]: raise ValueError("先撤回推进及报名，再结束测试场。")
            ledger["active"] = receipt["active"] = False
