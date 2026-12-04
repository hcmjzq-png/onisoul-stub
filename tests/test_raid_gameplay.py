from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app.business.raid_battles import RaidBattles, RANK_KEY, STARTER, EXECUTE, RAID
from app.business.registry import Registry


ROW = dict(id=STARTER, name="boss_name", minHp=100, maxHp=10000, limitTime=7200,
           paramUpType="normal", paymentType="fast", levelUpType="slow",
           costBp=20, costBpFriend=10, punishPoint=[300, 30000], losePoint=[60, 6000],
           punishSoul=[150, 200], loseSoul=[150, 200],
           punishPointOwnerRatio=1, punishPointFriendRatio=.3,
           losePointOwnerRatio=1, losePointFriendRatio=.5,
           punishSoulOwnerRatio=1, punishSoulFriendRatio=1,
           loseSoulOwnerRatio=1, loseSoulFriendRatio=1)


def player(pid):
    return dict(entity=dict(created=True, playerId=pid, username=pid, country="30"),
        resources={"gold": dict(amount=0, maxAmount=100000)},
        souls={"purple": 0}, tactics={}, friends={}, characters={"1": {"baseId": "card"}},
        decks={"avatar": {"id": "1", "grade": 1}},
        actionPoints={k: dict(point=100, maxPoint=100, confirmTime=0)
                      for k in ("battlePoint", "politicPoint", "missionPoint")})


def request(owner, index):
    return {"battleInformation": {"battleType": RAID, "entry": {"owner": owner, "index": index},
                                 "deckIndex": {"attacker": 0, "defender": 0}}}


class Raids(RaidBattles):
    damage = 40

    def formation(self, player):
        return [], {}

    def definition(self, table, code):
        if table == "raidBossLevel":
            level = int(code)
            return dict(id=level, param_normal=level, payment_fast=level, param_d=level,
                        up_slow=1, down_slow=3)
        return dict(ROW, id=code)

    def resolve(self, player, current, row, now, rng):
        left = max(0, current["hp"] - self.damage)
        return {"log": {"time": str(now), "defenderId": row["id"], "attackerName": player["entity"]["username"],
                        "winner": "attacker" if left == 0 else "defender"},
                "information": {"defender": {"initHp": current["hp"], "hp": left},
                                "battle": {"usedTactics": {"attacker": {}}}},
                "result": {"payment": {}}}, left

    def trophy_rules(self):
        return [dict(id=f"raidBossPoint_{i:03}", clearAmount=n, clearReward=str(i))
                for i, n in enumerate((300, 500), 1)]


