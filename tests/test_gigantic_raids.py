from contextlib import contextmanager
from copy import deepcopy
from random import Random
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from app.business.combat_rules import Fighter
from app.business.gigantic_raids import (GiganticRaids, KEY, LEDGER, TYPE, EXECUTE, ENTRY, READ,
    BATTLE_RESULT, EVENT_RESULT)
from app.business.gigantic_schedule import GiganticSchedule
from app.business.registry import Registry

ROW = dict(id="giant", name="boss", phase=3, minHp=100, maxHp=300,
    minAtk=10,maxAtk=30,minDef=1,maxDef=3,minInt=1,maxInt=3,
    firstCost=[40,0,0],cost=[40,20,20],enemyAttack=[1.2,1,.5],playerAttack=[1.2,1,.5],
    soul=[10,30],punishPoint=[1000,3000],attribute="evil",category="class4",skills=[],voice="none")


class Giants(GiganticRaids):
    damage = 40

    def resolve(self, player, current, row, now, rng):
        remaining=max(0,current["hp"]-self.damage)
        return dict(log={},information={"battle":{"usedTactics":{"attacker":{}}}},
                    result={}),remaining


class GiantTests(TestCase):
    def setUp(self):
        self.now=1100
        self.rows={p:dict(entity=dict(created=True,playerId=p,username=p,country=c,level=20),
            resources={},characters={},equips={},souls={"purple":0},tactics={},
            actionPoints={k:dict(point=100,maxPoint=100,confirmTime=0) for k in
                          ("battlePoint","politicPoint","missionPoint")})
            for p,c in (("alice","30"),("bob","30"),("eve","31"))}
        self.records={KEY:None}
        self.tables={"giganticRaidBoss":{"giant":ROW},"defines":{"gigantic_chain_expire_time":{"value":300}},
            "giganticLuckyCount":{"count_2":dict(count=2,contributePoint=50)},
            "giganticRaidBoss_trophy":{f"t{i}":dict(id=f"t{i}",clearAmount=i*300,clearReward=f"r{i}") for i in range(1,10)}}
        self.service=SimpleNamespace(_player_id=lambda s:(s or {}).get("playerId"),
            _prepare_state=lambda p,pid:deepcopy(p),catalog=SimpleNamespace(load=self.tables.__getitem__),
            _failure=lambda api,msg:{"succeeded":False,"errorReason":msg})
        self.giant=Giants(self.service,clock=lambda:self.now,atomic=self.atomic,
            schedule=GiganticSchedule({"boss":"giant","windows":[{"start":1000,"end":2000},
                {"start":10000,"end":11000}]}))
        def grant(service,player,rewards,**kw):
            player["souls"]["purple"]+=rewards.get("item11_0001101",0)
            return {}
        self.grant=patch("app.business.gigantic_raids.grant_or_parcel",side_effect=grant).start()
        self.addCleanup(patch.stopall)

    @contextmanager
    def atomic(self, *, player_ids=(), shared_keys=()):
        unit=SimpleNamespace(players={p:deepcopy(self.rows[p]) for p in player_ids},
            records={k:deepcopy(self.records.get(k)) for k in shared_keys})
        yield unit
        self.rows.update(unit.players);self.records.update(unit.records)

    def call(self, action, params=None, pid="alice", api=READ):
        return self.giant.call_giant(api,action,params or {},{"playerId":pid})

    def enter(self,pid="alice"):
        result=self.call(self.giant.enter,pid=pid,api=ENTRY)
        self.assertNotIn("errorReason",result)

    def test_registered_incomplete_and_unenrolled_requests_fail_without_mutation(self):
        registry = Registry()
        self.giant.register(registry)
        for api, params, reason in (
            (READ, {}, "enrollment required"),
            (BATTLE_RESULT, {}, "enrollment required"),
            (EXECUTE, {"battleInformation": {"battleType": TYPE}}, None),
            (EXECUTE, self.args(), "enrollment required"),
        ):
            with self.subTest(api=api, params=params):
                before = deepcopy((self.rows, self.records))
                code, body = registry.dispatch(api, params, {"playerId": "alice"})
                self.assertEqual(code, 200, body)
                self.assertFalse(body["succeeded"])
                self.assertTrue(body["errorReason"])
                if reason is not None:
                    self.assertIn(reason, body["errorReason"])
                self.assertEqual((self.rows, self.records), before)

    def args(self,n=1,phase=1):
        return dict(operationId=f"{n:032x}",battleInformation=dict(battleType=TYPE,eventId="1000",
            requestPhase=phase,buildingId="none",difficulty=2))

    def attack(self,n=1,phase=1,pid="alice",params=None):
        return self.call(self.giant.attack,params or self.args(n,phase),pid,EXECUTE)

    def boss(self,country="30"):
        return self.records[KEY]["events"]["1000"]["countries"][country]

    def test_status_entry_and_read_do_not_give_rewards(self):
        before=deepcopy(self.rows)
        self.assertFalse(self.call(self.giant.statuses)["giganticRaidBoss"]["isEntry"])
        self.enter();self.enter()
        result=self.call(self.giant.information)
        self.assertEqual((result["hp"],result["chain"],result["needPoint"]),(100,0,{"0":40,"1":0,"2":0}))
        self.assertEqual(self.rows["alice"]["souls"],before["alice"]["souls"])
        self.assertTrue(self.call(self.giant.statuses)["giganticRaidBoss"]["isEntry"])

    def test_actual_damage_shared_hp_cost_rewards_and_immutable_replay(self):
        self.enter();self.enter("bob")
        first=self.attack()
        self.assertNotIn("errorReason",first)
        self.assertEqual(self.boss()["hp"],60)
        self.assertEqual(self.rows["alice"]["souls"]["purple"],4)
        self.assertEqual(self.rows["alice"]["actionPoints"]["battlePoint"]["point"],100)
        self.assertEqual(self.attack(),first)
        self.attack(2,pid="bob")
        self.assertEqual(self.boss()["hp"],20)
        self.assertEqual(self.boss()["chain"],2)
        self.assertEqual(self.boss()["members"]["bob"]["contribution"],450)
        info=self.call(self.giant.information)
        self.assertEqual((info["hp"],info["damage"]),(100,80))
        self.assertEqual(info["personalDamage"],40)
        self.attack(3)
        self.assertEqual(self.rows["alice"]["actionPoints"]["battlePoint"]["point"],80)
        self.assertEqual((self.boss()["phase"],self.boss()["hp"],self.boss()["chain"]),(2,200,0))

    def test_country_bosses_are_independent_and_foreign_id_is_ignored(self):
        self.enter();self.enter("eve")
        args=self.args();args["playerId"]="eve"
        self.attack(params=args)
        self.assertEqual(self.boss("30")["hp"],60)
        self.assertEqual(self.boss("31")["hp"],100)
        self.assertEqual(self.rows["eve"]["souls"]["purple"],0)

    def test_skill_chain_bonus_preserves_crossed_lucky_milestones_and_replays_once(self):
        self.enter()
        self.tables["giganticLuckyCount"]["count_3"] = dict(count=3, contributePoint=75)
        base_resolve = self.giant.resolve

        def boosted(*args):
            feed, remaining = base_resolve(*args)
            return dict(feed, _chainBonus=2), remaining

        with patch.object(self.giant, "resolve", side_effect=boosted) as resolve:
            reply = self.attack()
            self.assertEqual(reply, self.attack())
            self.assertEqual(resolve.call_count, 1)
        self.assertNotIn("_chainBonus", reply)
        self.assertEqual(reply["giganticResult"]["chain"], 3)
        self.assertEqual(reply["additionalResult"]["chainBonus"], {"0": 2, "1": 3})
        self.assertEqual(reply["additionalResult"]["bonusContributePoint"], {"0": 50, "1": 75})
        self.assertEqual([record["count"] for record in self.boss()["lucky"]], [2, 3])

    def test_stale_phase_window_and_cannon_do_not_spend(self):
        self.enter()
        for field,value in (("requestPhase",2),("eventId","old"),("buildingId","fake"),("difficulty",True)):
            args=self.args();args["battleInformation"][field]=value
            before=deepcopy(self.rows)
            result=self.attack(params=args)
            self.assertTrue("errorReason" in result or "warning" in result,result)
            self.assertEqual(self.rows,before)

    def test_end_guard_result_retention_and_next_period(self):
        self.enter();self.attack()
        open_status = self.call(self.giant.statuses)["giganticRaidBoss"]
        self.assertEqual((open_status["status"], open_status["isEntry"]), ("open", True))
        self.now=1990
        self.assertIn("errorReason",self.attack(2))
        self.assertIn("giganticRaidBoss", self.call(self.giant.statuses))
        self.assertNotIn("giganticRaidBoss", self.call(self.giant.statuses, pid="bob"))
        self.now=2000
        pause_status = self.call(self.giant.statuses)["giganticRaidBoss"]
        self.assertEqual((pause_status["status"], pause_status["isEntry"]), ("pause", True))
        self.assertIn("errorReason",self.call(self.giant.event_result,api=EVENT_RESULT))
        self.now=2010
        close_status = self.call(self.giant.statuses)["giganticRaidBoss"]
        self.assertEqual((close_status["status"], close_status["isEntry"]), ("close", True))
        self.assertNotIn("giganticRaidBoss", self.call(self.giant.statuses, pid="bob"))
        self.assertEqual(self.call(self.giant.event_result,api=EVENT_RESULT)["punishPoint"],400)
        self.now=5610
        self.assertNotIn("giganticRaidBoss",self.call(self.giant.statuses))
        self.now=10001
        self.assertFalse(self.call(self.giant.statuses)["giganticRaidBoss"]["isEntry"])
        self.enter()
        self.assertEqual(self.call(self.giant.information)["punishPoint"],0)

    def test_receipts_survive_event_end_and_read_never_awards_again(self):
        self.enter();first=self.attack()
        self.now=9000
        before=deepcopy(self.rows)
        self.assertEqual(self.attack(),first)
        result=self.call(self.giant.battle_result,{"operationId":f"{1:032x}"},api=BATTLE_RESULT)
        self.assertEqual({k:v for k,v in result.items() if k not in ("now","succeeded")},first["additionalResult"])
        self.assertEqual(self.rows,before)

    def test_nonce_conflict_missing_nonce_and_undone_tombstone(self):
        self.enter();self.attack()
        args=self.args();args["battleInformation"]["difficulty"]=1
        self.assertIn("errorReason",self.attack(params=args))
        args=self.args(2);del args["operationId"]
        self.assertIn("errorReason",self.attack(params=args))
        self.rows["alice"][LEDGER]["operations"][f"{1:032x}"]["undone"]=True
        self.assertIn("errorReason",self.attack())

    def test_insufficient_points_and_delivery_failure_roll_back_boss_and_actor(self):
        self.enter();self.attack()
        self.rows["alice"]["actionPoints"]["battlePoint"]["point"]=0
        before=deepcopy((self.rows,self.records))
        self.assertIn("errorReason",self.attack(2))
        self.assertEqual((self.rows,self.records),before)
        self.rows["alice"]["actionPoints"]["battlePoint"]["point"]=100
        self.grant.side_effect=ValueError("invalid reward")
        before=deepcopy((self.rows,self.records))
        self.assertIn("errorReason",self.attack(2))
        self.assertEqual((self.rows,self.records),before)

    def test_chain_expiry_and_64_bit_hp_are_preserved(self):
        self.giant.damage=10
        self.enter();self.attack();self.attack(2)
        self.now+=300
        info=self.call(self.giant.information)
        self.assertEqual((info["chain"],info["nextLuckyCount"]),(0,2))
        self.attack(3)
        self.assertEqual(self.boss()["chain"],1)
        self.boss()["hp"]=3840000000
        self.records[KEY]["events"]["1000"]["definition"].update(minHp=3840000000,maxHp=3840000000)
        self.assertEqual(self.call(self.giant.information)["hp"],3840000000)

    def test_real_mode9_combat_uses_owned_stats_and_difficulty(self):
        class Actual(GiganticRaids):
            def formation(self,player,kind="quest",index=0,side="attacker"):
                stats={"atk":40,"def":50,"int":10}
                return [Fighter("attacker","5th",stats,"human")],{"5th":dict(stats)}
            def message(self,table,code): return code
            def definition(self,table,code):
                if table=="country_setting":return {"attribute":"human"}
                if table=="commonEffect":return {"id":code,"timing":"battle","conditionType":"normal","sign":"none","ratio":0}
                return super().definition(table,code)
        actual=Actual(self.service,schedule=self.giant.schedule)
        player=self.rows["alice"]
        feed,left=actual.resolve(player,{"level":1,"hp":100},ROW,1100,Random(1))
        self.assertLess(left,100)
        self.assertEqual(feed["giganticResult"] if "giganticResult" in feed else feed["information"]["defender"]["hp"],left)
        hard=dict(ROW,_playerCoef=1.2)
        _,hard_left=actual.resolve(player,{"level":1,"hp":100},hard,1100,Random(1))
        self.assertLess(hard_left,left)

    def test_normal_battle_reward_is_not_duplicated_as_lucky_reward(self):
        self.enter();result=self.attack()
        self.assertEqual(result["result"]["payment"],{"item11_0001101":4})
        self.assertEqual(result["additionalResult"]["reward"],{})
        log=self.call(self.giant.information)["attackList"]["0"]
        self.assertEqual((log["playerName"],log["damage"],log["time"],log["punish"]),("alice",40,1100,False))

    def test_mode9_equipment_grade_and_country_rank_use_owned_values_once(self):
        self.tables.update(character={"card":dict(attribute="human",troopClass="blade",sex="male",characterCode=1)},
            item01={"item01_0000001":dict(parameterId="card",nameId="name")},
            **{"item01Message.json":{"name":{"tw":"owned"}}},
            equip={"sword":dict(equipGrade=2)},countryRank={"rank":dict(questDeckAtk=10)})
        p=self.rows["alice"]
        p.update(countryRankId="rank",characters={"1":dict(baseId="card",grade=2,level=1,voice="none",atk=100,**{"def":50,"int":10},skills={})},
            equips={"9":dict(baseId="sword",grade=1,atk=20,**{"def":5,"int":2},skills={})},
            decks={"quest":{"0":{"ids":{"4":"1"},"equip":{"4":"9"}}}})
        fighter=self.giant.formation(p)[0][0]
        self.assertEqual(fighter.stats["atk"],132)
        p["characters"]["1"]["grade"]=1
        self.assertEqual(self.giant.formation(p)[0][0].stats["atk"],110)
        p["decks"]["quest"]["0"]["equip"]["4"]="foreign"
        with self.assertRaisesRegex(ValueError,"ownership"):
            self.giant.formation(p)

    def test_late_attack_receipt_has_current_absolute_inventory(self):
        self.enter();first=self.attack();self.attack(2)
        replay=self.attack()
        self.assertEqual(replay["giganticResult"],first["giganticResult"])
        self.assertEqual(replay["inventoryStatus"]["actionPoints"],self.rows["alice"]["actionPoints"])

    def test_previous_result_is_own_history_and_lucky_map_is_native_strings(self):
        self.enter();self.attack();self.attack(2)
        self.now=10001
        result=self.call(self.giant.event_result,{"term":"last"},api=EVENT_RESULT)
        self.assertEqual(result["punishPoint"],800)
        self.assertEqual(result["luckyCountList"],{"2":"alice"})
        self.assertIn("errorReason",self.call(self.giant.event_result,{"term":"last"},pid="eve",api=EVENT_RESULT))
        self.assertIn("errorReason",self.call(self.giant.event_result,{"term":"invalid"},api=EVENT_RESULT))

    def test_result_read_is_bound_to_actor_and_attack_even_after_other_attack(self):
        self.enter();first=self.attack();self.attack(2)
        body=self.call(self.giant.battle_result,{"operationId":f"{1:032x}"},api=BATTLE_RESULT)
        self.assertEqual(body["chain"],first["giganticResult"]["chain"])
        self.assertIn("errorReason",self.call(self.giant.battle_result,{"operationId":f"{1:032x}"},pid="eve",api=BATTLE_RESULT))

    def test_rankings_remain_readable_between_activities_and_last_is_previous(self):
        from functools import partial
        rank=partial(self.giant.ranking,api="ranking/getRankersInGiganticRaidBoss")
        self.assertEqual(self.call(rank)["entries"],0)
        self.enter();self.attack();self.now=9000
        self.assertEqual(self.call(rank)["myRecord"]["score"],400)
        self.now=10001
        self.assertEqual(self.call(rank)["entries"],0)
        self.assertEqual(self.call(rank,{"term":"last"})["myRecord"]["score"],400)
        brief=partial(self.giant.ranking,api="ranking/getBriefOfGiganticRaidBoss")
        self.assertEqual(self.call(brief)["brief"],{"rank":-1,"lastRank":1})

    def test_entry_without_attack_has_no_rank_and_can_read_empty_event_result(self):
        self.enter()
        self.assertEqual(self.call(self.giant.information)["contributeRank"],-1)
        self.now=2010
        result=self.call(self.giant.event_result,api=EVENT_RESULT)
        self.assertEqual((result["countryRank"],result["gainRatio"],result["damage"]["top"]["rank"]),(-1,0,-1))

    def test_final_phase_stops_without_repeated_free_bosses_or_charges(self):
        self.enter();self.giant.damage=1000
        for phase in range(1,4):self.attack(phase,phase)
        self.assertEqual((self.boss()["phase"],self.boss()["hp"]),(3,0))
        before=deepcopy(self.rows)
        self.assertIn("errorReason",self.attack(4,3))
        self.assertEqual(self.rows,before)

    def test_changed_country_cannot_add_second_membership_and_bad_receipt_ids_fail_cleanly(self):
        self.enter();self.rows["alice"]["entity"]["country"]="31"
        before=deepcopy(self.records)
        self.assertIn("errorReason",self.call(self.giant.enter,api=ENTRY))
        self.assertEqual(self.records,before)
        for value in ([1],{},True,"invalid"):
            self.assertIn("errorReason",self.call(self.giant.battle_result,{"operationId":value},api=BATTLE_RESULT))
