"""Item #60: portable original-row validation and all new-card entry points.

ONI_AUDIT_TABLE_DIR opts into a read-only comparison with the full installed
tables. No test here opens a database, service, client, or writes any asset.
"""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
from random import Random
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.business.character_skill_eligibility import issuance_rule_status
from app.business.character_skill_policy import AWAKENING_SLOTS, CharacterSkillPolicy
from app.business.character_unique_skills import SLOT_NAMES, load_config, validate_config
from app.business.combat_rules import Fighter, SkillBattleMode, battle_skill_rule
from app.business.gameplay import GameplayService
from app.business.item_delivery import ItemDelivery
from app.business.player_skill_effects import skill_description
from app.business.skill_growth import HARD_CURVE_FALLBACKS, experience_required, grow_skill
from app.business.story_battle_replay import StoryReplayCombat
from app.business.story_rewards import StoryRewards
from app.business.vs_combat import VsCombat
from app.tables import MissingTableError, TableCatalog

FIXTURE = Path(__file__).with_name("fixtures") / "character_skill_generation.json"
FIRST = "chara1_00318_01"


def fixture_tables() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf8"))


def service_for(tables: dict) -> GameplayService:
    service = GameplayService(catalog=SimpleNamespace(load=tables.__getitem__))
    service._possession_limits = lambda player: {"character": {"result": 10000}}
    return service


