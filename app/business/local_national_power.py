"""Explicit local gold/no-war national-power test period and guarded undo."""
from copy import deepcopy
from functools import partial
import hashlib
import json
import re
import time

from app import environment, state
from app.business import response_shapes
from app.business.card_growth_services import CardGrowthServices
from app.business.player_services import PlayerServices, integer
from app.business.rankings_aggregation import building_kokudaka, ranked
from app.business.rankings_aggregation import gigantic_gain_context


def gigantic_country_gain(event_store: dict, country: str, now: int) -> list[dict]:
    """Read-only national-state integration seam; pending until a base/period is verified."""
    return gigantic_gain_context(event_store, country, now)

ADD = "debug/dedicate"
RESET = "debug/resetDedication"
SWITCH = "debug/debugRankingNationalPowerAddScoreWithSwitch"
DEBUG_APIS = frozenset({ADD, RESET, SWITCH})
READ = "common/getBriefOfNationalPower"
DONATE = "common/dedicate"
RANK = "ranking/getBriefOfNationalPower"
NAMESPACE = "local_national_power_v1"
GLOBAL = (NAMESPACE, "active")
OPERATIONS = "nationalPowerOperationsV1"


def enabled():
    return environment.identity().get("environment") == "local-test"


def content(row):
    return {key: value for key, value in row.items() if key != "_revision"}


