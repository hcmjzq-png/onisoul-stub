"""Ordinary main-map journeys; original tables + explicitly versioned local RNG.

The recovered client does not specify the server's probability formula. Costs,
durations, thresholds, result IDs and reward quantities are original data. The
sampling policy below is ours; no synthetic planner or debug rewards are used.
"""
from __future__ import annotations

from copy import deepcopy
from functools import partial
from secrets import randbelow, token_hex

from app.business.economy_trade_services import EconomyTradeServices
from app.business.item_delivery import ItemDelivery
from app.business.player_services import integer
from app.business.rpc_identity import operation_id

POLICY = "main-travel-v1"
STATE_KEY = "travelTradeV1"
RECEIPTS = "travelTradeReceiptsV1"
BUILDING_LOCK_FIELDS = ("buildingTypeId", "deployedMapKey", "level", "x", "y", "instanceId")


def building_identity(building: dict | None) -> dict:
    return {key: (building or {}).get(key) for key in BUILDING_LOCK_FIELDS}


class TradeLockError(ValueError):
    pass


def validate_travel_locks(player: dict) -> None:
    record = player.get(STATE_KEY)
    if record is None:
        return
    if not isinstance(record, dict):
        raise TradeLockError("旅交易记录损坏，请恢复存档。")
    if record.get("phase") != "travelling":
        return
    held = record.get("held")
    if not isinstance(held, dict) or any(not isinstance(held.get(key), dict)
                                       for key in ("building", "deck", "characters", "equips")):
        raise TradeLockError("旅交易锁定记录损坏，请恢复存档。")
    if (building_identity(player.get("buildings", {}).get(record["buildingId"])) != held["building"]
            or player.get("decks", {}).get("politic", {}).get("0") != held["deck"]
            or any(player.get(kind, {}).get(key) != card
                   for kind in ("characters", "equips") for key, card in held[kind].items())):
        raise TradeLockError("旅交易尚未领取，出发建筑、内政编队及成员武具暂时锁定。")


