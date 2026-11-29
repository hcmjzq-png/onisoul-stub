"""Local paid-pack purchase ledger, explicit test pool, step reset and undo.

Prices/response shapes come from PC tables/callbacks. One purchase per discount
range and the small test prize pool are local compatibility policy, not recovered
original probabilities or campaign dates. All original packs are expired.
"""
from copy import deepcopy
import re
from secrets import choice
import time

from app import environment, state
from app.business import response_shapes
from app.business.card_issuance import CardChannel, CardIssuance
from app.business.card_growth_services import CardGrowthServices
from app.business.character_unique_skills import CLASSIC_REFERENCE, load_config
from app.business.decks import character_payload
from app.business.item_delivery import ItemDelivery, RETIRED_PATHS
from app.business.player_services import integer
from app.business.reward_delivery import grant_or_parcel

RESET = "debug/debugResetCreditStepCount"
READ = "politic/boosterPack/getRemains"
BUY = "politic/boosterPack/buy"
NAMESPACE = "local_paid_booster_v1"
STEPS = "creditStepCountV1"
OPERATIONS = "paidBoosterOperationsV1"
PACK = "pack10001"
POOL = ("item01_0032401", "item01_0000601")


class LocalPaidBooster(ItemDelivery):
    def __init__(self, service, *, choose=choice):
        super().__init__(service, issuance=CardIssuance(CardChannel.PAID_PACK, PACK))
        self.choose = choose

    def register(self, registry):
        for api, method in ((READ, self.read), (BUY, self.buy)):
            registry.register(api, self.service._guard(api, method))

    def require(self, session):
        pid = self.service._player_id(session)
        if not pid or environment.identity().get("environment") != "local-test":
            raise ValueError("需要登录本地测试服。")
        return pid

    @staticmethod
    def ranges(player):
        counts = player.get(STEPS, {})
        def name(kind):
            count = integer(counts.get(kind, 0))
            return "range" + "ABCDE"[count] if count < 5 else "default"
        return {"singleRange": name("single"), "giftRange": name("gift")}

    def price(self, player):
        row = self.table("booster_packs")[PACK]
        rank = self.ranges(player)["singleRange"]
        return integer(row["credit"] if rank == "default" else row["creditSingle" + rank[-1]], 1)

    def classic_pool(self):
        items = load_config()["catalog_sync"]["local_classic_items"]
        for card, item in items.items():
            definition = self.definition(item)
            if definition["category"] != "character" or definition["parameterId"] != card:
                raise ValueError("经典 BP 卡面与原表奖品对不上。")
        return tuple(items.values())

    def prepare(self, pid, *, classic=False):
        if environment.identity().get("environment") != "local-test":
            raise ValueError("local-test required")
        key = (NAMESPACE, pid)
        with state.atomic(player_ids=(pid,), shared_keys=(key,)) as unit:
            player, old = unit.players[pid], unit.records[key] or {}
            CardGrowthServices.require_player(player)
            if old.get("active"):
                raise ValueError("请先恢复或保留本轮付费卡包。")
            self.table("booster_packs")[PACK]
            if classic:
                self.classic_pool()
            elif any(self.category(code) != "character" for code in POOL):
                raise ValueError("test pool must contain characters")
            unit.records[key] = {"_revision": old.get("_revision", 0), "active": True,
                                 "pack": PACK, "classic": classic, "batches": [], "operations": []}

    def read(self, params, session):
        try:
            pid = self.require(session)
            player = state.load(pid)
            result = {"remains": {"busho": "-1", "item": "0"},
                      "creditStepCount": self.ranges(player), "receivedGiftExtra": {}}
        except ValueError as exc:
            return self.service._failure(READ, str(exc))
        return response_shapes.success(READ, result)

    def set_classic(self, pid: str, *, opened: bool) -> None:
        """Switch rounds without dropping purchases or replay receipts."""
        if environment.identity().get("environment") != "local-test":
            raise ValueError("请先连接本地测试服。")
        if opened:
            self.table("booster_packs")[PACK]
            self.classic_pool()
        key = (NAMESPACE, pid)
        with state.atomic(player_ids=(pid,), shared_keys=(key,)) as unit:
            player, old = unit.players[pid], unit.records[key] or {}
            CardGrowthServices.require_player(player)
            classic_is_open = bool(old.get("active") and old.get("classic"))
            if classic_is_open == opened:
                return
            revision = old.get("_revision", 0)
            if opened:
                player[STEPS] = {"single": 0, "gift": 0}
                unit.records[key] = {"_revision": revision, "active": True, "pack": PACK,
                                     "classic": True, "batches": [], "operations": []}
            else:
                unit.records[key] = {"_revision": revision, "active": False}

    def buy(self, params, session):
        try:
            pid = self.require(session)
            operation = params.get("operationId")
            if not isinstance(operation, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", operation):
                raise ValueError("本地购买需要每次点击的稳定请求编号。")
            if params.get("boosterPackId") != PACK or integer(params.get("quantity"), 1, 1) != 1:
                raise ValueError("本地阶次测试仅开放指定卡包的单抽。")
            quoted = integer(params.get("cost"), 1)
            key = (NAMESPACE, pid)
            with state.atomic(player_ids=(pid,), shared_keys=(key,)) as unit:
                player, receipt = unit.players[pid], unit.records[key]
                old = player.get(OPERATIONS, {}).get(operation)
                if old:
                    if old["status"] != "paid" or old["cost"] != quoted:
                        raise ValueError("购买请求已经撤回或内容冲突。")
                    return response_shapes.success(BUY, deepcopy(old["response"]))
                if not receipt or not receipt.get("active") or receipt.get("pack") != PACK:
                    raise ValueError("请先在本地工具开启付费卡包测试。")
                CardGrowthServices.require_player(player)
                price = self.price(player)
                if quoted != price:
                    # Native callback refreshes the changed price without buying.
                    return response_shapes.success(BUY, {"ErrorCode": 1, "remains": -1,
                        "creditStepCount": self.ranges(player), "receivedGiftExtra": {}})
                if integer(player["resources"]["credit"]["amount"]) < price:
                    raise ValueError("小判不够。请关闭卡包，按 F8 一键补给后再抽。")
                before = deepcopy(player)
                classic = receipt.get("classic") is True
                code = self.choose(self.classic_pool() if classic else POOL)
                if classic:
                    to_inbox = grant_or_parcel(
                        self.service, player, {code: 1}, issuance_id="classic-bp:" + operation,
                        authority="classic-bp", reference=CLASSIC_REFERENCE, created_time=time.time(),
                        card_issuance=CardIssuance(CardChannel.PAID_PACK, CLASSIC_REFERENCE))
                else:
                    self.grant(player, {code: 1})
                    to_inbox = {}
                player["resources"]["credit"]["amount"] -= price
                counts = player.setdefault(STEPS, {"single": 0, "gift": 0})
                counts["single"] += 1
                characters = {key: character_payload(value) for key, value in player["characters"].items()
                              if key not in before["characters"]}
                result = {"boosterPackId": PACK, "items": {"0": {code: 1}}, "characters": characters,
                          "extraItems": {}, "toInbox": to_inbox, "remains": -1,
                          "credit": deepcopy(player["resources"]["credit"]),
                          "creditStepCount": self.ranges(player), "receivedGiftExtra": {}}
                from app.business.local_state_debug import differences

                receipt["batches"].append({"changes": [c for c in differences(before, player)
                    if tuple(c["path"]) not in RETIRED_PATHS], "created": list(characters)})
                receipt["operations"].append(operation)
                player.setdefault(OPERATIONS, {})[operation] = {
                    "status": "paid", "cost": quoted, "response": deepcopy(result)}
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(BUY, str(exc))
        return response_shapes.success(BUY, result)

    @staticmethod
    def reset(player, _args):
        if not any(player.get(STEPS, {}).values()):
            raise ValueError("当前没有真实购买累积的付费阶次。")
        player[STEPS] = {"single": 0, "gift": 0}
        return {}, "已重置本地付费卡包购买阶次"

    def finish(self, pid, *, restore=True):
        key = (NAMESPACE, pid)
        with state.atomic(player_ids=(pid,), shared_keys=(key,)) as unit:
            player, receipt = unit.players[pid], unit.records[key]
            if not receipt or not receipt.get("active"):
                raise ValueError("当前没有本轮付费卡包记录。")
            if restore:
                from app.business.local_state_debug import apply_inverse

                reserved = CardGrowthServices.references(player, "characters")
                reserved |= set(player.get("protectedCards", {}).get("characters", ()))
                reserved |= set(player.get("storedCharacters", {}))
                if any(reserved.intersection(batch["created"]) for batch in receipt["batches"]):
                    raise ValueError("本轮武将已被使用，保留当前存档。")
                for batch in reversed(receipt["batches"]):
                    apply_inverse(player, batch["changes"])
                for operation in receipt["operations"]:
                    player[OPERATIONS][operation] = {"status": "undone", "cost": player[OPERATIONS][operation]["cost"]}
            unit.records[key] = {"_revision": receipt["_revision"], "active": False}
