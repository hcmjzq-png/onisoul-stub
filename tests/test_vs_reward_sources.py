from copy import deepcopy
from types import SimpleNamespace
from unittest import TestCase

from tools.audit_vs_rules import reward_sources


class VsRewardSourcesTest(TestCase):
    def test_amounts_and_other_modes_do_not_authorize_an_ordinary_vs_reward(self):
        tables = dict(reward02_battle={
            "first": dict(itemId1="item11_0000601", itemId2="item11_0000601"),
            "war": dict(itemId1="item11_0000501"),
            "raid": dict(itemId1="item11_0000101")},
            turf_war_battlefield={"field": dict(rewards0=["reward02_war", "reward02_war"])},
            raidBoss={"boss": dict(jewelReward="reward02_raid")})
        tables["reward02_battle"] = {"reward02_"+k:v for k,v in tables["reward02_battle"].items()}
        before = deepcopy(tables)
        proof = reward_sources(SimpleNamespace(load=tables.__getitem__))
        self.assertEqual(proof["rows"], 3)
        self.assertEqual(proof["rows_with_parameter"], {
            "item11_0000101": 1, "item11_0000501": 1, "item11_0000601": 1})
        self.assertEqual(proof["referenced_reward_rows"], {"turf_war_battlefield": 1, "raidBoss": 1})
        self.assertIn("unresolved", proof["ordinary_vs_selection"])
        self.assertEqual(tables, before)

    def test_missing_referenced_reward_is_an_evidence_error(self):
        tables = dict(reward02_battle={}, turf_war_battlefield={"field": {"rewards0": ["reward02_missing"]}}, raidBoss={})
        with self.assertRaisesRegex(ValueError, "reward02_missing"):
            reward_sources(SimpleNamespace(load=tables.__getitem__))