class TravelTrade(EconomyTradeServices):
    """Mounted normal APIs; the old research-only candidate remains unmounted."""

    def register(self, registry) -> None:
        super().register(registry)
        api = "politic/errantry/call3"
        registry.register(api, self.service._guard(api, partial(self.call_trade, api, self.cancel)))

    def building_available(self, player: dict, key: str, row: dict) -> bool:
        if row.get("deployedMapKey") != "map001":
            return False
        task = key in player.get("produce", {})
        if not task:
            return row.get("status") in ("none", "waiting")
        # Original castles are auto producers. Journey is a separate activity.
        return (row.get("status") == "producing" and
                self.row("building", row.get("buildingTypeId")).get("produceType") == "auto")

    def deck_view(self, player: dict) -> dict:
        members = self.deck(player, allow_empty=True)
        deck = player.get("decks", {}).get("politic", {}).get("0", {})
        result, used = {}, set()
        for slot, key in members.items():
            card = player["characters"][key]
            base = integer(card.get("int"))
            added = integer(card.get("intAdd", 0), -2147483647)
            equip_id = deck.get("equip", {}).get(slot, "empty")
            if equip_id != "empty":
                equip_id = str(equip_id)
                equip = player.get("equips", {}).get(equip_id)
                if not isinstance(equip, dict) or equip_id in used:
                    raise ValueError("内政武具不存在或重复装备。")
                used.add(equip_id)
                definition = self.row("equip", equip.get("baseId"))
                if integer(card.get("grade"), 1) >= integer(definition.get("equipGrade"), 1):
                    added += integer(equip.get("int", 0)) + integer(equip.get("intAdd", 0), -2147483647)
            integer(base + added)
            result[slot] = {"int": base, "intAdd": added, "baseId": card["baseId"],
                            "grade": integer(card.get("grade"), 1), "voice": card["voice"]}
        return {"politicDeck": result,
                "totalIntelligence": integer(sum(r["int"] + r["intAdd"] for r in result.values()))}

    def record(self, player: dict) -> dict | None:
        record = player.get(STATE_KEY)
        if record is None:
            return None
        if (not isinstance(record, dict) or record.get("policy") != POLICY
                or record.get("phase") not in ("travelling", "received", "cancelled")
                or not isinstance(record.get("results"), dict) or not record["results"]
                or integer(record.get("dueTime"), maximum=2**53-1)
                    <= integer(record.get("createdTime"), maximum=2**53-1)):
            raise ValueError("旅交易存档不兼容或损坏，不能覆盖。")
        operation_id(record.get("journeyId"))
        if (record.get("catalog") != "errantry" or not isinstance(record.get("deck"), dict)
                or set(record["results"]) != set(record["deck"])
                or not set(record["deck"]) <= {str(i) for i in range(5)}):
            raise ValueError("旅交易结果槽位损坏。")
        for outcome in record["results"].values():
            if (not isinstance(outcome, dict) or not isinstance(outcome.get("resultId"), str)
                    or not isinstance(outcome.get("reward"), dict) or not outcome["reward"]):
                raise ValueError("旅交易奖励记录损坏。")
            for code, count in outcome["reward"].items():
                if not isinstance(code, str):
                    raise ValueError("旅交易奖励物品记录损坏。")
                integer(count, 1)
        validate_travel_locks(player)
        return record

    @staticmethod
    def projection(record: dict) -> dict:
        return {**EconomyTradeServices.projection(record), "journeyId": record["journeyId"]}

    def status(self, player: dict, params: dict) -> dict:
        payload = super().status(player, params)
        # Additional fields serve only the local keyboard compatibility UI.
        payload["0"]["options"] = {key: {name: row[name] for name in
            ("nameId", "leastTotalIntelligence", "costAmounts", "dueInterval")}
            for key, row in self.table("errantry").items()}
        kinds = self.table("building_errantry")
        payload["0"]["availableBuildingId"] = next((key for key, row in
            sorted(player.get("buildings", {}).items())
            if self.building_available(player, key, row)
            and kinds.get(row.get("buildingTypeId"), {}).get("map0") == "errantry"), "")
        return payload

    def reward(self, result_table: str, result_id: str) -> dict:
        """Local policy: midpoint weights; one choice/group; independent ungrouped %.

        Original min/max weights do NOT prove interpolation or success rates.
        Reject unsupported selected goods instead of silently dropping them.
        """
        selected = self.row(result_table, result_id)
        definition = self.row("reward07_errantry", selected.get("rewardId"))
        groups, independent = {}, []
        for i in range(1, 11):
            code = definition.get(f"itemId{i}")
            if code == "none":
                continue
            weight = integer(definition.get(f"ratio{i}min")) + integer(definition.get(f"ratio{i}max"))
            lo, hi = integer(definition.get(f"count{i}min"), 1), integer(definition.get(f"count{i}max"), 1)
            if hi < lo:
                raise ValueError("旅交易奖励数量区间错误。")
            entry = (code, weight, lo, hi)
            group = definition.get(f"group{i}")
            if group == "none":
                independent.append(entry)
            elif isinstance(group, str) and group:
                groups.setdefault(group, []).append(entry)
            else:
                raise ValueError("旅交易奖励组错误。")
        chosen = []
        for entries in groups.values():
            total = sum(row[1] for row in entries)
            ticket = randbelow(integer(total, 1))
            for entry in entries:
                if ticket < entry[1]:
                    chosen.append(entry)
                    break
                ticket -= entry[1]
        for entry in independent:
            if entry[1] > 200:
                raise ValueError("旅交易独立奖励概率超出范围。")
            if randbelow(200) < entry[1]:
                chosen.append(entry)
        rewards = {}
        for code, _, lo, hi in chosen:
            ItemDelivery(self.service).category(code)
            rewards[code] = integer(rewards.get(code, 0) + lo + randbelow(hi - lo + 1), 1)
        if not rewards:
            raise ValueError("旅交易结果没有可发放奖励。")
        return rewards

    def send(self, player: dict, params: dict) -> dict:
        self.main_map(params)
        op = operation_id(params.get("operationId"))
        old = self.record(player)
        identity = {"mapId": 0, "buildingId": str(params.get("buildingId")), "errantryId": params.get("errantryId")}
        receipts = player.setdefault(RECEIPTS, {})
        if op in receipts:
            receipt = receipts[op]
            if receipt["intent"] != identity or receipt["action"] != "send":
                raise ValueError("操作标识已用于其他旅交易请求。")
            if not old or old["journeyId"] != receipt["response"]["journeyId"] or old["phase"] != "travelling":
                raise ValueError("该出发请求已结束，请刷新旅交易状态。")
            return deepcopy(receipt["response"])
        if old and old["phase"] == "travelling":
            raise ValueError("已有未领取的旅交易。")
        # Reserve the terminal receipt before accepting a new paid journey.
        if len(receipts) >= 2047:
            raise ValueError("旅交易收据需要归档，不能丢弃旧收据后继续结算。")
        if player["entity"].get("currentMapKey") != "map001":
            raise ValueError("请先返回主城。")
        building_id = identity["buildingId"]
        building = player.get("buildings", {}).get(building_id)
        if not isinstance(building, dict) or not self.building_available(player, building_id, building):
            raise ValueError("旅交易需要本人的主城城堡，不能处于建设或手动生产中。")
        if building_id in player.get("produce", {}):
            self.service.automatic_production.active(player, building_id)
        if self.row("building_errantry", building.get("buildingTypeId")).get("map0") != "errantry":
            raise ValueError("当前只开放普通主城旅交易。")
        code = identity["errantryId"]
        rule = self.row("errantry", code)
        if rule.get("costTypes") != ["item11_0000701", "item11_0000101"]:
            raise ValueError("不支持的旅交易费用定义。")
        costs = rule.get("costAmounts")
        if not isinstance(costs, list) or len(costs) != 2:
            raise ValueError("旅交易费用定义错误。")
        pp, gold = (integer(n, 1) for n in costs)
        points, money = player["actionPoints"]["politicPoint"], player["resources"]["gold"]
        if integer(points["point"]) < pp or integer(money["amount"]) < gold:
            raise ValueError("内政点或金钱不足。")
        members, view = self.deck(player), self.deck_view(player)
        if view["totalIntelligence"] < integer(rule.get("leastTotalIntelligence")):
            raise ValueError("内政队总智略不足。")
        table = self.table(rule.get("result"))
        bias = integer(rule.get("intelligenceBias"))
        results = {}
        for slot, member in view["politicDeck"].items():
            score = member["int"] + member["intAdd"] + randbelow(2*bias+1) - bias
            eligible = sorted(key for key, row in table.items()
                              if integer(row.get("leastIntelligence"), -2147483647) <= score)
            if not eligible:
                raise ValueError("没有符合智略门槛的旅交易结果。")
            result_id = eligible[randbelow(len(eligible))]
            results[slot] = {"resultId": result_id, "reward": self.reward(rule["result"], result_id)}
        now = integer(self.clock(), maximum=2**53-1)
        record = {"policy": POLICY, "phase": "travelling", "catalog": "errantry", "errantryId": code,
                  "journeyId": token_hex(16), "buildingId": building_id, "createdTime": now,
                  "dueTime": integer(now + integer(rule.get("dueInterval"), 1), maximum=2**53-1),
                  "results": results, "deck": members, "totalIntelligence": view["totalIntelligence"],
                  "costs": {"PP": pp, "gold": gold}, "held": {"building": building_identity(building),
                  "deck": deepcopy(player["decks"]["politic"]["0"]),
                  "characters": {key: deepcopy(player["characters"][key]) for key in members.values()},
                  "equips": {str(key): deepcopy(player["equips"][str(key)]) for key in
                             player["decks"]["politic"]["0"].get("equip", {}).values() if key != "empty"}}}
        points["point"] -= pp
        money["amount"] -= gold
        player[STATE_KEY] = record
        payload = self.projection(record)
        receipts[op] = {"action": "send", "intent": identity, "response": deepcopy(payload)}
        return payload

    def receive(self, player: dict, params: dict) -> dict:
        self.main_map(params)
        op = operation_id(params.get("operationId"))
        journey = operation_id(params.get("journeyId"))
        receipts = player.setdefault(RECEIPTS, {})
        identity = {"mapId": 0, "journeyId": journey}
        if op in receipts:
            receipt = receipts[op]
            if receipt["action"] != "receive" or receipt["intent"] != identity:
                raise ValueError("操作标识已用于其他旅交易请求。")
            return deepcopy(receipt["response"])
        record = self.record(player)
        if not record or record["journeyId"] != journey or record["phase"] != "travelling":
            raise ValueError("旅次已结束或不匹配，请刷新状态。")
        if integer(self.clock(), maximum=2**53-1) < record["dueTime"]:
            raise ValueError("旅交易尚未返程。")
        if len(receipts) >= 2048:
            raise ValueError("旅交易收据需要归档。")
        rewards = {}
        for result in record["results"].values():
            for code, amount in result["reward"].items():
                rewards[code] = integer(rewards.get(code, 0) + integer(amount, 1), 1)
        purple = integer(player.get("souls", {}).get("purple", 0)) + rewards.get("item11_0001101", 0)
        if purple > integer(self.row("defines", "soul_limit").get("value"), 1):
            raise ValueError("紫魂容量不足，请使用后再领取，奖励仍保留。")
        # Grant on a draft; a failed item/capacity check keeps the trip claimable.
        candidate = deepcopy(player)
        previous_characters = set(candidate.get("characters", {}))
        ItemDelivery(self.service).grant(candidate, rewards)
        for key in candidate.get("characters", {}).keys() - previous_characters:
            # The original initial skill pool is still unknown, as in soul lots.
            candidate["characters"][key]["skills"] = {}
        candidate[STATE_KEY].update(phase="received", receivedTime=int(self.clock()))
        candidate.setdefault("counters", {})["errantryTimes"] = integer(
            candidate.get("counters", {}).get("errantryTimes", 0) + 1)
        payload = {"catalog": record["catalog"], "errantryId": record["errantryId"],
                   "journeyId": journey, "results": deepcopy(record["results"])}
        candidate[RECEIPTS][op] = {"action": "receive", "intent": identity, "response": deepcopy(payload)}
        player.clear()
        player.update(candidate)
        return payload

    def cancel(self, player: dict, params: dict) -> dict:
        """Local no-refund policy. Native callback only clears TravelCommerce."""
        self.main_map(params)
        op = operation_id(params.get("operationId"))
        journey = operation_id(params.get("journeyId"))
        receipts = player.setdefault(RECEIPTS, {})
        intent = {"mapId": 0, "journeyId": journey}
        if op in receipts:
            receipt = receipts[op]
            if receipt["action"] != "cancel" or receipt["intent"] != intent:
                raise ValueError("操作标识已用于其他旅交易请求。")
            return deepcopy(receipt["response"])
        record = self.record(player)
        if not record or record["journeyId"] != journey or record["phase"] != "travelling":
            raise ValueError("旅次已结束或不匹配，请刷新状态。")
        if int(self.clock()) >= record["dueTime"]:
            raise ValueError("旅交易已返程，请领取奖励。")
        if len(receipts) >= 2048:
            raise ValueError("旅交易收据需要归档。")
        record.update(phase="cancelled", cancelledTime=int(self.clock()))
        payload = self.projection(record)
        receipts[op] = {"action": "cancel", "intent": intent, "response": deepcopy(payload)}
        return payload
