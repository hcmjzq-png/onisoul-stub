"""Full original point-trophy tables, inventory overflow and delayed replies."""
from copy import deepcopy
import json
from pathlib import Path
import unittest

from app.business.normal_vs import NormalVs
from app.business.raid_battles import RaidBattles
from app.business.social_inbox_services import SocialInboxServices
from tests import test_account_progress_services as account_fixture


class PointTrophyRewardsTests(unittest.TestCase):
    def setUp(self):
        self.f = account_fixture.AccountProgressTrophyTest(); self.f.setUp()
        path = Path(__file__).parent / "fixtures/account_progress/trophies/point-trophies.json"
        for name, rows in json.loads(path.read_text(encoding="utf8")).items():
            self.f.trophy_tables.setdefault(name, {}).update(rows)
        self.f.level(20)
        self.player = self.f.saved()
        self.now = 1800000000
        self.raid = RaidBattles(self.f.service, clock=lambda: self.now)
        self.vs = NormalVs(self.f.service, clock=lambda: self.now)
        self.raid.rollover(self.player)
        self.player["raidBossPoint"] = 2147483647
        self.vs.ledger(self.player)["days"][str(self.raid.day(self.now))] = 2147483647

    def args(self, scope, index):
        return {"category": "raidBossPoint" if scope == "raid" else "vsBattlePoint",
            "operationId": f"{index:032x}"}

    def test_all_45_original_point_tiers_generate_real_rewards_and_lock(self):
        for scope, service, maximum in (("raid", self.raid, 35), ("vs", self.vs, 10)):
            for index in range(1, maximum + 1):
                args = self.args(scope, index)
                result = service.claim(self.player, args)
                self.assertTrue(result["rewards"], (scope, index))
                self.assertEqual(result["progress"][args["category"]]["level"], min(index + 1, maximum))
                before = deepcopy(self.player)
                self.assertEqual(service.claim(self.player, args), result)
                self.assertEqual(self.player, before)
            self.assertEqual(result["progress"][args["category"]]["status"], "lock")
        # Exact source first-tier footprint: real inventory/whole parcels, not
        # response-only placeholders. Every target remains independently claimed.
        self.assertEqual(len(self.player["localRaidV1"]["trophyClaims"]), 35)
        self.assertEqual(len(self.player["localVsV1"]["claims"]), 10)
        self.assertGreater(len(self.player["characters"]), len(self.f.saved()["characters"]))

    def test_late_first_receipt_returns_current_progress_after_second_and_week_rollover(self):
        for scope, service in (("raid", self.raid), ("vs", self.vs)):
            first = service.claim(self.player, self.args(scope, 1))
            service.claim(self.player, self.args(scope, 2))
            before = deepcopy(self.player)
            replay = service.claim(self.player, self.args(scope, 1))
            self.assertEqual(replay["rewards"], first["rewards"])
            self.assertEqual(replay["progress"][self.args(scope, 1)["category"]]["level"], 3)
            self.assertEqual(self.player, before)
        self.now += 7 * 86400
        self.raid.rollover(self.player); self.vs.ledger(self.player)
        before = deepcopy(self.player)
        for scope, service in (("raid", self.raid), ("vs", self.vs)):
            replay = service.claim(self.player, self.args(scope, 1))
            self.assertEqual(replay["progress"][self.args(scope, 1)["category"]], {"level": 1, "status": "accept"})
        self.assertEqual(self.player, before)

    def test_full_original_raid_reward_is_whole_one_durable_parcel_then_real_instances(self):
        self.player.setdefault("souls", {})["green"] = 60000
        before = deepcopy(self.player)
        args = self.args("raid", 1)
        result = self.raid.claim(self.player, args)
        self.assertEqual(result["toInbox"], result["rewards"])
        self.assertEqual(result["characters"], {})
        self.assertEqual(self.player["characters"], before["characters"])
        self.assertEqual(self.player["items"], before["items"])
        self.assertEqual(self.player["souls"], before["souls"])
        pending = SocialInboxServices.ledger(self.player)["pending"]
        self.assertEqual(len(pending), 1)
        after = deepcopy(self.player)
        self.assertEqual(self.raid.claim(self.player, args), result)
        self.assertEqual(self.player, after)
        self.player["souls"]["green"] -= 500
        received = SocialInboxServices(self.f.service).resolve(self.player, {"responses": {next(iter(pending)): "accept"}})
        self.assertFalse(received["failed"])
        self.assertEqual(len(self.player["characters"]), len(before["characters"]) + 1)
        self.assertTrue(all(not card["skills"] for key, card in self.player["characters"].items() if key not in before["characters"]))


if __name__ == "__main__":
    unittest.main()
