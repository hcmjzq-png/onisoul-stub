"""Normal resource-market wiring, durable retries and cross-player settlement."""
from copy import deepcopy
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
import unittest

from app.business.registry import Registry
from app.business.resource_auction import ResourceAuction, PREFIX
from app.business.economy_market_services import MARKET_KEY
from tests import test_research331_d_market as fixture


class ResourceAuctionTests(unittest.TestCase):
    def setUp(self):
        self.db, self.now = fixture.MemoryAtomic(), 1000
        for pid in ("seller", "buyer", "other"):
            self.db.players[pid] = {"entity": {"playerId": pid, "created": True, "level": 20},
                "resources": {key: {"amount": 10000, "maxAmount": 100000}
                    for key in ("gold", "food", "wood", "iron", "credit")}}
        self.service = SimpleNamespace(_guard=lambda api, action: action,
            _player_id=lambda session: (session or {}).get("playerId"),
            _failure=lambda api, reason: {"succeeded": False, "errorReason": reason})
        self.reload()

    def reload(self):
        self.auction = ResourceAuction(self.service, atomic=self.db.atomic, clock=lambda: self.now)
        self.registry = Registry(); self.auction.register(self.registry)

    def call(self, name, pid="seller", **args):
        api = "auction/auctionStatus" if name == "Status" else PREFIX + name
        return self.registry.dispatch(api, args, {"playerId": pid} if pid else None)[1]

    def post(self, op="a"*32, **args):
        return self.call("OnShelf", operationId=op, resource_type="food", num="1000",
            price="100", period="600", slot_id="0", **args)

    def state(self):
        return deepcopy((self.db.players, self.db.records))

    def browse(self, **args):
        return self.call("Browse", page_index="0", item_per_page="300", sortby="credit", order="ascending", **args)

    def test_empty_integrated_market_reads_without_creating_rows_and_requires_auth(self):
        before = self.state()
        self.assertEqual(self.browse(), {})
        self.assertEqual(self.call("Sale"), {"params": {"base": "1000", "amount_mul": "0.001"}})
        self.assertEqual(self.call("Status")["status"], "1")
        self.assertIn("errorReason", self.call("Status", pid=None))
        self.assertEqual(self.state(), before)

    def test_normal_client_fields_post_search_buy_and_current_balances(self):
        listing = self.post()["item_sn"]
        self.assertEqual(self.db.players["seller"]["resources"]["gold"]["amount"], 9000)
        result = self.call("Search", pid="buyer", page_index="0", item_per_page="300", sortby="credit",
            order="ascending", resource_type="food", price_min="100", price_max="100", amount_min="1000", amount_max="1000")
        self.assertEqual(set(result), {"0"})  # no succeeded/now pseudo-listings
        self.assertEqual(result["0"]["item_sn"], listing)
        result = self.call("Buy", pid="buyer", operationId="b"*32, item_sn=listing)
        self.assertEqual(result["result"], 1)
        self.assertEqual(result["resources"]["food"]["amount"], 11000)
        self.assertEqual(result["resources"]["credit"]["amount"], 9900)
        self.assertEqual(self.db.players["seller"]["resources"]["credit"]["amount"], 10100)
        self.assertEqual(self.browse(), {})
        self.assertEqual(set(self.call("Sale")), {"params"})

    def test_missing_identity_and_forged_actor_never_spend_another_player(self):
        before = self.state()
        self.assertIn("errorReason", self.call("OnShelf", resource_type="food", num="10", price="2", period="600", slot_id="0"))
        self.assertEqual(self.state(), before)
        self.post(playerId="buyer", sellerId="other", ownerId="buyer")
        self.assertEqual(self.db.players["buyer"], before[0]["buyer"])
        self.assertEqual(self.db.players["other"], before[0]["other"])

    def test_retry_after_restart_and_slot_reuse_returns_current_state_without_reopening(self):
        first = self.post(); listing = first["item_sn"]
        self.call("OffShelf", operationId="b"*32, item_sn=listing)
        second = self.post("c"*32)
        before = self.state(); self.reload()
        replay = self.post()
        self.assertEqual(replay["item_sn"], listing)
        self.assertEqual(replay["resources"], self.db.players["seller"]["resources"])
        self.assertEqual(replay["selling"]["0"]["item_sn"], second["item_sn"])
        self.assertEqual(self.state(), before)
        self.assertIn("errorReason", self.call("OffShelf", operationId="a"*32, item_sn=second["item_sn"]))
        self.assertEqual(self.state(), before)

    def test_expiry_is_hidden_cannot_sell_and_remains_collectable_with_original_fee(self):
        listing = self.post()["item_sn"]; self.now = 1600
        before = self.state()
        self.assertEqual(self.browse(), {})
        self.assertEqual(self.call("Buy", pid="buyer", operationId="b"*32, item_sn=listing)["result"], 6)
        self.assertEqual(self.call("Sale")["0"]["remain_time"], "0")
        self.assertEqual(self.state(), before)
        self.assertEqual(self.call("OffShelf", operationId="c"*32, item_sn=listing)["result"], 1)
        self.assertEqual(self.db.players["seller"]["resources"]["food"]["amount"], 10000)
        self.assertEqual(self.db.players["seller"]["resources"]["gold"]["amount"], 9000)

    def test_capacity_failure_preserves_escrow_payment_and_retry_identity(self):
        listing = self.post()["item_sn"]
        self.db.players["buyer"]["resources"]["food"]["amount"] = 100000
        before = self.state()
        args = dict(operationId="b"*32, item_sn=listing)
        self.assertEqual(self.call("Buy", pid="buyer", **args)["result"], 11)
        self.assertEqual(self.state(), before)
        self.db.players["buyer"]["resources"]["food"]["amount"] -= 1000
        self.assertEqual(self.call("Buy", pid="buyer", **args)["result"], 1)

    def test_full_return_keeps_owned_listing_until_space_is_available(self):
        listing = self.post()["item_sn"]
        self.db.players["seller"]["resources"]["food"]["amount"] = 100000
        before = self.state()
        args = dict(operationId="b"*32, item_sn=listing)
        self.assertEqual(self.call("OffShelf", **args)["result"], 11)
        self.assertEqual(self.state(), before)
        self.db.players["seller"]["resources"]["food"]["amount"] -= 1000
        self.assertEqual(self.call("OffShelf", **args)["result"], 1)
        after = self.state()
        self.assertEqual(self.call("OffShelf", **args)["result"], 1)
        self.assertEqual(self.state(), after)

    def test_parallel_identical_buy_replays_success_but_only_one_settlement(self):
        listing = self.post()["item_sn"]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda _: self.call("Buy", pid="buyer", operationId="b"*32, item_sn=listing), range(20)))
        self.assertTrue(all(r["result"] == 1 for r in results))
        self.assertEqual(self.db.players["buyer"]["resources"]["credit"]["amount"], 9900)
        self.assertEqual(self.db.players["seller"]["resources"]["credit"]["amount"], 10100)
        self.assertEqual(len(self.db.records[MARKET_KEY]["receipts"]), 2)

    def test_competing_buyers_and_withdraw_have_exactly_one_winner(self):
        listing = self.post()["item_sn"]
        def act(i):
            return (self.call("OffShelf", operationId=f"{i+20:032x}", item_sn=listing) if i%3 == 0 else
                self.call("Buy", pid="buyer" if i%3 == 1 else "other", operationId=f"{i+20:032x}", item_sn=listing))
        with ThreadPoolExecutor(max_workers=8) as pool: results = list(pool.map(act, range(24)))
        self.assertEqual(sum(r.get("result") == 1 for r in results), 1)
        self.assertEqual(sum(p["resources"]["food"]["amount"] for p in self.db.players.values()), 30000)
        self.assertEqual(sum(p["resources"]["credit"]["amount"] for p in self.db.players.values()), 30000)

    def test_failed_commit_rolls_back_all_participants_then_original_request_can_succeed(self):
        listing = self.post()["item_sn"]; before = self.state()
        # Fail the actual two-player settlement commit, not its discovery read.
        self.auction.read_market = lambda: deepcopy(before[1][MARKET_KEY])
        self.auction.market.read_market = self.auction.read_market
        self.db.fail_commit = True
        result = self.call("Buy", pid="buyer", operationId="b"*32, item_sn=listing)
        self.assertFalse(result["succeeded"])
        self.assertEqual(self.state(), before)
        self.db.fail_commit = False
        self.assertEqual(self.call("Buy", pid="buyer", operationId="b"*32, item_sn=listing)["result"], 1)

    def test_lost_commit_ack_retries_durable_receipt_without_second_payment(self):
        listing = self.post()["item_sn"]
        atomic = self.db.atomic
        @contextmanager
        def lost_ack(**kwargs):
            with atomic(**kwargs) as unit:
                yield unit
            if len(kwargs.get("player_ids", ())) == 2:
                raise RuntimeError("committed but response acknowledgement lost")
        self.auction.market.atomic = lost_ack
        self.assertFalse(self.call("Buy", pid="buyer", operationId="b"*32, item_sn=listing)["succeeded"])
        before = self.state()
        self.auction.market.atomic = atomic
        self.assertEqual(self.call("Buy", pid="buyer", operationId="b"*32, item_sn=listing)["result"], 1)
        self.assertEqual(self.state(), before)

    def test_owner_level_slots_and_original_numeric_bounds(self):
        self.db.players["seller"]["entity"]["level"] = 19
        before = self.state()
        self.assertEqual(self.post()["result"], 12)
        self.assertEqual(self.state(), before)
        self.db.players["seller"]["entity"]["level"] = 20
        for price in ("1", "10000", True):
            self.assertIn("errorReason", self.call("OnShelf", operationId="a"*32, resource_type="food", num="1", price=price, period="600", slot_id="0"))
        for index in range(5):
            result = self.call("OnShelf", operationId=f"{index+1:032x}", resource_type="food", num="1", price="2", period="600", slot_id=str(index))
            self.assertEqual(result["result"], 1)
        before = self.state()
        self.assertIn("errorReason", self.post())
        self.assertEqual(self.call("OffShelf", pid="buyer", operationId="f"*32, item_sn=result["item_sn"])["result"], 6)
        self.assertEqual(self.state(), before)

    def test_undone_receipt_cannot_reopen_a_rolled_back_listing(self):
        listing = self.post()["item_sn"]
        data = self.db.records[MARKET_KEY]
        data["listings"].pop(listing)
        next(iter(data["receipts"].values()))["undone"] = True
        before = self.state()
        self.assertIn("errorReason", self.post())
        self.assertEqual(self.state(), before)

    def test_seller_credit_overflow_rolls_back_buyer_and_escrow(self):
        listing = self.post()["item_sn"]
        self.db.players["seller"]["resources"]["credit"]["amount"] = 2147483647
        before = self.state()
        self.assertEqual(self.call("Buy", pid="buyer", operationId="b"*32, item_sn=listing)["result"], 11)
        self.assertEqual(self.state(), before)



if __name__ == "__main__":
    unittest.main()
