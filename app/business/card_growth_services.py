"""Card sales, warehouse transfers and other card growth handlers.

Evidence and support limits: docs/analysis/research-331/results/c-card-growth/.
Uses PlayerServices.call and GameplayService's lock/save/revision boundary.
"""
from __future__ import annotations

import copy
import hashlib
import json
import time
from functools import partial
from typing import Any, Callable

from app.business.decks import KINDS, character_id, character_wire
from app.business.player_services import MAX_WIRE_INTEGER, PlayerServices, expansion_terms, integer
from app.business.card_growth_transactions import OperationContext, operation_key, settle_once
from app.business import character_collection, response_shapes
from app.business.rpc_identity import operation_id

SOUL_COLORS = ("red", "blue", "purple", "yellow", "green", "black", "white")
ITEM_USE_APIS = frozenset({"politic/support_item/useDopingItem",
                           "politic/support_item/useSkillPotion"})
ITEM_USE_RECEIPTS = "itemUseOperationsV1"
SELL_TACTICS = "deck/sellTactics"
TRANSFER_CHARACTERS = "deck/transferStoreCharacters"


class OperationReceipts:
    """Private bounded FIFO shared by item uses and login stamps.

    A list preserves commit order through JSON storage (including sorted keys).
    Only the most recent 512 explicit identities are protected; callers must
    generate a fresh rpc_identity operation ID for every new player intent.
    """
    LIMIT = 512

    def __init__(self, rows: Any) -> None:
        if not isinstance(rows, list) or len(rows) > self.LIMIT:
            raise ValueError("no stub response: invalid operation receipt ledger")
        seen = set()
        for row in rows:
            if (not isinstance(row, dict) or set(row) != {"operationId", "intent", "response"}
                    or not isinstance(row["intent"], str) or len(row["intent"]) != 64
                    or not isinstance(row["response"], dict)
                    or row["response"].get("succeeded") is not True):
                raise ValueError("no stub response: invalid operation receipt")
            op = operation_id(row["operationId"])
            if op in seen:
                raise ValueError("no stub response: duplicate operation receipt")
            seen.add(op)
        self.rows = rows

    @staticmethod
    def intent(api: str, params: dict, **context: Any) -> str:
        # Bind every semantic request field and its JSON type, but not an
        # authentication token that may change after reconnecting.
        body = {k: v for k, v in params.items() if k not in {"token", "operationId"}}
        try:
            encoded = json.dumps([api, body, context], sort_keys=True,
                                 ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        except (TypeError, ValueError) as exc:
            raise ValueError("invalid operation intent") from exc
        return hashlib.sha256(encoded.encode("utf-8")).hexdigest()

    def replay(self, op: str, intent: str) -> dict | None:
        for row in self.rows:
            if row["operationId"] == op:
                if row["intent"] != intent:
                    raise ValueError("操作标识已用于不同请求或签到日期，请刷新后重试。")
                return copy.deepcopy(row["response"])
        return None

    def record(self, op: str, intent: str, response: dict) -> list[dict]:
        return copy.deepcopy((self.rows + [{"operationId": op, "intent": intent,
                                           "response": response}])[-self.LIMIT:])


class CardGrowthServices(PlayerServices):
    allow_assigned_doping = False

    def call(self, api: str, action: Any, params: dict, session: dict | None) -> dict:
        if api not in ITEM_USE_APIS or "operationId" not in params:
            return super().call(api, action, params, session)
        found = self.service._session_player(api, session)
        if isinstance(found, dict):
            return found
        player_id, player, _dirty = found
        staged = copy.deepcopy(player)
        try:
            self.require_player(staged)
            op = operation_id(params["operationId"])
            receipts = OperationReceipts(staged.get(ITEM_USE_RECEIPTS, []))
            intent = receipts.intent(api, params)
            replay = receipts.replay(op, intent)
            if replay is not None:
                return replay  # Strict read: no save, normalization or FIFO refresh.
            body = {k: v for k, v in params.items() if k != "operationId"}
            response = response_shapes.success(api, copy.deepcopy(action(staged, body)))
            staged[ITEM_USE_RECEIPTS] = receipts.record(op, intent, response)
        except ValueError as exc:
            return self.service._failure(api, str(exc))
        # Consumption, growth and the original complete response share one CAS.
        self.service._save(staged, player_id)
        return copy.deepcopy(response)

    def register_mutations(
        self, registry: Any, *, operation_context: Callable[[], OperationContext | None]
    ) -> None:
        """Candidate registration requiring a real, reviewed transport adapter.

        Normal GameplayService.register does not invoke this method. The original
        client has no nonce. Test providers must never become production defaults.
        """
        for api in ("politic/support_item/useDopingItem",
                    "politic/support_item/useDopingRemoveItem", SELL_TACTICS):
            registry.register(api, partial(self.mutate, api, operation_context))

    def mutate(self, api: str, provider: Callable[[], OperationContext | None],
               params: dict, session: dict | None) -> dict:
        request = copy.deepcopy(params)

        def action(player: dict, body: dict) -> dict:
            self.require_player(player)
            if api not in ("politic/support_item/useDopingItem",
                           "politic/support_item/useDopingRemoveItem", SELL_TACTICS):
                raise ValueError("no stub response: unsupported card growth mutation")
            context = provider()
            if not isinstance(context, OperationContext):
                raise ValueError("no stub response: trusted operation context unavailable")
            context.validate(self.service._player_id(session), api, body)
            if api == SELL_TACTICS:
                action = partial(self._sell_tactics, params=body, operation_id=context.operation_id)
            else:
                handler = self.use_doping if api.endswith("/useDopingItem") else self.remove_doping
                action = partial(handler, params=body)
            return settle_once(player, api, body, context.operation_id, action)

        return self.service._guard(api, partial(self.call, api, action))(request, session)

    def sell_tactics_with_receipt(
        self, params: dict, session: dict | None, *, operation_id: str
    ) -> dict:
        """Retain the internal dispatcher entry and its historical receipt keys."""
        api = SELL_TACTICS
        # Snapshot before taking the lock: the caller cannot mutate the request
        # between validation, settlement and receipt persistence.
        request = copy.deepcopy(params)
        action = partial(self._sell_tactics, operation_id=operation_id)
        return self.service._guard(api, partial(self.call, api, action))(request, session)

    def register(self, registry: Any, *, apis: frozenset[str] | None = None) -> None:
        handlers = {
            "deck/sellCharacters": partial(self.sell, kind="characters", table="character", field="characterIds"),
            "deck/sellEquips": partial(self.sell, kind="equips", table="equip", field="equipIds"),
            SELL_TACTICS: self.sell_tactics,
            TRANSFER_CHARACTERS: self.transfer,
            "politic/lottery/getSouls": self.souls,
        }
        for api, action in handlers.items():
            if apis is None or api in apis:
                registry.register(api, self.service._guard(api, partial(self.call, api, action)))

    @staticmethod
    def ids(value: Any, *, allow_empty: bool = False) -> list[str]:
        if not isinstance(value, list) or not allow_empty and not value:
            raise ValueError("card ids must be an array")
        ids = [character_id(item) for item in value]
        if len(set(ids)) != len(ids):
            raise ValueError("duplicate card ids")
        return ids

    @staticmethod
    def references(player: dict, kind: str) -> set[str]:
        """Conservative service eligibility, NOT an original auction contract."""
        decks = player.get("decks") or {}
        result = set()
        if kind == "characters" and (decks.get("avatar") or {}).get("id"):
            result.add(character_id(decks["avatar"]["id"]))
        field = "ids" if kind == "characters" else "equip"
        for name in KINDS:
            for deck in (decks.get(name) or {}).values():
                for value in (deck.get(field) or {}).values():
                    if value != "empty":
                        result.add(character_id(value))
        return result

    @staticmethod
    def require_player(player: dict) -> None:
        if not (player.get("entity") or {}).get("created"):
            raise ValueError("created player required")

    def sell(self, player: dict, params: dict, *, kind: str, table: str, field: str) -> dict:
        self.require_player(player)
        ids = self.ids(params.get(field))
        if len(ids) > 8:
            raise ValueError("sale batch exceeds client eight-card limit")
        owned = player.get(kind) or {}
        if kind == "characters" and set(owned) & set(player.get("storedCharacters") or {}):
            raise ValueError("no stub response: duplicate inventory identity requires repair")
        blocked = self.references(player, kind) | set((player.get("protectedCards") or {}).get(kind) or [])
        if any(key not in owned or key in blocked for key in ids):
            raise ValueError("card is unowned, protected or referenced by a deck/avatar")
        rows = self.table(table)
        total = 0
        for key in ids:
            row = rows.get(owned[key].get("baseId"))
            if not row or "sellPrice" not in row:
                # A table exists but its referenced row/field is invalid, not a missing asset file.
                raise ValueError("no stub response: sale table row or sellPrice missing")
            total += integer(row["sellPrice"])
        gold = player["resources"]["gold"]
        amount = integer(gold["amount"])
        if amount + total > integer(gold["maxAmount"]):
            # Overflow settlement is not proven: reject the entire sale.
            raise ValueError("no stub response: sale gold overflow is unsupported")
        if kind == "characters":
            character_collection.record(player, (owned[key] for key in ids))
        for key in ids:
            del owned[key]
        gold["amount"] = amount + total
        player.setdefault("counters", {})["characterCount" if kind == "characters" else "equipCount"] = len(owned)
        return {"sellPrice": float(total), field: {str(i): float(key) for i, key in enumerate(ids)}}

    def transfer(self, player: dict, params: dict) -> dict:
        self.require_player(player)
        if set(params) - {"token", "toStoreIds", "toCharacterIds", "operationId"}:
            raise ValueError("unexpected warehouse transfer request field")
        if "operationId" in params:
            op = operation_id(params["operationId"])
            return settle_once(player, TRANSFER_CHARACTERS, params, op,
                               partial(self._transfer, params=params))
        return self._transfer(player, params)

    def _transfer(self, player: dict, params: dict) -> dict:
        into = self.ids(params.get("toStoreIds"), allow_empty=True)
        out = self.ids(params.get("toCharacterIds"), allow_empty=True)
        if not into and not out or set(into) & set(out):
            raise ValueError("nonempty, disjoint transfer directions required")
        owned, stored = player.get("characters") or {}, player.get("storedCharacters") or {}
        if set(owned) & set(stored):
            raise ValueError("no stub response: duplicate inventory identity requires repair")
        if any(key not in owned for key in into) or any(key not in stored for key in out):
            raise ValueError("transfer source does not own requested card")
        blocked = self.references(player, "characters") | set(
            (player.get("protectedCards") or {}).get("characters") or [])
        if blocked.intersection(into) or blocked.intersection(out):
            raise ValueError("cannot transfer a protected or deck/avatar character")
        info = player.get("characterStore", {})
        now = int(time.time())
        slots, _ = expansion_terms(info, "store", now)
        interval = self.storage_interval(info)
        if interval == 0:
            raise ValueError("no stub response: warehouse cooldown policy not configured")
        if now - integer(info.get("lastOpenDate", 0), maximum=MAX_WIRE_INTEGER) <= interval:
            raise ValueError("warehouse is cooling down")
        limit = self.storage_capacity(slots)
        carrying = integer(self.service._possession_limits(player, now=now)["character"]["result"])
        net = len(into) - len(out)
        # A warehouse already over its expired cap can make progress by emptying.
        # The other side still has to fit the entire net transfer.
        if (len(stored) + net > limit and net >= 0
                or len(owned) - net > carrying and net <= 0):
            raise ValueError("transfer exceeds destination capacity")
        for key in into:
            stored[key] = owned.pop(key)
        for key in out:
            owned[key] = stored.pop(key)
        player["characters"], player["storedCharacters"] = owned, stored
        # Commit time as lastOpenDate is an explicitly documented compatibility policy.
        player["characterStore"] = {**info, "lastOpenDate": now, "nextOpenLimit": interval}
        player.setdefault("counters", {})["characterCount"] = len(owned)
        return self.storage_info(player, {}, now=now)

    def sell_tactics(self, player: dict, params: dict) -> dict:
        # The compatible PC supplies a new ID per click and reuses it for HTTP retries.
        op = operation_id(params.get("operationId"))
        body = {key: value for key, value in params.items() if key != "operationId"}
        return self._sell_tactics(player, body, operation_id=op)

    def _sell_tactics(self, player: dict, params: dict, *, operation_id: str) -> dict:
        """All quantities, gold and receipt commit in PlayerServices.call's save."""
        self.require_player(player)
        receipt_key = operation_key(operation_id)
        raw = params.get("tactics")
        if set(params) - {"token", "tactics"}:
            raise ValueError("unexpected tactic sale request field")
        if not isinstance(raw, dict) or not 1 <= len(raw) <= 8:
            raise ValueError("tactics must contain one to eight card types")
        if any(not isinstance(key, str) or not key for key in raw):
            raise ValueError("tactic ids must be nonempty strings")
        quantities = {key: integer(value, 1) for key, value in sorted(raw.items())}
        # Service-internal durable ledger; not sent as a protocol field. No TTL
        # or eviction: expiring a receipt would make a delayed retry spend again.
        receipts = player.get("cardGrowthTacticSales", {})
        if not isinstance(receipts, dict):
            raise ValueError("no stub response: invalid tactic sale ledger")
        if receipt_key in receipts:
            receipt = receipts[receipt_key]
            if not isinstance(receipt, dict) or not isinstance(receipt.get("quantities"), dict):
                raise ValueError("no stub response: invalid tactic sale receipt")
            if receipt["quantities"] != quantities:
                raise ValueError("sale operation id was already used for different quantities")
            # DeckSale_Tactics adds sellPrice and subtracts tactics on EVERY
            # success. Replaying the old payload corrupts the client's balances.
            raise ValueError("sale already committed; refresh tactics and resources")
        # Bound this initial internal ledger without silently evicting receipts.
        # This is a service support limit, not an original game limit.
        if len(receipts) >= 1024:
            raise ValueError("no stub response: tactic sale receipt archive required")
        owned = player.get("tactics") or {}
        referenced = set()
        for kind in KINDS:
            for deck in ((player.get("decks") or {}).get(kind) or {}).values():
                referenced.update((deck.get("tactics") or {}).values())
        if any(key not in owned or key in referenced for key in quantities):
            raise ValueError("tactic is unowned or referenced by a deck")
        rows = self.table("tactics")
        remaining = {}
        total = 0
        for key, quantity in quantities.items():
            remaining[key] = integer(owned[key].get("amount", 0)) - quantity
            if remaining[key] < 0:
                raise ValueError("insufficient tactic quantity")
            row = rows.get(key)
            if not row or "sellPrice" not in row:
                raise ValueError("no stub response: tactic sale table row or sellPrice missing")
            total += quantity * integer(row["sellPrice"])
        gold = player["resources"]["gold"]
        amount = integer(gold["amount"])
        if total > 2147483647 or amount + total > integer(gold["maxAmount"]):
            raise ValueError("no stub response: sale gold overflow is unsupported")
        # Callback subtracts sold quantities; zero rows may remain in inventory.
        payload = {"sellPrice": float(total),
                   "tactics": {key: float(value) for key, value in quantities.items()}}
        for key, value in remaining.items():
            owned[key]["amount"] = value
        gold["amount"] = amount + total
        player["cardGrowthTacticSales"] = {**receipts, receipt_key: {
            "quantities": quantities, "payload": copy.deepcopy(payload)}}
        return payload

    def doping_target(self, player: dict, params: dict, *, remove: bool) -> tuple[str, dict]:
        self.require_player(player)
        allowed = {"token", "potionId", "characterId"} | (set() if remove else {"count"})
        if set(params) - allowed:
            raise ValueError("unexpected doping request field")
        key = character_id(params.get("characterId"))
        owned, stored = player.get("characters", {}), player.get("storedCharacters", {})
        if not isinstance(owned, dict) or not isinstance(stored, dict) or set(owned) & set(stored):
            raise ValueError("no stub response: invalid or duplicate character inventory")
        target = owned.get(key)
        if not isinstance(target, dict):
            raise ValueError("doping requires an owned carried character")
        # Conservative support policy: do not change protected or assigned cards.
        # This is not a claim that original item usage shares material-sale rules.
        if (not self.allow_assigned_doping and (key in self.references(player, "characters")
                or key in (player.get("protectedCards", {}).get("characters", [])))):
            raise ValueError("character is protected or referenced by a deck/avatar")
        if target.get("baseId") not in self.table("character"):
            raise ValueError("no stub response: character base row missing")
        for stat in ("atk", "def", "int"):
            if integer(target.get(stat)) < integer(target.get(stat + "Add")):
                raise ValueError("no stub response: inconsistent character doping totals")
        return key, target

    def doping_row(self, potion_id: str, *, remove: bool = False) -> dict:
        supported = ({"potion0000201"} if remove else
                     {f"potion00004{i:02d}" for i in range(1, 21)})
        if not isinstance(potion_id, str) or potion_id not in supported:
            raise ValueError("no stub response: unsupported doping potion")
        row = self.table("potion").get(potion_id)
        if (not isinstance(row, dict) or row.get("id") != potion_id
                or row.get("category") != ("dopingRemove" if remove else "doping")
                or not isinstance(row.get("itemID"), str) or not row["itemID"].startswith("item07_")):
            raise ValueError("no stub response: invalid doping potion row")
        if not remove:
            uses, effects = row.get("uses"), row.get("effects")
            if (uses not in (["atk"], ["def"], ["int"], ["atk", "def", "int"])
                    or not isinstance(effects, list) or len(effects) != len(uses)
                    or row.get("range") != [-1, -1]):
                raise ValueError("no stub response: unsupported doping effects or range")
            for effect in effects:
                integer(effect, 1)
        return row

    def use_doping(self, player: dict, params: dict) -> dict:
        """Apply each useful stone, clipping its effect at the saved grade/level cap."""
        _key, target = self.doping_target(player, params, remove=False)
        potion_id = params.get("potionId")
        row = self.doping_row(potion_id)
        count = integer(params.get("count"), 1, 10)
        if count not in (1, 5, 10):
            raise ValueError("unsupported doping batch; client offers 1, 5 or 10")
        grade, level = integer(target.get("grade"), 1), integer(target.get("level"), 1)
        level_row = self.table("characterLevel").get(f"{grade}_{level}")
        if not isinstance(level_row, dict) or "cap" not in level_row:
            raise ValueError("no stub response: character level cap row missing")
        cap = integer(level_row["cap"], 1)
        effects = [(stat, integer(effect, 1), max(0, cap - integer(target[stat])))
                   for stat, effect in zip(row["uses"], row["effects"])]
        # An all-stat stone is useful as long as one affected stat still has room.
        used = min(count, max((room + effect - 1) // effect for _, effect, room in effects))
        if not used:
            raise ValueError("强化石对应属性已达到上限。")
        items = player.get("items")
        if not isinstance(items, dict):
            raise ValueError("no stub response: invalid item inventory")
        remaining = integer(items.get(row["itemID"], 0)) - used
        if remaining < 0:
            raise ValueError("insufficient doping items")
        changed = copy.deepcopy(target)
        for stat, effect, room in effects:
            delta = min(used * effect, room)
            changed[stat] = target[stat] + delta
            changed[stat + "Add"] = target[stat + "Add"] + delta
        items[row["itemID"]] = remaining
        target.update(changed)
        return {"potion": {potion_id: {"amount": float(remaining)}},
                "character": character_wire(target)}

    def remove_doping(self, player: dict, params: dict) -> dict:
        """Clear stone bonuses and return whole stones as in the PC preview."""
        _key, target = self.doping_target(player, params, remove=True)
        potion_id = params.get("potionId")
        bell = self.doping_row(potion_id, remove=True)
        items = player.get("items")
        if not isinstance(items, dict):
            raise ValueError("no stub response: invalid item inventory")
        bell_left = integer(items.get(bell["itemID"], 0)) - 1
        if bell_left < 0:
            raise ValueError("insufficient removal items")
        if not any(target[stat + "Add"] for stat in ("atk", "def", "int")):
            raise ValueError("character has no removable doping")
        refunds, balances, changed = {}, {potion_id: {"amount": float(bell_left)}}, copy.deepcopy(target)
        item_balances = {bell["itemID"]: bell_left}
        for stat, first in (("atk", 1), ("def", 6), ("int", 11)):
            remaining = integer(target[stat + "Add"])
            rows = [(f"potion00004{i:02d}", self.doping_row(f"potion00004{i:02d}"))
                    for i in range(first, first + 5)]
            for pid, row in sorted(rows, key=lambda pair: pair[1]["effects"][0], reverse=True):
                if row["uses"] != [stat]:
                    raise ValueError("no stub response: inconsistent refund stone row")
                amount, remaining = divmod(remaining, integer(row["effects"][0], 1))
                if not amount:
                    continue
                item_id = row["itemID"]
                if item_id in item_balances:
                    raise ValueError("no stub response: overlapping refund item references")
                total = integer(items.get(item_id, 0)) + amount
                integer(total)  # Reject overflow atomically; never route to an invented inbox.
                refunds[pid], balances[pid] = float(amount), {"amount": float(total)}
                item_balances[item_id] = total
            # The PC removal preview lists only whole denominations.
            changed[stat] = target[stat] - target[stat + "Add"]
            changed[stat + "Add"] = 0
        items.update(item_balances)
        target.update(changed)
        return {"addItems": refunds, "changeItems": balances, "character": character_wire(target)}

    @staticmethod
    def souls(player: dict, params: dict) -> dict:
        CardGrowthServices.require_player(player)
        saved = player.get("souls") or {}
        # Existing profile uses the same balance mapping; absent means zero, never a grant.
        return {color: float(integer(saved.get(color, 0))) for color in SOUL_COLORS}
