from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime
from functools import partial
from random import Random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from threading import Barrier, Event, RLock, Thread

from app.business.combat_rules import Fighter, POSITIONS
from app.business.normal_vs import EXECUTE, SEQUENCE, TZ, NormalVs
from app.business.registry import Registry
from app.business.vs_kokugi import KOKUGI


def payment_row(*slots):
    return {f"{prefix}{slot}{suffix}": value for slot, item, amount in slots
            for prefix, suffix, value in (("itemId", "", item), ("count", "min", amount), ("count", "max", amount))}


def player(pid, strength=100):
    cards = {str(i): dict(baseId="card", grade=1, level=10, atk=strength, **{"def": strength, "int": strength}) for i in range(1, 6)}
    deck = dict(ids={str(i): str(i + 1) for i in range(5)}, equip={}, tactics={})
    return dict(entity=dict(created=True, playerId=pid, username=pid, country="country30", level=4),
                characters=cards, decks=dict(attack={"0": deepcopy(deck)}, defense={"0": deepcopy(deck)}),
                resources={k: dict(amount=10000, maxAmount=20000) for k in ("gold", "food", "wood", "iron")},
                souls={"red": 0}, tactics={}, actionPoints={})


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
        self.rows["rival"]["entity"]["country"] = "country31"
        self.records = {SEQUENCE: None, KOKUGI: None}
        self.now = datetime(2026, 11, 24, 12, tzinfo=TZ).timestamp()
        # Replay assertions compare whole responses; bind envelope time to the
        # same fixture clock as combat instead of racing a real second boundary.
        response_clock = patch("app.protocol.envelope._now", side_effect=lambda: float(int(self.now)))
        response_clock.start()
        self.addCleanup(response_clock.stop)
        self.tables = {
            "defines": {key: {"value": value} for key, value in {
                "critical_activate_ratio": 0, "critical_effect_ratio": 1.5,
                "skill_activate_up_max": 30, "skill_activate_down_max": 30,
                "skill_activate_min": 5, "skill_activate_max": 95,
                "equip_skill_activate_up_max": 30, "equip_skill_activate_down_max": 30,
                "equip_skill_activate_min": 5, "equip_skill_activate_max": 100,
                "soul_limit": 60000, "battle_point_bot": 2, "high_hierarchy_threshold_rel": 1.1,
                "low_hierarchy_threshold_rel": .9, "low_hierarchy_threshold_abs": -15}.items()},
            "commonEffect": {},
            "battleCost": {"cost": dict(category=1, index=1, range=[-1, 11], gold=100, food=10, wood=0, iron=0),
                           "cost2": dict(category=1, index=1, range=[11, -1], gold=200, food=20, wood=0, iron=0)},
            "country_setting": {"country30": {"attribute": "human", "neighboringCountries": ["country31"]},
                                "country31": {"attribute": "human", "neighboringCountries": ["country30"]},
                                "country47": {"attribute": "human", "neighboringCountries": []}},
            "vsBattle_trophy": {"vsBattlePoint_001": dict(id="vsBattlePoint_001", clearAmount=5, clearReward="reward"),
                                "vsBattlePoint_002": dict(id="vsBattlePoint_002", clearAmount=10, clearReward="reward")},
            "reward06_trophy": {"reward": dict(group1="none", itemId1="item11_0001201", ratio1min=100,
                                               ratio1max=100, count1min=7, count1max=7)},
            "reward02_battle": {
                "reward02_01_00004": payment_row((7, "item11_0000601", 5), (8, "item11_0000501", 9)),
                "reward02_02_00001_01": payment_row((9, "item11_0000101", 230), (10, "item11_0000101", 250)),
            },
        }
        self.service = SimpleNamespace(_player_id=lambda s: (s or {}).get("playerId"),
            _prepare_state=lambda p, pid: deepcopy(p), _failure=lambda api, msg: {"errorReason": msg},
            _resolve_country_rewards=lambda amounts, country: amounts,
            catalog=SimpleNamespace(load=lambda name: self.tables[name]))
        self.vs = Battles(self.service, atomic=self.atomic, discover=lambda: tuple(self.rows), clock=lambda: self.now,
                          local_bots=False)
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

    def win_battles(self, count):
        for i in range(count):
            if i:
                self.call(self.vs.rivals)
            self.call(self.vs.execute, self.request(f"operation_{i+1:08d}"))

    def test_official_attack_and_defense_point_tiers_use_record_points_not_card_strength(self):
        baseline = deepcopy((self.rows, self.records))
        today = "2026-11-24"
        for side, tiers in (("attacker", ((200,4),(100,3),(50,1))),
                            ("defender", ((200,6),(100,5),(50,3)))):
            for opponent_points, award in tiers:
                with self.subTest(side=side,opponent_points=opponent_points):
                    self.rows,self.records = deepcopy(baseline)
                    winner,loser = ("actor","rival") if side=="attacker" else ("rival","actor")
                    for pid,points in ((winner,100),(loser,opponent_points)):
                        self.vs.ledger(self.rows[pid]).update(days={today:points},winsByDay={today:0})
                    if side=="defender":
                        for card in self.rows["rival"]["characters"].values():card["def"]=1000
                    self.call(self.vs.rivals)
                    preview = self.call(self.vs.rivals)["rivals"]["rival"]
                    feed = self.call(self.vs.execute,self.request())
                    self.assertEqual(feed["log"]["winner"],side)
                    self.assertEqual(feed["result"]["points"][side],award)
                    self.assertEqual(self.vs.record(self.rows[winner])["dailyPoint"],100+award)
                    self.assertEqual(self.rows[winner]["localVsV1"]["winsByDay"][today],1)
                    if side=="attacker":self.assertEqual(preview["gainPoint"]["base"],award)

    def test_local_hierarchy_boundary_choice_is_exact_and_does_not_use_player_levels(self):
        a,d = self.rows["actor"],self.rows["rival"]
        a["entity"]["level"],d["entity"]["level"] = 1,9999
        for own,rival,expected in ((100,110,"near"),(100,111,"high"),(100,90,"near"),
                                   (100,85,"near"),(100,84,"low"),(0,0,"near"),(0,1,"high")):
            with self.subTest(own=own,rival=rival):
                self.vs.ledger(a)["days"]={"2026-11-24":own}
                self.vs.ledger(d)["days"]={"2026-11-24":rival}
                self.assertEqual(self.vs.hierarchy(a,d),expected)

    def test_matching_keeps_the_closest_neighbor_even_if_its_id_sorts_last(self):
        def scored(pid,points):
            row=player(pid);row["entity"]["country"]="country31"
            self.vs.ledger(row)["days"]={"2026-11-24":points}
            return row
        self.rows["actor"]["localVsV1"]["days"]={"2026-11-24":100}
        self.rows["rival"]=scored("rival",500)
        self.rows.update({f"a_{i}":scored(f"a_{i}",200+i) for i in range(8)})
        self.rows["z_nearest"]=scored("z_nearest",100)
        listing=self.call(self.vs.rivals)["rivals"]
        self.assertEqual(list(listing),["z_nearest",*[f"a_{i}" for i in range(7)]])
        self.assertNotIn("rival",listing)

    def test_native_settlement_costs_scores_logs_replay_and_retry(self):
        feed = self.call(self.vs.execute, self.request())
        self.assertNotIn("errorReason", feed)
        self.assertEqual(feed["log"]["winner"], "attacker")
        self.assertEqual(feed["result"]["points"], dict(attacker=3, defender=0))
        a, b = self.rows["actor"], self.rows["rival"]
        self.assertEqual(a["dailyMissionsV1"]["counts"], {"daily_mission_21": 1})
        self.assertNotIn("dailyMissionsV1", b)
        self.assertEqual(feed["result"]["payment"], {"item11_0000101": 230, "item11_0000501": 9, "item11_0000601": 5})
        self.assertEqual(a["resources"]["gold"]["amount"], 9730)
        self.assertEqual(a["entity"]["exp"], 9)
        self.assertNotIn("exp", b["entity"])
        self.assertEqual(a["resources"]["food"]["amount"], 9950)
        self.assertEqual(feed["information"]["attacker"]["resources"]["gold"]["amount"], 9500)
        self.assertEqual(self.vs.record(a), dict(won=1, lost=0, dailyPoint=3, weeklyPoint=3))
        self.assertEqual(self.vs.record(b)["lost"], 1)
        log = self.call(self.vs.logs, {"force": "attacker"})
        bid = feed["log"]["battleId"]
        self.assertEqual(log["details"], {"0": int(bid)})
        self.assertEqual(log["logs"][bid]["rivalId"], "rival")
        replay = self.call(self.vs.replay, {"battleId": int(bid)})
        self.assertEqual(replay["process"], feed["process"])
        self.assertEqual(replay["result"], feed["result"])
        before = deepcopy((self.rows, self.records))
        self.assertEqual(self.call(self.vs.execute, self.request()), feed)
        self.assertEqual((self.rows, self.records), before)
        self.assertIn("errorReason", self.call(self.vs.replay, {"battleId": int(bid)}, "outsider"))

    def setup_skill_growth(self):
        self.tables["skill"] = {"skill_a": dict(changeLevel=2, changeId="skill_b", levelUpType="fast"),
                                "skill_b": dict(changeLevel=3, changeId="none", levelUpType="fast")}
        self.tables["skillLevel"] = {"2": {"fast": 10}}
        self.rows["actor"]["characters"]["3"]["skills"] = {
            "0": dict(id="skill_a", learning=1, level=1, exp=8),
            "1": dict(id="skill_a", learning=1, level=1, exp=2),
            "2": dict(id="skill_a", learning=2, level=1, exp=0),
        }

    def test_loss_grows_learned_skills_without_victory_payment(self):
        self.setup_skill_growth()
        for card in self.rows["rival"]["characters"].values():
            card["def"] = 300
        feed = self.call(self.vs.execute, self.request())
        result = feed["result"]
        self.assertEqual(result["points"], dict(attacker=0, defender=5))
        self.assertEqual(result["record"]["consecutiveWin"]["value"], 0)
        self.assertEqual(result["payment"], {})
        self.assertEqual(list(result["skill"]), list(POSITIONS))
        self.assertEqual(result["skill"]["3rd"], {
            "1": dict(prevRatio=80, afterRatio=30, levelUpCount=1, changeId="skill_b"),
            "2": dict(prevRatio=20, afterRatio=70, levelUpCount=0, changeId="none"),
        })
        actor = self.rows["actor"]
        self.assertEqual(actor["resources"]["gold"]["amount"], 9500)
        self.assertNotIn("exp", actor["entity"])
        self.assertEqual(actor["characters"]["3"]["skills"]["0"], dict(id="skill_b", learning=1, level=1, exp=3))
        self.assertEqual(actor["characters"]["3"]["skills"]["2"]["exp"], 0)

    def test_concurrent_replay_and_new_operation_award_the_match_only_once(self):
        self.setup_skill_growth()
        locks = {pid: RLock() for pid in self.rows}
        self.service._lock_for = locks.__getitem__
        barrier = Barrier(3)
        responses = {}

        def execute(number, operation):
            barrier.wait(timeout=3)
            responses[number] = self.call(self.vs.execute, self.request(operation))

        operations = ["operation_00000001", "operation_00000001", "operation_00000002"]
        threads = [Thread(target=execute, args=(n, operation)) for n, operation in enumerate(operations)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(4)
            self.assertFalse(thread.is_alive())
        self.assertEqual(len(responses), 3)
        self.assertEqual(responses[0], responses[1])
        accepted = [feed for feed in responses.values() if "log" in feed]
        self.assertTrue(accepted)
        self.assertEqual({feed["log"]["battleId"] for feed in accepted}, {"1"})
        self.assertEqual(sum(feed.get("recoverable", False) for feed in responses.values()), 3 - len(accepted))
        actor = self.rows["actor"]
        self.assertEqual(actor["resources"]["gold"]["amount"], 9730)
        self.assertEqual(actor["entity"]["exp"], 9)
        self.assertEqual(actor["characters"]["3"]["skills"]["0"]["exp"], 3)
        self.assertEqual(self.vs.record(actor)["won"], 1)

    def test_bad_skill_growth_rolls_back_debit_and_reward_and_can_retry(self):
        self.setup_skill_growth()
        growth = self.tables["skillLevel"].pop("2")
        before = deepcopy((self.rows, self.records))
        self.assertIn("errorReason", self.call(self.vs.execute, self.request()))
        self.assertEqual((self.rows, self.records), before)
        self.tables["skillLevel"]["2"] = growth
        self.assertIn("log", self.call(self.vs.execute, self.request()))

    def test_settlement_reads_country_kokugi_and_replay_keeps_the_used_effects(self):
        code, effect = "kokugi_01010_01", "effect_30004_01"
        self.tables["kokugi"] = {code: dict(type="battle", battleType=[1, 2], valid="TRUE",
            param=effect, levelUpType="normal", maxLevel=1, lv1=10)}
        self.tables["kokugiLevel"] = {"1": {"normal": 60}}
        self.tables["commonEffect"][effect] = dict(id=effect, rule="kokugi", activateRatio=100, timing="battle",
            category="both", multiple=True, conditionType="normal", sign="none", effect1Target="self",
            effect1Action="paramUpRatio", effect1ValueA="attack", effect1ValueB="refValue")
        self.records[KOKUGI] = dict(start=int(self.now) - 1, end=int(self.now) + 1, countries={
            "country31": dict(levelRate=1, kokugiPoint={code: 60})})
        request = self.request(kokugiPoint={code: 1000}, levelRate=0.01)
        feed = self.call(self.vs.execute, request)
        owners = [event["value"]["owner"] for event in feed["process"].values()
                  if event["event"] == "execCommonEffect"]
        self.assertEqual(owners, [{"defender": {"0": order}} for order in POSITIONS])
        self.assertEqual(feed["information"]["defender"]["characters"]["1st"]["work"]["atk"], 110)
        self.now += 2
        before = deepcopy((self.rows, self.records))
        self.assertEqual(self.call(self.vs.execute, request)["result"], feed["result"])
        self.assertEqual(self.call(self.vs.execute, request)["process"], feed["process"])
        self.assertEqual((self.rows, self.records), before)

    def test_legacy_receipt_is_replayed_without_backfilling_rewards(self):
        feed = self.call(self.vs.execute, self.request())
        ledger = self.rows["actor"]["localVsV1"]
        saved = ledger["receipts"]["operation_00000001"]["feed"]
        saved["result"].update(payment={}, skill={})
        self.tables.pop("reward02_battle")
        before = deepcopy((self.rows, self.records))
        replay = self.call(self.vs.execute, self.request())
        self.assertEqual(replay["log"], feed["log"])
        self.assertEqual(replay["result"]["payment"], {})
        self.assertEqual((self.rows, self.records), before)

    def test_activated_reward_effects_apply_only_to_initiator_and_gold_respects_capacity(self):
        self.setup_skill_growth()
        self.rows["actor"]["resources"]["gold"]["maxAmount"] = 9800
        formation = self.vs.formation

        def equipped(*args, **kwargs):
            fighters, cards = formation(*args, **kwargs)
            fighters[0].skills = [(dict(id="reward_skill", type="battle", battleType=[1], timing="battle",
                ratio=100, minActivateRatio=100, maxActivateRatio=100,
                _description="报酬所获得的「技能经验值」增加50%。\n报酬所获得的「金钱」增加100%。"), 1)]
            return fighters, cards

        with patch.object(self.vs, "formation", side_effect=equipped), patch(
                "app.business.vs_combat.VsCombat.chance", return_value=100):
            feed = self.call(self.vs.execute, self.request())
        self.assertEqual(feed["result"]["payment"], {"item11_0000101": 300, "item11_0000501": 9, "item11_0000601": 7})
        self.assertEqual(self.rows["actor"]["resources"]["gold"]["amount"], 9800)
        self.assertEqual(self.rows["actor"]["characters"]["3"]["skills"]["0"]["exp"], 5)

    def test_unimplemented_skill_rejects_before_debit_receipt_or_matching_consumption(self):
        formation = self.vs.formation
        for text in ("不存在的效果。",
                     "※尚未支持的条件时发动。\n自身的攻击上升10%。"):
            with self.subTest(text=text):
                def equipped(*args, **kwargs):
                    fighters, cards = formation(*args, **kwargs)
                    fighters[0].skills = [(dict(id="unsupported", type="battle", battleType=[1],
                        timing="round", multiple=True, ratio=100, conditionType="normal", sign="none",
                        _equipment=text.startswith("※"), _description=text), 1)]
                    return fighters, cards
                before = deepcopy((self.rows, self.records))
                with patch.object(self.vs, "formation", side_effect=equipped):
                    self.assertIn("unimplemented VS skill rules", self.call(self.vs.execute, self.request())["errorReason"])
                self.assertEqual((self.rows, self.records), before)

    def test_unimplemented_tactic_rejects_without_debit_or_inventory_consumption(self):
        formation = self.vs.formation
        def equipped(*args, **kwargs):
            fighters, cards = formation(*args, **kwargs)
            fighters[0].tactics = dict(id="card_unknown", timing="battle", battleType=[1],
                activateRatio=100, conditionType="normal", sign="none", condition1B="none",
                effect1Target="self", effect1Action="unknown")
            return fighters, cards
        self.rows["actor"]["tactics"]["card_unknown"] = dict(amount=2)
        before = deepcopy((self.rows, self.records))
        with patch.object(self.vs, "formation", side_effect=equipped):
            self.assertIn("unsupported_action", self.call(self.vs.execute, self.request())["errorReason"])
        self.assertEqual((self.rows, self.records), before)

    def test_shared_defense_tactic_affects_five_rounds_but_consumes_one_book_once(self):
        formation = self.vs.formation
        code = "shared_defense_book"
        self.rows["rival"]["tactics"][code] = dict(amount=1)
        def equipped(owner, *args, **kwargs):
            fighters, cards = formation(owner, *args, **kwargs)
            if owner["entity"]["playerId"] == "rival":
                for f in fighters:
                    f.tactics = dict(id=code, timing="round", battleType=[1], activateRatio=100,
                        multiple=True, conditionType="normal", sign="none", condition1B="none",
                        effect1Target="self", effect1Action="paramUpRatio", effect1ValueA="defense", effect1ValueB=150)
            return fighters,cards
        with patch.object(self.vs,"formation",side_effect=equipped):
            request = self.request()
            feed = self.call(self.vs.execute,request)
            self.assertNotIn("errorReason",feed)
            self.assertEqual(feed["log"]["winner"],"defender")
            self.assertEqual(len(feed["information"]["battle"]["usedTactics"]["defender"]),5)
            self.assertEqual(self.rows["rival"]["tactics"][code]["amount"],0)
            before = deepcopy((self.rows,self.records))
            self.assertEqual(self.call(self.vs.execute,request),feed)
            self.assertEqual((self.rows,self.records),before)

    def test_retries_cannot_change_target_and_new_intent_requires_refresh(self):
        self.call(self.vs.execute, self.request())
        before = deepcopy(self.rows)
        self.assertIn("errorReason", self.call(self.vs.execute, self.request(rivalId="outsider")))
        refused = self.call(self.vs.execute, self.request("operation_00000002"))
        self.assertTrue(refused["recoverable"])
        self.assertNotIn("errorReason", refused)
        self.assertEqual(self.rows, before)
        self.call(self.vs.rivals)
        self.assertNotIn("errorReason", self.call(self.vs.execute, self.request("operation_00000002")))

    def test_history_translates_battle_outcome_for_each_viewer_without_changing_replay(self):
        self.rows["actor"]["decks"]["attack"]["0"]["ids"]["0"] = "empty"
        self.rows["rival"]["decks"]["defense"]["0"]["ids"]["0"] = "empty"
        self.rows["rival"]["characters"]["2"]["def"] = 10000
        feed = self.call(self.vs.execute, self.request())
        bid = feed["log"]["battleId"]
        before = deepcopy((self.rows, self.records))
        for actor, force, kind, expected in (("actor", "attacker", "attack", ["", "lose", "win", "win", "win"]),
                                             ("rival", "defender", "defense", ["", "win", "lose", "lose", "lose"])):
            log = self.call(self.vs.logs, {"force": force}, actor)["logs"][bid]
            self.assertEqual(log["type"], kind)
            self.assertEqual(log["winner"], "attacker")
            self.assertEqual(log["date"], "2026/11/24 12:00")
            self.assertEqual([log["decision"][p] for p in POSITIONS], expected)
        self.assertEqual(self.call(self.vs.logs, {"force": "defender"})["logs"], {})
        self.assertEqual(self.call(self.vs.replay, {"battleId": int(bid)}), feed)
        self.assertEqual((self.rows, self.records), before)

    def test_robot_history_translates_current_and_legacy_names_without_rewriting_receipts(self):
        bot = next(iter(self.enable_bots()))
        feed = self.call(self.vs.execute, self.request(rivalId=bot, isBot=True))
        bid = feed["log"]["battleId"]
        self.assertEqual(feed["log"]["botNameKey"], "CARD_NAME")
        for legacy in (False, True):
            if legacy:
                del self.rows["actor"]["localVsV1"]["battles"][bid]["log"]["botNameKey"]
            before = deepcopy((self.rows, self.records))
            log = self.call(self.vs.logs, {"force": "attacker"})["logs"][bid]
            self.assertTrue(log["isBot"])
            self.assertEqual(log["rival"], "CARD_NAME")
            self.assertEqual((self.rows, self.records), before)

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
        self.assertEqual(self.call(self.vs.execute, self.request())["errorCode"], "vs_match_refresh_required")

    def test_defense_wins_ties_and_missing_slots_use_current_owned_deck(self):
        self.rows["actor"]["characters"] = deepcopy(self.rows["rival"]["characters"])
        self.rows["actor"]["decks"]["attack"]["0"]["ids"]["0"] = "empty"
        feed = self.call(self.vs.execute, self.request())
        self.assertEqual(feed["log"]["winner"], "defender")
        self.assertEqual(self.vs.record(self.rows["rival"])["weeklyPoint"], 5)
        self.assertEqual(self.rows["actor"]["resources"]["gold"]["amount"], 9600)

    def test_failure_after_mutation_rolls_back_both_players_and_sequence(self):
        original = self.vs.resolve
        def fail(player, other, *args):
            original(player, other, *args)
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
        self.win_battles(2)  # Two nearby wins reach the original five-point target.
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
        self.win_battles(2)
        args = dict(category="vsBattlePoint", id="vsBattlePoint_001", week="2026-11-23")
        before = deepcopy(self.rows)
        with patch("app.business.normal_vs.ItemDelivery.grant", side_effect=ValueError("capacity")):
            self.assertIn("errorReason", self.call(self.vs.claim, args))
        self.assertEqual(self.rows, before)
        self.assertNotIn("errorReason", self.call(self.vs.claim, args))

    def test_native_claim_intent_cannot_advance_next_ready_tier_on_retry(self):
        self.win_battles(4)  # Twelve points make both original target tiers ready.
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

    def test_only_neighbors_match_and_forged_same_or_distant_country_intents_do_not_debit(self):
        self.rows["far"] = player("far")
        self.rows["far"]["entity"]["country"] = "country47"
        self.assertEqual(set(self.call(self.vs.rivals)["rivals"]), {"rival"})
        for pid in ("outsider", "far"):
            self.rows["actor"]["localVsV1"]["matching"][pid] = dict(expires=self.now + 600)
            before = deepcopy((self.rows, self.records))
            result = self.call(self.vs.execute, self.request(rivalId=pid))
            self.assertEqual(result["errorCode"], "vs_match_refresh_required")
            self.assertNotIn("errorReason", result)
            self.assertEqual((self.rows, self.records), before)

    def test_country_change_after_matching_is_checked_again_at_settlement(self):
        self.rows["rival"]["entity"]["country"] = "country30"
        before = deepcopy((self.rows, self.records))
        self.assertEqual(self.call(self.vs.execute, self.request())["errorCode"], "vs_match_refresh_required")
        self.assertEqual((self.rows, self.records), before)

    def enable_bots(self):
        self.vs.local_bots = True
        self.tables["item01"] = {"card": dict(parameterId="card", nameId="CARD_NAME")}
        self.tables["item01Message.json"] = {"CARD_NAME": dict(tw="守将")}
        return self.call(self.vs.rivals)["bots"]

    def test_local_bots_fill_three_opponents_with_frozen_neighbor_decks_and_native_name_keys(self):
        bots = self.enable_bots()
        self.assertEqual(len(bots), 2)  # One real neighbor plus two robots.
        for pid, preview in bots.items():
            self.assertLess(preview["level"], 0)  # AdversaryData.IsBot.
            self.assertEqual(preview["country"], "country31")
            self.assertEqual(preview["username"], "CARD_NAME")
            snapshot = self.rows["actor"]["localVsV1"]["matching"][pid]["bot"]
            self.assertEqual(len(snapshot["characters"]), 5)
            self.assertNotIn(pid, self.rows)
        snapshot = deepcopy(self.rows["actor"]["localVsV1"]["matching"])
        self.rows["actor"]["characters"]["1"]["atk"] = 99999
        self.assertEqual(self.rows["actor"]["localVsV1"]["matching"], snapshot)

    def test_robot_battle_commits_only_actor_once_and_replay_keeps_bot_identity(self):
        bot = next(iter(self.enable_bots()))
        original_ids, other = set(self.rows), deepcopy(self.rows["rival"])
        args = self.request(rivalId=bot, isBot=True)
        feed = self.call(self.vs.execute, args)
        self.assertTrue(feed["log"]["isBot"])
        self.assertEqual(feed["log"]["winner"], "attacker")
        self.assertEqual(self.rows["actor"]["resources"]["gold"]["amount"], 9730)
        self.assertEqual(set(self.rows), original_ids)
        self.assertEqual(self.rows["rival"], other)
        before = deepcopy((self.rows, self.records))
        self.assertEqual(self.call(self.vs.execute, args), feed)
        self.assertEqual((self.rows, self.records), before)
        self.assertIn("errorReason", self.call(self.vs.execute, self.request(rivalId=bot, isBot=False)))
        self.assertEqual((self.rows, self.records), before)
        logs = self.call(self.vs.logs, dict(force="attacker"))
        self.assertTrue(logs["logs"][feed["log"]["battleId"]]["isBot"])
        self.assertEqual(feed["result"]["points"]["attacker"], 2)
        self.assertEqual(self.ranking()["myRecord"]["score"], 2)
        self.assertEqual(self.vs.record(self.rows["actor"])["won"],1)

    def test_country_rank_bonus_points_use_the_opponents_actual_office(self):
        self.tables["countryRank"] = {"countryRank_001": {"vsBonusPoint": 4}}
        self.rows["rival"]["countryRankId"] = "countryRank_001"
        preview = self.call(self.vs.rivals)["rivals"]["rival"]
        self.assertEqual(preview["countryRank"], "countryRank_001")
        self.assertEqual(preview["gainPoint"]["countryRankBonus"], 4)
        feed = self.call(self.vs.execute, self.request())
        self.assertEqual(feed["result"]["points"]["attacker"], preview["gainPoint"]["base"] + 4)
        self.assertEqual(self.ranking()["myRecord"]["score"], feed["result"]["points"]["attacker"])

    def test_cloud_mode_does_not_offer_or_accept_local_robot_snapshots(self):
        bot = next(iter(self.enable_bots()))
        self.vs.local_bots = False
        before = deepcopy((self.rows, self.records))
        self.assertIn("errorReason", self.call(self.vs.execute, self.request(rivalId=bot, isBot=True)))
        self.assertEqual((self.rows, self.records), before)
        self.assertEqual(self.call(self.vs.rivals)["bots"], {})
        for role, expected in (("cloud", False), ("local-test", True)):
            with patch("app.business.normal_vs.environment.identity", return_value={"environment": role}):
                self.assertEqual(Battles(self.service).local_bots, expected)

    def test_robot_failure_after_mutation_rolls_back_actor_and_sequence(self):
        bot = next(iter(self.enable_bots()))
        def fail(player, other, *args):
            player["resources"]["gold"]["amount"] = 0
            raise ValueError("injected robot failure")
        self.vs.resolve = fail
        before = deepcopy((self.rows, self.records))
        self.assertIn("errorReason", self.call(self.vs.execute, self.request(rivalId=bot, isBot=True)))
        self.assertEqual((self.rows, self.records), before)

    def ranking(self, *, daily=False, national=False, **params):
        api = "ranking/" + ("getRankingOfCountriesInBattle" if national else
                            "getDailyRankersInBattle" if daily else "getRankersInBattle")
        return self.vs.call(api, partial(self.vs.ranking, daily=daily, national=national),
                            dict(term="current", startIndex=0, endIndex=49) | params, {"playerId": "actor"})

    def test_personal_ranking_uses_record_points_same_country_daily_weekly_and_previous(self):
        self.rows["actor"]["localVsV1"]["days"] = {"2026-11-24": 10, "2026-11-23": 5, "2026-11-22": 20}
        self.rows["actor"]["localVsV1"]["winsByDay"] = {"2026-11-24": 1,"2026-11-23": 1,"2026-11-22": 4}
        self.rows["outsider"]["localVsV1"] = {"days": {"2026-11-24": 15},"winsByDay":{"2026-11-24":9}}
        self.rows["rival"]["localVsV1"] = {"days": {"2026-11-24": 5000}}
        self.rows["actor"]["raidBossPoint"] = 999999
        before = deepcopy(self.rows["rival"])
        weekly = self.ranking()
        self.assertEqual(weekly["entries"], 2)
        self.assertEqual(weekly["myRecord"]["score"], 15)
        self.assertEqual(weekly["myRecord"]["rank"], 1)
        self.assertEqual(weekly["rankers"]["1"]["rank"],1)  # Same points tie despite different win counts.
        self.assertEqual(self.ranking(daily=True)["myRecord"]["score"], 10)
        previous = self.ranking(term="last")
        self.assertEqual(previous["myRecord"]["score"], 20)
        self.assertEqual(self.rows["rival"], before)

    def test_ranking_pagination_and_invalid_parameters(self):
        self.rows["actor"]["localVsV1"]["days"] = {"2026-11-24": 5}
        self.rows["outsider"]["localVsV1"] = {"days": {"2026-11-24": 10}}
        page = self.ranking(startIndex=0, endIndex=0)
        self.assertEqual(page["entries"], 2)
        self.assertEqual(len(page["rankers"]), 1)
        self.assertEqual(page["myRecord"]["rank"], 2)
        for params in (dict(term="bad"), dict(startIndex=-1), dict(endIndex=100)):
            self.assertIn("errorReason", self.ranking(**params))

    def country_feed(self, battle_id, winner="attacker", *, timestamp=None, bot=False):
        return dict(log=dict(battleId=str(battle_id),time=str(int(self.now if timestamp is None else timestamp)),
            attackerId="actor",defenderId="local-vs-bot-1" if bot else "rival",isBot=bot,
            attackerCountryId="country30",defenderCountryId="country31",winner=winner))

    def test_country_ranking_uses_dated_battles_not_cumulative_counters(self):
        self.rows["actor"]["localVsV1"].update(won=999,lost=0,
            battles={str(i):self.country_feed(i,"defender" if i==4 else "attacker") for i in range(1,5)})
        self.rows["rival"]["localVsV1"] = dict(won=999, lost=0, days={})
        ranking = self.ranking(national=True)
        self.assertEqual(ranking["countries"]["0"]["countryId"], "country30")
        self.assertEqual(ranking["myRecord"]["score"], .75)
        self.assertEqual(ranking["countries"]["1"]["score"], .25)
        self.assertEqual(self.ranking(national=True, term="last")["countries"], {})

    def test_country_daily_boundary_excludes_previous_day_and_future_results(self):
        start=datetime.fromtimestamp(self.now,TZ).replace(hour=0,minute=0,second=0).timestamp()
        self.rows["actor"]["localVsV1"]["battles"]={str(i):self.country_feed(i,winner,timestamp=stamp)
            for i,stamp,winner in ((1,start-1,"attacker"),(2,start,"attacker"),
                                   (3,self.now+1,"defender"),(4,start+86401,"defender"))}
        today=self.call(self.vs.country_record)
        self.assertEqual((today["won"],today["lost"]),(1,0))
        self.now+=86400
        tomorrow=self.call(self.vs.country_record)
        self.assertEqual((tomorrow["won"],tomorrow["lost"]),(0,1))
        self.assertEqual(self.rows["actor"]["localVsV1"].get("won",0),0)

    def test_country_receipts_survive_history_cap_and_duplicate_defense_copies(self):
        feeds={str(i):self.country_feed(i,"defender" if i==61 else "attacker") for i in range(1,62)}
        self.rows["actor"]["localVsV1"].update(receipts={"op_"+k:dict(feed=v) for k,v in feeds.items()},
            battles={k:v for k,v in feeds.items() if int(k)>11})
        self.rows["rival"]["localVsV1"]={"battles":deepcopy(feeds)}
        before=deepcopy(self.rows)
        result=self.call(self.vs.country_record)
        self.assertEqual((result["won"],result["lost"]),(60,1))
        neighbor=result["neighboring"]["0"]
        self.assertEqual((neighbor["won"],neighbor["lost"]),(1,60))
        self.assertEqual(result["score"],60/61)
        self.assertEqual(self.rows,before)

    def test_country_uses_battle_time_country_and_rejects_conflicting_copies(self):
        feed=self.country_feed(1)
        self.rows["actor"]["localVsV1"]["receipts"]={"op":dict(feed=feed)}
        self.rows["actor"]["entity"]["country"]="country47"
        ranking=self.ranking(national=True)
        self.assertEqual(ranking["countries"]["0"]["countryId"],"country30")
        self.assertEqual(ranking["myRecord"]["score"],0)
        bad=deepcopy(feed);bad["log"]["winner"]="defender"
        self.rows["rival"]["localVsV1"]={"battles":{"1":bad}}
        before=deepcopy(self.rows)
        self.assertIn("conflicting",self.ranking(national=True)["errorReason"])
        self.assertEqual(self.rows,before)

    def test_country_local_bot_has_no_fabricated_defender_national_record(self):
        current=self.country_feed(1,bot=True)
        legacy=self.country_feed(2,bot=True);legacy["log"]["isBot"]=False
        self.rows["actor"]["localVsV1"]["battles"]={"1":current,"2":legacy}
        record=self.call(self.vs.country_record)
        self.assertEqual((record["won"],record["lost"]),(2,0))
        self.assertEqual((record["neighboring"]["0"]["won"],record["neighboring"]["0"]["lost"]),(0,0))

    def test_self_record_costs_and_country_totals_read_actual_settlement(self):
        self.call(self.vs.execute, self.request())
        record = self.call(self.vs.self_record)
        self.assertTrue(record["open"])
        self.assertEqual(record["verificationCode"], "")
        self.assertEqual(record["costs"]["0"]["gold"], 500)
        self.assertEqual(record["vsBattlePoint"]["status"], "accept")
        country = self.call(self.vs.country_record)
        self.assertEqual((country["won"], country["lost"]), (1, 0))

    def test_other_battle_types_and_turf_war_keep_existing_handlers(self):
        registry = Registry()
        registry.register(EXECUTE, lambda p, s: {"previous": True})
        self.vs.register(registry)
        for info in ({"battleType": "RAIDBOSS_BATTLE"}, {"battleType": "VS_BATTLE", "isTurfWar": True}):
            self.assertEqual(registry._handlers[EXECUTE]({"battleInformation": info}, {}), {"previous": True})

    def test_cost_level_boundary_uses_original_half_open_range(self):
        self.rows["actor"]["characters"]["1"]["level"] = 11
        self.assertEqual(self.vs.costs(self.rows["actor"], 0)["gold"], 600)
