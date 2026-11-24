from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase

from app.business.patrol_story import PatrolStory
from app.business.raid_battles import RaidBattles, STARTER
from app.business.raid_encounters import RaidEncounters
from tests.test_raid_gameplay import ROW, player


LEVELS = json.loads((Path(__file__).parent / 'fixtures/raids/original-level-samples.json').read_text())['raidBossLevel']
OTHER = 'raidBoss1_00019_01'


class Tables(RaidBattles):
    def definition(self, table, key):
        if table == 'raidBossLevel':
            return LEVELS[key]
        if table == 'quest_1_index':
            return {'raidBossEncountId': 'pool' if key != '0_1' else 'none'}
        if table == 'raidBossEncount':
            return {'stepMin': 2, 'stepMax': 3, 'encountRatioMin': 50,
                    'ids': [STARTER, OTHER], 'ratio': [25, 75]}
        return dict(ROW, id=key, script='stq0_800000_01')


class Rolls:
    def __init__(self, *rolls):
        self.rolls = iter(rolls)

    def randrange(self, maximum):
        result = next(self.rolls)
        assert 0 <= result < maximum
        return result


class RaidEncounterTests(TestCase):
    def setUp(self):
        self.p = player('owner')
        self.raid = Tables(None, clock=lambda: 1800000000)

    def test_original_attribute_and_payment_curves_are_selected_by_type(self):
        for kind, expected in (('slow', 280), ('normal', 460), ('fast', 640)):
            row = dict(ROW, paramUpType=kind)
            self.assertEqual(self.raid.scaled(row, 'Hp', 10), expected)
        self.assertEqual(self.raid.level_value(ROW, 100, 10000, 2, 'payment'), 206)
        self.assertEqual(self.raid.level_value(ROW, 100, 10000, 10, 'payment'), 1881)
        actual = dict(ROW, minHp=50000, maxHp=8000000)
        self.assertEqual(self.raid.scaled(actual, 'Hp', 2), 66060)
        for level, expected in ((1, 50000), (100, 8000000)):
            self.assertEqual(self.raid.scaled(actual, 'Hp', level), expected)

    def test_escape_decrements_and_win_increments_use_original_level_type(self):
        for kind, expected in (('slow', 7), ('normal', 8), ('fast', 9)):
            self.assertEqual(self.raid.next_level(dict(ROW, levelUpType=kind), 10, won=False), expected)
        self.assertEqual(self.raid.next_level(ROW, 1, won=False), 1)
        self.assertEqual(self.raid.next_level(ROW, 100, won=True), 100)
        self.assertEqual(self.raid.next_level(ROW, 10, won=True), 11)

    def test_saved_level_and_hp_survive_queries_and_expired_confirmation(self):
        ledger = self.raid.ledger(self.p)
        ledger['levels'] = {STARTER: 10}
        self.raid.spawn(self.p)
        current = ledger['encounters'][STARTER]
        self.assertEqual((current['level'], current['maxHp']), (10, 460))
        current['limitDate'] = 1
        entry = self.raid.entries(self.p, {})['player']['entry']
        self.raid.remove(self.p, {'entry': entry})
        self.assertEqual(ledger['levels'][STARTER], 7)
        self.assertEqual(self.raid.entries(self.p, {})['player'], {})
        # A new encounter reads the saved next level; confirmation did not create it.
        ledger['levels'][STARTER] = 2
        self.raid.spawn(self.p)
        self.assertEqual(ledger['encounters'][STARTER]['maxHp'], 120)

    def test_legacy_hp_is_not_reduced_when_loading_new_curves(self):
        row = dict(ROW, minHp=50000, maxHp=8000000)
        current = {'level': 2, 'hp': 130303, 'limitDate': 1800007200}
        self.assertEqual(self.raid.boss_info(row, current, 1800000000)['maxHp'], 130303)

    def test_step_bounds_weighted_candidates_and_same_transaction_receipt(self):
        producer = RaidEncounters(self.raid, rng=Rolls(49, 25))
        patrol = PatrolStory(SimpleNamespace())
        patrol.raid_encounters = producer
        args = dict(questType='story', questId=1, chapterId=1, areaId=1,
                    expectedStep=0, operationId='a'*32)
        self.assertEqual(patrol.step(self.p, args)['eventInfo']['eventType'], 0)
        args.update(expectedStep=1, operationId='b'*32)
        response = patrol.step(self.p, args)
        self.assertEqual(response['eventInfo']['eventType'], 8)
        self.assertEqual(response['eventInfo']['encountInfo']['monsterId'], OTHER)
        saved = deepcopy(self.p)
        self.assertEqual(patrol.step(self.p, args), response)
        self.assertEqual(self.p, saved)
        entry = response['eventInfo']['encountInfo']['entry']
        self.assertEqual(entry, self.raid.entries(self.p, {})['player']['entry'])

    def test_maximum_forces_encounter_and_no_existing_target_is_overwritten(self):
        producer = RaidEncounters(self.raid, rng=Rolls(99, 0))
        self.assertIsNone(producer.advance(self.p, 1, 1))
        self.assertIsNone(producer.advance(self.p, 1, 1))
        self.assertEqual(producer.advance(self.p, 1, 1)['encountInfo']['monsterId'], STARTER)
        for status in ({}, {'hp': 0}, {'limitDate': 1}):
            self.raid.active(self.p)[1].update(status)
            before = deepcopy(self.p)
            self.assertIsNone(producer.advance(self.p, 1, 1))
            self.assertEqual(self.p, before)

    def test_tutorial_and_finished_step_do_not_generate(self):
        producer = RaidEncounters(self.raid, rng=Rolls())
        self.assertIsNone(producer.advance(self.p, 0, 1))
        patrol = PatrolStory(SimpleNamespace())
        patrol.raid_encounters = producer
        patrol.area(self.p, 1, 1)['step'] = 15
        result = patrol.step(self.p, dict(questType='story', questId=1, chapterId=1,
            areaId=1, expectedStep=15, operationId='c'*32))
        self.assertEqual(result['eventInfo']['eventType'], 6)
        self.assertIsNone(self.raid.active(self.p))
