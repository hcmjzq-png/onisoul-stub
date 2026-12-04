"""Local navigator lease, selection, expiry and guarded test rollback."""
from copy import deepcopy
from functools import partial
import hashlib
import json
import re
import time

from app import environment, state
from app.business import response_shapes
from app.business.player_services import PlayerServices, integer

NEAR = "debug/debugRentalNavigatorBarelyExpiration"
LEASES = "navigatorLeasesV1"
RETIRED = "navigatorRentalUndoneV1"
NAMESPACE = "local_navigator_v1"
NEAR_SECONDS = 60  # local test window, not an inferred original-server value
PREFIX = "navigator/"


class LocalNavigator(PlayerServices):
    def __init__(self, service, *, clock=time.time):
        super().__init__(service)
        self.clock = clock

    def register(self, registry):
        for name in ("getUsableNavigators", "getNavigatorDetails", "hireNavigator", "activateNavigator"):
            api = PREFIX + name
            registry.register(api, self.service._guard(api, partial(self.request, api, name)))
        for api in ("common/getPlayerParams", "politic/map/getMapData"):
            if api in registry._handlers:
                previous = registry._handlers[api]
                registry.register(api, self.service._guard(api, partial(self.reader, api, previous)))

    def require(self, session):
        player_id = self.service._player_id(session)
        if not player_id or environment.identity().get("environment") != "local-test":
            raise ValueError("需要登录本地测试服。")
        return player_id

    def definition(self, params):
        code, color = params.get("navigatorId"), params.get("colorIndex")
        if not isinstance(code, str):
            raise ValueError("navigator ID required")
        row = self.table("navigator").get(code)
        if not row or row.get("usageType") not in ("default", "rental"):
            raise ValueError("navigator is unavailable")
        if color is not None and (not isinstance(color, str) or not re.fullmatch(r"color[1-9]", color)
                                  or row.get(color) in (None, "none", "")):
            raise ValueError("invalid navigator color")
        return code, color, row

    def request(self, api, name, params, session):
        try:
            player_id = self.require(session)
            if name.startswith("get"):
                self.normalize(player_id)
                player = state.load(player_id)
                if name == "getUsableNavigators":
                    ids = sorted(code for code, row in self.table("navigator").items()
                                 if row.get("usageType") in ("default", "rental"))
                    result = {"activeNavigatorId": player["navigator"]["id"],
                              "navigatorIds": {str(i): code for i, code in enumerate(ids)}}
                else:
                    code, _color, row = self.definition(params)
                    details = {}
                    for color in (f"color{i}" for i in range(1, 10)):
                        if row.get(color) in (None, "", "none"):
                            continue
                        lease = player.get(LEASES, {}).get(code, {}).get(color, {})
                        valid = row["usageType"] == "default" or (lease.get("state") == "valid" and lease["expireAt"] > self.clock())
                        active = player["navigator"] == {"id": code, "colorIndex": color}
                        details[color] = {"status": ("active" if active else "activatable") if valid else "hirable",
                                          "expireAt": float(lease.get("expireAt", 0))}
                    result = {"navigatorId": code, "navigatorDetails": details}
            else:
                result = self.write(player_id, name, params)
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))
        return response_shapes.success(api, result)

    def write(self, player_id, name, params):
        code, color, row = self.definition(params)
        if color is None:
            raise ValueError("navigator color required")
        # Original hire requests have no intent ID. The valid lease/checkpoint
        # absorbs retries; after undo, reject the old session's delayed writes.
        fingerprint = hashlib.sha256(json.dumps([name, code, color, params.get("token", "")]).encode()).hexdigest()
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, receipt = unit.players[player_id], unit.records[key] or {}
            if not player.get("entity", {}).get("created"):
                raise ValueError("created player required")
            if fingerprint in player.get(RETIRED, []):
                raise ValueError("该会话的租约操作已撤回；重载原客户端后再开始新一轮。")
            lease = player.get(LEASES, {}).get(code, {}).get(color, {})
            valid = lease.get("state") == "valid" and lease.get("expireAt", 0) > self.clock()
            if name == "hireNavigator" and fingerprint in receipt.get("hires", {}):
                if receipt.get("active") and valid:
                    return deepcopy(receipt["hires"][fingerprint])
                raise ValueError("请先回退或保留本轮租约，再次租用。")
            before = deepcopy(player)
            result = {}
            if name == "hireNavigator":
                if row["usageType"] != "rental" or valid:
                    raise ValueError("navigator cannot be hired again")
                cost = integer(row.get("credit"), 1)
                period = integer(self.table("defines")["rental_navigator_validity_period"]["value"], 1)
                credit = player["resources"]["credit"]
                if integer(credit["amount"]) < cost:
                    raise ValueError("insufficient credit")
                credit["amount"] -= cost
                player.setdefault(LEASES, {}).setdefault(code, {})[color] = {
                    "expireAt": integer(int(self.clock()) + period, 1), "state": "valid", "notice": False}
                result = {"credit": deepcopy(credit)}
            else:
                if row["usageType"] == "rental" and not valid:
                    raise ValueError("navigator lease is unavailable or expired")
                selected = {"id": code, "colorIndex": color}
                if selected == player["navigator"]:
                    return {}
                if row["usageType"] == "rental":
                    lease["fallback"] = deepcopy(player["navigator"])
                player["navigator"] = selected
            from app.business.local_compat.local_state_debug import differences

            if not receipt.get("active"):
                receipt = {"_revision": receipt.get("_revision", 0), "active": True,
                           "batches": [], "requests": [], "hires": {}}
            receipt["batches"].append(list(differences(before, player)))
            receipt["requests"].append(fingerprint)
            if name == "hireNavigator":
                receipt["hires"][fingerprint] = deepcopy(result)
            unit.records[key] = receipt
        return result

    def near(self, player, _args):
        selected = player.get("navigator", {})
        lease = player.get(LEASES, {}).get(selected.get("id"), {}).get(selected.get("colorIndex"), {})
        if lease.get("state") != "valid" or lease.get("expireAt", 0) <= self.clock():
            raise ValueError("当前军师没有有效租约。")
        lease["expireAt"] = int(self.clock()) + NEAR_SECONDS
        return {}, f"当前租用军师将在 {NEAR_SECONDS} 秒后到期"

    def normalize(self, player_id, *, notify=False):
        from app.business.local_compat.local_state_debug import NAMESPACE as DEBUG_NAMESPACE, apply_inverse, differences

        # Default-only players retain their existing read path and save shape.
        if not state.load(player_id).get(LEASES):
            return {}
        key = (DEBUG_NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, receipt = unit.players[player_id], unit.records[key]
            before = deepcopy(player)
            original = None
            if receipt and receipt.get("active") and receipt.get("api") == NEAR:
                try:
                    original = deepcopy(before)
                    apply_inverse(original, receipt["changes"][player_id])
                except ValueError:
                    original = None  # preserve a conflicting debug checkpoint
            expired = {}
            for code, colors in player.get(LEASES, {}).items():
                for color, lease in colors.items():
                    if lease["state"] == "valid" and lease["expireAt"] <= self.clock():
                        lease.update(state="expired", notice=True)
                        if player["navigator"] == {"id": code, "colorIndex": color}:
                            player["navigator"] = deepcopy(lease["fallback"])
                    if notify and lease.get("notice"):
                        expired[code] = {}  # native expiry consumer only checks Count
                        lease["notice"] = False
            if original is not None and before != player:
                # Fold this debug-induced expiry/fallback/notice into its undo.
                # Other concurrent gameplay fields come from the current draft.
                receipt["changes"][player_id] = list(differences(original, player))
            return expired

    def reader(self, api, previous, params, session):
        try:
            player_id = self.require(session)
            self.normalize(player_id)
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))
        result = previous(params, session)
        if api == "politic/map/getMapData" and result.get("succeeded") is True:
            try:
                expired = self.normalize(player_id, notify=True)
                current = state.load(player_id)["navigator"]
            except (ValueError, state.StateConflictError) as exc:
                return self.service._failure(api, str(exc))
            result.setdefault("navigators", {}).update(activeNavigator=deepcopy(current), expiredNavigators=expired)
            result["expiredNavigators"] = deepcopy(expired)
        return result

    def finish(self, player_id, *, restore=True):
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, receipt = unit.players[player_id], unit.records[key]
            if not receipt or not receipt.get("active"):
                raise ValueError("当前没有活动租约回退记录。")
            if restore:
                from app.business.local_compat.local_state_debug import apply_inverse

                for batch in reversed(receipt["batches"]):
                    apply_inverse(player, batch)
                retired = player.setdefault(RETIRED, [])
                retired.extend(code for code in set(receipt["requests"]) if code not in retired)
            unit.records[key] = {"_revision": receipt["_revision"], "active": False}
