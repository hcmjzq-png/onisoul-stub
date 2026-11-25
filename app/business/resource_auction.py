"""Normal resource auction integration; card trading and recharge remain separate.

PC evidence: AuctionDataManager, AuctionTaxResource, AuctionSellResourcePage,
AuctionSellingResourceSlots and AuctionResourceSellingTimeDropListBtn. Defaults
1000/.001, level20, five slots and four durations are client defaults, not a
recovered live-server tariff. Exact decimal floor and 100% seller proceeds are
explicit local policy. Resources remain in escrow on overflow, never discarded.
"""
from contextlib import ExitStack
from copy import deepcopy
from functools import partial
import time
from typing import Any, Callable

from app import state
from app.business import response_shapes
from app.business.economy_market_services import MARKET_KEY, ResourceMarket, ResourceMarketRules
from app.business.economy_services import EconomyServices, auction_integer
from app.business.player_services import PlayerServices
from app.business.rpc_identity import operation_id

PREFIX = "auction/auctionResource"
WRITES = frozenset(PREFIX + name for name in ("OnShelf", "Buy", "OffShelf"))
RULES = ResourceMarketRules("1000", "0.001", "1", 20, 5, (600, 28800, 43200, 86400),
    "resource-auction-v1: PC default tariff/slots/durations; decimal floor and full seller credit are local policy",
    "direct-refuse-overflow")


class ResourceAuction(PlayerServices):
    def __init__(self, service: Any, *, atomic: Callable | None = None,
                 clock: Callable | None = None) -> None:
        super().__init__(service)
        self.atomic = atomic or state.atomic
        self.clock = clock or (lambda: int(time.time()))
        self.market = ResourceMarket(atomic=self.atomic, read_market=self.read_market,
            rules=RULES, clock=self.clock, replay_committed=True)
        self.reader = EconomyServices(service, self.market.snapshot)

    def read_market(self) -> dict:
        with self.atomic(shared_keys=(MARKET_KEY,)) as unit:
            # An integrated, never-used market is legitimately empty. Reading
            # does not insert a fake listing or mutate a player/shared record.
            return deepcopy(self.market.market(unit.records[MARKET_KEY], create=True))

    def register(self, registry: Any) -> None:
        for name in ("Browse", "Search", "Sale", "OnShelf", "Buy", "OffShelf"):
            api = PREFIX + name
            registry.register(api, partial(self.call, api))
        api = "auction/auctionStatus"
        registry.register(api, partial(self.call, api))

    def call(self, api: str, params: dict, session: dict | None) -> dict:
        actor = self.service._player_id(session)
        if not actor:
            return self.service._failure(api, "authentication required")
        try:
            if api in WRITES:
                operation_id(params.get("operationId"))
            if api.endswith("Buy"):
                listing = self.market.identifier(params.get("item_sn"))
                observed = self.read_market()["listings"].get(listing)
                seller = observed["seller"] if observed else actor
            else:
                seller = actor
            # Coordinate with legacy CAS-based player APIs before ordered SQL
            # player/shared locks. Client-supplied actor/owner IDs are ignored.
            with ExitStack() as locks:
                lock_for = getattr(self.service, "_lock_for", None)
                if lock_for:
                    for pid in sorted({actor, seller}):
                        locks.enter_context(lock_for(pid))
                if api in WRITES:
                    result = self.write(api, actor, params)
                    if result.get("result") == 1 and not api.endswith("Buy"):
                        result["selling"] = self.market.selling(actor)
                else:
                    with self.atomic(player_ids=(actor,)) as unit:
                        self.market.player(unit, actor)
                    if api.endswith("Browse") or api.endswith("Search"):
                        result = self.reader._resource_query(params, search=api.endswith("Search"))
                    elif api.endswith("Sale"):
                        result = self.market.selling(actor)
                    else:
                        result = {"status": "1"}
            return response_shapes.success(api, result)
        except state.StateConflictError:
            return self.service._failure(api, "state changed concurrently; retry")
        except ValueError as exc:
            # Original write callbacks consume numeric results; validation and
            # unsupported protocol errors use the common RPC error path.
            codes = {"resource market level locked": 12, "cannot buy own listing": 9,
                "listing unavailable or expired": 6, "no stub response: listing not found": 6,
                "listing not owned or already settled": 6,
                "no stub response: market delivery overflow; inbox delivery unsupported": 11}
            if api in WRITES and str(exc) in codes:
                return response_shapes.success(api, {"result": codes[str(exc)]})
            return self.service._failure(api, str(exc))

    def write(self, api: str, actor: str, params: dict) -> dict:
        operation = operation_id(params.get("operationId"))
        if api.endswith("OnShelf"):
            # Original text fields: four price digits, nine amount digits;
            # lowest allowed sale price is two credit.
            auction_integer(params.get("price"), 2, 9999)
            auction_integer(params.get("num"), 1, 999999999)
            return self.market.post(actor, params, operation)
        listing = self.market.identifier(params.get("item_sn"))
        action = self.market.buy if api.endswith("Buy") else self.market.off_shelf
        return action(actor, listing, operation)
