"""Normal soul lottery: original pool rows, weighted selection and atomic delivery.

Disabled items and broken references are excluded explicitly; surviving original
weights are retained. This availability policy is local, not a recovered event rule.
The compatible PC mints one operation ID before the HTTP retry loop. Legacy
nonce-less draws are rejected before debit; repeated IDs return the receipt.
"""
from __future__ import annotations

from copy import deepcopy
from secrets import randbelow, token_hex

from app import state
from app.business import response_shapes
from app.business.character_skill_policy import CharacterSkillPolicy
from app.business.item_delivery import ItemDelivery
from app.business.daily_missions import record_progress
from app.business.player_services import PlayerServices, integer
from app.business.rpc_identity import operation_id
from app.protocol.legacy_msgpack import NativeMsgpackResponse

API = "politic/lottery/lot"
POOLS = {"oni": "Onikuji_V", "turf_war": "Onikuji_R", "green": "Onikuji_G",
         "blue": "Onikuji_B", "yellow": "Onikuji_Y", "black": "Onikuji_D", "white": "Onikuji_W"}
REFERENCES = {"character": "character", "equip": "equip", "draft": "draft",
              "consumable": "potion", "tactics": "tactics"}
RECEIPT_LIMIT = 2048
RECEIPT_ORDER = "ordinaryLotteryReceiptOrderV1"


class OrdinaryLottery(PlayerServices):
    def configuration(self, pool_id, count):
        switches = self.table("onoff_table")
        count = integer(count, 1, 100)
        if count > 10 and not (count == 100 and switches.get("onikuji100", {}).get("enable1") is True):
            raise ValueError("客户端不支持这个抽签次数。")
        if (not isinstance(pool_id, str) or pool_id not in POOLS
                or switches.get(POOLS[pool_id], {}).get("enable1") is not True):
            raise ValueError("这个鬼签奖池未开放。")
        config = self.table("lottery").get(pool_id, {})
        if config.get("costType") not in {"purple", "red", "green", "blue", "yellow", "black", "white"}:
            raise ValueError("鬼签费用配置无效。")
        cost = integer(config.get("costAmount"), 1) * count
        integer(cost, 1)
        if config.get("prize") != "lottery_" + pool_id:
            raise ValueError("鬼签奖池引用无效。")
        rows, excluded = [], []
        delivery = ItemDelivery(self.service)
        for key, row in self.table(config["prize"]).items():
            code = row.get("id")
            weight, amount = integer(row.get("weight"), 0), integer(row.get("amount"), 1)
            if not weight:
                continue
            try:
                definition = delivery.definition(code)
                category, base = definition["category"], definition.get("parameterId")
                if category not in {*REFERENCES, "jewel"}:
                    raise ValueError("unsupported lottery item category")
                if category in REFERENCES and base not in self.table(REFERENCES[category]):
                    raise ValueError("missing item parameter reference")
                # PC associates one character row with each character prize.
                if category in ("character", "equip") and amount != 1:
                    raise ValueError("PC instance prize requires amount one")
            except ValueError as exc:
                excluded.append({"row": key, "item": code, "reason": str(exc), "weight": weight})
                continue
            rows.append((code, weight, amount, category))
        if not rows:
            raise ValueError("鬼签没有可发放的奖品，请检查奖池表。")
        return config["costType"], cost, count, rows, excluded

    def settle(self, player: dict, pool_id, count):
        color, cost, count, rows, excluded = self.configuration(pool_id, count)
        if not player.get("entity", {}).get("created"):
            raise ValueError("请先创建角色。")
        balance = integer(player.get("souls", {}).get(color, 0))
        if balance < cost:
            raise ValueError("魂不足。")
        # A failed delivery must not leave even an earlier prize or ID allocation.
        candidate = deepcopy(player)
        delivery = ItemDelivery(self.service)
        prizes, characters, equips = {}, {}, {}
        total = sum(row[1] for row in rows)
        for index in range(count):
            ticket = randbelow(total)
            for code, weight, amount, category in rows:
                if ticket < weight:
                    break
                ticket -= weight
            inventory = "characters" if category == "character" else "equips"
            before_ids = set(candidate.get(inventory, {}))
            delivery.deliver(candidate, code, amount)
            prizes[str(index)] = {code: amount}
            if category in ("character", "equip"):
                issued = candidate[inventory].keys() - before_ids
                if len(issued) != 1:
                    raise ValueError("鬼签实例发放数量异常。")
                instance = issued.pop()
                if category == "character":
                    card = candidate[inventory][instance]
                    card["skills"] = CharacterSkillPolicy(self.service.catalog).initial(
                        self.table("character")[card["baseId"]])
                target = characters if category == "character" else equips
                target[str(len(target))] = deepcopy(candidate[inventory][instance])
        candidate["souls"][color] = balance - cost
        record_progress(candidate, "daily_mission_9", count)
        payload = {"id": token_hex(16), "prizes": prizes, "characters": characters, "equips": equips}
        previous = candidate.get("ordinaryLotteryV1", {})
        candidate["ordinaryLotteryV1"] = {
            "drawCount": integer(previous.get("drawCount", 0) + count),
            "last": {"pool": pool_id, "color": color, "spent": cost, "before": balance,
                     "after": balance - cost, "weightTotal": total, "excluded": excluded,
                     "response": deepcopy(payload)}}
        player.clear()
        player.update(candidate)
        return payload

    def settle_request(self, player: dict, params: dict) -> dict:
        op = operation_id(params.get("operationId"))
        intent = {"lotteryId": params.get("lotteryId"), "times": integer(params.get("times"), 1, 100)}
        receipts = player.get("ordinaryLotteryReceiptsV1", {})
        if not isinstance(receipts, dict):
            raise ValueError("鬼签收据损坏，不能重新扣魂。")
        if op in receipts:
            if receipts[op]["intent"] != intent:
                raise ValueError("抽签操作标识已用于其他请求。")
            return deepcopy(receipts[op]["response"])
        # JSON storage sorts map keys, so dict insertion order cannot be FIFO.
        # Legacy receipts have no chronology: adopt their stored order once,
        # then persist an explicit queue across reloads. Evict only on success.
        order = player.get(RECEIPT_ORDER, list(receipts))
        if (not isinstance(order, list) or any(not isinstance(key, str) for key in order)
                or len(order) != len(receipts) or set(order) != set(receipts)):
            raise ValueError("鬼签收据顺序损坏，不能重新扣魂。")
        order = [*order, op]
        payload = self.settle(player, intent["lotteryId"], intent["times"])
        receipts = player.setdefault("ordinaryLotteryReceiptsV1", {})
        receipts[op] = {"intent": intent, "response": deepcopy(payload)}
        for expired in order[:-RECEIPT_LIMIT]:
            del receipts[expired]
        player[RECEIPT_ORDER] = order[-RECEIPT_LIMIT:]
        return payload

    def draw(self, params, session):
        player_id = self.service._player_id(session)
        if not player_id:
            return self.service._failure(API, "需要登录。")
        try:
            with state.atomic(player_ids=(player_id,)) as unit:
                payload = self.settle_request(unit.players[player_id], params)
        except ValueError as exc:
            return self.service._failure(API, str(exc))
        return NativeMsgpackResponse(response_shapes.success(API, payload))

    def register(self, registry):
        registry.register(API, self.service._guard(API, self.draw))
