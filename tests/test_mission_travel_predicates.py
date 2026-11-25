"""Regression: native journey receipt must not disconnect automatic missions."""
from copy import deepcopy
import unittest

from app.business import mission_validation as missions


class TravelMissionPredicatesTests(unittest.TestCase):
    def setUp(self):
        self.code="po_mission_00144"
        self.rows={self.code:{"index":169,"bootCheckFunc":"none","needClearCount":1,
            "conditionCount1":1,"conditionTypes1":["errantryTimes"],"conditionGrades1":["any"],
            "conditionLevels1":["none"],"conditionTargets1":["none"],
            "conditionCheckers1":["eq_greater_than"],"conditionArgs1":[1]}}
        self.player={"entity":{},"missions":{"169":"O"},"missionChecks":{},"buildings":{},"counters":{}}

    def test_original_thresholds_read_only_persisted_completed_journeys(self):
        for threshold in (1,3,5):
            self.rows[self.code]["conditionArgs1"]=[threshold]
            for count in (0,threshold-1,threshold):
                player=deepcopy(self.player);player["counters"]["errantryTimes"]=count
                self.assertEqual(missions.completed(player,self.rows,{},self.code),count>=threshold)
                self.assertEqual(player["counters"]["errantryTimes"],count)

    def test_native_finish_succeeds_after_receipt_and_never_grants_mission_reward(self):
        self.player["counters"]["errantryTimes"]=1
        self.assertEqual(missions.transition(self.player,self.rows,{},self.code,"finished"),"opened")
        self.assertEqual(self.player["missions"]["169"],"F")
        self.assertNotIn("missionRewards",self.player)
        self.assertEqual(missions.transition(self.player,self.rows,{},self.code,"finished"),"finished")
        self.assertEqual(self.player["counters"]["errantryTimes"],1)

    def test_unearned_or_corrupt_counter_cannot_finish_from_client_work_value(self):
        self.player["missionProgress"]={self.code:{"workingValues":[99999]}}
        with self.assertRaisesRegex(ValueError,"completion conditions"):
            missions.transition(self.player,self.rows,{},self.code,"finished")
        self.assertEqual(self.player["missions"]["169"],"O")
        for value in (-1,True,"5"):
            self.player["counters"]["errantryTimes"]=value
            with self.assertRaises(ValueError):missions.completed(self.player,self.rows,{},self.code)
