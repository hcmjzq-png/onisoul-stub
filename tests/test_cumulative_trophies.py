"""Original ordinary trophy rewards and authoritative normal settlement counters."""
from tests.test_audit_batch1_errors_missions import assert_failure
from copy import deepcopy
import json
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

from app.business.account_progress_trophies import AccountProgressTrophies
from app.business.social_inbox_services import SocialInboxServices
from tests import test_account_progress_services as account_fixture


class CumulativeTrophiesTests(unittest.TestCase):
    def setUp(self):
        self.f = account_fixture.AccountProgressTrophyTest()
        self.f.setUp()
        sample = Path(__file__).parent / "fixtures/account_progress/trophies/cumulative-trophies.json"
        for table, rows in json.loads(sample.read_text(encoding="utf8")).items():
            self.f.trophy_tables.setdefault(table, {}).update(rows)
        self.trophies = AccountProgressTrophies(self.f.service)

    def claim(self, category, index=1, operation=None, **extra):
        return self.f.claim(category=category, tierId=f"{category}_{index:03}",
            operationId=operation or f"{AccountProgressTrophies.CATEGORIES.index(category)*100+index:032x}", **extra)

    def prepare(self, category, count):
        player = self.f.saved()
        path = self.trophies.SOURCES[category]
        target = player
        for key in path[:-1]:
            target = target.setdefault(key, {})
        target[path[-1]] = count
        self.f.states.save(player, self.f.session["playerId"])

    def test_only_authoritative_categories_exposed_and_reads_do_not_initialize_counters(self):
        before = self.f.saved()
        self.assertEqual(set(self.f.progress()), set(AccountProgressTrophies.CATEGORIES))
        self.assertTrue(all(row == {"level": 1., "status": "accept", "window": 0.}
                            for row in self.f.progress().values()))
        for category in self.trophies.SOURCES:
            assert_failure(self, self.claim(category, level=9999, count=9999, status="complete"))
        self.assertEqual(self.f.saved(), before)

    def test_exact_original_25_tiers_rewards_and_independent_category_ledgers(self):
        expected = {
            "errantryTimes": (6, {"item11_0000101": 196000, "item11_0001101": 9900}),
            "raidBossKill": (6, {"item11_0000101": 196000, "item11_0001501": 9900}),
            "totalWin": (6, {"item11_0000101": 196000, "item11_0001101": 9900}),
            "onikujiTimes": (7, {"item01_0154501": 3, "item01_0156601": 3, "item01_0156101": 3,
                "item01_0134101": 3, "item01_0154401": 7, "item01_0156501": 7, "item01_0156001": 7}),
        }
        self.f.level(20)
        for category, (maximum, quantities) in expected.items():
            self.prepare(category, 1000)
            total = {}
            for index in range(1, maximum + 1):
                result = self.claim(category, index)
                self.assertTrue(result.get("succeeded"), result)
                for code, amount in result["rewards"].items():
                    total[code] = total.get(code, 0) + amount
            self.assertEqual(total, quantities, category)
            self.assertEqual(self.f.progress()[category]["status"], "lock")
        self.assertEqual(self.f.progress()["playerLevel"]["level"], 1)
        self.assertEqual(len(self.f.saved()["accountProgress"]["trophyClaims"]), 25)

    def test_foreign_owner_defeat_and_raid_points_are_not_personal_kills(self):
        player = self.f.saved()
        player["localRaidV1"] = {"defeated": {"boss": 100}, "records": {"totalWin": 0}}
        player["raidBossPoint"] = 999999
        self.f.states.save(player, self.f.session["playerId"])
        assert_failure(self, self.claim("raidBossKill"))
        self.prepare("raidBossKill", 1)
        self.assertTrue(self.claim("raidBossKill")["succeeded"])

    def test_category_identity_bound_and_late_retry_keeps_current_progress(self):
        self.prepare("errantryTimes", 10)
        first = self.claim("errantryTimes", operation="a"*32)
        self.assertTrue(self.claim("errantryTimes", 2, "b"*32)["succeeded"])
        self.prepare("totalWin", 1)
        before = self.f.saved()
        assert_failure(self, self.claim("totalWin", operation="a"*32))
        assert_failure(self, self.claim("errantryTimes", 3, "a"*32))
        replay = self.claim("errantryTimes", operation="a"*32)
        self.assertEqual(replay["rewards"], first["rewards"])
        self.assertEqual(replay["progress"]["errantryTimes"], {"level": 3., "status": "accept", "window": 0.})
        self.assertEqual(self.f.saved(), before)

    def test_character_capacity_moves_whole_trophy_to_one_claimable_parcel(self):
        self.prepare("onikujiTimes", 1)
        before = self.f.saved()
        with patch.object(self.f.service, "_possession_limits", return_value={"character": {"result": len(before["characters"])}}):
            result = self.claim("onikujiTimes")
        self.assertEqual(result["toInBox"], result["rewards"])
        self.assertEqual(result["characters"], {})
        player = self.f.saved()
        self.assertEqual(player["characters"], before["characters"])
        pending = SocialInboxServices.ledger(player)["pending"]
        self.assertEqual(len(pending), 1)
        reply = SocialInboxServices(self.f.service).resolve(player, {"responses": {next(iter(pending)): "accept"}})
        self.assertFalse(reply["failed"])
        self.assertEqual(len(player["characters"])-len(before["characters"]), 3)
        self.assertTrue(all(not card["skills"] for key, card in player["characters"].items() if key not in before["characters"]))

    def test_concurrent_cross_category_claims_preserve_each_award_and_shared_identity(self):
        for category in ("errantryTimes", "raidBossKill"):
            self.prepare(category, 1)
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(lambda i: self.claim("errantryTimes" if i % 2 else "raidBossKill", operation="d"*32), range(12)))
        successes = [row for row in results if row.get("succeeded")]
        self.assertEqual(len(successes), 6)
        after = self.f.saved()
        self.assertEqual(len(after["accountProgress"]["trophyClaims"]), 1)
        self.assertEqual(len(after["accountProgress"]["trophyOperationsV1"]), 1)

    def test_malformed_counters_and_unavailable_producers_cannot_be_claimed(self):
        for category in self.trophies.SOURCES:
            self.prepare(category, -1)
            before = self.f.saved()
            assert_failure(self, self.claim(category))
            self.assertEqual(self.f.saved(), before)
            self.prepare(category, 0)
        for category in ("entryTurfWarTimes", "entryStrategyTimes", "storyQuestClearTimes", "randomQuestClearTimes", "maxCastleGrade"):
            assert_failure(self, self.f.claim(category=category, tierId=category+"_001"))

    def test_weight_one_single_choice_is_certain_and_popup_ack_never_awards(self):
        self.prepare("errantryTimes", 1)
        self.assertEqual(self.claim("errantryTimes")["rewards"], {"item11_0000101": 1000., "item11_0001101": 100.})
        before = self.f.saved()
        self.assertTrue(self.f.call("trophy/messageWindowTrophy", access="mypage", category="errantryTimes",
                                   tierId="errantryTimes_001")["succeeded"])
        self.assertEqual(self.f.saved(), before)


