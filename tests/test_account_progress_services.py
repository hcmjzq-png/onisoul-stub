"""H APIs explicitly mounted in memory; no shared server or client touched."""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest
from unittest.mock import patch

from app import state
from app.business.account_progress_services import AccountProgressServices
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from app.tables import TableCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState

FIXTURES = Path(__file__).parent / "fixtures"


class AccountProgressTest(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions = MemoryState(), MemorySessions()
        self.reload()
        self.session, _ = self.service._issue_login("H-account")
        self.service.create_player({"username": "H-account", "countryId": "country01",
            "navigatorId": "navi8000101", "colorIndex": "color1"}, self.session)

    def reload(self):
        tables = FIXTURES / "gameplay" / "tables"
        self.service = GameplayService(catalog=TableCatalog(tables, tables / "table_list.tsv"),
            load_state=self.states.load, save_state=self.states.save, session_store=self.sessions)
        self.h = AccountProgressServices(self.service, clock=lambda: 1000,
            revisions={"server": 11, "unity": 22, "table": 33, "root": 44})
        self.registry = self.service.register(Registry())
        self.h.register(self.registry)
        self.registry.register_contract_defaults()

    def call(self, api, **params):
        status, body = self.registry.dispatch(api, params, self.session)
        self.assertEqual(status, 200, body)
        return body

    def saved(self):
        return self.states.load(self.session["playerId"])

    def entitled(self):
        player = self.saved()
        player["accountProgress"] = {"pluginExpiresAt": 2000}
        self.states.save(player, self.session["playerId"])

    def setting(self):
        return json.loads((FIXTURES / "account_progress" / "plugin-setting.json").read_text())

    def test_revisions_prelogin_and_no_invented_defaults(self):
        body = self.registry.dispatch("common/getRevisions", {"root": 999}, None)[1]
        self.assertEqual([body[k] for k in ("server", "unity", "table", "root")], [11, 22, 33, 44])
        self.assertIn("no stub response", AccountProgressServices(self.service).get_revisions({}, None)["errorReason"])
        for value in (-1, True, 1.5):
            with self.assertRaises(ValueError):
                AccountProgressServices(self.service, revisions=dict.fromkeys(("server", "unity", "table", "root"), value))

    def test_cogid_uses_session_not_target_parameter(self):
        before = self.saved()
        result = self.call("common/getPlayerCogid", playerId="other", cogid="other")
        self.assertEqual(result["playerId"], self.session["playerId"])
        self.assertEqual(self.saved(), before)

    def test_all_account_routes_require_authentication(self):
        for api in ("common/getPlayerCogid", "plugin/getPluginData", "plugin/setPluginData",
                    "plugin/getPluginLog", "plugin/addPluginLog"):
            result = self.registry.dispatch(api, {}, None)[1]
            self.assertIn("errorReason", result)

    def test_no_entitlement_or_initial_resource_grant_on_reads(self):
        player = self.saved()
        player["resources"]["gold"]["amount"] = 0
        player["actionPoints"]["missionPoint"]["point"] = 77
        self.states.save(player, self.session["playerId"])
        before = self.saved()
        for _ in range(2):
            self.assertEqual(self.call("plugin/getPluginData")["pluginTime"], {"pluginTime": 0.0})
            self.assertEqual(self.call("plugin/getPluginLog")["logdatas"], {})
            self.reload()
        self.assertEqual(self.saved(), before)

    def test_settings_replace_retry_and_relogin(self):
        self.entitled()
        setting = self.setting()
        self.assertTrue(self.call("plugin/setPluginData", pluginSetting=setting)["succeeded"])
        before = self.saved()
        self.call("plugin/setPluginData", pluginSetting=setting)
        self.assertEqual(self.saved(), before)
        setting.clear()
        self.reload()
        self.session, _ = self.service._issue_login("H-account")
        self.assertEqual(self.call("plugin/getPluginData")["pluginData"], self.setting())

    def test_expired_or_malformed_setting_does_not_write(self):
        before = self.saved()
        self.assertIn("errorReason", self.call("plugin/setPluginData", pluginSetting={}))
        self.assertEqual(self.saved(), before)
        self.entitled()
        before = self.saved()
        for setting in (None, [], {"pluginTime": 999999}, {"politic": []},
                        {"politic": {"x": {}}}, {"politic": {"x": float("nan")}},
                        {"politic": {"x": 10**400}}, {"politic": {"x": "x"*65537}}):
            self.assertIn("errorReason", self.call("plugin/setPluginData", pluginSetting=setting))
            self.assertEqual(self.saved(), before)

    def test_typed_client_settings_reject_crashing_payloads(self):
        self.entitled()
        before = self.saved()
        bad = ({"battle": {}}, {"battle": {"DreamSpaceType": "2"}},
               {"battle": {"DreamSpaceType": True}}, {"battle": {"DreamSpaceType": 0.5}},
               {"battle": {"DreamSpaceType": "not-an-index"}},
               {"potion": {"PoliticPotion": "yes"}}, {"potion": {"QuestPoint": True}},
               {"potion": {"AllPotionID": 1}}, {"politic": {"Map0": 1}},
               {"politic": {"ManualCount0": "10"}}, {"politic": {"TradeType": False}},
               {"politic": {"HarvestCount": float("inf")}},
               {"politic": {"HarvestCount": 10**400}})
        for setting in bad:
            with self.subTest(setting=setting):
                self.assertIn("errorReason", self.call("plugin/setPluginData", pluginSetting=setting))
                self.assertEqual(self.saved(), before)

    def test_settings_accept_original_wire_types_without_executing_them(self):
        self.entitled()
        for index in ("0", "1", 0.0, 1.0):
            setting = {**self.setting(), "battle": {"DreamSpaceType": index, "Battle": False,
                       "BattleMoney": 25.0, "EventType": "quest_n_0001"},
                       "politic": {"Map0": True, "ManualBuilding0": "", "ManualProduce0": "",
                                   "ManualCount0": 0.0, "TradeType": ""}}
            before = self.saved()
            self.assertTrue(self.call("plugin/setPluginData", pluginSetting=setting)["succeeded"])
            self.assertEqual(self.call("plugin/getPluginData")["pluginData"], setting)
            self.assertEqual(self.saved()["resources"], before["resources"])
            self.assertEqual(self.saved()["actionPoints"], before["actionPoints"])

    def test_unsafe_imported_setting_is_not_returned_or_rewritten(self):
        self.entitled()
        player = self.saved()
        player["accountProgress"]["pluginSetting"] = {"battle": {}}
        self.states.save(player, self.session["playerId"])
        before = self.saved()
        result = self.call("plugin/getPluginData")
        self.assertIn("errorReason", result)
        self.assertEqual(self.saved(), before)

    def test_log_cannot_grant_rewards_or_change_entitlement(self):
        before = self.saved()
        log = {"action": "diagnostic only", "reward": {"item11_0000301": 5000}, "time": -100}
        for _ in range(2):
            self.call("plugin/addPluginLog", logdata=log, playerId="other")
        self.reload()
        logs = self.call("plugin/getPluginLog")["logdatas"]
        self.assertEqual(set(logs), {"1", "2"})  # no request nonce: append-only diagnostic retries
        self.assertEqual(logs["1"]["time"], 1000)
        after = self.saved()
        after.pop("accountProgress")
        self.assertEqual(after, before)
        logs.clear()
        self.assertEqual(len(self.call("plugin/getPluginLog")["logdatas"]), 2)

    def test_log_invalid_batch_rolls_back(self):
        before = self.saved()
        for log in ({}, {"action": "x", "reward": {"ok": 1, "bad": -1}},
                    {"action": "x", "reward": {"bad": True}},
                    {"action": "x", "reward": {}, "pluginTime": 99999}):
            self.assertIn("errorReason", self.call("plugin/addPluginLog", logdata=log))
            self.assertEqual(self.saved(), before)

    def test_account_isolation(self):
        self.entitled()
        self.call("plugin/setPluginData", pluginSetting=self.setting())
        self.call("plugin/addPluginLog", logdata={"action": "private", "reward": {}})
        other, _ = self.service._issue_login("H-other")
        for api, key in (("plugin/getPluginData", "pluginData"), ("plugin/getPluginLog", "logdatas")):
            self.assertEqual(self.registry.dispatch(api, {"playerId": self.session["playerId"]}, other)[1][key], {})

    def test_concurrent_logs_and_retention(self):
        def append(index):
            return self.call("plugin/addPluginLog", logdata={"action": str(index), "reward": {}})
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(append, range(205)))
        self.assertTrue(all(row["succeeded"] for row in results))
        logs = self.call("plugin/getPluginLog")["logdatas"]
        self.assertEqual(set(logs), {str(i) for i in range(6, 206)})

    def test_revision_conflict_does_not_commit_and_retry_succeeds(self):
        self.entitled()
        before = self.saved()
        with patch.object(self.service, "_save", side_effect=state.StateConflictError("conflict")):
            result = self.call("plugin/setPluginData", pluginSetting=self.setting())
        self.assertIn("errorReason", result)
        self.assertEqual(self.saved(), before)
        self.assertTrue(self.call("plugin/setPluginData", pluginSetting=self.setting())["succeeded"])

    def test_only_reviewed_account_subset_is_mounted(self):
        registry = self.service.register(Registry()).register_contract_defaults()
        for api in ("common/getRevisions", "plugin/setPluginData"):
            self.assertEqual(registry._handlers[api].__module__, "app.business.placeholders")
        self.assertEqual(registry.dispatch("plugin/getPluginData", {}, self.session)[1]["pluginTime"],
                         {"pluginTime": 0.0})



