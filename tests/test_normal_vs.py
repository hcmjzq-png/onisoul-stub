from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from random import Random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from threading import Event, RLock, Thread

from app.business.combat_rules import Fighter, POSITIONS
from app.business.normal_vs import EXECUTE, SEQUENCE, TZ, NormalVs
from app.business.registry import Registry


def player(pid, strength=100):
    cards = {str(i): dict(baseId="card", grade=1, level=10, atk=strength, **{"def": strength, "int": strength}) for i in range(1, 6)}
    deck = dict(ids={str(i): str(i + 1) for i in range(5)}, equip={}, tactics={})
    return dict(entity=dict(created=True, playerId=pid, username=pid, country="country30", level=4),
                characters=cards, decks=dict(attack={"0": deepcopy(deck)}, defense={"0": deepcopy(deck)}),
                resources={k: dict(amount=10000, maxAmount=20000) for k in ("gold", "food", "wood", "iron")},
                souls={"red": 0}, tactics={})


class Battles(NormalVs):
    def formation(self, player, kind="quest", index=0, side="attacker"):
        fighters, cards = [], {}
        for slot, cid in player["decks"][kind][str(index)]["ids"].items():
            if cid == "empty":
                continue
            stats = {key: player["characters"][cid][key] for key in ("atk", "def", "int")}
            order = POSITIONS[int(slot)]
            fighters.append(Fighter(side, order, stats, "human"))
            cards[order] = deepcopy(player["characters"][cid])
        if not fighters:
            raise ValueError("empty battle formation")
        return fighters, cards