class GameplayCounterTests(unittest.TestCase):
    def test_real_ten_draws_cost_rewards_and_retry_are_counted_ten_not_one(self):
        from tests.test_ordinary_lottery import OrdinaryLotteryTests
        f = OrdinaryLotteryTests(); f.setUp(); self.addCleanup(f.doCleanups)
        trophies = AccountProgressTrophies(f.lottery.service)
        with patch("app.business.ordinary_lottery.randbelow", return_value=9):
            args = dict(f.params, times=10)
            self.assertTrue(f.lottery.draw(args, f.session)["succeeded"])
            before = deepcopy(f.player)
            self.assertTrue(f.lottery.draw(args, f.session)["succeeded"])
            self.assertEqual(f.player, before)
        self.assertEqual(trophies.score(f.player, "onikujiTimes"), 10)

    def test_real_travel_receive_only_counts_after_return_and_cancel_never_counts(self):
        from tests.test_travel_trade import TravelTradeTests
        f = TravelTradeTests(); f.setUp(); self.addCleanup(f.doCleanups)
        trophies = AccountProgressTrophies(f.service)
        self.assertTrue(f.call("send3")["succeeded"])
        self.assertEqual(trophies.score(f.saved(), "errantryTimes"), 0)
        assert_failure(self, f.call("receive3"))
        f.fixture.now = 1900
        self.assertTrue(f.call("receive3")["succeeded"])
        self.assertTrue(f.call("receive3")["succeeded"])
        self.assertEqual(trophies.score(f.saved(), "errantryTimes"), 1)
        self.assertTrue(f.call("send3", operationId="c"*32)["succeeded"])
        self.assertTrue(f.call("call3", operationId="d"*32, journeyId=f.saved()["travelTradeV1"]["journeyId"])["succeeded"])
        self.assertEqual(trophies.score(f.saved(), "errantryTimes"), 1)

    def test_shared_raid_last_attacker_gets_personal_kill_and_retry_never_counts_twice(self):
        from tests.test_raid_gameplay import RaidGameplayTests, request
        f = RaidGameplayTests(); f.setUp(); self.addCleanup(f.doCleanups)
        trophies = AccountProgressTrophies(f.service)
        f.rows["owner"]["friends"] = {"friend": {}}
        f.rows["friend"]["friends"] = {"owner": {}}
        f.raid.ledger(f.rows["owner"])["encounters"][next(iter(f.raid.ledger(f.rows["owner"])["encounters"]))]["rescue"] = True
        f.call(f.raid.execute, request("owner", 1), "owner")
        self.assertEqual(trophies.score(f.rows["owner"], "raidBossKill"), 0)
        f.raid.damage = 100
        result = f.call(f.raid.execute, request("owner", 2), "friend")
        self.assertNotIn("errorReason", result)
        self.assertEqual(trophies.score(f.rows["friend"], "raidBossKill"), 1)
        self.assertEqual(trophies.score(f.rows["owner"], "raidBossKill"), 0)
        before = deepcopy(f.rows)
        self.assertNotIn("errorReason", f.call(f.raid.execute, request("owner", 2), "friend"))
        self.assertEqual(f.rows, before)

    def test_real_vs_counts_winner_in_attack_or_defense_not_both_players(self):
        from tests.test_normal_vs import NormalVsTests
        f = NormalVsTests(); f.setUp(); self.addCleanup(f.doCleanups)
        trophies = AccountProgressTrophies(f.service)
        self.assertEqual(f.call(f.vs.execute, f.request())["log"]["winner"], "attacker")
        self.assertEqual(trophies.score(f.rows["actor"], "totalWin"), 1)
        self.assertEqual(trophies.score(f.rows["rival"], "totalWin"), 0)
        for card in f.rows["rival"]["characters"].values(): card["def"] = 1000
        f.call(f.vs.rivals)
        self.assertEqual(f.call(f.vs.execute, f.request("operation_00000002"))["log"]["winner"], "defender")
        self.assertEqual(trophies.score(f.rows["actor"], "totalWin"), 1)
        self.assertEqual(trophies.score(f.rows["rival"], "totalWin"), 1)


if __name__ == "__main__":
    unittest.main()
