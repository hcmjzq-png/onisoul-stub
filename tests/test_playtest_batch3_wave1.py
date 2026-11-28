"""Main-map name and source-backed draft purchase regressions."""
import os
from pathlib import Path
import unittest

from app.business.gameplay import GameplayService
from app.business.registry import Registry
from app.tables import TableCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState


TABLES = os.environ.get("ONISOUL_REAL_TABLE_DIR")


@unittest.skipUnless(TABLES and Path(TABLES).is_dir(), "requires recovered PC tables")
class Wave1TownTest(unittest.TestCase):
    def setUp(self):
        self.state, self.sessions = MemoryState(), MemorySessions()
        self.service = GameplayService(catalog=TableCatalog(Path(TABLES)),
            load_state=self.state.load, save_state=self.state.save, session_store=self.sessions)
        self.registry = self.service.register(Registry()).register_contract_defaults()
        self.session, _ = self.service._issue_login("wave1-town")
        self.success("auth/createPlayer", username="wave1-town", countryId="country02",
                     navigatorId="navi8000101", colorIndex="color1")
        self.player_id = self.session["playerId"]

    def call(self, api, **params):
        status, body = self.registry.dispatch(api, params, self.session)
        self.assertEqual(status, 200, body)
        return body

    def success(self, api, **params):
        reply = self.call(api, **params)
        self.assertTrue(reply.get("succeeded"), reply)
        return reply

    def transition(self, code, to, **params):
        return self.call("politic/mission/changeState", missionIds=[code], states=[to], **params)

    def shop(self):
        return self.success("politic/shop/getShopItems", category="draft")["shopItems"]

    def buy(self, sku):
        return self.call("politic/shop/buyShopItem", shopItemId=sku, index=-1,
                         quantity=1, storetable="shop_item")

    def seed(self):
        player = self.state.load(self.player_id)
        rows = self.service.missions.rows()
        for code in ("po_mission_00008", "po_mission_00034", "po_mission_00125"):
            player["missions"][str(rows[code]["index"])] = "C"
        player["resources"]["gold"]["amount"] = 50000
        player["shopUnlockedItems"] = ["shop0000058"]
        player["buildings"]["1"] = dict(instanceId=1, buildingTypeId="building200_000_01_01_1_1",
            deployedMapKey="map001", level=1, exp=0, x=7, y=7, status="none", durability=10001)
        player["counters"]["nextBuildingId"] = 2
        self.state.save(player, self.player_id)

    def test_map_name_and_mission_use_the_same_saved_main_map(self):
        self.seed()
        self.assertEqual(self.success("politic/map/getMapData", assets=["map0"])["map"]["name"], "城")
        code = "po_mission_00028"
        self.assertTrue(self.transition(code, "opened")["succeeded"])
        self.assertFalse(self.transition(code, "finished", mapName="伪造城名")["succeeded"])
        self.assertEqual(self.call("politic/map/setMapName2", mapId=0, mapName="城"), {})
        self.assertFalse(self.transition(code, "finished")["succeeded"])
        self.assertEqual(self.call("politic/map/setMapName2", mapId=0, mapName="故乡"), {})
        self.assertEqual(self.success("politic/map/getMapData", assets=["map0"])["map"]["name"], "故乡")
        self.assertTrue(self.transition(code, "finished")["succeeded"])
        self.assertTrue(self.transition(code, "closed")["succeeded"])

    def test_castle_repairs_only_its_farm_shop_and_preserves_prior_unlocks(self):
        self.seed()
        shops = self.shop()
        self.assertEqual([shops[f"shop000000{i}"]["state"] for i in (4, 5, 6)],
                         ["lock", "lock", "open"])
        self.assertEqual(shops["shop0000058"]["state"], "open")
        self.assertFalse(self.buy("shop0000005")["succeeded"])
        self.assertEqual(self.buy("shop0000006")["result"], {"item04_0200006": 1.0})
        farm = self.success("politic/task/submitBuildTask", draftId="draft2000006", originCoord=[13, 13])
        self.success("politic/task/completeTasks", buildingIds=[farm["buildingId"]])
        code = "po_mission_00089"
        for target in ("opened", "finished", "closed"):
            reply = self.transition(code, target)
            self.assertTrue(reply["succeeded"], reply)
