"""Scenario-backed ordinary soul draws for the local PC client."""
from __future__ import annotations

from copy import deepcopy
from secrets import choice, token_hex

from app import environment, state
from app.business import decks, response_shapes
from app.business.card_issuance import CardChannel, CardIssuance
from app.business.card_growth_services import CardGrowthServices
from app.business.player_services import PlayerServices, integer
from app.business.ordinary_lottery import OrdinaryLottery
from app.protocol.legacy_msgpack import NativeMsgpackResponse


API = "politic/lottery/lot"
NAMESPACE = "local_lottery_debug_v1"
# Original item IDs, grouped solely for testing result and inventory handling.
POOLS = {
    "oni": ("紫魂", "Onikuji_V", ("item01_0032401", "item01_0000601")),
    "turf_war": ("赤魂", "Onikuji_R", ("item01_0000701", "item01_0000801")),
    "green": ("绿魂", "Onikuji_G", ("item01_0000601", "item01_0000701")),
    "yellow": ("黄魂", "Onikuji_Y", ("item01_0000801", "item01_0032401")),
    "black": ("黑魂", "Onikuji_D", ("item01_0000701", "item01_0032401")),
    "white": ("白魂", "Onikuji_W", ("item01_0000601", "item01_0000801")),
    "blue": ("青魂", "Onikuji_B", ("item01_0000801", "item01_0000701")),
}


