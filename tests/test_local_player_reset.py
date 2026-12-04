from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock,patch
from app.business.local_compat import local_player_reset as reset


class PlayerResetTest(unittest.TestCase):
    def setUp(self):
        self.actor={"_revision":0,"entity":{"playerId":"local","created":True,"username":"name","country":"country30","level":4},
            "characters":{"10":{"baseId":"card"}},"equips":{"5":{}},"buildings":{"20":{}},"storedCharacters":{},
            "localCharacterDebugHighWater":12,"counters":{"nextBuildingId":25},"friends":{"other":{}},
            "socialInbox":{"version":1,"pending":{"parcel":{"rewards":{"item11_0000101":100}}},"resolved":{}},
            "socialInboxIssuances":{"version":1,"grants":{"grant":{"parcelId":"parcel"}}},
            "collectionRewardOperationsV1":{"old":{"status":"applied","signature":"old"}}}
        self.other={"_revision":0,"entity":{"playerId":"other","created":True},"friends":{"local":{}},"socialOffers":{}}
        self.records={("local_inventory_debug_v1","local"):{"_revision":0,"active":False,"oldSnapshot":"preserved"}}
        self.players={"local":self.actor,"other":self.other}
        self.game=Mock();self.game._create_player.side_effect=self.factory
        self.game._failure.side_effect=lambda api,msg:{"succeeded":False,"errorReason":msg}
        self.service=reset.LocalPlayerReset(self.game)
        for mock in (patch.object(reset,"transaction",self.transaction),patch.object(reset,"enabled",return_value=True)):
            mock.start();self.addCleanup(mock.stop)

    def factory(self,pid,**kwargs):
        return {"entity":{"playerId":pid,"created":True,**kwargs,"level":1},"characters":{"1":{"baseId":"starter"}},
            "equips":{},"buildings":{},"counters":{"nextBuildingId":1},
            "decks":{"avatar":{"id":1.0,"grade":1.0},"quest":{"0":{"ids":{"4":1.0}}}}}

    @contextmanager
    def transaction(self):
        unit=reset.ResetUnit(deepcopy(self.players),deepcopy(self.records));yield unit
        self.players,self.records=unit.players,unit.records

    def request(self,**params):
        return self.service.request({"isCreatePlayer":True,"operationId":"reset-intent-0000001",**params},{"playerId":"local"})

    def test_rebuilds_same_role_and_uses_nonrecycled_character_and_building_ids(self):
        self.assertTrue(self.request()["succeeded"])
        p=self.players["local"]
        self.assertEqual(p["entity"]["country"],"country30");self.assertEqual(p["entity"]["username"],"name")
        self.assertEqual(p["entity"]["level"],1);self.assertEqual(set(p["characters"]),{"13"})
        self.assertEqual(p["decks"]["avatar"]["id"],13)
        self.assertEqual(p["decks"]["quest"]["0"]["ids"]["4"],13)
        self.assertEqual(p["counters"]["nextBuildingId"],25)

    def test_social_inbox_and_old_reward_intents_retire_atomically(self):
        self.request();p=self.players["local"]
        self.assertNotIn("local",self.players["other"]["friends"])
        self.assertEqual(self.players["other"]["socialRemovals"]["local"],"dissolved")
        self.assertEqual(p["socialInbox"]["pending"],{})
        self.assertTrue(p["socialInbox"]["resolved"]["parcel"])
        self.assertEqual(p["socialInboxIssuances"],self.actor["socialInboxIssuances"])
        self.assertEqual(p["collectionRewardOperationsV1"]["old"]["status"],"undone")

    def test_story_permanent_issuances_survive_player_rebuild_retry_and_undo(self):
        from app.business.story_quest import KEY
        from app.business.story_rewards import LEDGER
        ledger = {"firstClear": {"issuedId": "story-mvp:real-run", "components": {"A": {"issued": True}}},
                  "runs": {"real-run": {"status": "claimed"}}, "operations": {"original": {"runId": "real-run"}}}
        self.actor[KEY] = deepcopy(ledger)
        rewards = {"chapter:1:1": {"issued": True}, "collection:1:1:1": {"issued": True}}
        self.actor[LEDGER] = deepcopy(rewards)
        self.request()
        self.assertEqual(self.players["local"][KEY], ledger)
        self.assertEqual(self.players["local"][LEDGER], rewards)
        self.request()
        self.assertEqual(self.players["local"][KEY], ledger)
        self.assertEqual(self.players["local"][LEDGER], rewards)
        self.service.restore("local")
        self.assertEqual(self.players["local"][KEY], ledger)
        self.assertEqual(self.players["local"][LEDGER], rewards)

    def test_full_inverse_restores_references_but_keeps_instance_high_water(self):
        before=deepcopy((self.players,self.records));self.request();self.service.restore("local")
        self.assertEqual(self.players["other"],before[0]["other"])
        self.assertEqual(self.records["local_inventory_debug_v1","local"],before[1]["local_inventory_debug_v1","local"])
        current=self.players["local"]
        for field in (reset.GENERATION,reset.decks.CHARACTER_DEBUG_HIGH_WATER,reset.EQUIP_HIGH_WATER):current.pop(field,None)
        expected=before[0]["local"];expected.pop(reset.decks.CHARACTER_DEBUG_HIGH_WATER,None)
        self.assertEqual(current,expected)

    def test_retry_and_retired_intent_do_not_reset_twice(self):
        self.request();before=deepcopy((self.players,self.records))
        self.request();self.assertEqual((self.players,self.records),before)
        self.assertFalse(self.request(operationId="another-reset-intent")["succeeded"])
        self.service.restore("local")
        self.assertFalse(self.request()["succeeded"])

    def test_active_or_unknown_shared_references_block_without_writes(self):
        for key,value in ((("local_navigator_v1","local"),{"active":True}),
                          (("local_turf_campaign_v1","active"),{"eventId":"trial"}),
                          (("unknown_reward","event"),{"playerId":"local"})):
            self.records[key]=value;before=deepcopy((self.players,self.records))
            self.assertFalse(self.request()["succeeded"])
            self.assertEqual((self.players,self.records),before);self.records.pop(key)

    def test_player_or_shared_conflict_prevents_partial_inverse(self):
        self.request();self.players["other"]["friends"]["local"]={}
        before=deepcopy((self.players,self.records))
        with self.assertRaises(ValueError):self.service.restore("local")
        self.assertEqual((self.players,self.records),before)
        self.players["other"]["friends"].pop("local")
        self.records["local_inventory_debug_v1","local"]["active"]=True
        before=deepcopy((self.players,self.records))
        with self.assertRaises(ValueError):self.service.restore("local")
        self.assertEqual((self.players,self.records),before)

    def test_external_auth_invalid_branch_and_missing_intent_fail_closed(self):
        for params in ({"isCreatePlayer":False},{"operationId":"short"}):self.assertFalse(self.request(**params)["succeeded"])
        self.assertFalse(self.service.request({},None)["succeeded"])
        with patch.object(reset,"enabled",return_value=False):
            self.assertFalse(self.request()["succeeded"])
            with self.assertRaises(ValueError):self.service.restore("local")

    def test_closed_activity_history_remains_attached_to_existing_account(self):
        key=("local_turf_campaign_v1","trial")
        self.records[key]={"history":[{"playerId":"local","action":"entered"}]}
        self.request();self.assertEqual(self.records[key]["history"][0]["playerId"],"local")
        self.assertEqual(self.players["local"]["entity"]["playerId"],"local")
