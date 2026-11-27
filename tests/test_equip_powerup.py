"""Original PC equipment preview/response and atomic strengthening invariants."""
from __future__ import annotations
from tests.test_audit_batch1_errors_missions import assert_failure

import copy
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import unittest
from unittest.mock import patch

from app import state
from app.business.decks import KINDS
from app.business.equip_powerup import API, GROWTH
from app.business.item_delivery import EQUIP_HIGH_WATER, ItemDelivery
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from app.tables import MissingTableError, TableCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState

BASE, SHIELD = "equip_00001_01", "equip_00002_01"


class EquipCatalog(TableCatalog):
    def __init__(self):
        root = Path(__file__).parent / "fixtures"
        super().__init__(root / "gameplay/tables", root / "gameplay/tables/table_list.tsv")
        self.samples = json.loads((root / "equip_powerup/tables.json").read_text(encoding="utf8"))
        self.missing = None

    def load(self, name):
        if name == self.missing:
            raise MissingTableError(name)
        return self.samples[name] if name in self.samples else super().load(name)


class EquipPowerUpTests(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions, self.catalog = MemoryState(), MemorySessions(), EquipCatalog()
        self.reload()
        self.session, _ = self.service._issue_login("equip-powerup")
        self.service.create_player(dict(username="equip-powerup", countryId="country01",
                                       navigatorId="navi8000101", colorIndex="color1"), self.session)
        player = self.saved()
        player["equips"] = {k: self.card(base) for k, base in (("80", BASE), ("90", BASE), ("91", SHIELD))}
        player["counters"]["equipCount"] = 3
        self.save(player)

    def card(self, base=BASE):
        row = self.catalog.load("equip")[base]
        return {"baseId": base, "grade": 1.0, "level": 1.0, "exp": 0.0,
                "combinedPoint": 37.0, "skills": {},
                **{stat: float(row[stat + "Min"]) for stat in ("atk", "def", "int")},
                **{stat + "Add": 0.0 for stat in ("atk", "def", "int")}}

    def reload(self):
        self.service = GameplayService(catalog=self.catalog, load_state=self.states.load,
                                       save_state=self.states.save, session_store=self.sessions)
        self.registry = self.service.register(Registry()).register_contract_defaults()

    def saved(self):
        return self.states.load(self.session["playerId"])

    def save(self, player):
        self.states.save(player, self.session["playerId"])

    def call(self, **changes):
        params = dict(baseId=80, materialIds=[90], itemId="empty")
        params.update(changes)
        with patch("app.business.growth_rules.randbelow", return_value=0):
            status, body = self.registry.dispatch(API, params, self.session)
        self.assertEqual(status, 200, body)
        return body

    def reject(self, **changes):
        before = self.saved()
        assert_failure(self, self.call(**changes))
        self.assertEqual(self.saved(), before)

    def test_native_preview_exp_cost_full_snapshot_and_continue_after_reload(self):
        before = self.saved()
        first = self.call()
        self.assertNotIn("errorReason", first)
        self.assertEqual(first["usedIds"], {"0": 90.0})
        self.assertEqual(first["usedResources"], {"gold": 20.0})
        self.assertEqual((first["addExp"], first["addLevel"], first["powerUpRank"]), (240.0, 6.0, 1.0))
        self.assertEqual((first["equipData"]["level"], first["equipData"]["exp"]), (7.0, 0.0))
        self.assertEqual(first["addParams"], {"atk": 21.0, "def": 0.0, "int": 0.0})
        self.assertEqual(first["equipData"], self.saved()["equips"]["80"])
        self.assertEqual(first["equipData"]["combinedPoint"], 37.0)
        self.assertEqual(self.saved()[EQUIP_HIGH_WATER], 91)
        self.reload()
        self.session, _ = self.service._issue_login("equip-powerup")
        _, equips = self.registry.dispatch("common/getEquips", {}, self.session)
        self.assertEqual(equips["80"], first["equipData"])
        self.assertNotIn(GROWTH, first["equipData"])
        self.reject()
        second = self.call(materialIds=[91])
        self.assertEqual(second["usedResources"], {"gold": 40.0})
        self.assertEqual((second["equipData"]["level"], second["equipData"]["exp"]), (10.0, 43.0))
        self.assertEqual(second["equipData"]["atk"], 212.0)
        self.assertEqual(self.saved()["characters"], before["characters"])
        self.assertEqual(self.saved()["counters"]["equipCount"], 1)

    def test_two_material_batch_uses_initial_level_cost_and_same_stat_rounding(self):
        batch = self.call(materialIds=[90, 91])
        self.assertEqual(batch["usedResources"], {"gold": 40.0})
        expected = batch["equipData"]
        self.setUp()
        self.call()
        serial = self.call(materialIds=[91])
        self.assertEqual(serial["equipData"], expected)

    def test_eight_material_limit_and_no_character_faction_multiplier(self):
        player = self.saved()
        for n in range(90, 99):
            player["equips"][str(n)] = self.card()
        self.save(player)
        self.reject(materialIds=list(range(90, 99)))
        body = self.call(materialIds=list(range(90, 98)))
        self.assertEqual(body["addExp"], 1920.0)
        self.assertEqual(body["usedResources"], {"gold": 160.0})

    def test_no_level_branch_keeps_stats_and_saves_remaining_exp(self):
        player = self.saved()
        player["equips"]["80"].update(level=49.0, atk=352.0)
        self.save(player)
        body = self.call()
        self.assertEqual(body["addLevel"], 0.0)
        self.assertEqual(body["addParams"], {"atk": 0.0, "def": 0.0, "int": 0.0})
        self.assertEqual((body["equipData"]["exp"], body["equipData"]["atk"]), (240.0, 352.0))

    def test_cap_discards_excess_exp_then_rejects_without_consuming(self):
        player = self.saved()
        player["equips"]["80"].update(level=49.0, exp=850.0, atk=352.0)
        self.save(player)
        body = self.call()
        self.assertEqual((body["equipData"]["level"], body["equipData"]["exp"]), (50.0, 0.0))
        self.reject(materialIds=[91])

    def test_protected_or_equipped_main_is_allowed_materials_blocked_in_all_pages(self):
        original = self.saved()
        for kind in KINDS:
            player = copy.deepcopy(original)
            player["decks"][kind]["1"] = {"ids": {}, "equip": {"0": "90"}, "tactics": {}}
            self.save(player)
            self.reject()
        player = copy.deepcopy(original)
        player["protectedCards"] = {"equips": ["90"]}
        self.save(player)
        self.reject()
        player = copy.deepcopy(original)
        player["protectedCards"] = {"equips": ["80"]}
        player["decks"]["attack"]["0"]["equip"]["0"] = "80"
        self.save(player)
        self.assertNotIn("errorReason", self.call())
        self.assertEqual(self.saved()["decks"], player["decks"])

    def test_invalid_request_or_wrong_inventory_leaves_state_unchanged(self):
        for changes in ({"baseId": 90}, {"baseId": 1}, {"materialIds": [80]},
                        {"materialIds": [90, 90]}, {"materialIds": []}, {"materialIds": [999]},
                        {"materialIds": [True]}, {"materialIds": [90.5]}, {"materialIds": "90"},
                        {"itemId": "not-empty"}, {"baseId": BASE}, {"cost": 0}):
            self.reject(**changes)

    def test_material_level_exp_and_different_grade_cost_use_equip_tables(self):
        player = self.saved()
        player["equips"]["90"]["level"] = 2.0
        player["equips"]["80"].update(grade=2.0, atk=240.0)
        self.save(player)
        body = self.call()
        self.assertEqual(body["addExp"], 255.0)  # 240 base + original 1_2 materialPoint=15.
        self.assertEqual(body["usedResources"]["gold"], self.catalog.load("equipLevel")["2_1"]["cost"])
        self.assertEqual(body["equipData"]["grade"], 2.0)

    def test_only_strengthening_material_allowed_not_evolution_material_or_material_main(self):
        original = self.saved()
        for code in ("equip_01500_01", "equip_01601_01"):
            player = copy.deepcopy(original)
            player["equips"]["80"] = self.card(code)
            self.save(player)
            self.reject()
        player = copy.deepcopy(original)
        player["equips"]["90"] = self.card("equip_01601_01")
        self.save(player)
        self.reject()
        player["equips"]["90"] = self.card("equip_01500_01")
        self.save(player)
        self.assertEqual(self.call()["addExp"], 7000.0)

    def test_missing_late_table_or_funds_and_active_campaign_reject_atomically(self):
        for name in ("equip", "equipLevel", "equipGrade", "eventCoef"):
            self.catalog.missing = name
            self.reject()
        self.catalog.missing = None
        player = self.saved(); player["resources"]["gold"]["amount"] = 19; self.save(player)
        self.reject()
        player["resources"]["gold"]["amount"] = 10000; self.save(player)
        self.catalog.samples["equipLevel"].pop("1_5")
        self.reject()
        self.setUp()
        self.catalog.samples["eventCoef"]["power_up_exp_coef"]["value"] = 2
        self.reject()

    def test_doping_skills_and_existing_values_survive_without_double_add(self):
        player = self.saved()
        player["equips"]["80"].update(atk=190.0, atkAdd=10.0, skills={"2": {"id": "existing", "learning": 3}})
        self.save(player)
        body = self.call()
        self.assertEqual(body["equipData"]["atk"], 211.0)
        self.assertEqual(body["equipData"]["atkAdd"], 10.0)
        self.assertEqual(body["equipData"]["skills"], player["equips"]["80"]["skills"])
        self.assertEqual(body["addParams"]["atk"], 21.0)

    def test_last_material_race_commits_once_and_save_conflict_spends_nothing(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            bodies = list(pool.map(lambda _: self.call(), range(2)))
        self.assertEqual(sum(b.get('succeeded') is not False for b in bodies), 1)
        self.setUp()
        before = self.saved()
        with patch.object(self.service, "save_state", side_effect=state.StateConflictError("conflict")):
            assert_failure(self, self.call())
        self.assertEqual(self.saved(), before)

    def test_consumed_highest_identity_is_retired_for_future_item_delivery(self):
        self.call(materialIds=[90, 91])
        player = self.saved()
        with patch.object(self.service, "_possession_limits", return_value={"equip": {"result": 100}}):
            # Allocation uses the shared highwater before consulting its blueprint.
            from app.business.equip_generation import EquipGeneration
            with patch.object(EquipGeneration, "create", return_value=self.card()):
                ItemDelivery(self.service).instances(player, "equip", BASE, 1)
        self.assertIn("92", player["equips"])
        self.assertNotIn("90", player["equips"])
        self.assertNotIn("91", player["equips"])

    def test_anchor_change_or_invalid_rate_rejected_before_spending(self):
        self.call()
        player = self.saved(); player["equips"]["80"]["atk"] += 1; self.save(player)
        self.reject(materialIds=[91])
        self.setUp()
        self.catalog.samples["equip"][BASE]["growRate"] = float("nan")
        self.reject()


if __name__ == "__main__":
    unittest.main()