class CharacterSkillGenerationTests(unittest.TestCase):
    def setUp(self):
        self.tables = fixture_tables()
        self.service = service_for(self.tables)
        self.config = deepcopy(load_config())

    def assert_presets(self, card: dict) -> None:
        self.assertEqual({slot: skill["learning"] for slot, skill in card["skills"].items()}, AWAKENING_SLOTS)
        self.assertEqual(len({skill["id"] for skill in card["skills"].values()}), 3)
        self.assertTrue(all(skill["visible"] is True and skill["level"] == 1 and skill["exp"] == 0
                            for skill in card["skills"].values()))

    def test_config_covers_41_real_versions_all_factions_and_four_pools_yellow_is_material_only(self):
        configured = self.config["characters"]
        self.assertEqual(len(configured), 41)
        self.assertEqual({self.tables["character"][cid]["attribute"] for cid in configured}, {"oni", "human", "evil"})
        memberships = self.tables["open_pool_characters"]
        self.assertEqual(len(memberships), 5)
        self.assertEqual(memberships["lottery_yellow"], [])
        self.assertTrue(all(ids for name, ids in memberships.items() if name != "lottery_yellow"))
        self.assertEqual(set().union(*(set(ids) for ids in memberships.values())), set(configured))
        for cid, entry in configured.items():
            self.assertEqual(self.tables["character"][cid]["id"], cid)
            self.assertEqual(entry["source"], "curated_table_compat")
            self.assertIn("待验证", entry["note"])
            for rule in entry["slots"].values():
                for item in rule["pool"]:
                    definition = self.tables["skill"][item["skill_id"]]
                    self.assertEqual(definition["id"], item["skill_id"])
                    self.assertEqual(self.tables["skillMessage.json"][definition["name"]]["tw"], item["skill_name"])
                    self.assertGreaterEqual(definition["rarity"], 2)
                    self.assertTrue(not definition["inheritFlag"] or definition["inheritConditions"])
                    self.assertEqual(issuance_rule_status(definition, self.tables["skillMessage.json"]), "ready")

    def test_every_configured_skill_passes_real_vs_preflight_and_story_effect_dispatch(self):
        ids = {item["skill_id"] for entry in self.config["characters"].values()
               for rule in entry["slots"].values() for item in rule["pool"]}
        for code in ids:
            with self.subTest(skill=code):
                row = self.tables["skill"][code]
                row = dict(row, _description=skill_description(self.tables["skillMessage.json"], row))
                fighter = Fighter("attacker", "1st", {"atk": 2000, "def": 1000, "int": 1500},
                                  "oni", skills=[(row, 1)])
                rival = Fighter("defender", "1st", {"atk": 1000, "def": 1000, "int": 1000}, "evil")
                versus = VsCombat([fighter], [rival], Random(60), {}, {})
                self.assertEqual(versus.unsupported, {})
                story = StoryReplayCombat([fighter], [rival], Random(60), SkillBattleMode.STORY_MONSTER, pve=True)
                self.assertTrue(story.effects(row))
                self.assertEqual(battle_skill_rule(row, pve=True)[1], "ready")

    def test_100_rolls_per_character_have_expected_unique_and_generic_combinations(self):
        rng = Random(60)
        policy = CharacterSkillPolicy(self.service.catalog)
        with patch("app.business.character_skill_policy.randbelow", side_effect=rng.randrange), patch(
                "app.business.character_skill_policy.choice", side_effect=rng.choice):
            for cid, entry in self.config["characters"].items():
                samples = [policy.initial(self.tables["character"][cid]) for _ in range(100)]
                with self.subTest(character=cid):
                    for skills in samples:
                        self.assert_presets({"skills": skills})
                    self.assertGreater(len({tuple(skill["id"] for skill in sample.values()) for sample in samples}), 1)
                    for slot, threshold in AWAKENING_SLOTS.items():
                        rule = entry["slots"].get(SLOT_NAMES[threshold])
                        if rule is None:
                            continue
                        unique_ids = {item["skill_id"] for item in rule["pool"]}
                        hits = [sample[slot]["id"] for sample in samples if sample[slot]["id"] in unique_ids]
                        self.assertGreater(len(hits), 10)
                        self.assertLess(len(hits), 80)
                        self.assertEqual(set(hits), unique_ids)
                        self.assertTrue(all(sample[other]["id"] not in unique_ids for sample in samples
                                            for other in AWAKENING_SLOTS if other != slot))

    def test_explicit_skills_including_empty_dict_are_preserved_and_copied(self):
        source = self.tables["character"][FIRST]
        legacy = {"1": dict(id="explicit-test", learning=2, level=9, exp=55, visible=False)}
        with patch.object(CharacterSkillPolicy, "initial", side_effect=AssertionError("rerolled")):
            card = self.service._new_character(FIRST, source, skills=legacy)
            self.assertEqual(card["skills"], legacy)
            card["skills"]["1"]["exp"] = 0
            self.assertEqual(legacy["1"]["exp"], 55)
            self.assertEqual(self.service._new_character(FIRST, source, skills={})["skills"], {})

    def test_materials_get_no_random_skills_but_explicit_inheritance_donors_survive(self):
        for cid in ("chara1_01566_01", "chara1_01583_01", "chara1_01341_01"):
            source = self.tables["character"][cid]
            self.assertEqual(self.service._new_character(cid, source)["skills"], {})
            explicit = {"0": dict(id="explicit-donor", learning=1, level=1, exp=0, visible=True)}
            self.assertEqual(self.service._new_character(cid, source, skills=explicit)["skills"], explicit)

    def test_explicit_native_debug_blueprints_do_not_mix_or_reroll_random_slots(self):
        from tests.test_local_character_debug import LocalCharacterDebugTest

        harness = LocalCharacterDebugTest()
        self.addCleanup(harness.doCleanups)
        harness.setUp()
        with patch.object(CharacterSkillPolicy, "initial", side_effect=AssertionError("randomized explicit debug blueprint")):
            card = harness.debug.blueprint(harness.base, {}, harness.params["skills"])
            self.assertEqual(set(card["skills"]), {"3"})
            harness.debug.create("test", harness.params)
            before = deepcopy(harness.player)
            harness.debug.create("test", harness.params)
        self.assertEqual(harness.player, before)

    def test_itemdelivery_starters_and_mission_tutorial_use_same_factory(self):
        source = self.tables["character"][FIRST]
        self.tables["item01"] = {"item01_0031801": dict(enable=True, category="character", parameterId=FIRST)}
        self.tables["beginning_equipment"] = {"country01": {"questCharacters": ["item01_0031801"]}}
        self.assert_presets(self.service._initial_characters("country01")["1"])
        player = {"characters": {}, "counters": {}}
        ItemDelivery(self.service).grant(player, {"item01_0031801": 2})
        for card in player["characters"].values():
            self.assert_presets(card)
        self.service._tutorial_card_sources = lambda items: {"item01_0031801": (FIRST, source)}
        self.service._grant_tutorial_cards(player, {"item01_0031801": 1})
        self.assert_presets(player["characters"]["3"])

    def test_mission_and_story_rewards_keep_presets_without_refilling_legacy_cards(self):
        item = "item01_0031801"
        source = "quest_1_0001_test"
        self.tables["item01"] = {item: dict(enable=True, category="character", parameterId=FIRST)}
        self.tables["quest_1_0001_reward"] = {source: dict(
            itemId1=item, group1="fixed", ratio1min=100, ratio1max=100, count1min=1, count1max=1)}
        legacy = self.service._new_character(FIRST, self.tables["character"][FIRST], skills={})
        player = dict(characters={"1": deepcopy(legacy)}, counters={}, items={},
                      resources={"gold": {"amount": 0}}, entity={"country": "country01"})
        self.service._grant_items(player, {item: 1}, issuance_id="politic-mission:test", reference="test")
        self.assert_presets(player["characters"]["2"])
        rewards = StoryRewards(self.service)
        receipt = rewards.issue(player, source, "first:1:1:1", "seed", 1000)
        self.assertEqual(receipt["characterIds"], ["3"])
        self.assert_presets(player["characters"]["3"])
        self.assertEqual(player["characters"]["1"], legacy)
        after = deepcopy(player)
        self.assertTrue(rewards.issue(player, source, "first:1:1:1", "seed", 1001)["replay"])
        self.assertEqual(player, after)

    def test_active_debug_lottery_generates_presets_and_replays_without_reroll(self):
        from tests.test_local_lottery import LocalLotteryTests

        harness = LocalLotteryTests()
        self.addCleanup(harness.doCleanups)
        harness.setUp()
        game = harness.service.service
        old_load = game.catalog.load
        game.catalog.load = lambda name: self.tables[name] if name.startswith("skill") else old_load(name)
        game._new_character = GameplayService._new_character.__get__(game)
        harness.service.prepare(harness.pid, "oni", 2)
        first = harness.service.draw(harness.params, harness.session)
        for card in first["characters"].values():
            self.assert_presets(card)
        before = deepcopy(harness.player)
        with patch.object(CharacterSkillPolicy, "initial", side_effect=AssertionError("rerolled receipt")):
            again = harness.service.draw(harness.params, harness.session)
        self.assertEqual(again["characters"], first["characters"])
        self.assertEqual(harness.player, before)

    def test_local_paid_booster_generates_presets_and_replays_original_cards(self):
        from tests.test_local_paid_booster import PaidBoosterTest

        harness = PaidBoosterTest()
        self.addCleanup(harness.doCleanups)
        harness.setUp()
        harness.tables.update({name: value for name, value in self.tables.items() if name.startswith("skill")})
        harness.service.prepare("local")
        first = harness.buy()
        self.assertTrue(first["succeeded"], first)
        for card in first["characters"].values():
            self.assert_presets(card)
        before = deepcopy(harness.player)
        with patch.object(CharacterSkillPolicy, "initial", side_effect=AssertionError("rerolled receipt")):
            again = harness.buy()
        self.assertEqual(again["characters"], first["characters"])
        self.assertEqual(harness.player, before)

    def test_broken_or_vs_only_or_politic_skills_cannot_enter_default_pool(self):
        pool = self.tables["skillRefreshG2"]
        original = self.tables["skill"][next(iter(pool))]
        for code, changes in (("missing-description", {"desc": "missing"}),
                              ("unsupported", {"desc": "broken"}),
                              ("vs-only", {"battleType": [1]}), ("politic", {"type": "politic"})):
            self.tables["skill"][code] = dict(original, id=code, **changes)
            pool[code] = dict(id=code, rate=1, rate_credit=1)
        self.tables["skillMessage.json"]["broken"] = {"tw": "不存在的神奇效果。"}
        policy = CharacterSkillPolicy(self.service.catalog, config={"characters": {}})
        for _ in range(100):
            self.assertNotIn(policy.select({}, 2, set())["id"], {"missing-description", "unsupported", "vs-only", "politic"})

    def test_invalid_config_probabilities_weights_slots_and_duplicates_fail_validation(self):
        for field, value in (("chance", -0.01), ("chance", 1), ("chance", 1.01), ("chance", True),
                             ("chance", float("nan")), ("mode", "guaranteed"),
                             ("weight", 0), ("weight", -1), ("weight", float("inf")), ("weight", True)):
            config = deepcopy(self.config)
            rule = next(iter(config["characters"][FIRST]["slots"].values()))
            rule.update(mode="chance", chance=0.5)
            if field == "weight":
                rule["pool"][0][field] = value
            else:
                rule[field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate_config(config)
        config = deepcopy(self.config)
        entry = config["characters"][FIRST]
        entry["slots"]["g4"] = deepcopy(entry["slots"]["g2"])
        with self.assertRaises(ValueError):
            validate_config(config)

    def test_weighted_unique_pool_uses_exact_decimal_weights_and_boundary_tickets(self):
        rule = self.config["characters"][FIRST]["slots"]["g2"]
        rule["pool"][0]["weight"], rule["pool"][1]["weight"] = 0.1, 0.3
        policy = CharacterSkillPolicy(self.service.catalog, config=validate_config(self.config))
        for ticket, expected in ((0, 0), (1, 1), (3, 1)):
            with patch("app.business.character_skill_policy.randbelow", side_effect=[0, ticket]) as choose:
                result = policy.select(self.tables["character"][FIRST], 2, set())
                self.assertEqual(result["id"], rule["pool"][expected]["skill_id"])
                self.assertEqual([call.args for call in choose.call_args_list], [(2,), (4,)])

    def test_configured_skills_cannot_leak_to_another_character_version(self):
        policy = CharacterSkillPolicy(self.service.catalog, config=self.config)
        rule = self.config["characters"][FIRST]["slots"]["g2"]
        reserved = rule["pool"][0]["skill_id"]
        self.tables["skillRefreshG2"][reserved] = {"id": reserved}
        # Make the injected skill otherwise legal so only the global reservation
        # prevents it from entering the generic pool.
        self.tables["skill"][reserved].update(inheritClass=["all"], inheritGrade=1, inheritConditions=[])
        owner = self.tables["character"][FIRST]
        other = dict(owner, id=FIRST[:-2] + "99")
        with patch("app.business.character_skill_policy.randbelow", side_effect=[0, 0]):
            self.assertEqual(policy.select(owner, 2, set())["id"], reserved)

        def pick(candidates):
            self.assertNotIn(reserved, candidates)
            return candidates[0]

        with patch("app.business.character_skill_policy.choice", side_effect=pick), patch(
                "app.business.character_skill_policy.randbelow", return_value=1) as roll:
            self.assertNotEqual(policy.select(owner, 2, set())["id"], reserved)
            roll.assert_called_once_with(2)
            roll.reset_mock()
            self.assertNotEqual(policy.select(other, 2, set())["id"], reserved)
            roll.assert_not_called()

    def test_invalid_unique_reference_fails_before_itemdelivery_commit_even_on_chance_miss(self):
        rule = next(iter(self.config["characters"][FIRST]["slots"].values()))
        rule.update(mode="chance", chance=0)
        rule["pool"][0]["skill_id"] = "does-not-exist"
        self.service._character_skill_policy = CharacterSkillPolicy(self.service.catalog, config=self.config)
        self.tables["item01"] = {"item01_0031801": dict(enable=True, category="character", parameterId=FIRST)}
        player = {"characters": {}, "counters": {}}
        before = deepcopy(player)
        with self.assertRaisesRegex(ValueError, "configured unique skill"):
            ItemDelivery(self.service).grant(player, {"item01_0031801": 2})
        self.assertEqual(player, before)

    def test_declared_but_missing_refresh_assets_do_not_fabricate_empty_cards(self):
        service = GameplayService(catalog=SimpleNamespace(load=lambda name: (_ for _ in ()).throw(MissingTableError(name))))
        with self.assertRaisesRegex(ValueError, "stub has no assets"):
            service._new_character(FIRST, self.tables["character"][FIRST])


class HardSkillGrowthTests(unittest.TestCase):
    def setUp(self):
        self.tables = fixture_tables()
        self.service = SimpleNamespace(table=self.tables.__getitem__)

    def test_all_75_original_hard_skills_advance_on_original_fallback_curves(self):
        hard = {code: row for code, row in self.tables["skill"].items() if row["levelUpType"] in HARD_CURVE_FALLBACKS}
        self.assertEqual(len(hard), 75)
        for code, row in hard.items():
            with self.subTest(skill=code):
                need = self.tables["skillLevel"]["2"][HARD_CURVE_FALLBACKS[row["levelUpType"]]]
                selected = dict(id=code, level=1, exp=0)
                self.assertEqual(grow_skill(self.service, selected, need - 1), dict(id=code, level=1, exp=need-1))
                self.assertEqual(grow_skill(self.service, selected, need), dict(id=code, level=2, exp=0))
                self.assertEqual(selected, dict(id=code, level=1, exp=0))

    def test_real_hard_columns_override_fallback_and_unknown_types_still_reject(self):
        self.assertEqual(experience_required({"hard1": 77, "verySlow": 90}, {"levelUpType": "hard1"}), 77)
        with self.assertRaises(ValueError):
            experience_required({"normal": 10}, {"levelUpType": "unknown"})

    def test_story_growth_and_progress_projection_use_same_hard_curve(self):
        code = next(code for code, row in self.tables["skill"].items() if row["levelUpType"] == "hard1")
        definition = self.tables["skill"][code]
        need = experience_required(self.tables["skillLevel"]["2"], definition)
        selected = dict(id=code, learning=2, level=1, exp=need-1, visible=True)
        player = {"characters": {"1": dict(grade=2, skills={"0": selected})},
                  "decks": {"quest": {"0": {"ids": {"0": "1"}}}}}
        formation = {"deck": {"ids": {"0": "1"}}, "characters": deepcopy(player["characters"])}
        engine = StoryRewards(SimpleNamespace(catalog=SimpleNamespace(load=self.tables.__getitem__)))
        engine.grow_skills(player, 1)
        self.assertEqual((selected["level"], selected["exp"]), (2, 0))
        wire = engine.skill_wire(player, formation)
        self.assertEqual(wire["1st"]["1"]["levelUpCount"], 1)
        self.assertEqual(wire["1st"]["1"]["afterRatio"], 0)


@unittest.skipUnless(os.environ.get("ONI_AUDIT_TABLE_DIR"), "set ONI_AUDIT_TABLE_DIR for full read-only source comparison")
class InstalledSkillSourceTests(unittest.TestCase):
    def test_excerpts_and_config_ids_match_installed_original_tables(self):
        catalog = TableCatalog(os.environ["ONI_AUDIT_TABLE_DIR"])
        fixture = fixture_tables()
        for name in ("character", "skill", "skillMessage.json", "skillLevel", "skillRefreshG2", "skillRefreshG4", "skillRefreshG6"):
            original = catalog.load(name)
            for code, row in fixture[name].items():
                self.assertEqual(original[code], row, (name, code))
        for filename, digest in fixture["source"]["sha256"].items():
            self.assertEqual(sha256((catalog.table_dir / filename).read_bytes()).hexdigest(), digest, filename)
        configured = set(load_config()["characters"])
        for name, ids in fixture["open_pool_characters"].items():
            membership = {catalog.load("item01")[r["id"]].get("parameterId")
                          for r in catalog.load(name).values() if r["id"] in catalog.load("item01")}
            self.assertEqual(set(ids), membership & configured)
            if name == "lottery_yellow":
                self.assertTrue(all(CharacterSkillPolicy.material(catalog.load("character")[cid])
                                    for cid in membership if cid in catalog.load("character")))


if __name__ == "__main__":
    unittest.main()