class AccountProgressTrophyTest(unittest.TestCase):
    setUp = AccountProgressTest.setUp
    call = AccountProgressTest.call
    saved = AccountProgressTest.saved

    def reload(self):
        AccountProgressTest.reload(self)
        original_load = self.service.catalog.load
        tables = FIXTURES / 'account_progress' / 'trophies'
        catalog = TableCatalog(tables, tables / 'table_list.tsv')
        self.trophy_tables = {entry.root_key: catalog.load(entry.root_key) for entry in catalog.entries}
        self.trophy_tables.update(json.loads((tables / 'ordinary-trophy-items.json').read_text()))
        self.service.catalog.load = lambda name: self.trophy_tables[name] if name in self.trophy_tables else original_load(name)
        self.registry = self.service.register(Registry()).register_contract_defaults()

    def level(self, level=4):
        player = self.saved();player['entity']['level'] = level
        self.service._apply_limits(player);self.states.save(player,self.session['playerId'])

    def claim(self, **extra):
        return self.call('trophy/completeTrophy', **{'access':'mypage','category':'playerLevel',
            'tierId':'playerLevel_001','operationId':'1'*32,**extra})

    def progress(self, **extra):
        return self.call('trophy/getTrophyProgress', **{'access':'mypage',**extra})

    def test_progress_uses_real_level_and_next_unclaimed_tier(self):
        before=self.saved()
        self.assertEqual(self.progress(level=99),{'playerLevel':{'level':1.0,'status':'accept','window':0.0}})
        self.assertEqual(self.saved(),before)
        self.level(5);self.assertEqual(self.progress()['playerLevel']['status'],'complete')
        self.claim();self.assertEqual(self.progress()['playerLevel'],{'level':2.0,'status':'complete','window':0.0})

    def test_original_first_reward_and_ledger_survive_relogin(self):
        self.level();before=self.saved();result=self.claim(playerId='other',reward=99999)
        self.assertTrue(result['succeeded'])
        self.assertEqual(result['rewards'],{'item11_0000101':100000.0,'item08_0102701':6.0})
        self.assertEqual(result['toInBox'],{})
        self.assertEqual(result['progress']['playerLevel'],{'level':2.0,'status':'accept','window':0.0})
        self.reload();self.session,_=self.service._issue_login('H-account')
        after=self.saved();self.assertEqual(after['resources']['gold']['amount'],before['resources']['gold']['amount']+100000)
        self.assertEqual(after['items']['item08_0102701'],6)
        self.assertEqual(self.claim()['rewards'],result['rewards']);self.assertEqual(self.saved(),after)

    def test_old_or_forged_identity_never_awards(self):
        self.level(20);before=self.saved()
        for extra in ({'operationId':None},{'operationId':'bad'},{'tierId':None},
                      {'tierId':'playerLevel_002'},{'tierId':'other'},{'category':'totalWin'}):
            self.assertIn('errorReason',self.claim(**extra));self.assertEqual(self.saved(),before)

    def test_ineligible_rejects_client_qualification(self):
        before=self.saved();self.assertIn('errorReason',self.claim(level=99,status='complete'))
        self.assertEqual(self.saved(),before)

    def test_late_retry_does_not_claim_next_tier_or_revert_displayed_progress(self):
        self.level(6);first=self.claim()
        second=self.claim(tierId='playerLevel_002',operationId='2'*32)
        self.assertTrue(second['succeeded']);before=self.saved();replay=self.claim()
        self.assertEqual(replay['rewards'],first['rewards'])
        self.assertEqual(replay['progress']['playerLevel']['level'],3)
        self.assertEqual(replay['inventoryStatus']['resources'],before['resources'])
        self.assertEqual(self.saved(),before)
        for extra in ({'tierId':'playerLevel_003'},{'operationId':'3'*32}):
            self.assertIn('errorReason',self.claim(**extra));self.assertEqual(self.saved(),before)

    def test_all_17_real_tiers_award_once_and_final_state_locks(self):
        from app.business.social_inbox_services import SocialInboxServices
        self.level(20);base=self.saved();totals={}
        for index in range(1,18):
            result=self.claim(tierId=f'playerLevel_{index:03}',operationId=f'{index:032x}')
            self.assertTrue(result['succeeded'],result)
            for code,amount in result['rewards'].items():totals[code]=totals.get(code,0)+amount
            self.assertEqual(self.progress()['playerLevel']['level'],min(index+1,17))
        # Independent original-table totals, rather than only checking the
        # inventory against whatever quantities the handler happened to return.
        self.assertEqual(totals,{
            'item11_0000101':13650000,'item08_0102701':6,
            'item04_0200043':5,'item04_0200044':5,'item04_0200045':5,
            'item11_0001101':9000,'item11_0001501':9000,'item11_0001401':1000,
            'item07_0080001':10,'item07_0080002':3,'item07_0080003':1,
            'item01_0154401':6,'item01_0156501':6,'item01_0156001':6,'item01_0134101':2,
            'item07_0010007':1,'item07_0020001':1,'item07_0060005':1,'item07_0030005':1})
        self.assertEqual(self.progress()['playerLevel']['status'],'lock')
        # Drain the durable full-reward parcels after preparing enough resource room.
        player=self.saved();credited_gold=player['resources']['gold']['amount']-base['resources']['gold']['amount']
        from app.business.reward_delivery import RewardDelivery
        inbox=SocialInboxServices(self.service)
        for parcel in list(inbox.ledger(player)['pending']):
            player['resources']['gold']['amount']=0  # prepare room, keep the real level cap.
            result=inbox.resolve(player,{'responses':{parcel:'accept'}});self.assertFalse(result['failed'])
            credited_gold+=player['resources']['gold']['amount']
        for code,total in totals.items():
            if code=='item11_0000101':self.assertEqual(credited_gold,total)
            else:self.assertEqual(RewardDelivery(self.service).amount(player,code),(RewardDelivery(self.service).amount(base,code)or 0)+total,code)
        self.assertEqual(len(player['characters'])-len(base['characters']),20)
        self.assertTrue(all(not row['skills']for key,row in player['characters'].items()if key not in base['characters']))
        self.assertEqual(len(player['accountProgress']['trophyClaims']),17)

    def test_concurrent_same_intent_is_replayed_without_extra_award(self):
        self.level()
        with ThreadPoolExecutor(max_workers=8)as pool:results=list(pool.map(lambda _:self.claim(),range(24)))
        self.assertTrue(all(r.get('succeeded')for r in results))
        self.assertEqual(self.saved()['items']['item08_0102701'],6)
        self.assertEqual(len(self.saved()['accountProgress']['trophyOperationsV1']),1)

    def test_different_concurrent_intents_cannot_claim_one_tier_twice(self):
        self.level()
        with ThreadPoolExecutor(max_workers=8)as pool:results=list(pool.map(lambda i:self.claim(operationId=f'{i:032x}'),range(1,25)))
        self.assertEqual(sum(r.get('succeeded',False)for r in results),1)
        self.assertEqual(self.saved()['items']['item08_0102701'],6)

    def test_full_reward_is_one_durable_parcel_and_claim_advances_once(self):
        self.level();player=self.saved();player['resources']['gold']['amount']=350001
        self.states.save(player,self.session['playerId']);before=self.saved();result=self.claim();after=self.saved()
        self.assertTrue(result['succeeded']);self.assertEqual(result['toInBox'],result['rewards'])
        self.assertEqual(after['resources'],before['resources']);self.assertEqual(after['items'],before['items'])
        self.assertEqual(len(after['socialInbox']['pending']),1)
        self.claim();self.assertEqual(self.saved(),after)

    def test_bad_inventory_or_rule_is_not_converted_to_overflow(self):
        import copy
        self.level();player=self.saved();player['items']['item08_0102701']=2147483647
        self.states.save(player,self.session['playerId']);before=self.saved()
        self.assertIn('errorReason',self.claim());self.assertEqual(self.saved(),before)
        player['items']['item08_0102701']=0;self.states.save(player,self.session['playerId']);before=self.saved()
        row=copy.deepcopy(self.trophy_tables['reward06_trophy']['reward06_playerLevel_001'])
        for change in ({'ratio1min':50},{'count2max':7},{'group2':'A'},
                       {'itemId2':'item01_unknown'},{'count2min':-1,'count2max':-1}):
            self.trophy_tables['reward06_trophy']['reward06_playerLevel_001']={**row,**change}
            self.assertIn('errorReason',self.claim());self.assertEqual(self.saved(),before)

    def test_save_failure_and_lost_response_retry_preserve_exactly_once(self):
        self.level();player=self.saved();player['resources']['gold']['amount']=350001
        self.states.save(player,self.session['playerId']);before=self.saved()
        with patch.object(self.service,'_save',side_effect=state.StateConflictError('collision')):
            self.assertIn('errorReason',self.claim())
        self.assertEqual(self.saved(),before)
        save=self.service._save
        def lost(player,pid):save(player,pid);raise RuntimeError('lost response')
        with patch.object(self.service,'_save',side_effect=lost):
            status,_=self.registry.dispatch('trophy/completeTrophy',{'access':'mypage','category':'playerLevel','tierId':'playerLevel_001','operationId':'1'*32},self.session)
            self.assertEqual(status,500)
        after=self.saved();self.assertTrue(self.claim()['succeeded']);self.assertEqual(self.saved(),after)
        self.assertEqual(len(after['socialInbox']['pending']),1)

    def test_separate_service_instances_save_receipt_and_reward_with_one_cas_winner(self):
        import copy
        import threading
        self.level();self.call('common/getPlayerParams')
        rows={self.session['playerId']:self.saved()};rows[self.session['playerId']]['_revision']=0
        lock,gate=threading.Lock(),threading.Barrier(2)
        def load(pid):
            with lock:result=copy.deepcopy(rows[pid])
            gate.wait(timeout=5);return result
        def save(player,pid):
            with lock:
                if player.get('_revision',0)!=rows[pid]['_revision']:raise state.StateConflictError('CAS conflict')
                updated=copy.deepcopy(player);updated['_revision']+=1;rows[pid]=updated
        registries=[]
        for _ in range(2):
            service=GameplayService(catalog=self.service.catalog,load_state=load,save_state=save,session_store=self.sessions)
            registries.append(service.register(Registry()))
        def claim(registry):return registry.dispatch('trophy/completeTrophy',{'access':'mypage','category':'playerLevel','tierId':'playerLevel_001','operationId':'1'*32},self.session)[1]
        with ThreadPoolExecutor(max_workers=2)as pool:results=list(pool.map(claim,registries))
        self.assertEqual(sum(r.get('succeeded',False)for r in results),1)
        saved=rows[self.session['playerId']]
        self.assertEqual(saved['items']['item08_0102701'],6)
        self.assertEqual(saved['_revision'],1)
        self.assertEqual(len(saved['accountProgress']['trophyOperationsV1']),1)

    def test_legacy_first_tier_migrates_without_reissuing(self):
        self.level(5);player=self.saved();player['accountProgress']={'trophyClaims':{'playerLevel_001':{'rewards':{'item11_0000101':100000,'item08_0102701':6}}},'levelTrophyNoticeSeen':True}
        self.states.save(player,self.session['playerId']);self.call('common/getPlayerParams');before=self.saved()
        self.assertEqual(self.progress()['playerLevel'],{'level':2.0,'status':'complete','window':0.0})
        self.assertIn('errorReason',self.claim());self.assertEqual(self.saved(),before)
        self.assertTrue(self.claim(tierId='playerLevel_002',operationId='2'*32)['succeeded'])

    def test_missing_tables_bad_ledger_and_cross_account_do_not_write(self):
        self.level();before=self.saved();self.trophy_tables['reward06_trophy'].pop('reward06_playerLevel_001')
        self.assertIn('no stub response',self.claim()['errorReason']);self.assertEqual(self.saved(),before)
        for bad in (None,[],{'trophyClaims':[]},{'levelTrophyNoticeSeen':'false'},
                    {'trophyClaims':{'playerLevel_002':{'rewards':{'item11_0000101':1}}}}, {'trophyOperationsV1':[]}):
            player=self.saved();player['accountProgress']=bad;self.states.save(player,self.session['playerId']);before=self.saved()
            self.assertIn('errorReason',self.progress());self.assertEqual(self.saved(),before)
        self.assertIn('errorReason',self.registry.dispatch('trophy/completeTrophy',{},None)[1])
        other,_=self.service._issue_login('other')
        self.service.create_player({'username':'other','countryId':'country01','navigatorId':'navi8000101','colorIndex':'color1'},other)
        result=self.registry.dispatch('trophy/completeTrophy',{'access':'mypage','category':'playerLevel','tierId':'playerLevel_001','operationId':'1'*32,'level':99,'playerId':self.session['playerId']},other)[1]
        self.assertIn('errorReason',result)

    def test_notification_confirmation_is_not_reward(self):
        self.level();before=self.saved()
        for _ in range(2):self.assertTrue(self.call('trophy/messageWindowTrophy',access='mypage',category='playerLevel')['succeeded'])
        after=self.saved();self.assertEqual(after['resources'],before['resources']);self.assertEqual(after['items'],before['items'])
        self.assertEqual(self.progress()['playerLevel']['window'],0)

    def test_fixed_original_reward_samples(self):
        self.assertEqual(len(self.trophy_tables['reward06_trophy']),17)
        self.assertEqual(self.trophy_tables['trophy_setting']['playerLevel']['maxLevel'],17)
        self.assertEqual(self.trophy_tables['reward06_trophy']['reward06_playerLevel_017']['count1min'],1500000)


if __name__ == "__main__":
    unittest.main()