class RaidGameplayTests(TestCase):
    def setUp(self):
        self.rows = {pid: player(pid) for pid in ("owner", "friend", "outsider")}
        self.records = {RANK_KEY: None}
        self.service = SimpleNamespace(_player_id=lambda s: (s or {}).get("playerId"),
            _prepare_state=lambda p, pid: deepcopy(p),
            catalog=SimpleNamespace(load=lambda name: {"soul_limit": {"value": 60000}} if name == "defines" else {}),
            _failure=lambda api, message, **kw: {"errorReason": message, **kw.get("payload", {})})
        self.raid = Raids(self.service, clock=lambda: 1800000000, atomic=self.atomic)
        self.raid.spawn(self.rows["owner"])

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        unit = SimpleNamespace(players={pid: deepcopy(self.rows[pid]) for pid in player_ids},
                               records={key: deepcopy(self.records.get(key)) for key in shared_keys})
        yield unit
        self.rows.update(unit.players)
        self.records.update(unit.records)

    def call(self, action, params, pid="owner"):
        return self.raid.call(EXECUTE, action, params, {"playerId": pid})

    def test_loss_and_win_persist_damage_debit_awards_and_retry(self):
        first = self.call(self.raid.execute, request("owner", 1))
        self.assertNotIn("errorReason", first)
        p = self.rows["owner"]
        self.assertEqual(p["actionPoints"]["battlePoint"]["point"], 80)
        self.assertEqual(p["souls"]["purple"], 150)
        self.assertEqual(p["raidBossPoint"], 60)
        self.assertEqual(p["localRaidV1"]["encounters"][STARTER]["hp"], 60)
        saved = deepcopy(self.rows)
        self.assertEqual(self.call(self.raid.execute, request("owner", 1)), first)
        self.assertEqual(self.rows, saved)
        self.raid.damage = 100
        self.call(self.raid.execute, request("owner", 2))
        p = self.rows["owner"]
        self.assertEqual(p["raidBossPoint"], 360)
        self.assertEqual(p["localRaidV1"]["records"]["totalWin"], 1)
        self.assertEqual(p["localRaidV1"]["records"]["consecutiveWin"], 1)
        self.assertEqual(p["localRaidV1"]["encounters"][STARTER]["participants"]["owner"]["attackCount"], 2)
        self.assertEqual(p["localRaidV1"]["encounters"][STARTER]["participants"]["owner"]["totalDamage"], 100)
        self.assertEqual(self.records[RANK_KEY]["players"]["owner"]["score"], 360)
        self.call(self.raid.remove, {"ownerId": "owner", "index": 3})
        ledger = self.rows["owner"]["localRaidV1"]
        self.assertEqual(ledger["encounters"], {})
        self.assertNotIn("activeBoss", ledger)
        self.assertEqual(ledger["defeated"][STARTER], 1)
        saved = deepcopy(self.rows)
        self.call(self.raid.remove, {"ownerId": "owner", "index": 3})
        self.assertEqual(self.rows, saved)

    def test_empty_list_does_not_create_encounter_or_consume_index(self):
        p = self.rows["outsider"]
        ledger = self.raid.ledger(p)
        before = deepcopy(ledger)
        for _ in range(2):
            result = self.raid.entries(p, {})
            self.assertEqual(result["player"], {})
            self.assertEqual(result["friend"], {})
        self.assertEqual(ledger, before)

    def test_expired_confirmation_clears_without_respawn_and_keeps_friends(self):
        p = self.rows["owner"]
        p["localRaidV1"]["encounters"][STARTER]["limitDate"] = 1
        self.rows["owner"]["friends"] = {"friend": {}}
        self.rows["friend"]["friends"] = {"owner": {}}
        self.raid.spawn(self.rows["friend"])
        self.rows["friend"]["localRaidV1"]["encounters"][STARTER]["rescue"] = True
        before = deepcopy(p)
        self.assertEqual(self.raid.entries(p, {})["player"]["raidBossInfo"]["status"], "escape")
        self.raid.remove(p, {"ownerId": "owner", "index": 1})
        for _ in range(2):
            result = self.raid.entries(p, {}, rows=self.rows)
            self.assertEqual(result["player"], {})
            self.assertIn("friend", result["friend"])
        self.assertEqual(p["localRaidV1"]["nextIndex"], before["localRaidV1"]["nextIndex"])
        self.assertEqual(p["actionPoints"], before["actionPoints"])
        self.assertNotIn("defeated", p["localRaidV1"])

    def test_live_encounter_cannot_be_cleared(self):
        before = deepcopy(self.rows)
        self.assertIn("errorReason", self.call(self.raid.remove, {"ownerId": "owner", "index": 1}))
        self.assertEqual(self.rows, before)

    def test_legacy_current_migrates_once_and_stays_empty_after_confirmation(self):
        p = self.rows["outsider"]
        p["localRaidV1"] = dict(nextIndex=8, receipts={},
                               current=dict(index=7, hp=75, limitDate=1))
        first = self.raid.entries(p, {})["player"]
        self.assertEqual(first["entry"], {"owner": "outsider", "index": 7})
        self.assertEqual(first["raidBossInfo"]["status"], "escape")
        self.assertNotIn("current", p["localRaidV1"])
        self.raid.remove(p, {"entry": first["entry"]})
        self.assertEqual(self.raid.entries(p, {})["player"], {})
        self.assertEqual(p["localRaidV1"]["nextIndex"], 8)

    def test_rescue_authorization_request_cost_and_single_shared_hp(self):
        self.rows["owner"]["friends"] = {"friend": {}}
        self.rows["friend"]["friends"] = {"owner": {}}
        before = deepcopy(self.rows)
        self.assertIn("errorReason", self.call(self.raid.execute, request("owner", 1), "outsider"))
        self.assertIn("errorReason", self.call(self.raid.execute, request("owner", 1), "friend"))
        self.assertEqual(self.rows, before)
        with patch("app.business.raid_battles.state.load", side_effect=lambda pid: deepcopy(self.rows[pid])):
            self.call(self.raid.rescue, {})
            listed = self.call(self.raid.entries, {}, "friend")
        self.assertIn("owner", listed["friend"])
        feed = self.call(self.raid.execute, request("owner", 1), "friend")
        self.assertNotIn("errorReason", feed)
        self.assertEqual(self.rows["friend"]["actionPoints"]["battlePoint"]["point"], 90)
        self.assertEqual(self.rows["friend"]["raidBossPoint"], 30)
        self.assertEqual(self.rows["owner"]["actionPoints"]["battlePoint"]["point"], 100)
        self.assertEqual(self.rows["owner"]["localRaidV1"]["encounters"][STARTER]["hp"], 60)
        self.assertEqual(self.call(self.raid.execute, request("owner", 1), "friend"), feed)
        self.assertIn("errorReason", self.call(self.raid.execute, request("owner", 1)))

    def test_failed_grant_rolls_back_hp_debit_and_all_records(self):
        before = deepcopy((self.rows, self.records))
        with patch("app.business.reward_delivery.RewardDelivery.grant", side_effect=ValueError("invalid reward")):
            self.assertIn("errorReason", self.call(self.raid.execute, request("owner", 1)))
        self.assertEqual((self.rows, self.records), before)

    def test_expired_dead_insufficient_bp_and_invalid_deck_are_read_only(self):
        for change in (lambda p: p["actionPoints"]["battlePoint"].update(point=0),
                       lambda p: p["localRaidV1"]["encounters"][STARTER].update(limitDate=1),
                       lambda p: p["localRaidV1"]["encounters"][STARTER].update(hp=0)):
            saved = deepcopy(self.rows)
            change(self.rows["owner"])
            before = deepcopy(self.rows)
            self.assertIn("errorReason", self.call(self.raid.execute, request("owner", 1)))
            self.assertEqual(self.rows, before)
            self.rows = saved
        invalid = request("owner", 1)
        invalid["battleInformation"]["deckIndex"]["attacker"] = 1
        self.assertIn("errorReason", self.call(self.raid.execute, invalid))

    def test_trophy_all_tiers_stable_retry_and_rejected_claim_do_not_advance(self):
        p = self.rows["owner"]
        p["raidBossPoint"] = 700
        self.assertEqual(self.raid.trophy_progress(p, {})["raidBossPoint"]["status"], "complete")
        args = {"category": "raidBossPoint", "operationId": "operation_first_01"}
        with patch("app.business.raid_battles.CollectionServices.reward", return_value={"item11_0001101": 10}):
            first = self.call(self.raid.claim, args)
            self.assertEqual(self.call(self.raid.claim, args), first)
            self.assertEqual(self.rows["owner"]["souls"]["purple"], 10)
            self.assertEqual(first["progress"]["raidBossPoint"], {"level": 2, "status": "complete"})
            args["operationId"] = "operation_second_02"
            final = self.call(self.raid.claim, args)
            self.assertEqual(final["progress"]["raidBossPoint"]["status"], "lock")
            self.assertEqual(self.rows["owner"]["souls"]["purple"], 20)
            args["operationId"] = "operation_third_03"
            self.assertIn("errorReason", self.call(self.raid.claim, args))

    def test_ranking_events_survive_day_week_rollover_and_tie(self):
        for pid in ("owner", "friend"):
            p = self.rows[pid]
            p["raidBossPoint"] = 60
            self.raid.record_score(p, 60, int(self.raid.clock()), self.records)
        rows = self.raid.rank_rows(self.records, int(self.raid.clock()), daily=True)
        self.assertEqual([r["rank"] for r in rows], [1, 1])
        tomorrow = int(self.raid.clock()) + 86400
        self.assertEqual(self.raid.rank_rows(self.records, tomorrow, daily=True), [])
        self.assertEqual(self.raid.rank_rows(self.records, tomorrow, daily=True, last=True), rows)
        self.assertEqual(self.raid.rank_rows(self.records, int(self.raid.clock()), national=True)[0]["score"], 120)

    def test_routing_preserves_other_battle_and_trophy_handlers(self):
        registry = Registry()
        for api in (EXECUTE, "trophy/getTrophyProgress", "trophy/completeTrophy"):
            registry.register(api, lambda p, s: {"original": True})
        self.raid.register(registry)
        for api, args in ((EXECUTE, {"battleInformation": {"battleType": "QUEST_BATTLE"}}),
                          ("trophy/getTrophyProgress", {"access": "mypage"}),
                          ("trophy/completeTrophy", {"access": "giganticRaidBoss"})):
            self.assertEqual(registry.dispatch(api, args, None), (200, {"original": True}))

    def test_weekly_reset_keeps_old_claim_intents_and_rank_history(self):
        p = self.rows["owner"]
        self.raid.rollover(p)
        p["raidBossPoint"] = 300
        p["localRaidV1"]["trophyClaims"] = {"raidBossPoint_001": {}}
        p["localRaidV1"]["trophyOperations"] = {"old_operation_123": {"rewards": {"item11_0001101": 10}}}
        self.raid.record_score(p, 300, int(self.raid.clock()), self.records)
        self.raid.clock = lambda: 1800000000 + 7 * 86400
        self.raid.rollover(p)
        self.assertEqual(p["raidBossPoint"], 0)
        self.assertEqual(p["localRaidV1"]["trophyClaims"], {})
        replay = self.raid.claim(p, {"category": "raidBossPoint", "operationId": "old_operation_123"})
        self.assertEqual(replay["rewards"], {"item11_0001101": 10})
        self.assertEqual(replay["progress"]["raidBossPoint"], {"level": 1, "status": "accept"})
        self.assertEqual(self.raid.rank_rows(self.records, int(self.raid.clock())), [])
        self.assertEqual(self.raid.rank_rows(self.records, int(self.raid.clock()), last=True)[0]["score"], 300)

    def test_rescue_and_logs_have_bare_numeric_record_maps(self):
        with patch("app.business.raid_battles.state.load", side_effect=lambda pid: deepcopy(self.rows[pid])):
            result = self.raid.call("battle/sendRescueRequest", self.raid.rescue, {}, {"playerId": "owner"})
            self.assertEqual(result, {})
        self.call(self.raid.execute, request("owner", 1))
        with patch("app.business.raid_battles.state.load", side_effect=lambda pid: deepcopy(self.rows[pid])):
            result = self.raid.call("battle/getRaidBossLogs", self.raid.logs, {}, {"playerId": "owner"})
        self.assertEqual(list(result), ["0", "1"])
        self.assertEqual(result["0"]["values"]["damage"], 40)
        self.assertEqual(result["1"]["action"], "Encount")

    def test_trophy_none_groups_deliver_every_fixed_slot(self):
        from app.business.collection_rewards import CollectionServices
        service = SimpleNamespace(_resolve_country_rewards=lambda amounts, country: amounts)
        delivery = CollectionServices(service, random_number=lambda maximum: 0)
        row = {}
        for i, code in enumerate(("item11_0001101", "item11_0001501"), 1):
            row.update({f"itemId{i}": code, f"group{i}": "none", f"ratio{i}min": 100,
                        f"ratio{i}max": 100, f"count{i}min": i, f"count{i}max": i})
        with patch.object(delivery, "table", return_value={"reward": row}):
            self.assertEqual(delivery.reward("reward", "30", table="reward06_trophy"),
                             {"item11_0001101": 1, "item11_0001501": 2})

    def test_debug_prepare_battle_restore_includes_week_participants_and_ranking(self):
        from app.business.local_compat.local_raid_debug import RaidScenario, NAMESPACE
        self.records[NAMESPACE, "owner"] = None
        before = deepcopy(self.rows["owner"])
        scenario = RaidScenario(self.raid, STARTER, "item11_0001101")
        scenario.state = SimpleNamespace(atomic=self.atomic)
        scenario.prepare("owner")
        self.raid.damage = 100
        index = self.rows["owner"]["localRaidV1"]["encounters"][STARTER]["index"]
        self.call(self.raid.execute, request("owner", index))
        self.assertEqual(self.rows["owner"]["localRaidV1"]["levels"][STARTER], 2)
        self.assertIn("owner", self.records[RANK_KEY]["players"])
        scenario.restore("owner", original=True)
        final = deepcopy(self.rows["owner"])
        final["localRaidV1"]["nextIndex"] = before["localRaidV1"]["nextIndex"]
        self.assertEqual(final, before)
        self.assertNotIn("owner", self.records[RANK_KEY]["players"])

    def test_compatible_jewel_drop_uses_original_rate_and_role_coefficient(self):
        from random import Random
        row = dict(jewelRatioBase=[100, 100], jewelCoefOwner=1, jewelCoefFriend=0, jewelReward="pool")
        tables = {"reward02_battle": {"pool": {"itemId1": "item08_0102001"}},
                  "item08": {"item08_0102001": {"enable": True, "category": "jewel"}}}
        with patch.object(self.raid, "table", side_effect=tables.__getitem__):
            self.assertEqual(self.raid.jewel_drop(row, 1, "Owner", Random(1)), "item08_0102001")
            self.assertIsNone(self.raid.jewel_drop(row, 1, "Friend", Random(1)))
