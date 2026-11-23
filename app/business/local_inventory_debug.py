"""Reversible grants for the original debug/addItems wrapper on local-test."""
from __future__ import annotations

from app import environment, state
from app.business import response_shapes
from app.business.player_services import integer
from app.business.production_inventory import ProductionInventory, RESOURCES, SOULS


API = "debug/addItems"
NAMESPACE = "local_inventory_debug_v1"
RESOURCE_NAMES = {"gold": "金钱", "wood": "木材", "food": "粮食", "iron": "铁矿"}
SOUL_NAMES = {"purple": "紫魂", "red": "赤魂", "blue": "青魂", "yellow": "黄魂",
              "green": "绿魂", "black": "黑魂", "white": "白魂"}


def enabled() -> bool:
    return environment.identity().get("environment") == "local-test"


class LocalInventoryDebug(ProductionInventory):
    def targets(self) -> dict[str, str]:
        items = self.table("item07")
        names = self.table("item07Message.json")
        labels = {code: RESOURCE_NAMES[key] for code, key in RESOURCES.items()}
        labels.update({code: SOUL_NAMES[key] for code, key in SOULS.items()})
        for potion in self.table("potion").values():
            code = potion.get("itemID")
            row = items.get(code, {})
            name = names.get(row.get("nameId"), {}).get("tw")
            if row.get("category") == "consumable" and name:
                labels[code] = name
        return labels

    def field(self, player: dict, item_id: str) -> tuple[dict, str]:
        kind, key = self.route(item_id)
        if kind == "resource":
            return player["resources"][key], "amount"
        return player[kind], key

    def apply(self, player_id: str, ids: object) -> dict:
        labels = self.targets()
        if not isinstance(ids, dict) or not ids or not ids.keys() <= labels.keys():
            raise ValueError("请选择已接入的测试资源或药品。")
        quantities = {item: integer(quantity, 1) for item, quantity in ids.items()}
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, record = unit.players[player_id], unit.records[key] or {}
            if not player.get("entity", {}).get("created"):
                raise ValueError("请先创建本地角色。")
            if record.get("active"):
                if record["quantities"] != quantities:
                    raise ValueError("请先撤回本次补发，再补发其他物品。")
                return record["changes"]
            changes = {}
            for item in quantities:
                box, field = self.field(player, item)
                changes[item] = {"before": box.get(field)}
            self.grant(player, quantities)
            for item, change in changes.items():
                box, field = self.field(player, item)
                change["after"] = box[field]
            unit.records[key] = {"_revision": record.get("_revision", 0), "active": True,
                                 "quantities": quantities, "changes": changes}
        return changes

    def restore(self, player_id: str) -> None:
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, record = unit.players[player_id], unit.records[key]
            if not record or not record.get("active"):
                raise ValueError("当前没有可撤回的补发。")
            for item, change in record["changes"].items():
                box, field = self.field(player, item)
                if box.get(field) != change["after"]:
                    raise ValueError("补发物品已经使用或数量发生变化，已保留当前存档。")
                if change["before"] is None:
                    box.pop(field, None)
                else:
                    box[field] = change["before"]
            unit.records[key] = {"_revision": record["_revision"], "active": False}

    def request(self, params: dict, session: dict | None) -> dict:
        player_id = self.service._player_id(session)
        if not enabled() or not player_id:
            return self.service._failure(API, "需要登录本地测试服。")
        try:
            self.apply(player_id, params.get("ids"))
        except ValueError as exc:
            return self.service._failure(API, str(exc))
        return response_shapes.success(API)


def register(registry, gameplay) -> None:
    if enabled():
        registry.register(API, gameplay._guard(API, LocalInventoryDebug(gameplay).request))
