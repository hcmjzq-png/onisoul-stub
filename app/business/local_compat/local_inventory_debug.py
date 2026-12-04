"""Reversible grants for the original debug/addItems wrapper on local-test."""
from __future__ import annotations

from copy import deepcopy

from app import environment, state
from app.business import response_shapes
from app.business.card_growth_services import CardGrowthServices
from app.business.item_delivery import ItemDelivery, RETIRED_PATHS
from app.business.player_services import integer
from app.business.production_inventory import RESOURCES, SOULS
from app.business.storage_expansion import EXPANSION_TICKETS


API = "debug/addItems"
NAMESPACE = "local_inventory_debug_v1"
RESOURCE_NAMES = {"gold": "金钱", "wood": "木材", "food": "粮食", "iron": "铁矿"}
SOUL_NAMES = {"purple": "紫魂", "red": "赤魂", "blue": "青魂", "yellow": "黄魂",
              "green": "绿魂", "black": "黑魂", "white": "白魂"}


def enabled() -> bool:
    return environment.identity().get("environment") == "local-test"


class LocalInventoryDebug(ItemDelivery):
    def __init__(self, service) -> None:
        super().__init__(service, record_character_history=False)

    def targets(self) -> dict[str, str]:
        labels = {code: RESOURCE_NAMES[key] for code, key in RESOURCES.items()}
        labels.update({code: SOUL_NAMES[key] for code, key in SOULS.items()})
        labels.update({code: code for code in EXPANSION_TICKETS})
        for number in range(1, 17):
            name = f"item{number:02d}"
            try:
                rows = self.table(name)
            except (ValueError, KeyError):
                continue
            try:
                messages = self.table(name + "Message.json")
            except (ValueError, KeyError):
                messages = {}
            for code, row in rows.items():
                if row.get("enable") is True:
                    labels.setdefault(code, messages.get(row.get("nameId"), {}).get("tw") or code)
        return labels

    def field(self, player: dict, item_id: str) -> tuple[dict, str]:
        # Legacy receipts contain scalar balances only.
        if item_id in RESOURCES:
            return player["resources"][RESOURCES[item_id]], "amount"
        if item_id in SOULS:
            return player["souls"], SOULS[item_id]
        return player["items"], item_id

    def apply(self, player_id: str, ids: object) -> dict:
        if not isinstance(ids, dict) or not ids or len(ids) > 12032:
            raise ValueError("请选择原表物品和数量。")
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
            before = deepcopy(player)
            changes = {item: {"before": self.amount(player, item)} for item in quantities}
            self.grant(player, quantities)
            for item, change in changes.items():
                change["after"] = self.amount(player, item)
            from app.business.local_compat.local_state_debug import differences

            unit.records[key] = {"_revision": record.get("_revision", 0), "active": True,
                                 "version": 2, "quantities": quantities, "changes": changes,
                                 "diffs": list(differences(before, player)),
                                 "created": {kind: sorted(player.get(kind, {}).keys() - before.get(kind, {}).keys())
                                             for kind in ("characters", "equips")}}
        return changes

    def restore(self, player_id: str) -> None:
        key = (NAMESPACE, player_id)
        with state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            player, record = unit.players[player_id], unit.records[key]
            if not record or not record.get("active"):
                raise ValueError("当前没有可撤回的补发。")
            if record.get("version") == 2:
                from app.business.local_compat.local_state_debug import apply_inverse

                for kind, ids in record["created"].items():
                    protected = (CardGrowthServices.references(player, kind)
                                 | set(player.get("protectedCards", {}).get(kind, ())))
                    if kind == "characters":
                        protected |= player.get("storedCharacters", {}).keys()
                    if protected.intersection(ids):
                        raise ValueError("补发实例已保护、编队或转移，已保留当前存档。")
                changes = [c for c in record["diffs"] if tuple(c["path"]) not in RETIRED_PATHS]
                try:
                    apply_inverse(player, changes)
                except ValueError as exc:
                    raise ValueError("补发物品已经使用或数量发生变化，已保留当前存档。") from exc
                unit.records[key] = {"_revision": record["_revision"], "active": False}
                return
            for item, change in record["changes"].items():
                box, field = self.field(player, item)
                if box.get(field) != change["after"]:
                    raise ValueError("补发物品已经使用或数量发生变化，已保留当前存档。")
                if change["before"] is None:
                    box.pop(field, None)
                else:
                    box[field] = change["before"]
            unit.records[key] = {"_revision": record["_revision"], "active": False}

    def keep(self, player_id: str, revision: int) -> None:
        key = (NAMESPACE, player_id)
        with state.atomic(shared_keys=(key,)) as unit:
            record = unit.records[key]
            if not record or not record.get("active") or record["_revision"] != revision:
                raise ValueError("本次补发记录已变化，请核对当前记录。")
            record["active"] = False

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
