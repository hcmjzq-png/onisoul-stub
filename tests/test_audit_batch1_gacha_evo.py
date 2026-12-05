"""Batch 1-C: legal presets, successful awakening and bounded retry receipts.

Production-table cases require ONI_AUDIT_TABLE_DIR and skip when it is absent.
They never connect to MySQL, change assets, or run a client.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
import json
import os
from pathlib import Path
from threading import RLock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app.business import ordinary_lottery as lottery
from app.business.card_issuance import CARD_ISSUANCE, CardChannel, CardIssuance
from app.business.character_evolution import CharacterEvolution
from app.business.character_inheritance import CharacterInheritance
from app.business.character_skill_policy import AWAKENING_SLOTS, CharacterSkillPolicy
from app.business.decks import character_payload, character_wire
from app.business.gameplay import GameplayService
from app.protocol.legacy_msgpack import NativeMsgpackResponse, pack, unpack
from app.tables import MissingTableError, TableCatalog
from tests import test_character_evolution as existing_evolution

TABLE_DIR = Path(os.environ["ONI_AUDIT_TABLE_DIR"]) if os.environ.get("ONI_AUDIT_TABLE_DIR") else None
BASE = "chara1_00001_01"
# Actual original refresh IDs; the small metadata below is a test fixture.
CODES = ("skill1_02003_01", "skill1_07077_01", "skill1_06388_01")


def small_catalog() -> SimpleNamespace:
    tables = {"skill": {code: {"id": code, "type": "battle", "inheritClass": ["all"],
                               "inheritGrade": 1, "inheritConditions": [], "desc": "desc",
                               "inheritFlag": True, "inheritRatio": 65, "rarity": 1,
                               "minActivateRatio": 100, "maxActivateRatio": 100, "changeLevel": 1,
                               "conditionType": "normal", "sign": "none", "condition1B": "none"}
                         for code in CODES},
              "skillMessage.json": {"desc": {"tw": "自身的攻击上升10%。"}}}
    for grade in AWAKENING_SLOTS.values():
        tables[f"skillRefreshG{grade}"] = {code: {"id": code, "rate": 1, "rate_credit": 1}
                                            for code in CODES}
    return SimpleNamespace(load=tables.__getitem__, tables=tables)


def service_for(catalog) -> SimpleNamespace:
    service = SimpleNamespace(catalog=catalog,
        _possession_limits=lambda player: {"character": {"result": 10000}},
        _player_id=lambda session: (session or {}).get("playerId"),
        _failure=lambda api, error: {"succeeded": False, "errorReason": error})
    service._new_character = GameplayService._new_character.__get__(service)
    return service


def player_for(catalog, skills: dict | None = None) -> dict:
    card = service_for(catalog)._new_character(BASE, catalog.load("character")[BASE], skills={})
    card["skills"] = deepcopy(skills or {})
    return {"entity": {"created": True}, "characters": {"1": card}, "storedCharacters": {},
            "resources": {"gold": {"amount": 10000000}}, "counters": {}, "decks": {}}


def evolve_once(engine, player, grade: int) -> dict:
    card = player["characters"]["1"]
    card.update(grade=float(grade), level=float(engine.row("characterGrade", str(grade))["levelCap"]))
    player["characters"]["2"] = engine.service._new_character(BASE, engine.row("character", BASE))
    # Equal-grade material has original-table 100% odds.
    player["characters"]["2"]["grade"] = float(grade)
    return engine.evolve(player, {"baseId": 1, "materialId": 2, "itemId": "empty"})


class SkillPolicyTests(unittest.TestCase):
    def test_presets_are_three_distinct_visible_but_locked_skills(self):
        policy = CharacterSkillPolicy(small_catalog())
        with patch("app.business.character_skill_policy.choice", side_effect=lambda rows: rows[0]):
            skills = policy.initial({"troopClass": "blade", "sex": "male"})
        self.assertEqual({slot: row["learning"] for slot, row in skills.items()}, AWAKENING_SLOTS)
        self.assertEqual(len({row["id"] for row in skills.values()}), 3)
        self.assertTrue(all(row["learning"] > 1 and row["visible"] for row in skills.values()))
        self.assertTrue(all(row["level"] == 1 and row["exp"] == 0 for row in skills.values()))

    def test_conservative_class_sex_grade_and_duplicate_filters(self):
        catalog = small_catalog()
        definitions = catalog.tables["skill"]
        definitions[CODES[0]]["inheritClass"] = ["spear"]
        definitions[CODES[1]]["inheritConditions"] = ["sex_invalid_male_unknown"]
        policy = CharacterSkillPolicy(catalog)
        source = {"troopClass": "blade", "sex": "male"}
        self.assertEqual(policy.select(source, 2, set())["id"], CODES[2])
        with self.assertRaises(ValueError):
            policy.select(source, 2, {CODES[2]})
        definitions[CODES[2]]["inheritGrade"] = 4
        with self.assertRaises(ValueError):
            policy.select(source, 2, set())
        self.assertEqual(policy.select(source, 4, set())["id"], CODES[2])
        definitions[CODES[2]]["inheritConditions"] = ["unknown_constraint"]
        with self.assertRaises(ValueError):
            policy.select(source, 4, set())

    def test_generic_pool_rejects_red_skills_even_when_otherwise_eligible(self):
        catalog = small_catalog()
        catalog.tables["skill"][CODES[0]]["rarity"] = 2
        with patch("app.business.character_skill_policy.choice", side_effect=lambda rows: rows[0]):
            skill = CharacterSkillPolicy(catalog).select({"troopClass": "blade", "sex": "male"}, 2, set())
        self.assertEqual(skill["id"], CODES[1])

    def test_missing_assets_and_bad_references_never_fabricate_skills(self):
        catalog = small_catalog()
        catalog.tables["skillRefreshG2"]["bad"] = {"id": "bad"}
        with self.assertRaises(ValueError):
            CharacterSkillPolicy(catalog).initial({})
        catalog.load = lambda name: (_ for _ in ()).throw(MissingTableError(name))
        with self.assertRaisesRegex(ValueError, "stub has no assets"):
            CharacterSkillPolicy(catalog).initial({})


class EvolutionClosureTests(unittest.TestCase):
    def setUp(self):
        self.catalog = existing_evolution.EvolutionCatalog()
        self.catalog.samples.update(small_catalog().tables)
        # Existing numeric fixtures only sample low grades. Evolution checks
        # presence of level rows; these empty unit fixtures claim no growth data.
        for grade, row in self.catalog.load("characterGrade").items():
            for level in (1, row["levelCap"]):
                self.catalog.samples["characterLevel"].setdefault(f"{grade}_{level}", {})
        self.engine = CharacterEvolution(service_for(self.catalog))

    def test_new_presets_awaken_only_at_g2_g4_g6_and_preserve_stats(self):
        skills = CharacterSkillPolicy(self.catalog).initial(self.catalog.load("character")[BASE])
        player = player_for(self.catalog, skills)
        before_stats = {key: player["characters"]["1"][key]
                        for key in ("atk", "def", "int", "atkAdd", "defAdd", "intAdd")}
        for grade in range(1, 7):
            with self.subTest(new_grade=grade + 1):
                result = evolve_once(self.engine, player, grade)
                expected = {slot: value for slot, value in skills.items() if value["learning"] == grade + 1}
                self.assertEqual(result["learningSkills"], expected)
                self.assertEqual(player["characters"]["1"]["skills"], skills)
                self.assertEqual(result["characterData"], character_wire(player["characters"]["1"]))
                self.assertEqual({key: result["characterData"][key] for key in before_stats}, before_stats)
                self.assertEqual({row["id"] for row in result["characterData"]["skills"].values()
                                  if row["learning"] <= grade + 1},
                                 {row["id"] for row in skills.values() if row["learning"] <= grade + 1})

    def test_old_empty_card_fills_only_crossed_slot_and_never_touches_other_cards(self):
        player = player_for(self.catalog)
        untouched = deepcopy(player["characters"]["1"])
        player["characters"]["9"] = deepcopy(untouched)
        for grade in range(1, 7):
            result = evolve_once(self.engine, player, grade)
            expected_slots = {slot for slot, threshold in AWAKENING_SLOTS.items() if threshold <= grade + 1}
            self.assertEqual(set(player["characters"]["1"]["skills"]), expected_slots)
            self.assertEqual(len(result["learningSkills"]), int(grade + 1 in (2, 4, 6)))
            self.assertEqual(player["characters"]["9"], untouched)
        self.assertEqual(len({row["id"] for row in player["characters"]["1"]["skills"].values()}), 3)
        # A previously empty G5 card gains only its newly crossed G6 skill.
        player = player_for(self.catalog)
        result = evolve_once(self.engine, player, 5)
        self.assertEqual(set(player["characters"]["1"]["skills"]), {"2"})
        self.assertEqual(set(result["learningSkills"]), {"2"})

    def test_existing_legacy_thresholds_are_preserved_at_g7(self):
        legacy_red = "skill1_03009_01"
        self.catalog.samples["skill"][legacy_red] = dict(self.catalog.samples["skill"][CODES[1]], id=legacy_red, rarity=2)
        skills = {"0": {"id": CODES[0], "learning": 1, "level": 3, "exp": 5, "visible": True},
                  "1": {"id": legacy_red, "learning": 2, "level": 2, "exp": 7, "visible": False},
                  "2": {"id": CODES[2], "learning": 8, "level": 1, "exp": 0, "visible": True}}
        player = player_for(self.catalog, skills)
        self.assertEqual(evolve_once(self.engine, player, 1)["learningSkills"], {"1": skills["1"]})
        # A saved G8 skill remains in the card and stays locked at the new cap.
        player["resources"]["gold"]["amount"] = 10000000
        result = evolve_once(self.engine, player, 6)
        self.assertEqual(result["grade"], 7)
        self.assertEqual(result["learningSkills"], {})
        self.assertEqual(result["characterData"]["skills"]["2"]["learning"], 8)
        self.assertEqual(player["characters"]["1"]["skills"], skills)

    def test_failed_evolution_neither_selects_nor_saves_awakening(self):
        player = player_for(self.catalog)
        card = player["characters"]["1"]
        card.update(grade=3.0, level=70.0)
        before = deepcopy(card)
        player["characters"]["2"] = self.engine.service._new_character(BASE, self.catalog.load("character")[BASE])
        with patch("app.business.character_evolution.randbelow", return_value=99), \
                patch.object(CharacterSkillPolicy, "select", side_effect=AssertionError("failed evolution rolled a skill")):
            result = self.engine.evolve(player, {"baseId": 1, "materialId": 2, "itemId": "empty"})
        self.assertEqual(result["result"], "failed")
        self.assertEqual(result["learningSkills"], {})
        self.assertEqual(player["characters"]["1"], before)
        self.assertNotIn("2", player["characters"])


class ReceiptWindowTests(unittest.TestCase):
    def setUp(self):
        tables = {"lottery": {"oni": {"costType": "purple", "costAmount": 1, "prize": "lottery_oni"}},
                  "lottery_oni": {"0": {"id": "item04_0000001", "weight": 1, "amount": 1}},
                  "onoff_table": {"Onikuji_V": {"enable1": True}}, "draft": {"draft1": {}},
                  "item04": {"item04_0000001": {"enable": True, "category": "draft", "parameterId": "draft1"}}}
        self.engine = lottery.OrdinaryLottery(service_for(SimpleNamespace(load=tables.__getitem__)))
        self.player = {"entity": {"created": True}, "souls": {"purple": 10000}}
        self.lock = RLock()

    @staticmethod
    def params(index: int) -> dict:
        # Descending IDs deliberately differ from JSON's sorted-key order.
        return {"operationId": f"{100000 - index:032x}", "lotteryId": "oni", "times": 1}

    @contextmanager
    def atomic(self, *, player_ids):
        self.assertEqual(player_ids, ("p",))
        with self.lock:
            unit = SimpleNamespace(players={"p": deepcopy(self.player)})
            yield unit
            self.player = unit.players["p"]

    def test_over_2048_draws_continue_and_recent_receipts_replay_after_sorted_reload(self):
        with patch.object(lottery, "randbelow", return_value=0):
            first = self.engine.settle_request(self.player, self.params(0))
            for index in range(1, 2055):
                last = self.engine.settle_request(self.player, self.params(index))
            self.assertNotEqual(first["id"], last["id"])
            self.assertEqual(len(self.player["ordinaryLotteryReceiptsV1"]), 2048)
            self.assertEqual(self.player["souls"]["purple"], 10000 - 2055)
            self.assertEqual(self.player["items"]["item04_0000001"], 2055)
            self.assertEqual(self.player["ordinaryLotteryV1"]["drawCount"], 2055)
            self.assertNotIn(self.params(0)["operationId"], self.player["ordinaryLotteryReceiptsV1"])
            self.player = json.loads(json.dumps(self.player, sort_keys=True))
            before = deepcopy(self.player)
            self.engine = lottery.OrdinaryLottery(self.engine.service)
            for index in (7, 1000, 2054):
                expected = before["ordinaryLotteryReceiptsV1"][self.params(index)["operationId"]]["response"]
                self.assertEqual(self.engine.settle_request(self.player, self.params(index)), expected)
            with self.assertRaises(ValueError):
                self.engine.settle_request(self.player, {**self.params(2054), "times": 2})
            self.assertEqual(self.player, before)
            self.engine.settle_request(self.player, self.params(2055))
            self.assertNotIn(self.params(7)["operationId"], self.player["ordinaryLotteryReceiptsV1"])
            self.assertIn(self.params(8)["operationId"], self.player["ordinaryLotteryReceiptsV1"])

    def test_old_receipts_need_no_migration_and_failed_draw_does_not_evict(self):
        old = {self.params(i)["operationId"]: {"intent": {"lotteryId": "oni", "times": 1},
                                                "response": {"id": f"old-{i}"}} for i in range(2050)}
        self.player["ordinaryLotteryReceiptsV1"] = old
        self.player["souls"]["purple"] = 0
        before = deepcopy(self.player)
        with self.assertRaises(ValueError):
            self.engine.settle_request(self.player, self.params(2050))
        self.assertEqual(self.player, before)
        self.assertEqual(self.engine.settle_request(self.player, self.params(2049)), {"id": "old-2049"})
        self.player["souls"]["purple"] = 10
        with patch.object(lottery, "randbelow", return_value=0):
            self.engine.settle_request(self.player, self.params(2050))
        self.assertEqual(len(self.player["ordinaryLotteryReceiptsV1"]), 2048)
        self.assertIn(self.params(2050)["operationId"], self.player["ordinaryLotteryReceiptsV1"])

    def test_same_operation_concurrent_draws_commit_one_debit_and_replay(self):
        with patch.object(lottery.state, "atomic", self.atomic), patch.object(lottery, "randbelow", return_value=0):
            with ThreadPoolExecutor(max_workers=8) as pool:
                results = list(pool.map(lambda _: self.engine.draw(self.params(0), {"playerId": "p"}), range(16)))
        self.assertTrue(all(isinstance(result, NativeMsgpackResponse) for result in results))
        self.assertTrue(all(result["id"] == results[0]["id"] for result in results))
        self.assertEqual(self.player["souls"]["purple"], 9999)
        self.assertEqual(self.player["items"]["item04_0000001"], 1)

    def test_cas_failure_cannot_commit_debit_receipt_or_eviction(self):
        before = deepcopy(self.player)

        @contextmanager
        def conflict(**kwargs):
            yield SimpleNamespace(players={"p": deepcopy(self.player)})
            raise lottery.state.StateConflictError("simulated CAS conflict")

        with patch.object(lottery.state, "atomic", conflict), patch.object(lottery, "randbelow", return_value=0):
            with self.assertRaises(lottery.state.StateConflictError):
                self.engine.draw(self.params(0), {"playerId": "p"})
        self.assertEqual(self.player, before)


@unittest.skipUnless(TABLE_DIR is not None and TABLE_DIR.is_dir(), "production tables unavailable; set ONI_AUDIT_TABLE_DIR")
class ProductionTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = TableCatalog(TABLE_DIR)
        cls.service = service_for(cls.catalog)

    def assert_legal_skills(self, card: dict) -> None:
        from app.business.character_skill_eligibility import issuance_rule_status
        source = self.catalog.load("character")[card["baseId"]]
        if CharacterSkillPolicy.material(source):
            self.assertEqual(card["skills"], {})
            return
        self.assertEqual(set(card["skills"]), set(AWAKENING_SLOTS))
        self.assertEqual(len({row["id"] for row in card["skills"].values()}), 3)
        policy = CharacterSkillPolicy(self.catalog)
        for slot, threshold in AWAKENING_SLOTS.items():
            row = card["skills"][slot]
            self.assertEqual(row["learning"], threshold)
            self.assertGreater(row["learning"], card["grade"])
            self.assertIn(row["id"], self.catalog.load(f"skillRefreshG{threshold}"))
            self.assertNotIn(row["id"], policy.reserved_ids)
            definition = self.catalog.load("skill")[row["id"]]
            self.assertEqual(issuance_rule_status(definition, self.catalog.load("skillMessage.json")), "ready")
            self.assertEqual(definition["rarity"], 1)
            self.assertGreater(CharacterInheritance.odds(definition, source, threshold), 0)

    def test_original_pool_counts_ids_and_absence_of_innate_mapping(self):
        for grade, count in ((2, 200), (4, 235), (6, 158)):
            pool = self.catalog.load(f"skillRefreshG{grade}")
            self.assertEqual(len(pool), count)
            self.assertTrue(set(pool) <= self.catalog.load("skill").keys())
            self.assertTrue(all(set(row) == {"id", "rate", "rate_credit"} for row in pool.values()))
        self.assertEqual(len(self.catalog.load("character")), 3814)
        self.assertFalse(any("skill" in key.lower() for row in self.catalog.load("character").values() for key in row))

    def test_all_ordinary_pool_character_prizes_deliver_real_locked_skills_and_native_wire(self):
        engine = lottery.OrdinaryLottery(self.service)
        switches = self.catalog.load("onoff_table")
        opened = {pool for pool, switch in lottery.POOLS.items() if switches[switch]["enable1"]}
        self.assertEqual(opened, {"oni", "turf_war", "green", "yellow", "black"})
        for pool in lottery.POOLS:
            if pool in opened:
                self.assert_pool_character_prizes(engine, pool)
                continue
            with self.assertRaisesRegex(ValueError, "未开放"):
                engine.configuration(pool, 1)
            simulated = {**switches, lottery.POOLS[pool]: {"enable1": True}}
            with patch.object(engine, "table", side_effect=lambda name: simulated if name == "onoff_table"
                              else self.catalog.load(name)):
                self.assert_pool_character_prizes(engine, pool, require_all=False)

    def assert_pool_character_prizes(self, engine: lottery.OrdinaryLottery, pool: str, *, require_all: bool = True) -> None:
        color, cost, _, rows, excluded = engine.configuration(pool, 1)
        if require_all:
            self.assertEqual(excluded, [])
        self.assertTrue(any(category == "character" for _, _, _, category in rows), pool)
        offset = 0
        for code, weight, _, category in rows:
            if category == "character":
                with self.subTest(pool=pool, prize=code):
                    player = {"entity": {"created": True}, "souls": {color: cost}}
                    with patch.object(lottery, "randbelow", return_value=offset):
                        payload = engine.settle_request(player, {"lotteryId": pool, "times": 1,
                                                                "operationId": "a" * 32})
                    card = payload["characters"]["0"]
                    self.assert_legal_skills(card)
                    saved = next(iter(player["characters"].values()))
                    self.assertEqual(saved[CARD_ISSUANCE], CardIssuance(CardChannel.SOUL, pool).record())
                    self.assertEqual(character_payload(saved), card)
                    native = NativeMsgpackResponse(payload).native_payload()
                    self.assertEqual(unpack(pack(native))["characters"][0]["skills"], card["skills"])
            offset += weight

    def test_production_new_and_legacy_cards_awaken_g2_g4_g6_without_duplicates(self):
        engine = CharacterEvolution(self.service)
        for legacy in (False, True):
            skills = {} if legacy else CharacterSkillPolicy(self.catalog).initial(self.catalog.load("character")[BASE])
            player = player_for(self.catalog, skills)
            for grade in range(1, 6):
                with self.subTest(legacy=legacy, new_grade=grade + 1):
                    result = evolve_once(engine, player, grade)
                    self.assertEqual(len(result["learningSkills"]), int(grade + 1 in (2, 4, 6)))
                    saved = player["characters"]["1"]["skills"]
                    self.assertEqual(len({row["id"] for row in saved.values()}), len(saved))
                    for row in result["learningSkills"].values():
                        self.assertEqual(row["learning"], grade + 1)
                        self.assertIn(row["id"], self.catalog.load(f"skillRefreshG{grade + 1}"))
                    self.assertFalse(any(row["learning"] <= grade for row in result["learningSkills"].values()))

    def test_production_full_inventory_rolls_back_souls_ids_and_skills(self):
        service = service_for(self.catalog)
        service._possession_limits = lambda player: {"character": {"result": 0}}
        engine = lottery.OrdinaryLottery(service)
        player = {"entity": {"created": True}, "souls": {"purple": 100}}
        before = deepcopy(player)
        rows = engine.configuration("oni", 1)[3]
        offset = 0
        for _, weight, _, category in rows:
            if category == "character":
                break
            offset += weight
        with patch.object(lottery, "randbelow", return_value=offset):
            with self.assertRaises(ValueError):
                engine.settle_request(player, {"lotteryId": "oni", "times": 1, "operationId": "a" * 32})
        self.assertEqual(player, before)


if __name__ == "__main__":
    unittest.main()