class LocalLottery(PlayerServices):
    def pools(self) -> dict[str, dict]:
        rows, switches = self.table("lottery"), self.table("onoff_table")
        return {pool_id: {"name": title, "color": rows[pool_id]["costType"],
                          "price": integer(rows[pool_id]["costAmount"], 1), "items": items}
                for pool_id, (title, switch, items) in POOLS.items()
                if pool_id in rows and switches.get(switch, {}).get("enable1") is True}

    def pool(self, pool_id: object) -> dict:
        pool = self.pools().get(pool_id) if isinstance(pool_id, str) else None
        if pool is None:
            raise ValueError("这个鬼签卡池在本地客户端未开放。")
        return pool

    def draw_counts(self) -> tuple[int, ...]:
        counts = tuple(range(1, 11))
        if self.table("onoff_table").get("onikuji100", {}).get("enable1") is True:
            counts += (100,)
        return counts

    def count(self, value: object) -> int:
        value = integer(value, 1, 100)
        if value not in self.draw_counts():
            raise ValueError("客户端不支持这个抽卡次数。")
        return value

    def require_space(self, player: dict, count: int) -> None:
        limit = self.service._possession_limits(player)["character"]["result"]
        if len(player["characters"]) + count > limit:
            raise ValueError("武将栏空间不足，请先整理武将栏。")

    def prepare(self, player_id: str, pool_id: str, count: int) -> None:
        pool, count = self.pool(pool_id), self.count(count)
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            previous, player = unit.records[key] or {}, unit.players[player_id]
            if previous.get("active"):
                raise ValueError("请先还原当前鬼签场景，再切换卡池。")
            CardGrowthServices.require_player(player)
            self.require_space(player, count)
            souls = player["souls"]
            original = souls.get(pool["color"])
            # Native multi-draw takes as many as the displayed balance allows, up to ten.
            prepared = count * pool["price"]
            souls[pool["color"]] = prepared
            unit.records[key] = {"_revision": previous.get("_revision", 0), "active": True,
                                 "pool": pool_id, "count": count, "color": pool["color"],
                                 "price": pool["price"], "original": original, "prepared": prepared}

    def draw(self, params: dict, session: dict | None) -> dict:
        player_id = self.service._player_id(session)
        if not player_id:
            return self.service._failure(API, "需要登录本地客户端。")
        key = (NAMESPACE, player_id)
        try:
            pool_id, count = params.get("lotteryId"), self.count(params.get("times"))
            pool = self.pool(pool_id)
            with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
                record, player = unit.records[key], unit.players[player_id]
                if not record or not record.get("active"):
                    payload = OrdinaryLottery(self.service).settle_request(player, params)
                    return NativeMsgpackResponse(response_shapes.success(API, payload))
                if (pool_id, count) != (record["pool"], record["count"]):
                    raise ValueError("请按本地调试工具显示的卡池和抽卡次数操作。")
                receipt = record.get("receipt")
                if receipt is None:
                    receipt = self.settle(player, record, pool)
                    record["receipt"] = receipt
                payload = deepcopy(receipt["response"])
        except ValueError as exc:
            return self.service._failure(API, str(exc))
        return response_shapes.success(API, payload)

    def settle(self, player: dict, record: dict, pool: dict) -> dict:
        count, color = record["count"], record["color"]
        balance = player["souls"].get(color)
        spent = count * record["price"]
        if (pool["color"], pool["price"], balance) != (color, record["price"], record["prepared"]):
            raise ValueError("魂余额或卡池费用已经改变，请检查当前场景。")
        self.require_space(player, count)

        item_table, card_table = self.table("item01"), self.table("character")
        messages = self.table("item01Message.json")
        owned, stored = player["characters"], player.get("storedCharacters", {})
        index = max((int(decks.character_id(key)) for key in owned.keys() | stored.keys()), default=0)
        index = max(index, player.get(decks.CHARACTER_DEBUG_HIGH_WATER, 0))
        grants, characters, prizes, items = {}, {}, {}, []
        issuance = CardIssuance(CardChannel.LOCAL_SOUL, record["pool"])
        for draw_index in range(count):
            item_id = choice(pool["items"])
            item = item_table.get(item_id, {})
            base = item.get("parameterId")
            card = card_table.get(base)
            name = messages.get(item.get("nameId"), {}).get("tw")
            if not item.get("enable") or item.get("category") != "character" or not card or not name:
                raise ValueError("本地鬼签奖品缺少武将表或中文名称。")
            instance = decks.character_id(index + draw_index + 1)
            grants[instance] = self.service._new_character(base, card, issuance=issuance)
            # PC walks both Hashtables in enumeration order to associate each card with its prize.
            characters[str(draw_index)] = decks.character_payload(grants[instance])
            prizes[str(draw_index)] = {item_id: 1}
            items.append({"name": name, "rarity": card["rarity"], "instance": instance})

        owned.update(grants)
        player["counters"]["characterCount"] = len(owned)
        player["souls"][color] = balance - spent
        return {"before": balance, "after": balance - spent, "items": items, "grants": grants,
                "response": {"id": token_hex(8), "prizes": prizes, "characters": characters}}

    def restore(self, player_id: str, *, original: bool = False) -> None:
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            record, player = unit.records[key], unit.players[player_id]
            if not record or not record.get("active"):
                raise ValueError("没有可恢复的鬼签场景。")
            receipt = record.get("receipt")
            color = record["color"]
            expected = receipt["after"] if receipt else record["prepared"]
            if player["souls"].get(color) != expected:
                raise ValueError("测试用的魂余额已被其他操作改变，已保留当前存档。")
            if receipt:
                self.remove_cards(player, receipt["grants"])
            if original:
                if record["original"] is None:
                    player["souls"].pop(color, None)
                else:
                    player["souls"][color] = record["original"]
                unit.records[key] = {"_revision": record["_revision"], "active": False}
            else:
                player["souls"][color] = record["prepared"]
                record.pop("receipt", None)

    @staticmethod
    def remove_cards(player: dict, characters: dict) -> None:
        owned = player["characters"]
        reserved = (CardGrowthServices.references(player, "characters")
                    | set(player.get("protectedCards", {}).get("characters", ()))
                    | set(player.get("storedCharacters", {})))
        if reserved & characters.keys() or any(owned.get(key) != card for key, card in characters.items()):
            raise ValueError("抽到的卡已被编队、保护、转移或修改，已保留当前存档。")
        for key in characters:
            del owned[key]
        player["counters"]["characterCount"] = len(owned)


def register(registry, gameplay) -> None:
    if environment.identity().get("environment") == "local-test":
        registry.register(API, gameplay._guard(API, LocalLottery(gameplay).draw))
