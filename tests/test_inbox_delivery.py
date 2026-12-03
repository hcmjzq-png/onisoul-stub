"""Generic parcels, whole-parcel capacity, replay and per-parcel batch atomicity."""
from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

from app.business import character_collection
from app.business.character_skill_policy import AWAKENING_SLOTS
from app.business.reward_delivery import grant_or_parcel
from tests.test_character_skill_generation import fixture_tables
from tests import test_social_services as social


class InboxDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.fixture=social.SocialInboxServicesTest();self.fixture.setUp()
        self.addCleanup(self.fixture.h.doCleanups)
        self.h=self.fixture.h;self.inbox=self.fixture.inbox
        self.capacity=200
        self.h.service._possession_limits=lambda p:{k:{"result":self.capacity}for k in ("character","equip","building")}
        self.codes={"character":"item01_9999901","equip":"item16_9999901","tactics":"item03_9999901",
                    "draft":"item04_9999901","jewel":"item08_9999901","artifact":"item09_9999901"}
        base=next(iter(self.h.service.catalog.load("character")))
        self.tables={"equip":{"equip":{"equipCode":401,"rarity":1,
                     "atkMin":1,"atkMax":1,"defMin":2,"defMax":2,"intMin":3,"intMax":3}},
                     "equipSkillLot":{},
                     "equipSkill":{"eskill1_01001_01":{"id":"eskill1_01001_01","type":"battle",
                         "rarity":1,"inheritGrade":1,"inheritClass":["all"],"inheritConditions":[],"desc":"desc"}},
                     "equipSkillMessage.json":{"desc":{"tw":"自身的攻击上升10%。"}},
                     "equipGrade":{"1":{"levelCap":1}},"equipLevel":{"1_1":{"exp":0}},
                     "tactics":{"tactic":{}},"draft":{"draft":{}},"defines":{"soul_limit":{"value":60000}}}
        for kind,code in self.codes.items():
            self.tables[code[:6]]={code:{"enable":True,"category":kind,
                "parameterId":base if kind=="character"else {"equip":"equip","tactics":"tactic","draft":"draft"}.get(kind,"none")}}
        original=self.h.service.catalog.load
        self.h.service.catalog.load=lambda key:deepcopy(self.tables[key])if key in self.tables else original(key)
        player=self.saved();player["socialInbox"]={"version":1,"pending":{},"resolved":{}}
        for field in ("equips","souls","tactics","storedCharacters"):player.setdefault(field,{})
        self.h.states.save(player,self.h.a["playerId"])

    def saved(self):return self.fixture.saved()

    def stage(self, rewards, identity="test-issue"):
        with self.h.states.transaction((self.h.a["playerId"],))as rows:
            return self.inbox.stage_parcel(rows[self.h.a["playerId"]],issuance_id=identity,
                source={"kind":"administrator","authority":"unit-test","reference":identity},
                rewards=rewards,created_time=1000)

    def claim(self,*ids):return self.fixture.resolve({key:"accept"for key in ids})

    def test_character_collection_updates_only_after_successful_inbox_claim(self):
        base = "chara1_99998_02"
        tables = self.h.service.catalog.load("character")
        source = next(iter(tables.values()))
        self.tables["character"] = {**tables, base: {**source, "id": base}}
        self.tables["item01"][self.codes["character"]]["parameterId"] = base

        def album():
            return self.h.registry.dispatch(character_collection.API, {}, self.h.a)[1]

        key = self.stage({self.codes["character"]: 1})
        self.assertNotIn("9999802", album())
        before = self.saved()
        self.capacity = len(before["characters"])
        self.assertIn(key, self.claim(key)["failed"])
        self.assertEqual(self.saved(), before)
        self.capacity += 1
        self.assertIn(key, self.claim(key)["successful"])
        after = self.saved()
        self.assertEqual(after[character_collection.HISTORY][base], 1)
        self.assertEqual(album()["9999802"], 1)
        self.assertEqual(self.claim(key)["successful"][key]["rewards"], {})
        self.assertEqual(self.saved(), after)

    def test_mixed_entities_stacks_tactics_drafts_real_ids_readback_and_replay(self):
        self.tables.update({name: rows for name, rows in fixture_tables().items() if name.startswith("skill")})
        rewards={code:2 for code in self.codes.values()};pid=self.stage(rewards);before=self.saved()
        response=self.claim(pid);after=self.saved()
        self.assertEqual(response["successful"][pid]["rewards"],rewards)
        for kind in ("characters","equips"):
            added=after[kind].keys()-before[kind].keys();self.assertEqual(len(added),2)
            self.assertGreater(min(map(int,added)),max(map(int,before[kind]),default=0))
        for key in after["characters"].keys() - before["characters"].keys():
            skills = after["characters"][key]["skills"]
            self.assertEqual({slot: row["learning"] for slot, row in skills.items()}, AWAKENING_SLOTS)
            self.assertEqual(len({row["id"] for row in skills.values()}), 3)
        self.assertEqual({key: after["characters"][key] for key in before["characters"]}, before["characters"])
        self.assertEqual(after["tactics"]["tactic"]["amount"],2)
        self.assertEqual(after["items"][self.codes["draft"]],2)
        self.assertEqual(response["inventoryStatus"]["characterCount"],len(after["characters"]))
        self.assertEqual(response["inventoryStatus"]["resources"],after["resources"])
        self.assertEqual(self.claim(pid)["successful"][pid]["rewards"],{})
        self.assertEqual(self.saved(),after)

    def test_full_mixed_parcel_stays_whole_and_batch_can_claim_another(self):
        full=self.stage({"item11_0000101":5,self.codes["character"]:1},"full")
        free=self.stage({self.codes["jewel"]:3},"free")
        self.capacity=len(self.saved()["characters"]);before=self.saved()
        result=self.claim(full,free)
        self.assertIn(full,result["failed"]);self.assertIn(free,result["successful"])
        after=self.saved();self.assertEqual(after["resources"],before["resources"])
        self.assertEqual(after["characters"],before["characters"])
        self.assertIn(full,after["socialInbox"]["pending"])
        self.assertNotIn(full,after["socialInbox"]["resolved"])
        self.capacity+=1
        self.assertIn(full,self.claim(full)["successful"])

    def test_allocation_failure_after_first_reward_does_not_retire_or_issue_partial_ids(self):
        pid=self.stage({self.codes["character"]:1,self.codes["equip"]:201})
        before=self.saved();self.assertIn(pid,self.claim(pid)["failed"])
        self.assertEqual(self.saved(),before)

    def test_soul_capacity_uses_original_limit_and_remains_claimable(self):
        pid=self.stage({"item11_0001101":3,self.codes["jewel"]:1})
        player=self.saved();player["souls"]["purple"]=60000;self.h.states.save(player,self.h.a["playerId"])
        self.assertIn(pid,self.claim(pid)["failed"]);self.assertEqual(self.saved(),player)
        player["souls"]["purple"]=59997;self.h.states.save(player,self.h.a["playerId"])
        self.assertIn(pid,self.claim(pid)["successful"]);self.assertEqual(self.saved()["souls"]["purple"],60000)

    def test_parallel_claims_and_reissue_do_not_mint_multiple_instances(self):
        pid=self.stage({self.codes["character"]:1});before=self.saved()
        with ThreadPoolExecutor(max_workers=8)as pool:results=list(pool.map(lambda _:self.claim(pid),range(24)))
        self.assertEqual(sum(bool(r["successful"][pid]["rewards"])for r in results),1)
        self.assertEqual(len(self.saved()["characters"]),len(before["characters"])+1)
        after=self.saved();self.assertEqual(self.stage({self.codes["character"]:1}),pid)
        self.assertEqual(self.saved(),after)

    def test_unowned_or_client_supplied_contents_cannot_grant(self):
        pid=self.stage({self.codes["equip"]:1});before=self.saved()
        result=self.fixture.call("resolveParcels",actor=self.h.b,responses={pid:"accept"})
        self.assertIn(pid,result["failed"]);self.assertEqual(self.saved(),before)
        result=self.fixture.resolve({"forged":"accept"},rewards={self.codes["equip"]:9999})
        self.assertIn("forged",result["failed"]);self.assertEqual(self.saved(),before)

    def test_invalid_definition_is_not_treated_as_overflow(self):
        player=self.saved();before=deepcopy(player)
        self.tables["item01"][self.codes["character"]]["parameterId"]="missing"
        with self.assertRaises(ValueError):grant_or_parcel(self.h.service,player,{self.codes["character"]:1},
            issuance_id="bad",authority="test",reference="bad",created_time=1000)
        self.assertEqual(player,before)

    def test_queued_source_cannot_grant_again_after_space_frees_or_parcel_is_claimed(self):
        player=self.saved();self.capacity=len(player["characters"])
        amounts={self.codes["character"]:1}
        def issue():return grant_or_parcel(self.h.service,player,amounts,
            issuance_id="queued",authority="test",reference="one-event",created_time=1000)
        self.assertEqual(issue(),amounts)
        queued=deepcopy(player);pid=next(iter(player["socialInbox"]["pending"]))
        self.capacity+=1
        self.assertEqual(issue(),amounts);self.assertEqual(player,queued)
        self.h.states.save(player,self.h.a["playerId"]);self.claim(pid)
        player=self.saved();claimed=deepcopy(player)
        self.assertEqual(issue(),amounts);self.assertEqual(player,claimed)

    def test_overflow_is_durable_exactly_once_and_retry_snapshot_repairs_lost_response(self):
        player=self.saved();self.capacity=len(player["characters"])
        amounts={self.codes["character"]:1,self.codes["draft"]:2}
        moved=grant_or_parcel(self.h.service,player,amounts,issuance_id="overflow",authority="test",reference="proof",created_time=1000)
        self.assertEqual(moved,amounts);self.assertNotIn(self.codes["draft"],player.get("items",{}))
        pid=next(iter(player["socialInbox"]["pending"]));self.h.states.save(player,self.h.a["playerId"])
        self.assertIn(pid,self.claim(pid)["failed"])
        self.capacity+=1
        save=self.h.service.save_state
        def lost(p,key):save(p,key);raise RuntimeError("lost response")
        with patch.object(self.h.service,"save_state",side_effect=lost):
            status,_=self.h.registry.dispatch("inbox/resolveParcels",{"responses":{pid:"accept"}},self.h.a)
            self.assertEqual(status,500)
        after=self.saved();reply=self.claim(pid)
        self.assertEqual(reply["successful"][pid]["rewards"],{})
        self.assertEqual(reply["inventoryStatus"]["characterCount"],len(after["characters"]))
        self.assertEqual(self.saved(),after)

    def test_exact_500_limit_and_501_rejection_do_not_partially_claim(self):
        player = self.saved()
        code = self.codes["jewel"]
        player["socialInbox"]["pending"] = {str(i): {"createdTime": 1000,
            "rewards": {code: 1}} for i in range(501)}
        self.h.states.save(player, self.h.a["playerId"])
        rejected = self.claim(*map(str, range(501)))
        self.assertFalse(rejected["succeeded"], rejected)
        self.assertEqual(self.saved(), player)
        response = self.claim(*map(str, range(500)))
        self.assertEqual(len(response["successful"]), 500)
        self.assertEqual(response["failed"], {})
        after = self.saved()
        self.assertEqual(after["items"][code], player.get("items", {}).get(code, 0) + 500)
        self.assertEqual(set(after["socialInbox"]["pending"]), {"500"})
        replay = self.claim(*map(str, range(500)))
        self.assertTrue(all(row["rewards"] == {} for row in replay["successful"].values()))
        self.assertEqual(replay["inventoryStatus"]["inboxParcelCount"], 1)
        self.assertEqual(self.saved(), after)

    def test_overlapping_500_parcel_concurrent_batches_credit_each_id_once(self):
        player = self.saved()
        code = self.codes["jewel"]
        player["socialInbox"]["pending"] = {str(i): {"createdTime": 1000,
            "rewards": {code: 1}} for i in range(600)}
        self.h.states.save(player, self.h.a["playerId"])
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda start: self.claim(*map(str, range(start, start + 500))),
                                    (0, 100, 0, 100)))
        self.assertEqual(sum(row["rewards"].get(code, 0)
            for response in results for row in response["successful"].values()), 600)
        self.assertTrue(all(response["failed"] == {} for response in results))
        after = self.saved()
        self.assertEqual(after["items"][code], player.get("items", {}).get(code, 0) + 600)
        self.assertEqual(after["socialInbox"]["pending"], {})
        self.assertEqual(len(after["socialInbox"]["resolved"]), 600)

    def test_mixed_capacity_parallel_retry_preserves_pending_and_snapshot_without_double_rewards(self):
        code = self.codes["jewel"]
        full = self.stage({code: 4, "item11_0000201": 5}, "wood-full")
        free = self.stage({code: 3}, "free-stack")
        player = self.saved()
        player["resources"]["wood"]["amount"] = player["resources"]["wood"]["maxAmount"]
        self.h.states.save(player, self.h.a["playerId"])
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda _: self.claim(full, free), range(8)))
        self.assertTrue(all(set(r["failed"]) == {full} for r in results))
        self.assertEqual(sum(r["successful"][free]["rewards"].get(code, 0) for r in results), 3)
        after = self.saved()
        self.assertEqual(after["resources"], player["resources"])
        self.assertEqual(after["items"].get(code, 0), player["items"].get(code, 0) + 3)
        self.assertEqual(set(after["socialInbox"]["pending"]), {full})
        self.assertNotIn(full, after["socialInbox"]["resolved"])
        after["resources"]["wood"]["amount"] -= 5
        self.h.states.save(after, self.h.a["playerId"])
        response = self.claim(full, free)
        self.assertEqual(response["failed"], {})
        self.assertEqual(response["successful"][free]["rewards"], {})
        self.assertEqual(response["successful"][full]["rewards"], {code: 4., "item11_0000201": 5.})
        claimed = self.saved()
        replay = self.claim(full, free)
        self.assertEqual(replay["inventoryStatus"]["resources"], claimed["resources"])
        self.assertEqual(replay["inventoryStatus"]["inboxParcelCount"], 0)
        self.assertTrue(all(row["rewards"] == {} for row in replay["successful"].values()))
        self.assertEqual(self.saved(), claimed)
        replay["inventoryStatus"]["resources"]["wood"]["amount"] = -1
        self.assertEqual(self.saved(), claimed)

    def test_identical_display_names_keep_item_ids_separate_and_same_id_stacks(self):
        code, other = self.codes["jewel"], "item08_9999902"
        self.tables["item08"][code]["name"] = "same-name"
        self.tables["item08"][other] = {**self.tables["item08"][code], "parameterId": "another-jewel"}
        first = self.stage({code: 2, other: 3}, "same-name-1")
        second = self.stage({code: 4}, "same-name-2")
        before = self.saved()
        response = self.claim(first, second)
        self.assertEqual(response["failed"], {})
        after = self.saved()
        self.assertEqual(after["items"].get(code, 0), before["items"].get(code, 0) + 6)
        self.assertEqual(after["items"].get(other, 0), before["items"].get(other, 0) + 3)
        self.assertEqual(self.claim(first, second)["successful"],
                         {first: {"rewards": {}}, second: {"rewards": {}}})
        self.assertEqual(self.saved(), after)

    def test_stack_integer_overflow_rolls_back_whole_parcel_and_later_parcel_succeeds(self):
        code, other = self.codes["jewel"], self.codes["artifact"]
        full = self.stage({other: 5, code: 2}, "stack-overflow")
        free = self.stage({other: 3}, "other-stack")
        player = self.saved()
        player["items"][code] = 2147483646
        self.h.states.save(player, self.h.a["playerId"])
        response = self.claim(full, free)
        self.assertEqual(set(response["failed"]), {full})
        self.assertEqual(set(response["successful"]), {free})
        after = self.saved()
        self.assertEqual(after["items"][code], 2147483646)
        self.assertEqual(after["items"].get(other, 0), player["items"].get(other, 0) + 3)
        self.assertIn(full, after["socialInbox"]["pending"])
        # Exact integer maximum is supported without wrapping or clipping.
        after["items"][code] -= 1
        self.h.states.save(after, self.h.a["playerId"])
        self.assertEqual(self.claim(full)["failed"], {})
        self.assertEqual(self.saved()["items"][code], 2147483647)

    def test_distinct_item_ids_aliasing_one_tactic_accumulate_atomically(self):
        code, alias = self.codes["tactics"], "item03_9999902"
        self.tables["item03"][alias] = deepcopy(self.tables["item03"][code])
        parcel = self.stage({code: 2, alias: 3}, "tactic-alias")
        self.assertEqual(self.claim(parcel)["failed"], {})
        after = self.saved()
        self.assertEqual(after["tactics"]["tactic"]["amount"], 5)
        self.assertEqual(self.claim(parcel)["successful"][parcel]["rewards"], {})
        self.assertEqual(self.saved(), after)
