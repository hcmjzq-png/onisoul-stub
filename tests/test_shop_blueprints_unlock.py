"""Ordinary shop gates and construction against excerpts of recovered PC tables."""
import json
import os
from pathlib import Path
import unittest

from app.business.gameplay import GameplayService
from app.business.registry import Registry
from app.tables import TableCatalog, TableError
from tools.gameplay_smoke import MemorySessions, MemoryState


FIXTURES = Path(__file__).parent / "fixtures"
EXCERPTS = json.loads((FIXTURES / "shop-blueprints-unlock.json").read_text("utf-8"))
REAL_TABLES = os.environ.get("ONISOUL_REAL_TABLE_DIR")
FACTORIES = ("building200_041_01_01_1_1", "building200_039_01_01_1_1", "building200_040_01_01_1_1")
SHOP_NUMBERS = (43, 44, 45, 80, 81, 82, 616, 617)
RETAINED = (3, 31, 35, 66, 69, 75, 76, 613, 614, 621)


class ShopBlueprintsTest(unittest.TestCase):
    def setUp(self):
        self.states, self.sessions = MemoryState(), MemorySessions()
        self.mount(fixture=True)
        self.session, _ = self.service._issue_login("shop-blueprints")
        self.player_id = self.session["playerId"]
        self.ok("auth/createPlayer", username="shop-blueprints", countryId="country01",
                navigatorId="navi8000101", colorIndex="color1")
        self.mount()

    def mount(self, *, fixture=False):
        if REAL_TABLES and not fixture:
            catalog = TableCatalog(Path(REAL_TABLES))
        else:
            base = FIXTURES / "gameplay" / "tables"
            catalog = TableCatalog(base, base / "table_list.tsv")
            load = catalog.load

            def load_excerpt(name):
                if name not in EXCERPTS:
                    return load(name)
                try:
                    rows = load(name)
                except TableError:
                    rows = {}
                return {**rows, **EXCERPTS[name]}

            catalog.load = load_excerpt
        self.service = GameplayService(catalog=catalog, load_state=self.states.load,
                                       save_state=self.states.save, session_store=self.sessions)
        self.registry = self.service.register(Registry()).register_contract_defaults()

    def saved(self):
        return self.states.load(self.player_id)

    def save(self, player):
        self.states.save(player, self.player_id)

    def call(self, api, **params):
        status, body = self.registry.dispatch(api, params, self.session)
        self.assertEqual(status, 200, body)
        return body

    def ok(self, api, **params):
        body = self.call(api, **params)
        self.assertTrue(body["succeeded"], body)
        return body

    def shop(self):
        return self.ok("politic/shop/getShopItems", category="draft")["shopItems"]

    def buy(self, number):
        return self.call("politic/shop/buyShopItem", shopItemId=f"shop{number:07}",
                         index=-1, quantity=1, storetable="shop_item")

    @staticmethod
    def building(instance, kind, *, level=1, status="none", map_key="none"):
        return {"instanceId": instance, "buildingTypeId": kind, "level": level,
                "exp": 0, "x": 3, "y": 3, "status": status, "durability": 10001,
                "deployedMapKey": map_key, "remainedClickCount": 0}

    def seed(self, *, open_shop=True, level=10, missions=None, levels=(7, 7, 7)):
        player = self.saved()
        player["entity"]["level"] = level
        player["resources"]["gold"]["amount"] = 60000
        player["shopUnlockedItems"] = ["shop0000058"]
        player["missions"].update(missions or {})
        if open_shop:
            player["missions"]["8"] = "C"
        player["buildings"].update({str(n): self.building(n, kind, level=lv)
            for n, (kind, lv) in enumerate(zip(FACTORIES, levels, strict=True), 1)})
        player["counters"]["nextBuildingId"] = 4
        self.save(player)

    def test_legacy_backfill_honors_level_clear_and_finished_building_boundaries(self):
        self.seed(open_shop=False, level=4, missions={"318": "F"}, levels=(6, 7, 7))
        player = self.saved()
        player["buildings"]["2"]["status"] = "building"
        self.save(player)
        shop = self.shop()
        self.assertTrue(all(shop[f"shop{n:07}"]["state"] == "lock" for n in SHOP_NUMBERS))
        before = self.saved()
        self.assertFalse(self.buy(45)["succeeded"])
        self.assertEqual(self.saved(), before)

        player = self.saved()
        player["missions"]["8"] = "C"
        player["entity"]["level"] = 5
        self.save(player)
        shop = self.shop()
        self.assertEqual({n for n in SHOP_NUMBERS if shop[f"shop{n:07}"]["state"] == "open"},
                         {45, 80, 81, 82})
        self.assertIn("shop0000058", self.saved()["shopUnlockedItems"])
        before = self.saved()
        self.assertFalse(self.buy(43)["succeeded"])
        self.assertEqual(self.saved(), before)

        player = self.saved()
        del player["buildings"]["3"]
        self.save(player)
        self.mount()
        self.assertEqual(self.shop()["shop0000045"]["state"], "open")

    def test_closing_predecessor_persists_swamp_unlock_in_mission_transaction(self):
        self.seed(missions={"317": "C", "318": "F"})
        player = self.saved()
        player["missionProgress"]["po_mission_00293"] = {"state": "finished", "timestamp": 1.0}
        player["buildings"]["4"] = self.building(4, "building200_050_01_01_1_1", map_key="map001")
        player["counters"]["nextBuildingId"] = 5
        self.save(player)
        self.assertEqual(self.shop()["shop0000616"]["state"], "lock")
        self.ok("politic/mission/changeState", missionIds=["po_mission_00293"], states=["closed"])
        self.assertIn("shop0000616", self.saved()["shopUnlockedItems"])

    def test_all_eight_purchase_and_construct_using_catalogue_prices_and_drafts(self):
        self.seed(missions={"318": "C"})
        shop = self.shop()
        self.assertTrue(all(shop[f"shop{n:07}"]["state"] == "open" for n in SHOP_NUMBERS))
        self.assertTrue(all(shop[f"shop{n:07}"]["state"] == "lock" for n in RETAINED))
        self.assertFalse({"shop0000029", "shop0000030"} & shop.keys())
        before = self.saved()
        for number in (*RETAINED, 29, 30):
            self.assertFalse(self.buy(number)["succeeded"])
        self.assertEqual(self.saved(), before)

        for index, number in enumerate(SHOP_NUMBERS):
            with self.subTest(number=number):
                item, draft = f"item04_020{number:04}", f"draft200{number:04}"
                gold = self.saved()["resources"]["gold"]["amount"]
                purchase = self.buy(number)
                self.assertTrue(purchase["succeeded"], purchase)
                self.assertEqual(purchase["result"], {item: 1.0})
                is_processor = number in (43, 44, 45)
                self.assertEqual(purchase["resources"]["gold"]["amount"], gold - (15000 if is_processor else 200))
                self.assertEqual(self.call("politic/building/getDrafts")[draft]["amount"], 1)
                self.mount()
                submit = "submitBuildTask" if is_processor else "submitBuildAndComplete"
                built = self.ok(f"politic/task/{submit}", draftId=draft,
                                originCoord=[4 + 5 * (index % 4), 4 + 5 * (index // 4)])
                building_id = built["buildingId"]
                if is_processor:
                    self.ok("politic/task/progressBuildTask", buildingId=building_id)
                    finished = self.ok("politic/task/completeTasks", buildingIds=[building_id])
                    self.assertIn(building_id, finished["autoProducings"])
                self.assertEqual(self.saved()["buildings"][building_id]["buildingTypeId"],
                                 f"building200_{number:03}_01_01_1_1")
                self.assertNotIn(item, self.saved()["items"])
