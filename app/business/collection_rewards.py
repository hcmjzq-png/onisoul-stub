"""PC collection reads and atomic, operation-addressed collection claims.

The operation ID is a local client extension, created once per UI intent and
retained by its reliable-RPC closure. Stock and reward changes share one save.
"""
from __future__ import annotations

from copy import deepcopy
from functools import partial
import re
import time
from secrets import randbelow

from app import environment, state
from app.business import response_shapes
from app.business.card_issuance import CardChannel, CardIssuance
from app.business.card_growth_services import CardGrowthServices
from app.business.collection_card_sources import JEWEL_CARD_SOURCES, jewel_card_source
from app.business.item_delivery import ItemDelivery, RETIRED_PATHS
from app.business.player_services import integer
from app.business.reward_delivery import grant_or_parcel

LEGACY = "localCollectionDebugV1"
CLAIMS = "collectionReceivesV1"
OPERATIONS = "collectionRewardOperationsV1"
NAMESPACE = "local_collection_reward_v1"
READ_APIS = {kind: f"politic/mypage/get{title}Series" for kind, title in (("jewel", "Jewel"), ("artifact", "Artifact"))}
REWARD_APIS = {kind: api + "Reward" for kind, api in READ_APIS.items()}


class CollectionServices(ItemDelivery):
    def __init__(self, service, *, random_number=randbelow):
        super().__init__(service)
        self.random_number = random_number

    def register(self, registry) -> None:
        for kind, api in READ_APIS.items():
            registry.register(api, self.service._guard(api, partial(self.read, kind)))
        for kind, api in REWARD_APIS.items():
            registry.register(api, self.service._guard(api, partial(self.claim, kind)))

    def require_session(self, session: dict | None) -> str:
        player_id = self.service._player_id(session)
        if not player_id or environment.identity().get("environment") != "local-test":
            raise ValueError("需要登录本地测试服。")
        return player_id

    def series_definition(self, kind: str, series: str) -> tuple[dict, list[str], int]:
        row = self.table(kind + "Series").get(series)
        if not isinstance(row, dict):
            raise ValueError("unknown collection series")
        items = [code for code in row.get("items", ()) if isinstance(code, str)
                 and re.fullmatch(r"item\d{2}_\d{7}", code)]
        if not items or len(set(items)) != len(items):
            raise ValueError("invalid collection item definition")
        units = 1 if kind == "artifact" else max(1, integer(row.get("needAmount"), 1) // len(items))
        if kind == "jewel" and units * len(items) != integer(row["needAmount"], 1):
            raise ValueError("collection consumption does not match the PC item layout")
        return row, items, units

    @staticmethod
    def stock(player: dict, kind: str, series: str, item: str) -> int:
        legacy = player.get(LEGACY, {}).get(kind, {}).get(series, {})
        return integer(integer(player.get("items", {}).get(item, 0)) + integer(legacy.get(item, 0)))

    def projection(self, player: dict, kind: str, series: str) -> dict:
        _row, items, units = self.series_definition(kind, series)
        counts = {item: self.stock(player, kind, series, item) for item in items}
        payable = min(count // units for count in counts.values())
        received = integer(player.get(CLAIMS, {}).get(kind, {}).get(series, 0))
        # The native setup() adds reserved claimable sets back to each remainder.
        return {"items": {item: float(count - payable * units) for item, count in counts.items()},
                "payableCount": float(payable), "receiveCount": float(received)}

    def read(self, kind: str, params: dict, session: dict | None) -> dict:
        api = READ_APIS[kind]
        try:
            player_id = self.require_session(session)
            category, page = integer(params.get("category")), integer(params.get("page"), 1)
            size = integer(params.get("seriesMax"), 1, 12032)
            definitions = self.table(kind + "Series")
            matching = sorted(code for code, row in definitions.items() if category == 0 or row["category"] == category)
            page_max = max(1, (len(matching) + size - 1) // size)
            page = min(page, page_max)
            player = state.load(player_id)
            series = {code: self.projection(player, kind, code) for code in matching[(page - 1) * size:page * size]}
        except ValueError as exc:
            return self.service._failure(api, str(exc))
        return response_shapes.success(api, {"page": float(page), "pageMax": float(page_max), "series": series})

    def reward(self, reward_id: str, country: str, *, table: str = "reward04_mypage", definition: dict | None = None) -> dict[str, int]:
        row = self.table(table).get(reward_id) if definition is None else definition
        if not isinstance(row, dict):
            raise ValueError("collection reward definition is missing")
        groups = {}
        for index in range(1, 11):
            item = row.get(f"itemId{index}")
            if item in (None, "", "none"):
                continue
            group = row.get(f"group{index}")
            if table == "reward06_trophy" and group == "none":
                group = f"fixed_slot_{index}"
            weight = integer(row.get(f"ratio{index}min"), 1)
            if not isinstance(group, str) or group in ("", "none") or weight != row.get(f"ratio{index}max"):
                raise ValueError("invalid collection reward group or weight")
            low, high = integer(row.get(f"count{index}min"), 1), integer(row.get(f"count{index}max"), 1)
            if low > high:
                raise ValueError("invalid collection reward count range")
            groups.setdefault(group, []).append((item, weight, low, high))
        if not groups:
            raise ValueError("collection reward is empty")
        amounts = {}
        for choices in groups.values():
            picked = self.random_number(sum(weight for _item, weight, _low, _high in choices))
            for item, weight, low, high in choices:
                if picked < weight:
                    amount = low + self.random_number(high - low + 1)
                    amounts[item] = integer(amounts.get(item, 0) + amount)
                    break
                picked -= weight
        return self.service._resolve_country_rewards(amounts, country)

    def claim(self, kind: str, params: dict, session: dict | None) -> dict:
        api = REWARD_APIS[kind]
        try:
            player_id = self.require_session(session)
            series, operation = params.get("seriesId"), params.get("operationId")
            if not isinstance(series, str) or not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", operation):
                raise ValueError("collection claim requires a stable client operationId")
            key = (NAMESPACE, player_id)
            with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
                player = unit.players[player_id]
                if not player.get("entity", {}).get("created"):
                    raise ValueError("created player required")
                previous = player.get(OPERATIONS, {}).get(operation)
                if previous:
                    if previous["kind"] != kind or previous["series"] != series or previous.get("undone"):
                        raise ValueError("collection operation is conflicting or was undone")
                    return response_shapes.success(api, deepcopy(previous["response"]))
                row, items, units = self.series_definition(kind, series)
                current = self.projection(player, kind, series)
                if not current["payableCount"]:
                    raise ValueError("collection stock is insufficient")
                if len(player.get(OPERATIONS, {})) >= 10000:
                    raise ValueError("collection operation history is full")
                before = deepcopy(player)
                reward_id = row["rewardFirst" if current["receiveCount"] == 0 else "reward"]
                amounts = self.reward(reward_id, player["entity"]["country"])
                issuance = CardIssuance(CardChannel.COLLECTION, kind + ":" + series + ":" + reward_id)
                if (kind == "jewel" and series in JEWEL_CARD_SOURCES
                        and any(code.startswith("item01_") for code in amounts)):
                    issuance = jewel_card_source(series, row, reward_id, amounts, self.table("item01")) or issuance
                # Stock and either direct rewards or a durable parcel share this transaction.
                to_inbox = grant_or_parcel(self.service, player, amounts,
                    issuance_id="collection:"+operation, authority="collection",
                    reference=kind+":"+series, created_time=time.time(),
                    # Reversible local claims remain visible through the owned card.
                    card_issuance=issuance, record_character_history=False)
                for item in items:
                    legacy = player.get(LEGACY, {}).get(kind, {}).get(series, {})
                    take = min(units, integer(legacy.get(item, 0)))
                    if take:
                        legacy[item] -= take
                    remaining = units - take
                    if remaining:
                        player["items"][item] -= remaining
                received = integer(int(current["receiveCount"]) + 1)
                player.setdefault(CLAIMS, {}).setdefault(kind, {})[series] = received
                remaining = self.projection(player, kind, series)
                payload = {"series": {series: {"payable": remaining["payableCount"], "receive": float(received)}},
                           "reward": {item: float(amount) for item, amount in amounts.items()}, "toInbox": to_inbox}
                from app.business.local_compat.local_state_debug import differences

                receipt = unit.records[key] or {"_revision": 0, "active": False}
                if not receipt.get("active"):
                    receipt = {"_revision": receipt["_revision"], "active": True, "batches": [],
                               "operations": [], "created": {"characters": [], "equips": []}}
                receipt["batches"].append([c for c in differences(before, player) if tuple(c["path"]) not in RETIRED_PATHS])
                receipt["operations"].append(operation)
                for inventory in receipt["created"]:
                    receipt["created"][inventory].extend(player.get(inventory, {}).keys() - before.get(inventory, {}).keys())
                unit.records[key] = receipt
                player.setdefault(OPERATIONS, {})[operation] = {"kind": kind, "series": series, "response": deepcopy(payload)}
        except ValueError as exc:
            return self.service._failure(api, str(exc))
        return response_shapes.success(api, payload)

    def restore(self, player_id: str) -> None:
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, receipt = unit.players[player_id], unit.records[key]
            if not receipt or not receipt.get("active"):
                raise ValueError("当前没有可撤回的收藏领奖。")
            for inventory, ids in receipt["created"].items():
                blocked = CardGrowthServices.references(player, inventory) | set(player.get("protectedCards", {}).get(inventory, ()))
                if inventory == "characters":
                    blocked |= player.get("storedCharacters", {}).keys()
                if blocked.intersection(ids):
                    raise ValueError("收藏奖品已保护、编队或转移，已保留当前存档。")
            from app.business.local_compat.local_state_debug import apply_inverse

            for batch in reversed(receipt["batches"]):
                apply_inverse(player, batch)
            for operation in receipt["operations"]:
                player[OPERATIONS][operation]["undone"] = True
            unit.records[key] = {"_revision": receipt["_revision"], "active": False}
