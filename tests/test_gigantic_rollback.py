from contextlib import contextmanager
from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase

from app.business.gigantic_raids import KEY,LEDGER
from tools.local_gigantic_rollback import restore


class GiganticRollbackTests(TestCase):
    def setUp(self):
        self.before={"alice":{"entity":{"country":"country01"},"souls":{"purple":10},
            "characters":{"1":{}},"localCharacterDebugHighWater":1}}
        self.rows=deepcopy(self.before)
        self.rows["alice"].update(souls={"purple":15},characters={"1":{},"2":{}},
            localCharacterDebugHighWater=2,**{LEDGER:{"events":{"1000":{"points":300}},
            "operations":{"a"*32:dict(signature="signed",eventId="1000",result={})}}})
        self.record={"events":{"1000":{"countries":{"country01":{"members":{"alice":{}}}}}}}
        self.checkpoint=dict(before=deepcopy(self.before),after=deepcopy(self.rows),
            sharedBefore=None,sharedAfter=deepcopy(self.record))

    @contextmanager
    def atomic(self,**kw):
        self.assertEqual(kw["shared_keys"],(KEY,))
        unit=SimpleNamespace(players=deepcopy(self.rows),records={KEY:deepcopy(self.record)})
        yield unit
        self.rows=unit.players;self.record=unit.records[KEY]

    def test_balances_instances_and_events_restore_with_monotonic_ids_and_tombstones(self):
        result=restore(self.checkpoint,atomic=self.atomic)
        self.assertEqual(result["retiredOperations"],1)
        self.assertEqual(self.rows["alice"]["souls"],{"purple":10})
        self.assertEqual(self.rows["alice"]["characters"],{"1":{}})
        self.assertEqual(self.rows["alice"]["localCharacterDebugHighWater"],2)
        self.assertTrue(self.rows["alice"][LEDGER]["operations"]["a"*32]["undone"])
        self.assertEqual(self.record["events"],{})

    def test_unrelated_post_checkpoint_change_survives_and_conflicting_spend_aborts(self):
        self.rows["alice"]["note"]="unrelated"
        restore(self.checkpoint,atomic=self.atomic)
        self.assertEqual(self.rows["alice"]["note"],"unrelated")
        self.setUp();self.rows["alice"]["souls"]["purple"]=16
        before=deepcopy(self.rows)
        with self.assertRaises(ValueError):restore(self.checkpoint,atomic=self.atomic)
        self.assertEqual(self.rows,before)

    def test_other_participant_and_shared_race_abort_without_mutation(self):
        self.checkpoint["sharedAfter"]["events"]["1000"]["countries"]["country01"]["members"]["bob"]={}
        with self.assertRaisesRegex(ValueError,"other participants"):
            restore(self.checkpoint,atomic=self.atomic)
        self.setUp();self.record["events"]["new"]={}
        with self.assertRaisesRegex(ValueError,"changed after sealing"):
            restore(self.checkpoint,atomic=self.atomic)

    def test_natural_other_points_and_unrelated_quest_pages_survive(self):
        for rows in (self.before,self.checkpoint["before"]):
            rows["alice"]["actionPoints"]={"politicPoint":{"point":30}}
        self.rows["alice"]["actionPoints"]={"politicPoint":{"point":40}}
        self.rows["alice"]["decks"]={"quest":{"0":{"ids":{}},"2":{"ids":{"0":"1"}}}}
        self.checkpoint["after"]=deepcopy(self.rows)
        restore(self.checkpoint,atomic=self.atomic)
        self.assertEqual(self.rows["alice"]["actionPoints"]["politicPoint"]["point"],40)
        self.assertEqual(self.rows["alice"]["decks"]["quest"],{"2":{"ids":{"0":"1"}}})
