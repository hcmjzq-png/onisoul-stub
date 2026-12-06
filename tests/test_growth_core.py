"""Item45: original PC callback contracts, real tables, memory-only transactions.

fixtures/growth_core/tables.json is a read-only extract of the installed 2014
tables: 72 equip, 117 equipSkill, 10 grades, 850 levels; refresh pools 200/235/158,
their 494 unique skill definitions, six payment rows and three helper potions.
No client, runtime directory, external service or database is changed by tests.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
import random
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import state
from app.business.decks import CHARACTER_DEBUG_HIGH_WATER, KINDS, character_wire
from app.business.equip_evolution import API as EVO
from app.business.equip_generation import EquipGeneration
from app.business.equip_powerup import GROWTH
from app.business.gameplay import GameplayService
from app.business.growth_rules import POWER_UP_RANKS, power_up_outcome
from app.business.growth_transactions import LEDGER, LIMIT
from app.business.item_delivery import EQUIP_HIGH_WATER, ItemDelivery
from app.business.registry import Registry
from app.business.skill_refresh import COINS_API, REFRESH_API, PAYMENTS
from app.business.vs_skill_effects import compile_vs_effects
from app.business.player_skill_effects import skill_description
from app.protocol.legacy_msgpack import pack, unpack
from tests import test_character_evolution as evolution_fixture
from tests import test_equip_powerup as equip_fixture
from tests import test_character_inheritance as inherit_fixture
from tests import test_audit_batch2_combat_raids_vs as combat_fixture
from tests.test_character_powerup import BASE, SMALL
from tools.gameplay_smoke import MemorySessions, MemoryState

EQUIP = equip_fixture.BASE


class GrowthCatalog(evolution_fixture.EvolutionCatalog):
    def __init__(self):
        super().__init__()
        tables = json.loads((Path(__file__).parent / "fixtures/growth_core/tables.json").read_text(encoding="utf8"))
        for name, rows in tables.items():
            self.samples.setdefault(name, {}).update(rows)
        lot = Path(__file__).parent / "fixtures/growth_core/equip_skill_lot.json"
        self.samples.update(json.loads(lot.read_text(encoding="utf8")))
        generation = json.loads((Path(__file__).parent / "fixtures/character_skill_generation.json").read_text(encoding="utf8"))
        self.samples["skill"].update(generation["skill"])
        self.samples["skillMessage.json"] = generation["skillMessage.json"]


class GrowthCoreTests(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions, self.catalog = MemoryState(), MemorySessions(), GrowthCatalog()
        self.mount()
        self.session, _ = self.game._issue_login("growth-core")
        self.game.create_player(dict(username="growth", countryId="country01",
                                    navigatorId="navi8000101", colorIndex="color1"), self.session)
        player = self.saved()
        for key, base in (("80", BASE), ("90", SMALL), ("91", BASE)):
            player["characters"][key] = self.game._new_character(base, self.catalog.load("character")[base])
        player["equips"] = {key: self.equip() for key in ("80", "90", "91")}
        player["equips"]["80"]["level"] = 50.0
        player["resources"]["gold"].update(amount=5000000, maxAmount=9999999)
        player["resources"]["credit"]["amount"] = 10000
        player["skillCoins"] = 20000
        player["items"] = {"item07_0030004": 2, "item07_0030005": 2, "item07_0060005": 2}
        self.save(player)

    def mount(self):
        self.game = GameplayService(catalog=self.catalog, load_state=self.states.load,
                                    save_state=self.states.save, session_store=self.sessions)
        self.registry = self.game.register(Registry()).register_contract_defaults()

    def equip(self, base=EQUIP):
        return EquipGeneration(self.game, draw=lambda size: 0).create(base, self.catalog.load("equip")[base])

    def saved(self):
        return self.states.load(self.session["playerId"])

    def save(self, player):
        self.states.save(player, self.session["playerId"])

    def call(self, api, **params):
        status, body = self.registry.dispatch(api, params, self.session)
        self.assertEqual(status, 200, body)
        return body

    def reject(self, api, **params):
        before = self.saved()
        body = self.call(api, **params)
        self.assertIs(body["succeeded"], False, body)
        self.assertTrue(body.get("recoverable"), body)
        self.assertNotIn("errorReason", body)
        self.assertEqual(self.saved(), before)
        return body

    def evo(self, **changes):
        return self.call(EVO, **dict(baseId=80, materialId=90, itemId="empty", **changes))

    def grade(self, grade=6):
        player = self.saved()
        player["characters"]["80"].update(grade=float(grade), level=1.0)
        self.save(player)

    def test_native_equip_preview_grade_warning_persists_the_assignment(self):
        player = self.saved()
        definition = next(row for row in self.catalog.load("equip").values()
                          if row["equipGrade"] > 1 and type(row["atkMin"]) in (int, float))
        original_equip = self.equip(definition["id"])
        player["equips"]["80"] = original_equip
        threshold = definition["equipGrade"]
        player["characters"]["80"]["grade"] = threshold - 1
        self.save(player)
        proposed = deepcopy(player["decks"])
        proposed["attack"]["0"].update(ids={"4": 80.0}, equip={"4": "80"})
        self.assertEqual(self.call("deck/setDecks", decks=proposed),
                         {"equipDeckWarning": {"0": "failedCharacterGrade"}})
        self.assertEqual(self.call("deck/getDecks")["attack"]["0"], proposed["attack"]["0"])
        self.assertEqual(self.call("common/getEquips")["80"], original_equip)
        self.assertEqual(self.saved()["equips"]["80"], original_equip)

        player = self.saved()
        player["characters"]["80"]["grade"] = threshold
        self.save(player)
        self.assertEqual(self.call("deck/setDecks", decks=proposed), {})

    def test_rank_boundaries_and_complete_config(self):
        self.assertEqual(POWER_UP_RANKS, ((1, 80, 1.0), (2, 15, 1.5), (3, 5, 2.0)))
        for ticket, expected in ((0, (1, 1.0)), (79, (1, 1.0)), (80, (2, 1.5)),
                                 (94, (2, 1.5)), (95, (3, 2.0)), (99, (3, 2.0))):
            self.assertEqual(power_up_outcome(lambda size: ticket), expected)
        for bad in (-1, 100, True):
            with self.assertRaises(ValueError):
                power_up_outcome(lambda size: bad)

    def test_character_great_and_super_add_actual_exp_and_correct_wire_rank(self):
        original = self.saved()
        for ticket, rank, exp in ((0, 1, 18), (80, 2, 27), (95, 3, 36)):
            self.save(deepcopy(original))
            with patch("app.business.growth_rules.randbelow", return_value=ticket):
                body = self.call("deck/powerUpCharacter", baseId=80, materialIds=[90], itemId="empty")
            self.assertEqual((body["powerUpRank"], body["addExp"]), (rank, exp))
            self.assertEqual(body["usedResources"], {"gold": 20.0})
            self.assertEqual(body["characterData"], character_wire(self.saved()["characters"]["80"]))
            self.assertEqual(body["addLevel"], 1 if rank == 3 else 0)
            self.assertEqual(body["characterData"]["exp"], 5 if rank == 3 else exp)

    def test_equip_great_super_multiplier_and_replay_without_reroll(self):
        original = self.saved()
        for ticket, rank, exp in ((0, 1, 240), (80, 2, 360), (95, 3, 480)):
            player = deepcopy(original); player["equips"]["80"]["level"] = 1.0; self.save(player)
            params = dict(baseId=80, materialIds=[90], itemId="empty", operationId="a" * 32)
            with patch("app.business.growth_rules.randbelow", return_value=ticket):
                first = self.call("deck/powerUpEquip", **params)
            self.assertEqual((first["powerUpRank"], first["addExp"]), (rank, exp))
            self.assertEqual(first["equipData"], self.saved()["equips"]["80"])
            after = self.saved()
            with patch("app.business.growth_rules.randbelow", side_effect=AssertionError("reroll")):
                self.assertEqual(self.call("deck/powerUpEquip", **params), first)
            self.assertEqual(self.saved(), after)

    def test_all_72_original_equipment_rows_roll_inclusive_ranges(self):
        rows, skill_rows = self.catalog.load("equip"), self.catalog.load("equipSkill")
        self.assertEqual((len(rows), len(skill_rows)), (72, 117))
        malformed = []
        for base, row in rows.items():
            if any(type(row.get(stat + bound)) not in (int, float)
                   for stat in ("atk", "def", "int") for bound in ("Min", "Max")):
                malformed.append(base)
                with self.assertRaisesRegex(ValueError, "区间缺失"):
                    EquipGeneration(self.game).create(base, row)
                continue
            low = EquipGeneration(self.game, draw=lambda n: 0).create(base, row)
            high = EquipGeneration(self.game, draw=lambda n: n - 1).create(base, row)
            for stat in ("atk", "def", "int"):
                self.assertEqual(low[stat], row[stat + "Min"])
                self.assertEqual(high[stat], row[stat + "Max"])
            if base not in self.catalog.load("equipSkillLot"):
                self.assertEqual(low["skills"], {})
        self.assertEqual(malformed, ["equip_00046_01"])

    def test_seeded_delivery_changes_only_new_instances_and_real_skill_compiles(self):
        rng1, rng2 = random.Random(45), random.Random(45)
        row = self.catalog.load("equip")[EQUIP]
        one = EquipGeneration(self.game, draw=rng1.randrange).create(EQUIP, row)
        two = EquipGeneration(self.game, draw=rng2.randrange).create(EQUIP, row)
        self.assertEqual(one, two)
        player = self.saved(); old = deepcopy(player["equips"])
        with patch.object(self.game, "_possession_limits", return_value={"equip": {"result": 100}}):
            ItemDelivery(self.game).instances(player, "equip", EQUIP, 2)
        self.assertEqual({k: player["equips"][k] for k in old}, old)
        self.assertEqual(set(player["equips"]) - set(old), {"92", "93"})
        self.assertTrue(all(player["equips"][k]["skills"] for k in ("92", "93")))
        self.save(player)
        inventory = self.call("common/getEquips")
        self.assertEqual(inventory, player["equips"])
        self.assertFalse(inventory["92"]["skills"]["1"]["visible"])
        self.assertEqual(self.saved()["equips"], player["equips"])
        definition = self.catalog.load("equipSkill")[self.equip()["skills"]["1"]["id"]]
        effects, status = compile_vs_effects(dict(definition, _equipment=True,
            _description=skill_description(self.catalog.load("equipSkillMessage.json"), definition)))
        self.assertEqual(status, "ready")
        self.assertTrue(effects)

    def test_original_lot_resolves_weights_and_per_candidate_grade_without_deduplication(self):
        base = "equip_00021_01"
        row = self.catalog.load("equip")[base]
        lots = self.catalog.load("equipSkillLot")
        for ticket, suffix, grade in ((0, "01005", 2), (39, "01005", 2),
                                     (40, "01010", 2), (60, "09011", 2),
                                     (92, "10008", 5), (99, "10008", 5)):
            generation = EquipGeneration(self.game, draw=lambda size: min(ticket, size - 1))
            card = generation.create(base, row)
            self.assertEqual(card["skills"]["1"], dict(id=f"eskill1_{suffix}_01",
                                 learning=grade, level=1, exp=0, visible=False))
            if grade == 5:
                self.assertEqual(generation.awaken(card, row, 1, 2), {})
                self.assertFalse(card["skills"]["1"]["visible"])
                self.assertTrue(generation.awaken(card, row, 4, 5)["1"]["visible"])
        self.assertEqual(self.equip()["skills"]["1"]["id"], self.equip()["skills"]["2"]["id"])
        self.assertEqual(self.equip("equip_00024_01")["skills"], {})
        fixed = self.equip("equip_00052_01")["skills"]
        self.assertEqual(fixed["1"], dict(id="eskill1_10001_01", learning=1, level=1, exp=0, visible=True))
        self.assertEqual((fixed["2"]["id"], fixed["2"]["learning"]), ("eskill1_10002_01", 3))
        lots[EQUIP].update(id6a="eskill1_01003_01", rate6a=100, view6a=6, grade6a=6)
        self.assertEqual(self.equip()["skills"]["6"]["learning"], 6)

    def test_equip_evolution_backfills_only_future_empty_slots_on_legacy_cards(self):
        player = self.saved()
        skill = dict(id="eskill1_01001_01", learning=1, level=2, exp=9, visible=True)
        player["equips"]["80"]["skills"] = {"1": skill}
        self.save(player)
        with patch("app.business.equip_generation.randbelow", return_value=0):
            body = self.evo()
        self.assertEqual(body["learningSkills"], {})
        self.assertEqual(body["equipData"]["skills"]["1"], skill)
        self.assertEqual(body["equipData"]["skills"]["2"]["learning"], 4)
        self.assertFalse(body["equipData"]["skills"]["2"]["visible"])

    def test_equipment_evolution_learns_g4_g5_and_g6_at_original_slots(self):
        original = self.saved()
        for grade, slot in ((4, "2"), (5, "3"), (6, "4")):
            with self.subTest(grade=grade):
                player = deepcopy(original)
                card = player["equips"]["80"]
                card.update(grade=grade - 1, level=self.catalog.load("equipGrade")[str(grade - 1)]["levelCap"])
                for skill in card["skills"].values():
                    skill["visible"] = skill["learning"] <= card["grade"]
                self.save(player)
                with (patch("app.business.equip_evolution.randbelow", return_value=0),
                      patch("app.business.equip_generation.randbelow", side_effect=AssertionError("reroll"))):
                    body = self.evo()
                self.assertEqual(body["grade"], grade)
                self.assertEqual(body["learningSkills"], {slot: dict(card["skills"][slot], visible=True)})
                self.assertEqual(self.saved()["equips"]["80"]["skills"], {
                    key: dict(skill, visible=skill["learning"] <= grade)
                    for key, skill in card["skills"].items()
                })

    def test_missing_equip_lot_and_dangling_candidate_fail_before_consumption(self):
        player = self.saved()
        player["equips"]["80"]["skills"] = {}
        self.save(player)
        self.catalog.missing = "equipSkillLot"
        result = self.evo()
        self.assertIs(result["succeeded"], False)
        self.assertIn("stub has no assets: required table equipSkillLot", result["errorReason"])
        self.assertEqual(self.saved(), player)
        self.catalog.missing = None
        self.catalog.load("equipSkillLot")[EQUIP]["id1a"] = "bad_skill_id"
        self.reject(EVO, baseId=80, materialId=90, itemId="empty")

    def test_equipment_evolution_native_callback_success_and_anchor_reset(self):
        before = self.saved(); player = deepcopy(before)
        player[GROWTH] = {"80": {"legacy": True}, "90": {"legacy": True}, "91": {"keep": True}}
        self.save(player)
        body = self.evo()
        self.assertEqual(body["result"], "succeeded")
        self.assertEqual(body["usedId"], 90.0)
        self.assertEqual(body["usedResources"], {"gold": 10000.0})
        self.assertEqual((body["grade"], body["equipData"]["level"], body["equipData"]["exp"]), (2, 1, 0))
        self.assertEqual(body["images"], "equip_00001_02")
        self.assertEqual(body["equipData"]["atk"], before["equips"]["80"]["atk"])
        learned = body["learningSkills"]
        self.assertEqual(learned, {"1": dict(before["equips"]["80"]["skills"]["1"], visible=True)})
        self.assertFalse(body["equipData"]["skills"]["2"]["visible"])
        self.assertEqual(self.call("common/getEquips")["80"], body["equipData"])
        self.assertEqual(body["equipData"], self.saved()["equips"]["80"])
        self.assertEqual(self.saved()[GROWTH], {"91": {"keep": True}})
        self.assertEqual(self.saved()[EQUIP_HIGH_WATER], 91)
        self.reject(EVO, baseId=80, materialId=90, itemId="empty")
        # The next strengthening uses a new grade anchor and still consumes real EXP.
        with patch("app.business.growth_rules.randbelow", return_value=0):
            continued = self.call("deck/powerUpEquip", baseId=80, materialIds=[91], itemId="empty")
        self.assertTrue(continued["succeeded"], continued)

    def test_evolution_failure_costs_material_and_retains_target_snapshot(self):
        player = self.saved(); player["equips"]["80"].update(grade=2.0, level=60.0)
        before = deepcopy(player["equips"]["80"]); self.save(player)
        with patch("app.business.equip_evolution.randbelow", return_value=75):
            body = self.evo()
        self.assertEqual(body["result"], "failed")
        self.assertEqual(body["equipData"], before)
        self.assertEqual(body["learningSkills"], {})
        self.assertEqual(body["usedResources"], {"gold": 30000.0})
        self.assertNotIn("90", self.saved()["equips"])

    def test_evolution_protect_all_deck_kinds_and_invalid_inputs_do_not_charge(self):
        original = self.saved()
        for target in ("80", "90"):
            player = deepcopy(original); player["protectedCards"] = {"equips": [target]}; self.save(player)
            self.reject(EVO, baseId=80, materialId=90, itemId="empty")
            for kind in KINDS:
                player = deepcopy(original)
                player["decks"][kind]["1"] = {"ids": {}, "equip": {"0": target}}
                self.save(player); self.reject(EVO, baseId=80, materialId=90, itemId="empty")
        for changes in ({"baseId": True}, {"materialId": 80}, {"materialId": 999},
                        {"itemId": "unknown"}, {"cost": 0}):
            self.save(deepcopy(original))
            params = dict(baseId=80, materialId=90, itemId="empty"); params.update(changes)
            self.reject(EVO, **params)
        for field, value in (("level", 49), ("grade", 10)):
            player = deepcopy(original); player["equips"]["80"][field] = value; self.save(player)
            self.reject(EVO, baseId=80, materialId=90, itemId="empty")
        player = deepcopy(original); player["resources"]["gold"]["amount"] = 9999; self.save(player)
        self.reject(EVO, baseId=80, materialId=90, itemId="empty")
        player = deepcopy(original); player["equips"]["90"] = self.equip(equip_fixture.SHIELD); self.save(player)
        self.reject(EVO, baseId=80, materialId=90, itemId="empty")

    def test_equipment_evolution_replay_concurrency_reload_and_cas_rollback(self):
        params = dict(baseId=80, materialId=90, itemId="empty", operationId="e" * 32)
        with ThreadPoolExecutor(max_workers=2) as pool:
            bodies = list(pool.map(lambda _: self.call(EVO, **params), range(2)))
        self.assertEqual(bodies[0], bodies[1])
        after = self.saved(); self.mount()
        self.assertEqual(self.call(EVO, **params), bodies[0])
        self.assertEqual(self.saved(), after)
        self.reject(EVO, **{**params, "materialId": 91})
        player = self.saved(); player["equips"]["80"]["level"] = 60.0; self.save(player)
        before = self.saved()
        with patch.object(self.game, "save_state", side_effect=state.StateConflictError("concurrent")):
            self.reject(EVO, baseId=80, materialId=91, itemId="empty", operationId="f" * 32)
        self.assertEqual(self.saved(), before)

    def test_verified_gradeup_potions_consumed_once_and_force_real_success(self):
        for potion in ("potion0000304", "potion0000305"):
            player = self.saved(); player["equips"]["80"].update(grade=2.0, level=60.0)
            player["equips"]["90"] = self.equip(); self.save(player)
            body = self.call(EVO, baseId=80, materialId=90, itemId=potion)
            self.assertEqual(body["result"], "succeeded")
            self.assertEqual(self.saved()["items"][self.catalog.load("potion")[potion]["itemID"]], 1)

    def test_character_evolution_auxiliary_original_potion_bonus(self):
        player = self.saved(); player["characters"]["80"].update(grade=2.0, level=60.0)
        player["characters"]["90"] = deepcopy(player["characters"]["91"]); self.save(player)
        with patch("app.business.character_evolution.randbelow", side_effect=AssertionError("guaranteed")):
            body = self.call("deck/gradeUpCharacter", baseId=80, materialId=90, itemId="potion0000304")
        self.assertEqual(body["result"], "succeeded")
        self.assertEqual(self.saved()["items"]["item07_0030004"], 1)

    def test_inheritance_protector_failure_preserves_donor_and_receipt_prevents_double_fee(self):
        player = self.saved()
        for key, code in (("80", inherit_fixture.OLD), ("90", inherit_fixture.NEW)):
            player["characters"][key].update(grade=2.0, skills={"1": {
                "id": code, "learning": 2, "level": 1, "exp": 0, "visible": True}})
        self.save(player)
        params = dict(destCharacterId=80, destSkillSlot=1, srcCharacterId=90, srcSkillSlot=1,
                      potionId="potion0000605", operationId="c" * 32)
        with patch("app.business.character_inheritance.randbelow", return_value=99):
            body = self.call("deck/inheritCharacterSkill", **params)
        self.assertFalse(body["isSucceed"])
        self.assertEqual(body["removeCharacterId"], "empty")
        self.assertEqual(body["useItems"], {"0": "potion0000605"})
        self.assertIn("90", self.saved()["characters"])
        self.assertEqual(self.saved()["items"]["item07_0060005"], 1)
        after = self.saved(); self.mount()
        self.assertEqual(self.call("deck/inheritCharacterSkill", **params), body)
        self.assertEqual(self.saved(), after)

    def test_coin_conversion_native_ids_and_skillcoin_balance_readback(self):
        before = self.saved()
        body = self.call(COINS_API, characterIds=[90, 91])
        self.assertEqual(body["characterIds"], {"0": 90.0, "1": 91.0})
        self.assertEqual(body["skillCoins"], before["skillCoins"] + 12 + 500)
        self.assertEqual(self.saved()["skillCoins"], body["skillCoins"])
        self.assertEqual(self.saved()[CHARACTER_DEBUG_HIGH_WATER], 91)
        self.reject(COINS_API, characterIds=[90, 91])
        self.mount()
        # DeckScene initializes skillCoins through the existing getCharacters response companion.
        self.assertEqual(self.saved()["skillCoins"], body["skillCoins"])

    def test_coin_conversion_protection_avatar_all_pages_and_overflow_atomicity(self):
        original = self.saved()
        variants = [{"protectedCards": {"characters": ["90"]}}]
        player = deepcopy(original); player["decks"]["avatar"]["id"] = "90"; variants.append(player)
        for kind in KINDS:
            player = deepcopy(original); player["decks"][kind]["1"] = {"ids": {"0": "90"}}
            variants.append(player)
        for variant in variants:
            player = deepcopy(original); player.update(variant); self.save(player)
            self.reject(COINS_API, characterIds=[90])
        self.save(deepcopy(original))
        for ids in ([], [90, 90], [999], [True], [90.5], "90"):
            self.reject(COINS_API, characterIds=ids)
        player = deepcopy(original); player["skillCoins"] = 2147483647; self.save(player)
        self.reject(COINS_API, characterIds=[90])

    def test_coin_conversion_receipt_replay_and_conflicting_intent(self):
        params = dict(characterIds=[90], operationId="b" * 32)
        with ThreadPoolExecutor(max_workers=2) as pool:
            bodies = list(pool.map(lambda _: self.call(COINS_API, **params), range(2)))
        self.assertEqual(bodies[0], bodies[1])
        after = self.saved(); self.mount()
        self.assertEqual(self.call(COINS_API, **params), bodies[0])
        self.assertEqual(self.saved(), after)
        self.reject(COINS_API, characterIds=[91], operationId="b" * 32)

    def test_all_six_refresh_payments_weighted_original_pools_and_native_result(self):
        self.grade()
        for index, (payment, (threshold, category)) in enumerate(PAYMENTS.items()):
            rows = self.catalog.load(f"skillRefreshG{threshold}")
            self.assertEqual(len(rows), {2: 200, 4: 235, 6: 158}[threshold])
            field = "rate" if category == "card" else "rate_credit"
            total = sum(row[field] for row in rows.values())
            before = self.saved()
            balance = before["skillCoins"] if category == "card" else before["resources"]["credit"]["amount"]
            with patch("app.business.skill_refresh.randbelow", return_value=total - 1) as draw:
                body = self.call(REFRESH_API, baseId=80, paymentId=payment, operationId=f"{index:032x}")
            draw.assert_called_once_with(total)
            result = body["result"]
            self.assertEqual(result["category"], category)
            self.assertEqual(result["amount"], balance - self.catalog.load("skill_slot_payment")[payment]["amount"])
            self.assertEqual(result["character"], character_wire(self.saved()["characters"]["80"]))
            skill = next(row for row in result["character"]["skills"].values() if row["learning"] == threshold)
            self.assertEqual(skill["id"], sorted(rows)[-1])
            self.assertEqual((skill["level"], skill["exp"]), (1, 0))
            self.assertEqual(unpack(pack(body)), body)

    def test_refresh_replay_reload_race_changed_intent_new_click_and_cas(self):
        self.grade()
        params = dict(baseId=80, paymentId="slot_0001_1", operationId="d" * 32)
        with ThreadPoolExecutor(max_workers=2) as pool:
            bodies = list(pool.map(lambda _: self.call(REFRESH_API, **params), range(2)))
        self.assertEqual(bodies[0], bodies[1])
        after = self.saved(); self.mount()
        with patch("app.business.skill_refresh.randbelow", side_effect=AssertionError("reroll")):
            self.assertEqual(self.call(REFRESH_API, **params), bodies[0])
        self.assertEqual(self.saved(), after)
        self.reject(REFRESH_API, **{**params, "paymentId": "slot_0001_2"})
        self.assertTrue(self.call(REFRESH_API, **{**params, "operationId": "a" * 32})["succeeded"])
        self.assertEqual(self.saved()["skillCoins"], after["skillCoins"] - 500)
        with patch.object(self.game, "save_state", side_effect=state.StateConflictError("concurrent")):
            self.reject(REFRESH_API, **{**params, "operationId": "f" * 32})

    def test_refresh_missing_identity_locked_slot_bad_pool_and_funds_are_recoverable(self):
        self.reject(REFRESH_API, baseId=80, paymentId="slot_0001_1")
        self.reject(REFRESH_API, baseId=80, paymentId="slot_0001_1", operationId="a" * 32)
        self.grade()
        for changes in ({"paymentId": "unknown"}, {"baseId": 999}, {"operationId": ""},
                        {"slot": 0}, {"operationId": True}):
            params = dict(baseId=80, paymentId="slot_0001_1", operationId="a" * 32); params.update(changes)
            self.reject(REFRESH_API, **params)
        player = self.saved(); player["skillCoins"] = 499; self.save(player)
        self.reject(REFRESH_API, baseId=80, paymentId="slot_0001_1", operationId="a" * 32)
        player["skillCoins"] = 500; self.save(player)
        rows = self.catalog.samples["skillRefreshG2"]
        for row in rows.values():
            row["rate"] = 0
        self.reject(REFRESH_API, baseId=80, paymentId="slot_0001_1", operationId="a" * 32)

    def test_new_equipment_projects_and_activates_in_vs_story_raid_and_gigantic(self):
        from app.business.combat_rules import Fighter
        from app.business.vs_combat import VsFormation, VsCombat
        from app.business.story_battle_replay import StoryFormation
        from app.business.raid_battles import RaidBattles, RaidCombat
        from app.business.gigantic_raids import GiganticRaids
        tables = combat_fixture.fixture_tables()
        gear = self.equip()
        tables["equip"] = {EQUIP: self.catalog.load("equip")[EQUIP]}
        tables["equipSkill"] = self.catalog.load("equipSkill")
        tables["equipSkillMessage"] = self.catalog.load("equipSkillMessage.json")
        game = SimpleNamespace(catalog=SimpleNamespace(load=lambda n: tables[n.removesuffix(".json")]))
        player = combat_fixture.player(count=1)
        player["characters"]["1"]["skills"] = {}
        player["equips"]["9"] = gear
        for deck in player["decks"].values():
            deck["0"]["equip"] = {"0": "9"}
        before = deepcopy(player)
        skill_id = gear["skills"]["1"]["id"]
        for formation, mode in ((VsFormation, 1), (StoryFormation, 4), (RaidBattles, 7), (GiganticRaids, 9)):
            self.assertEqual(formation(game).formation(player)[0][0].skills, [])
            gear["grade"] = 2
            fighters, replay = formation(game).formation(player)
            self.assertEqual(fighters[0].stats["atk"], 100 + gear["atk"])
            self.assertEqual(replay["1st"]["atk"], fighters[0].stats["atk"])
            self.assertEqual([row["id"] for row, level in fighters[0].skills], [skill_id])
            defender = Fighter("defender", "monster", {"atk": 1, "def": 1, "int": 1}, "evil")
            if mode == 1:
                engine = VsCombat(fighters, [defender], random.Random(1), tables["defines"],
                                  {"attacker": "human", "defender": "evil"})
            else:
                engine = RaidCombat(fighters, [defender], random.Random(1), mode=mode)
            engine.phase("round", fighters, [defender])
            self.assertGreater(fighters[0].stats["atk"], 100 + gear["atk"])
            self.assertIn(skill_id, [e["value"]["id"] for e in engine.process.values() if e["event"] == "execSkill"])
            gear["grade"] = 1
        self.assertEqual(player, before)

    def test_missing_skill_and_invalid_stat_tables_rollback_whole_reward(self):
        player = self.saved(); before = deepcopy(player)
        delivery = ItemDelivery(self.game)
        self.catalog.samples["equip"][EQUIP]["atkMax"] = -1
        with patch.object(self.game, "_possession_limits", return_value={"equip": {"result": 100}}):
            with self.assertRaises(ValueError):
                delivery.grant(player, {"item11_0000101": 1, "item16_0000001": 1})
        self.assertEqual(player, before)

    def test_protected_inheritance_without_identity_and_missing_potion_are_nonspending(self):
        params = dict(destCharacterId=80, destSkillSlot=1, srcCharacterId=90, srcSkillSlot=1,
                      potionId="potion0000605")
        self.reject("deck/inheritCharacterSkill", **params)
        player = self.saved(); player["items"]["item07_0060005"] = 0; self.save(player)
        self.reject("deck/inheritCharacterSkill", **params, operationId="a" * 32)

    def test_unimplemented_original_reward_effect_keeps_item_and_stays_dormant_in_vs(self):
        from app.business.combat_rules import Fighter
        from app.business.vs_combat import VsCombat, VsFormation

        tables = combat_fixture.fixture_tables()
        tables["equip"] = self.catalog.load("equip")
        tables["equipSkill"] = self.catalog.load("equipSkill")
        tables["equipSkillMessage"] = self.catalog.load("equipSkillMessage.json")
        game = SimpleNamespace(catalog=SimpleNamespace(load=lambda n: tables[n.removesuffix(".json")]))
        gear = EquipGeneration(self.game, draw=lambda size: size - 1).create(EQUIP, tables["equip"][EQUIP])
        player = combat_fixture.player(count=1)
        player["characters"]["1"]["skills"] = {}
        gear.update(grade=5)
        player["equips"]["9"] = gear
        player["decks"]["attack"]["0"]["equip"] = {"0": "9"}
        fighters, _ = VsFormation(game).formation(player)
        code = gear["skills"]["3"]["id"]
        self.assertEqual(code, "eskill1_09003_01")
        self.assertIn(code, [row["id"] for row, _ in fighters[0].skills])
        defender = Fighter("defender", "1st", {"atk": 1, "def": 1, "int": 1}, "evil")
        engine = VsCombat(fighters, [defender], random.Random(1), tables["defines"],
                          {"attacker": "human", "defender": "evil"})
        engine.phase("round", fighters, [defender])
        self.assertNotIn(code, [e["value"]["id"] for e in engine.process.values() if e["event"] == "execSkill"])

    def test_zero_coins_donor_conversion_then_native_slot_refresh_full_flow(self):
        self.grade(2)
        player = self.saved(); player["skillCoins"] = 0; self.save(player)
        coins = self.call(COINS_API, characterIds=[90, 91])
        self.assertEqual(coins["skillCoins"], 512)
        body = self.call(REFRESH_API, baseId=80, paymentId="slot_0001_1", operationId="a" * 32)
        self.assertTrue(body["succeeded"], body)
        self.assertEqual(body["result"]["amount"], 12)
        self.assertEqual(self.saved()["skillCoins"], 12)
        self.reject(COINS_API, characterIds=[90, 91])
        self.assertIn(body["result"]["character"]["skills"]["0"]["id"], self.catalog.load("skillRefreshG2"))

    def test_permanent_receipt_bound_retains_old_replay_and_rejects_new_intents(self):
        self.grade(2)
        op = "ab" * 16
        params = dict(baseId=80, paymentId="slot_0001_1", operationId=op)
        first = self.call(REFRESH_API, **params)
        player = self.saved()
        record = player[LEDGER][op]
        player[LEDGER] = {f"{i:032x}": deepcopy(record) for i in range(LIMIT - 1)}
        player[LEDGER][op] = record
        self.save(player)
        self.assertEqual(self.call(REFRESH_API, **params), first)
        self.reject(REFRESH_API, **{**params, "operationId": "f" * 32})
        self.assertEqual(len(self.saved()[LEDGER]), LIMIT)

    def test_protected_inheritance_success_still_retires_donor_and_consumes_one_potion(self):
        player = self.saved()
        for key, code in (("80", inherit_fixture.OLD), ("90", inherit_fixture.NEW)):
            player["characters"][key].update(grade=2.0, skills={"1": {
                "id": code, "learning": 2, "level": 3, "exp": 1, "visible": True}})
        self.save(player)
        with patch("app.business.character_inheritance.randbelow", return_value=0):
            body = self.call("deck/inheritCharacterSkill", destCharacterId=80, destSkillSlot=1,
                srcCharacterId=90, srcSkillSlot=1, potionId="potion0000605", operationId="a" * 32)
        self.assertTrue(body["isSucceed"], body)
        self.assertEqual(body["removeCharacterId"], "90")
        self.assertNotIn("90", self.saved()["characters"])
        self.assertEqual(self.saved()["items"]["item07_0060005"], 1)
        self.assertEqual(body["destCharacter"]["skills"]["1"]["id"], inherit_fixture.NEW)
        self.assertEqual(body["destCharacter"]["skills"]["1"]["level"], 1)


if __name__ == "__main__":
    unittest.main()
