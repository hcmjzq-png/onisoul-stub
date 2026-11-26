from tests.test_audit_batch1_errors_missions import assert_failure
from datetime import datetime, timezone
from pathlib import Path
import unittest
from unittest.mock import patch

from app.business.account_daily_policy import login_stamps
from app.business.daily_missions import DailyMissions, GOALS, KEY, ledger, points, record_progress
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from app.tables import TableCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState

NOW = int(datetime(2026, 11, 25, 6, tzinfo=timezone.utc).timestamp())


class DailyMissionTests(unittest.TestCase):
    def setUp(self):
        self.states = MemoryState()
        directory = Path(__file__).parent / "fixtures/gameplay/tables"
        catalog = TableCatalog(directory, directory / "table_list.tsv")
        original = catalog.load
        extra = {"daily_mission": {key: {} for key in GOALS},
                 "item07": {f"item07_001000{i}": {"enable": True, "category": "consumable", "parameterId": f"p{i}"} for i in (1, 3)},
                 "potion": {"p1": {}, "p3": {}}}
        catalog.load = lambda name: extra[name] if name in extra else original(name)
        self.service = GameplayService(catalog=catalog, load_state=self.states.load,
            save_state=self.states.save, session_store=MemorySessions())
        self.registry = self.service.register(Registry()).register_contract_defaults()
        self.session, _ = self.service._issue_login("daily")
        self.service.create_player(dict(username="daily", countryId="country01", navigatorId="navi8000101", colorIndex="color1"), self.session)
        self.service.get_player_params({}, self.session)
        timer = patch("app.business.daily_missions.time.time", return_value=NOW)
        timer.start(); self.addCleanup(timer.stop)

    def saved(self):
        return self.states.load(self.session["playerId"])

    def save(self, player):
        self.states.save(player, self.session["playerId"])

    def call(self, endpoint, **params):
        return self.registry.dispatch("dailymission/" + endpoint, params, self.session)[1]

    def progress(self, *missions):
        player = self.saved()
        for mission in missions:
            record_progress(player, mission)
        self.save(player)

    def test_native_page_is_read_only_no_client_progress_or_date_override(self):
        before = self.saved()
        page = self.call("getDailyMission")
        self.assertEqual(set(page), {"daily"})
        self.assertEqual(page["daily"]["point"], 0)
        self.assertEqual(len(page["daily"]["mission"]), 4)
        self.assertEqual(self.call("getPoint")["Result"], 0)
        self.assertEqual(self.saved(), before)
        for params in ({"curCount": 10}, {"day": 1}, {"point": 100}):
            assert_failure(self, self.call("getDailyMission", **params))
        self.assertFalse(self.call("getDailyMissionReward", rewardIndex=0)["succeeded"])
        self.assertEqual(self.saved(), before)

    def test_reward_and_exchange_replay_do_not_grant_or_spend_twice(self):
        self.progress(*GOALS)
        player = self.saved(); gold = player["resources"]["gold"]["amount"]
        first = self.call("getDailyMissionReward", rewardIndex=0)
        self.assertEqual(first["Result"], 0)
        after = self.saved()
        self.assertEqual(after["resources"]["gold"]["amount"], gold + 100)
        self.assertEqual(self.call("getDailyMissionReward", rewardIndex=0)["Result"], 0)
        self.assertEqual(self.saved(), after)
        first = self.call("exchangeDailyMissionItem", rewardIndex=0)
        self.assertEqual(first["Result"], {"0": 30})
        after = self.saved()
        self.assertEqual(after["items"]["item07_0010001"], 1)
        self.assertEqual(self.call("exchangeDailyMissionItem", rewardIndex=0)["Result"], {"0": 30})
        self.assertEqual(self.saved(), after)

    def test_utc8_reset_does_not_reuse_yesterday_points_and_clock_reversal_fails(self):
        self.progress("daily_mission_9")
        player = self.saved()
        self.assertEqual(points(ledger(player, NOW)), 10)
        with patch("app.business.daily_missions.time.time", return_value=NOW + 86400):
            self.assertEqual(self.call("getPoint")["Result"], 0)
            self.assertFalse(self.call("getDailyMissionReward", rewardIndex=0)["succeeded"])
        self.assertEqual(self.saved(), player)
        with self.assertRaises(ValueError):
            ledger(player, NOW - 86400)
        boundary = (NOW + 8 * 3600) // 86400 * 86400 - 8 * 3600
        self.assertEqual(ledger({}, boundary)["day"], ledger({}, boundary - 1)["day"] + 1)

    def test_capacity_or_save_failure_keeps_reward_receipt_and_balance_unchanged(self):
        self.progress("daily_mission_9")
        player = self.saved(); player["resources"]["gold"]["amount"] = player["resources"]["gold"]["maxAmount"]
        self.save(player); before = self.saved()
        self.assertFalse(self.call("getDailyMissionReward", rewardIndex=0)["succeeded"])
        self.assertEqual(self.saved(), before)
        player["resources"]["gold"]["amount"] = 0; self.save(player); before = self.saved()
        with patch.object(self.service, "_save", side_effect=RuntimeError("save failed")):
            with self.assertRaises(RuntimeError):
                DailyMissions(self.service).call("dailymission/getDailyMissionReward", DailyMissions(self.service).reward, {"rewardIndex": 0}, self.session)
        self.assertEqual(self.saved(), before)

    def test_progress_caps_once_and_corrupt_ledger_does_not_reset_to_free_points(self):
        self.progress("daily_mission_9", "daily_mission_9")
        self.assertEqual(self.call("getPoint")["Result"], 10)
        player = self.saved(); player[KEY]["spent"] = 20
        self.save(player); before = self.saved()
        assert_failure(self, self.call("getDailyMission"))
        self.assertEqual(self.saved(), before)

    def test_real_shop_action_records_progress_only_on_success(self):
        player = self.saved(); player["resources"]["gold"]["amount"] = 5000; player["missions"]["8"] = "C"
        self.save(player)
        params = dict(shopItemId="shop0000041", index=0, quantity=1, storetable="shop_item")
        status, body = self.registry.dispatch("politic/shop/buyShopItem", params, self.session)
        self.assertTrue(body["succeeded"], body)
        self.assertEqual(self.call("getPoint")["Result"], 10)
        before = self.saved()
        self.registry.dispatch("politic/shop/buyShopItem", {**params, "quantity": -1}, self.session)
        self.assertEqual(self.saved(), before)

    def test_monthly_stamp_rollover_fourteen_rewards_and_real_login_trigger(self):
        stamps = login_stamps(self.service, now=NOW)
        self.assertEqual(stamps.plan.campaign_id, "local-monthly-202611")
        self.assertEqual(len(stamps.plan.rewards), 14)
        player = self.saved()
        with patch("app.business.gameplay.login_stamps", side_effect=lambda service: login_stamps(service, now=NOW)):
            params = self.service.get_player_params({}, self.session)
        self.assertEqual(params["nextStampDate"], stamps.next_stamp_date(player))
        self.assertLessEqual(stamps.plan.starts_at, NOW)
        self.assertTrue(stamps.call("common/stampLoginSheet", {}, self.session)["succeeded"])
        after = self.saved()
        self.assertFalse(stamps.call("common/stampLoginSheet", {}, self.session)["succeeded"])
        self.assertEqual(self.saved(), after)
        next_month = login_stamps(self.service, now=stamps.plan.ends_at)
        self.assertEqual(next_month.plan.campaign_id, "local-monthly-202612")
        self.assertTrue(next_month.call("common/stampLoginSheet", {}, self.session)["succeeded"])

    def test_full_resource_monthly_stamp_does_not_block_login_or_repeat_award(self):
        player = self.saved()
        maximum = player["resources"]["gold"]["maxAmount"]
        player["resources"]["gold"]["amount"] = maximum
        self.save(player)
        stamps = login_stamps(self.service, now=NOW)
        result = stamps.call("common/stampLoginSheet", {}, self.session)
        self.assertTrue(result["succeeded"])
        self.assertEqual(result["stampCount"], 1)
        after = self.saved()
        self.assertEqual(after["resources"]["gold"]["amount"], maximum)
        self.assertFalse(stamps.call("common/stampLoginSheet", {}, self.session)["succeeded"])
        self.assertEqual(self.saved(), after)