class NormalVsTests(TestCase):
    def setUp(self):
        self.rows = {"actor": player("actor", 200), "rival": player("rival"), "outsider": player("outsider")}
        self.records = {SEQUENCE: None}
        self.now = datetime(2026, 11, 24, 12, tzinfo=TZ).timestamp()
        self.tables = {
            "battleCost": {"cost": dict(category=1, index=1, range=[-1, 11], gold=100, food=10, wood=0, iron=0),
                           "cost2": dict(category=1, index=1, range=[11, -1], gold=200, food=20, wood=0, iron=0)},
            "country_setting": {"country30": {"attribute": "human"}},
            "vsBattle_trophy": {"vsBattlePoint_001": dict(id="vsBattlePoint_001", clearAmount=5, clearReward="reward"),
                                "vsBattlePoint_002": dict(id="vsBattlePoint_002", clearAmount=10, clearReward="reward")},
            "reward06_trophy": {"reward": dict(group1="none", itemId1="item11_0001201", ratio1min=100,
                                               ratio1max=100, count1min=7, count1max=7)},
        }
        self.service = SimpleNamespace(_player_id=lambda s: (s or {}).get("playerId"),
            _prepare_state=lambda p, pid: deepcopy(p), _failure=lambda api, msg: {"errorReason": msg},
            _resolve_country_rewards=lambda amounts, country: amounts,
            catalog=SimpleNamespace(load=lambda name: self.tables[name]))
        self.vs = Battles(self.service, atomic=self.atomic, discover=lambda: tuple(self.rows), clock=lambda: self.now)
        self.vs.rivals(self.rows["actor"], {}, rows=self.rows)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys=()):
        unit = SimpleNamespace(players={pid: deepcopy(self.rows.get(pid, {})) for pid in player_ids},
                               records={key: deepcopy(self.records[key]) for key in shared_keys})
        yield unit
        self.rows.update(unit.players)
        self.records.update(unit.records)

    def request(self, operation="operation_00000001", **changes):
        info = dict(battleType="VS_BATTLE", rivalId="rival", itemId="none", isTurfWar=False, isBot=False,
                    deckIndex=dict(attacker=0, defender=0), operationId=operation)
        info.update(changes)
        return {"battleInformation": info}

    def call(self, action, params=None, actor="actor"):
        return self.vs.call(EXECUTE, action, params or {}, {"playerId": actor})

    def test_native_settlement_costs_scores_logs_replay_and_retry(self):
        feed = self.call(self.vs.execute, self.request())
        self.assertNotIn("errorReason", feed)
        self.assertEqual(feed["log"]["winner"], "attacker")
        self.assertEqual(feed["result"]["points"], dict(attacker=5, defender=0))
        a, b = self.rows["actor"], self.rows["rival"]
        self.assertEqual(a["resources"]["gold"]["amount"], 9500)
        self.assertEqual(a["resources"]["food"]["amount"], 9950)
        self.assertEqual(feed["information"]["attacker"]["resources"], a["resources"])
        self.assertEqual(self.vs.record(a), dict(won=1, lost=0, dailyPoint=5, weeklyPoint=5))
        self.assertEqual(self.vs.record(b)["lost"], 1)
        log = self.call(self.vs.logs, {"force": "attacker"})
        bid = feed["log"]["battleId"]
        self.assertEqual(log["details"], {"0": int(bid)})
        self.assertEqual(log["logs"][bid]["rivalId"], "rival")
        self.assertEqual(self.call(self.vs.replay, {"battleId": int(bid)})["process"], feed["process"])
        before = deepcopy((self.rows, self.records))
        self.assertEqual(self.call(self.vs.execute, self.request())["process"], feed["process"])
        self.assertEqual((self.rows, self.records), before)
        self.assertIn("errorReason", self.call(self.vs.replay, {"battleId": int(bid)}, "outsider"))

    def test_retries_cannot_change_target_and_new_intent_requires_refresh(self):
        self.call(self.vs.execute, self.request())
        before = deepcopy(self.rows)
        for req in (self.request(rivalId="outsider"), self.request("operation_00000002")):
            self.assertIn("errorReason", self.call(self.vs.execute, req))
        self.assertEqual(self.rows, before)
        self.call(self.vs.rivals)
        self.assertNotIn("errorReason", self.call(self.vs.execute, self.request("operation_00000002")))

    def test_invalid_or_expired_requests_do_not_debit(self):
        self.rows["actor"]["resources"]["gold"]["amount"] = 499
        cases = (self.request(), self.request(operationId=""), self.request(isBot=True), self.request(rivalId="actor"),
                 self.request(deckIndex=dict(attacker=9, defender=0)), self.request(itemId="item08_unknown"))
        for req in cases:
            with self.subTest(req=req):
                before = deepcopy((self.rows, self.records))
                self.assertIn("errorReason", self.call(self.vs.execute, req))
                self.assertEqual((self.rows, self.records), before)
        self.now += 601
        self.assertIn("errorReason", self.call(self.vs.execute, self.request()))

    def test_defense_wins_ties_and_missing_slots_use_current_owned_deck(self):
        self.rows["actor"]["characters"] = deepcopy(self.rows["rival"]["characters"])
        self.rows["actor"]["decks"]["attack"]["0"]["ids"]["0"] = "empty"
        feed = self.call(self.vs.execute, self.request())
        self.assertEqual(feed["log"]["winner"], "defender")
        self.assertEqual(self.vs.record(self.rows["rival"])["weeklyPoint"], 5)
        self.assertEqual(self.rows["actor"]["resources"]["gold"]["amount"], 9600)

    def test_failure_after_mutation_rolls_back_both_players_and_sequence(self):
        original = self.vs.resolve
        def fail(player, other, index, rng):
            original(player, other, index, rng)
            player["resources"]["gold"]["amount"] = 1
            other["localVsV1"]["won"] = 999
            raise ValueError("injected failure")
        self.vs.resolve = fail
        before = deepcopy((self.rows, self.records))
        self.assertIn("errorReason", self.call(self.vs.execute, self.request()))
        self.assertEqual((self.rows, self.records), before)

    def test_same_tactic_in_two_slots_never_creates_negative_inventory(self):
        original = self.vs.resolve
        def two_uses(*args):
            feed = original(*args)
            feed["information"]["battle"]["usedTactics"]["attacker"] = {"1st": "tactic", "2nd": "tactic"}
            return feed
        self.vs.resolve = two_uses
        self.rows["actor"]["tactics"]["tactic"] = {"amount": 1}
        before = deepcopy((self.rows, self.records))
        self.assertIn("errorReason", self.call(self.vs.execute, self.request()))
        self.assertEqual((self.rows, self.records), before)

    def test_listing_does_not_initialize_unrelated_opponents_progress(self):
        before = deepcopy(self.rows["outsider"])
        self.call(self.vs.rivals)
        self.assertEqual(self.rows["outsider"], before)

    def test_undone_operations_cannot_charge_or_award_after_debug_restore(self):
        self.rows["actor"]["normalVsUndoneV1"] = {"operation_00000001": True, "claim_intent_00000001": True}
        before = deepcopy((self.rows, self.records))
        self.assertIn("errorReason", self.call(self.vs.execute, self.request()))
        self.assertIn("errorReason", self.call(self.vs.claim, dict(category="vsBattlePoint", operationId="claim_intent_00000001")))
        self.assertEqual((self.rows, self.records), before)

    def test_normal_vs_waits_for_legacy_deck_save_on_both_players(self):
        locks = {pid: RLock() for pid in self.rows}
        self.service._lock_for = locks.__getitem__
        for pid in ("actor", "rival"):
            with self.subTest(legacy_writer=pid):
                started, entered = Event(), Event()
                original = self.vs.atomic
                @contextmanager
                def observed(**kwargs):
                    entered.set()
                    with original(**kwargs) as unit:
                        yield unit
                self.vs.atomic = observed
                def request():
                    started.set()
                    self.call(self.vs.rivals)
                with locks[pid]:
                    worker = Thread(target=request)
                    worker.start()
                    self.assertTrue(started.wait(1))
                    self.assertFalse(entered.wait(.02))
                worker.join(2)
                self.assertFalse(worker.is_alive())
                self.assertTrue(entered.is_set())
                self.vs.atomic = original

    def test_original_trophy_grants_once_and_next_tier_stays_locked(self):
        self.call(self.vs.execute, self.request())
        args = dict(category="vsBattlePoint", id="vsBattlePoint_001", week="2026-11-23")
        self.assertEqual(self.call(self.vs.claim, args)["rewards"], {"item11_0001201": 7})
        before = deepcopy(self.rows)
        self.call(self.vs.claim, args)
        self.assertEqual(self.rows, before)
        self.assertEqual(self.rows["actor"]["souls"]["red"], 7)
        self.assertEqual(self.call(self.vs.progress)["vsBattlePoint"], dict(level=2, status="accept"))
        self.assertIn("errorReason", self.call(self.vs.claim, dict(args, id="vsBattlePoint_002")))
        self.now += 7 * 86400
        self.assertIn("errorReason", self.call(self.vs.claim, args))

    def test_trophy_grant_failure_is_atomic_and_retryable(self):
        self.call(self.vs.execute, self.request())
        args = dict(category="vsBattlePoint", id="vsBattlePoint_001", week="2026-11-23")
        before = deepcopy(self.rows)
        with patch("app.business.normal_vs.ItemDelivery.grant", side_effect=ValueError("capacity")):
            self.assertIn("errorReason", self.call(self.vs.claim, args))
        self.assertEqual(self.rows, before)
        self.assertNotIn("errorReason", self.call(self.vs.claim, args))

    def test_native_claim_intent_cannot_advance_next_ready_tier_on_retry(self):
        self.call(self.vs.execute, self.request())
        self.call(self.vs.rivals)
        self.call(self.vs.execute, self.request("operation_00000002"))
        args = dict(category="vsBattlePoint", operationId="claim_intent_00000001")
        first = self.call(self.vs.claim, args)
        self.assertEqual(first["progress"]["vsBattlePoint"], dict(level=2, status="complete"))
        before = deepcopy(self.rows)
        self.assertEqual(self.call(self.vs.claim, args), first)
        self.assertEqual(self.rows, before)
        self.assertEqual(self.call(self.vs.claim, dict(args, operationId="claim_intent_00000002"))["progress"]["vsBattlePoint"]["status"], "lock")

    def test_matching_omits_self_uncreated_and_empty_defense_without_fake_bots(self):
        self.rows["outsider"]["entity"]["created"] = False
        listing = self.call(self.vs.rivals)
        self.assertEqual(set(listing["rivals"]), {"rival"})
        self.assertEqual(listing["bots"], {})
        self.rows["rival"]["decks"]["defense"]["0"]["ids"] = {}
        self.assertEqual(self.call(self.vs.rivals)["rivals"], {})

    def test_sparse_defense_explicitly_clears_previous_rivals_preview_slots(self):
        self.rows["rival"]["decks"]["defense"]["0"]["ids"] = {"4": "1"}
        deck = self.call(self.vs.rivals)["rivals"]["rival"]["deck"]
        self.assertEqual(set(deck), {str(i) for i in range(5)})
        self.assertEqual(deck["0"], dict(baseId="empty", grade=1))
        self.assertEqual(deck["4"], dict(baseId="card", grade=1))

    def test_self_record_costs_and_country_totals_read_actual_settlement(self):
        self.call(self.vs.execute, self.request())
        record = self.call(self.vs.self_record)
        self.assertTrue(record["open"])
        self.assertEqual(record["verificationCode"], "")
        self.assertEqual(record["costs"]["0"]["gold"], 500)
        self.assertEqual(record["vsBattlePoint"]["status"], "complete")
        country = self.call(self.vs.country_record)
        self.assertEqual((country["won"], country["lost"]), (1, 1))

    def test_other_battle_types_and_turf_war_keep_existing_handlers(self):
        registry = Registry()
        registry.register(EXECUTE, lambda p, s: {"previous": True})
        self.vs.register(registry)
        for info in ({"battleType": "RAIDBOSS_BATTLE"}, {"battleType": "VS_BATTLE", "isTurfWar": True}):
            self.assertEqual(registry._handlers[EXECUTE]({"battleInformation": info}, {}), {"previous": True})

    def test_cost_level_boundary_uses_original_half_open_range(self):
        self.rows["actor"]["characters"]["1"]["level"] = 11
        self.assertEqual(self.vs.costs(self.rows["actor"], 0)["gold"], 600)
