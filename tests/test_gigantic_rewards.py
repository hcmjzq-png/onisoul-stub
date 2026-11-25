from copy import deepcopy
import json
from pathlib import Path
from unittest import TestCase

from app.business.gigantic_raids import GiganticRaids, LEDGER
from app.business.gigantic_schedule import GiganticSchedule
from tests import test_account_progress_services as fixture


class GiganticRewardTests(TestCase):
    def setUp(self):
        self.f=fixture.AccountProgressTrophyTest();self.f.setUp()
        tables=json.loads((Path(__file__).parent/'fixtures/gigantic-rewards.json').read_text(encoding='utf8'))
        for name,rows in tables.items():self.f.trophy_tables.setdefault(name,{}).update(rows)
        self.f.level(20);self.player=self.f.saved();self.now=1100
        self.g=GiganticRaids(self.f.service,clock=lambda:self.now,
            schedule=GiganticSchedule({'windows':[{'start':1000,'end':2000},{'start':10000,'end':11000}]}))
        country=str(self.player['entity']['country'])
        self.player[LEDGER]={'events':{'1000':{'points':1000000000,'claims':{},'country':country}},'operations':{}}
        self.store={'events':{'1000':{'countries':{country:{'members':{self.player['entity']['playerId']:{}}}}}}}

    def claim(self,index):
        return self.g.claim_target(self.player,dict(access='giganticRaidBoss',category='giganticRaidBossPoint',
            eventId='1000',operationId=f'{index:032x}'),store=self.store,now=self.now)

    def test_all_nine_original_tiers_deliver_once_and_lock(self):
        for index in range(1,10):
            result=self.claim(index)
            self.assertTrue(result['rewards'])
            before=deepcopy(self.player)
            self.assertEqual(self.claim(index),result)
            self.assertEqual(self.player,before)
        self.assertEqual(len(self.player[LEDGER]['events']['1000']['claims']),9)
        self.assertEqual(result['progress']['giganticRaidBossPoint'],{'level':9,'status':'lock'})

    def test_old_receipt_uses_current_period_progress_and_inventory(self):
        first=self.claim(1);self.claim(2)
        self.assertEqual(self.claim(1)['progress']['giganticRaidBossPoint']['level'],3)
        self.now=10001
        replay=self.claim(1)
        self.assertEqual(replay['rewards'],first['rewards'])
        self.assertEqual(replay['progress']['giganticRaidBossPoint'],{'level':1,'status':'accept'})
        self.assertEqual(replay['inventoryStatus']['resources'],self.player['resources'])
