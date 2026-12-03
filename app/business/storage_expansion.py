"""Paid and ticket-based storage expansions on the player save transaction."""
from __future__ import annotations

import time
from functools import partial

from app.business.card_growth_transactions import settle_once
from app.business.player_services import (
    MAX_EXPANSION_SLOTS, PlayerServices, expansion_terms, integer,
)
from app.business.rpc_identity import operation_id
from app.business.registry import Registry

CHARACTER_API = "deck/enlargeCharacterLimit"
STORE_API = "deck/extendCharacterStore"
EQUIP_API = "deck/enlargeEquipLimit"
TICKET_API = "deck/useStorageExpansionItem"
NATIVE_EXPANSION_APIS = frozenset({CHARACTER_API, STORE_API})
PAID_TARGETS = {CHARACTER_API: "character", STORE_API: "store", EQUIP_API: "equip"}
# Local ticket IDs and fixed products. Keep them distinct from original item IDs.
EXPANSION_TICKETS = {
    "storage_expand_character": ("character", "enlarge_0001"),
    "storage_expand_store": ("store", "enlarge_0004"),
    "storage_expand_equip": ("equip", "enlarge_0001"),
}


class StorageExpansion(PlayerServices):
    def register(self, registry: Registry, *, compat: bool = False) -> None:
        apis = (EQUIP_API, TICKET_API) if compat else (CHARACTER_API, STORE_API)
        for api in apis:
            action = partial(self.expand, api)
            registry.register(api, self.service._guard(api, partial(self.call, api, action)))

    def expand(self, api: str, player: dict, params: dict) -> dict:
        if not player["entity"].get("created"):
            raise ValueError("created player required")
        field = "itemId" if api == TICKET_API else "enlargeId"
        if params.keys() - {"token", "operationId", field}:
            raise ValueError("unexpected storage expansion request field")
        code = params.get(field)
        if not isinstance(code, str):
            raise ValueError(f"{field} is required")
        op = operation_id(params.get("operationId"))
        return settle_once(player, api, params, op, partial(self.settle, api, code))

    def settle(self, api: str, code: str, player: dict) -> dict:
        if api == TICKET_API:
            if code not in EXPANSION_TICKETS:
                raise ValueError("unknown storage expansion ticket")
            kind, product = EXPANSION_TICKETS[code]
        else:
            kind, product = PAID_TARGETS[api], code

        name = "enlarge_equip_limit" if kind == "equip" else "enlarge_character_limit"
        row = self.table(name).get(product)
        if not isinstance(row, dict) or row.get("category") != kind or row.get("enable") is not True:
            raise ValueError("storage expansion product unavailable")
        slots = integer(row.get("enlarge"), 1, MAX_EXPANSION_SLOTS[kind])
        duration = integer(row.get("expiration"), 1, 30 * 86400)
        now = int(time.time())
        if kind == "store":
            extensions = player
            key = "characterStore"
            self.storage_capacity(slots)
        else:
            extensions = player.setdefault("possessionExpansions", {})
            key = kind
        if not isinstance(extensions, dict):
            raise ValueError("invalid saved storage expansions")
        info = extensions.get(key, {})
        if expansion_terms(info, kind, now)[0]:
            raise ValueError("storage expansion is already active")
        extensions[key] = {**info, "extendSlot": slots, "extendLimit": now + duration}

        limits = self.service._possession_limits(player, now=now)
        if kind != "store" and limits[kind]["base"] < 1:
            raise ValueError("stub has no assets: missing base possession limit")
        payload = self.pay(api, player, code, row)
        payload["possessionLimits"] = limits
        if kind == "store":
            payload.update(self.storage_info(player, {}, now=now))
        return payload

    @staticmethod
    def pay(api: str, player: dict, code: str, row: dict) -> dict:
        if api == TICKET_API:
            amount = integer(player["items"].get(code, 0))
            if not amount:
                raise ValueError("insufficient storage expansion tickets")
            player["items"][code] = amount - 1
            return {"itemId": code, "amount": float(amount - 1)}

        price = integer(row.get("credit"), 1)
        credit = player["resources"]["credit"]
        balance = integer(credit.get("amount"))
        if balance < price:
            raise ValueError("insufficient credit")
        credit["amount"] = balance - price
        return {"credit": dict(credit)} if api == EQUIP_API else {}
