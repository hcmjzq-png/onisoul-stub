"""Local PC migration/cooldown workflow; preserve the existing save and references.

The original table supplies price and interval. Local migration retains city,
cards and histories; national ranking restrictions are not reconstructed.
"""
from copy import deepcopy
from functools import partial
import hashlib
import json
import re
import time

from app import environment, state
from app.business import response_shapes
from app.business.player_services import PlayerServices, integer

STATUS = "politic/mypage/getMigratePlansStatus"
COUNTRIES = "politic/mypage/getMigratePlanCountryStatus"
MIGRATE = "politic/mypage/migrate"
CLEAR = "debug/clearLastMigrateTime"
LEDGER = "migrationV1"
RETIRED = "localMigrationUndoneV1"
NAMESPACE = "local_migration_v1"
TURF_ACTIVE = ("local_turf_campaign_v1", "active")
NATIONAL_ACTIVE = ("local_national_power_v1", "active")


class LocalMigration(PlayerServices):
    def __init__(self, service, *, clock=time.time):
        super().__init__(service)
        self.clock = clock

    def register(self, registry):
        for api, method in ((STATUS, self.status), (COUNTRIES, self.countries), (MIGRATE, self.migrate)):
            registry.register(api, self.service._guard(api, partial(self.request, api, method)))

    def require(self, session):
        player_id = self.service._player_id(session)
        if not player_id or environment.identity().get("environment") != "local-test":
            raise ValueError("需要登录本地测试服。")
        return player_id

    def request(self, api, method, params, session):
        try:
            player_id = self.require(session)
            result = method(player_id, params)
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))
        return response_shapes.success(api, result)

    def plan(self, name):
        if not isinstance(name, str):
            raise ValueError("migration plan required")
        row = self.table("migrate").get(name)
        if not row:
            raise ValueError("unknown migration plan")
        if integer(row.get("upperRankAllowable")) != 0:
            raise ValueError("migration rank restrictions are not configured locally")
        integer(row.get("interval"), 1)
        integer(row.get("credit"))
        return row

    def availability(self, player, name):
        row = self.plan(name)
        last = integer(player.get(LEDGER, {}).get("lastMigrateAt", 0))
        available = last + row["interval"] if last else 0
        reasons = []
        if available > self.clock():
            reasons.append("canNotMigrateYet")
        if integer(player["resources"]["credit"]["amount"]) < row["credit"]:
            reasons.append("lackOfCredit")
        return available, reasons

    def status(self, player_id, _params):
        player = state.load(player_id)
        plans = {}
        available = 0
        for name in sorted(self.table("migrate")):
            available, reasons = self.availability(player, name)
            plans[name] = {"executable": not reasons, "reason": {str(i): value for i, value in enumerate(reasons)}}
        return {"migratableTime": float(available), "migratePlans": plans}

    def countries(self, player_id, params):
        name = params.get("migratePlan")
        self.plan(name)
        player = state.load(player_id)
        # Zero is an explicit unknown-rank placeholder for this local unranked
        # plan. Do not pretend it is the live national-power ranking.
        return {"migratePlan": name, "countries": {
            code: {"migratable": code != player["entity"]["country"], "rank": 0.0}
            for code in self.table("beginning_equipment")},
            "selfCountry": {"country": player["entity"]["country"], "rank": 0.0}}

    def migrate(self, player_id, params):
        args = {name: params.get(name) for name in ("migratePlan", "countryId", "navigatorId", "colorIndex", "migrateKey")}
        row = self.plan(args["migratePlan"])
        if type(args["migrateKey"]) is not int or args["migrateKey"] != 0:
            raise ValueError("local migration supports the ordinary credit plan only")
        if not isinstance(args["countryId"], str) or args["countryId"] not in self.table("beginning_equipment"):
            raise ValueError("invalid migration country")
        if not isinstance(args["navigatorId"], str) or args["navigatorId"] not in self.table("navigator"):
            raise ValueError("invalid migration navigator")
        if not isinstance(args["colorIndex"], str) or not re.fullmatch(r"color[1-9][0-9]*", args["colorIndex"]):
            raise ValueError("invalid navigator color")
        navigator = self.table("navigator")[args["navigatorId"]]
        if navigator.get("usageType") != "default" or navigator.get(args["colorIndex"]) in (None, "", "none"):
            raise ValueError("migration requires an original default navigator/color")
        fingerprint = hashlib.sha256(json.dumps(args, sort_keys=True).encode()).hexdigest()
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key, TURF_ACTIVE, NATIONAL_ACTIVE)) as unit:
            player, record = unit.players[player_id], unit.records[key] or {}
            if record.get("active"):
                if record["args"] == args:
                    return {}  # lost acknowledgement: no second charge or timestamp
                raise ValueError("请先回退或保留本轮移籍，再开始下一次移籍。")
            if fingerprint in player.get(RETIRED, []):
                raise ValueError("this local migration request was undone")
            event = unit.records[TURF_ACTIVE] or {}
            if event.get("eventId") and event.get("closesAt", 0) > self.clock():
                raise ValueError("migration unavailable: openEvents")
            national = unit.records[NATIONAL_ACTIVE] or {}
            if national.get("active") and national.get("owner") == player_id:
                raise ValueError("migration unavailable: active national-power test")
            if not player.get("entity", {}).get("created"):
                raise ValueError("created player required")
            if args["countryId"] == player["entity"]["country"]:
                raise ValueError("already in the selected country")
            _, reasons = self.availability(player, args["migratePlan"])
            if reasons:
                raise ValueError("migration unavailable: " + ", ".join(reasons))
            before = deepcopy(player)
            player["resources"]["credit"]["amount"] -= row["credit"]
            player["entity"]["country"] = args["countryId"]
            player["navigator"] = {"id": args["navigatorId"], "colorIndex": args["colorIndex"]}
            player[LEDGER] = {"lastMigrateAt": integer(int(self.clock()), 1), "plan": args["migratePlan"]}
            from app.business.local_compat.local_state_debug import differences

            unit.records[key] = {"_revision": record.get("_revision", 0), "active": True, "args": args,
                                 "fingerprint": fingerprint, "changes": list(differences(before, player))}
        return {}

    @staticmethod
    def clear(player, _args):
        if not player.get(LEDGER, {}).get("lastMigrateAt"):
            raise ValueError("当前角色没有已保存的移籍冷却。")
        player[LEDGER]["lastMigrateAt"] = 0
        return {}, "已清除移籍冷却；重新打开领主的移籍页面读取"

    def finish(self, player_id, *, restore=True):
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, record = unit.players[player_id], unit.records[key]
            if not record or not record.get("active"):
                raise ValueError("当前没有活动移籍回退记录。")
            if restore:
                from app.business.local_compat.local_state_debug import apply_inverse

                apply_inverse(player, record["changes"])
                player.setdefault(RETIRED, []).append(record["fingerprint"])
            unit.records[key] = {"_revision": record["_revision"], "active": False}