class LocalNationalPower(PlayerServices):
    def __init__(self, service, *, clock=time.time):
        super().__init__(service)
        self.clock = clock

    def register(self, registry):
        if enabled():
            for api in (READ, RANK, DONATE, *sorted(DEBUG_APIS)):
                registry.register(api, self.service._guard(api, partial(self.request, api)))

    def require(self, session):
        pid = self.service._player_id(session)
        if not pid or not enabled():
            raise ValueError("需要登录本地测试服。")
        return pid

    def kokudaka(self, player):
        # Original per-building float32 formula; local policy excludes officers,
        # subcities and unfinished construction rather than guessing effects.
        rows = self.table("building")
        return sum(building_kokudaka(rows[b["buildingTypeId"]], b["level"])
                   for b in player["buildings"].values()
                   if b.get("deployedMapKey") == "map001" and b.get("status") != "building")

    def prepare(self, pid):
        if not enabled(): raise ValueError("local-test required")
        key = (NAMESPACE, pid)
        with state.atomic(player_ids=(pid,), shared_keys=(GLOBAL, key)) as unit:
            player, old = unit.players[pid], unit.records[GLOBAL] or {}
            CardGrowthServices.require_player(player)
            if old.get("active") or (unit.records[key] or {}).get("active"):
                raise ValueError("请先恢复或保留本轮国力测试。")
            now = int(self.clock())
            unit.records[GLOBAL] = {"_revision": old.get("_revision", 0), "active": True,
                "period": f"local-gold-{now}", "owner": pid, "start": now, "end": now + 1800,
                "rankingEnabled": True, "rows": {pid: {"playerId": pid, "username": player["entity"]["username"],
                    "country": player["entity"]["country"], "point": 0, "rankingScore": 0}},
                "kokudaka": self.kokudaka(player)}
            old_receipt = unit.records[key] or {}
            unit.records[key] = {"_revision": old_receipt.get("_revision", 0), "active": True, "batches": []}

    def gate(self, ledger, pid, player):
        if not ledger or not ledger.get("active") or ledger.get("owner") != pid:
            raise ValueError("请先开启本地金钱供纳测试期。")
        if self.clock() >= ledger["end"]:
            raise ValueError("本地供纳测试期已结束；先恢复或保留本轮。")
        if ledger["rows"][pid]["country"] != player["entity"]["country"]:
            raise ValueError("测试期内国家发生变化，已保留原账本。")

    def view(self, pid):
        key = (NAMESPACE, pid)
        with state.atomic(player_ids=(pid,), shared_keys=(GLOBAL, key)) as unit:
            return deepcopy(unit.records[GLOBAL] or {}), deepcopy(unit.records[key] or {})

    @staticmethod
    def projection(ledger, pid):
        mine = ledger["rows"][pid]
        people = ranked([{**row, "score": row["rankingScore"]} for row in ledger["rows"].values()])
        nations = {}
        for row in ledger["rows"].values():
            box = nations.setdefault(row["country"], {**row, "score": 0})
            box["score"] += row["rankingScore"]
        national = ranked(list(nations.values()), national=True)
        rank = next(row["rank"] for row in people if row["playerId"] == pid)
        country = next(row for row in national if row["countryId"] == mine["country"])
        power = float(sum(row["point"] for row in ledger["rows"].values() if row["country"] == mine["country"]))
        return {"dedication": float(mine["point"]), "nationalPower": power, "rank": "",
                "dedicationRanking": {"current": rank, "prev": -1.0},
                "nationalPowerRanking": {"current": country["rank"], "prev": -1.0},
                "battleRanking": {"current": -1.0, "prev": -1.0},
                "kokudaka": float(ledger["kokudaka"]), "change": power,
                "siegeResultLogCount": 0.0, "siegeResult": {"enable": False},
                "myRank": {"rank": rank, "countryRank": country["rank"]}}

    def request(self, api, params, session):
        try:
            pid = self.require(session)
            key = (NAMESPACE, pid)
            with state.atomic(player_ids=(pid,), shared_keys=(GLOBAL, key)) as unit:
                player, ledger, receipt = unit.players[pid], unit.records[GLOBAL], unit.records[key]
                self.gate(ledger, pid, player)
                if api in (READ, RANK):
                    result = self.projection(ledger, pid)
                    if api == RANK:
                        if params.get("term") not in (None, "current"):
                            raise ValueError("本地测试没有历史排名覆盖。")
                        country = player["entity"]["country"]
                        score = sum(row["rankingScore"] for row in ledger["rows"].values() if row["country"] == country)
                        result = {"brief": {"rank": result["nationalPowerRanking"]["current"],
                                           "score": float(score), "lastRank": -1.0}}
                    else:
                        result.pop("myRank")
                else:
                    operation = params.get("operationId")
                    if not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", operation):
                        raise ValueError("本地供纳操作需要稳定的每次点击编号。")
                    signature = hashlib.sha256(json.dumps([api, {k: v for k, v in params.items()
                        if k not in ("token", "operationId")}], sort_keys=True).encode()).hexdigest()
                    previous = player.get(OPERATIONS, {}).get(operation)
                    if previous:
                        if previous["status"] != "applied" or previous["signature"] != signature:
                            raise ValueError("供纳操作已撤回或请求冲突。")
                        return response_shapes.success(api, deepcopy(previous["response"]))
                    before_player, before_ledger = deepcopy(player), deepcopy(ledger)
                    mine = ledger["rows"][pid]
                    gain = 0
                    if api == SWITCH:
                        ledger["rankingEnabled"] = not ledger["rankingEnabled"]
                    elif api == RESET:
                        mine.update(point=0, rankingScore=0)
                    else:
                        if api == DONATE:
                            article = params.get("article")
                            if params.get("category") != "gold" or not isinstance(article, dict) or set(article) != {"item11_0000101"}:
                                raise ValueError("本地供纳测试只接受金钱。")
                            amount = integer(article["item11_0000101"], 1000)
                            if amount % 1000: raise ValueError("金钱供纳以1000为单位。")
                            gain = amount // 1000
                            if mine["point"] + gain > ledger["kokudaka"] * 10:
                                raise ValueError("dedication limit exceeded")
                            balance = player["resources"]["gold"]["amount"]
                            if balance < amount: raise ValueError("insufficient gold")
                            player["resources"]["gold"]["amount"] -= amount
                        else:
                            gain = integer(params.get("score"), 1, 100000)
                        mine["point"] = integer(mine["point"] + gain)
                        if ledger["rankingEnabled"]:
                            mine["rankingScore"] = integer(mine["rankingScore"] + gain)
                    view = self.projection(ledger, pid)
                    result = {} if api == SWITCH else ({"score": view["dedication"], "nationalPower": view["nationalPower"]}
                        if api in (ADD, RESET) else {"gainPoint": float(gain), "bonus": {},
                            "dedication": {"point": view["dedication"], "limit": float(ledger["kokudaka"] * 10),
                                           "rank": view["myRank"]["rank"]},
                            "nationalPower": view["nationalPower"], "myRank": view["myRank"]})
                    from app.business.local_state_debug import differences

                    receipt["batches"].append({"player": list(differences(before_player, player)),
                        "before": before_ledger, "after": deepcopy(ledger), "operation": operation})
                    player.setdefault(OPERATIONS, {})[operation] = {
                        "status": "applied", "signature": signature, "response": deepcopy(result)}
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))
        return response_shapes.success(api, result)

    def undo(self, pid):
        from app.business.local_state_debug import apply_inverse

        key = (NAMESPACE, pid)
        with state.atomic(player_ids=(pid,), shared_keys=(GLOBAL, key)) as unit:
            player, ledger, receipt = unit.players[pid], unit.records[GLOBAL], unit.records[key]
            if not receipt or not receipt.get("active") or not receipt.get("batches"):
                raise ValueError("没有可撤回的供纳操作。")
            batch = receipt["batches"][-1]
            if content(ledger) != content(batch["after"]):
                raise ValueError("共享供纳账本已改变，拒绝覆盖。")
            apply_inverse(player, batch["player"])
            restored = deepcopy(batch["before"])
            restored["_revision"] = ledger.get("_revision", 0)
            unit.records[GLOBAL] = restored
            player[OPERATIONS][batch["operation"]]["status"] = "undone"
            receipt["batches"].pop()

    def finish(self, pid):
        key = (NAMESPACE, pid)
        with state.atomic(player_ids=(pid,), shared_keys=(GLOBAL, key)) as unit:
            ledger, receipt = unit.records[GLOBAL], unit.records[key]
            if not receipt or not receipt.get("active") or ledger.get("owner") != pid:
                raise ValueError("没有本轮供纳测试。")
            if receipt["batches"]:
                raise ValueError("先逐次撤回供纳操作，再结束测试期。")
            ledger["active"] = False
            receipt["active"] = False
