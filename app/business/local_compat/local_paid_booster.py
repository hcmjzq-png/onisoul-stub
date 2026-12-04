"""Local paid-pack rounds with native PC prices and a scoped prize pool."""
from collections import Counter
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
CLASSIC_PACK = "pack10002"
CLASSIC_LIMIT = 20
# These four approved prizes lack both the G1 and costume portrait in the PC snapshot.
# Keep the wider F9 pool available while the native renderer requires portraits.
NATIVE_MISSING_ART = frozenset({"item01_0050101", "item01_0055201", "item01_0061501", "item01_0065701"})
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

    def price(self, player, pack=PACK, *, gift=False):
        row = self.table("booster_packs")[pack]
        kind = "gift" if gift else "single"
        rank = self.ranges(player)[kind + "Range"]
        if rank == "default":
            return integer(row["giftCredit" if gift else "credit"], 1)
        return integer(row["credit" + kind.title() + rank[-1]], 1)

    @staticmethod
    def remains(receipt):
        if not (receipt and receipt.get("active") and receipt.get("classic")):
            return -1
        # Pre-native rounds have single-draw operations only.
        return max(0, CLASSIC_LIMIT - receipt.get("drawn", len(receipt.get("operations", []))))

    def classic_pool(self):
        items = load_config()["catalog_sync"]["local_classic_items"]
        for card, item in items.items():
            definition = self.definition(item)
            if definition["category"] != "character" or definition["parameterId"] != card:
                raise ValueError("经典 BP 卡面与原表奖品对不上。")
        return tuple(items.values())

    def native_pool(self):
        return tuple(code for code in self.classic_pool() if code not in NATIVE_MISSING_ART)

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
                self.table("booster_packs")[CLASSIC_PACK]
                self.classic_pool()
            elif any(self.category(code) != "character" for code in POOL):
                raise ValueError("test pool must contain characters")
            unit.records[key] = {"_revision": old.get("_revision", 0), "active": True,
                                 "pack": PACK, "classic": classic, "batches": [], "operations": []}

    def read(self, params, session):
        try:
            pid = self.require(session)
            key = (NAMESPACE, pid)
            with state.snapshot(player_ids=(pid,), shared_keys=(key,)) as unit:
                player, receipt = unit.players[pid], unit.records[key]
                remains = self.remains(receipt)
                result = {"remains": {"busho": str(remains), "item": "0"},
                          "creditStepCount": self.ranges(player), "receivedGiftExtra": {}}
                if remains >= 0:
                    result["localBooster"] = {"id": CLASSIC_PACK, "limit": CLASSIC_LIMIT,
                                              "items": list(self.native_pool())}
        except ValueError as exc:
            return self.service._failure(READ, str(exc))
        return response_shapes.success(READ, result)

    def set_classic(self, pid: str, *, opened: bool) -> None:
        """Switch rounds without dropping purchases or replay receipts."""
        if environment.identity().get("environment") != "local-test":
            raise ValueError("请先连接本地测试服。")
        if opened:
            self.table("booster_packs")[CLASSIC_PACK]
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
            pack = params.get("boosterPackId")
            quantity = integer(params.get("quantity"), 1)
            native = pack == CLASSIC_PACK
            if pack != PACK and not native:
                raise ValueError("本地测试未开放这个卡包。")
            if quantity != 1 and (not native or quantity != self.table("booster_packs")[pack]["giftQuantity"]):
                raise ValueError("当前卡包不支持该购买档位。")
            gift = quantity > 1
            quoted = integer(params.get("cost"), 1)
            key = (NAMESPACE, pid)
            with state.atomic(player_ids=(pid,), shared_keys=(key,)) as unit:
                player, receipt = unit.players[pid], unit.records[key]
                old = player.get(OPERATIONS, {}).get(operation)
                if old:
                    if (old["status"] != "paid" or old["cost"] != quoted
                            or old.get("pack", PACK) != pack or old.get("quantity", 1) != quantity):
                        raise ValueError("购买请求已经撤回或内容冲突。")
                    return response_shapes.success(BUY, deepcopy(old["response"]))
                if not receipt or not receipt.get("active") or receipt.get("pack") != PACK:
                    raise ValueError("请先在本地工具开启付费卡包测试。")
                CardGrowthServices.require_player(player)
                classic = receipt.get("classic") is True
                if native and not classic:
                    raise ValueError("请先开启经典卡包。")
                remains = self.remains(receipt)
                price = self.price(player, pack, gift=gift)
                if quoted != price or 0 <= remains < quantity:
                    return response_shapes.success(BUY, {"ErrorCode": 1, "remains": remains,
                        "creditStepCount": self.ranges(player), "receivedGiftExtra": {}})
                if integer(player["resources"]["credit"]["amount"]) < price:
                    raise ValueError("小判不够。请关闭卡包，按 F8 一键补给后再抽。")
                before = deepcopy(player)
                pool = self.native_pool() if native else self.classic_pool() if classic else POOL
                codes = [self.choose(pool) for _ in range(quantity)]
                if classic:
                    to_inbox = grant_or_parcel(
                        self.service, player, dict(Counter(codes)), issuance_id="classic-bp:" + operation,
                        authority="classic-bp", reference=CLASSIC_REFERENCE, created_time=time.time(),
                        card_issuance=CardIssuance(CardChannel.PAID_PACK, CLASSIC_REFERENCE))
                else:
                    self.grant(player, {codes[0]: 1})
                    to_inbox = {}
                player["resources"]["credit"]["amount"] -= price
                counts = player.setdefault(STEPS, {"single": 0, "gift": 0})
                kind = "gift" if gift else "single"
                counts[kind] = counts.get(kind, 0) + 1
                characters = {key: character_payload(player["characters"][key])
                              for key in sorted(player["characters"].keys() - before["characters"].keys(), key=int)}
                if gift and characters:
                    # The PC result renderer pairs its prize rows with character IDs in ascending order.
                    code_by_card = {self.definition(code)["parameterId"]: code for code in codes}
                    codes = [code_by_card[card["baseId"]] for card in characters.values()]
                if classic:
                    remains -= quantity
                    receipt["drawn"] = CLASSIC_LIMIT - remains
                result = {"boosterPackId": pack, "items": {str(i): {code: 1} for i, code in enumerate(codes)},
                          "characters": characters, "extraItems": {}, "toInbox": to_inbox, "remains": remains,
                          "credit": deepcopy(player["resources"]["credit"]),
                          "creditStepCount": self.ranges(player), "receivedGiftExtra": {}}
                from app.business.local_compat.local_state_debug import differences

                receipt["batches"].append({"changes": [c for c in differences(before, player)
                    if tuple(c["path"]) not in RETIRED_PATHS], "created": list(characters)})
                receipt["operations"].append(operation)
                player.setdefault(OPERATIONS, {})[operation] = {
                    "status": "paid", "cost": quoted, "pack": pack, "quantity": quantity,
                    "response": deepcopy(result)}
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
                from app.business.local_compat.local_state_debug import apply_inverse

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
