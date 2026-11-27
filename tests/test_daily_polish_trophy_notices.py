"""Six ordinary trophy notice categories, durable acknowledgements, no live IO."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from hashlib import md5
from pathlib import Path
import unittest
from unittest.mock import patch

from app.business.account_progress_trophies import AccountProgressTrophies
from app.business.story_completion_facts import STORY_LEDGER
from tests import test_account_progress_services as fixtures


class TrophyNoticeTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.AccountProgressTrophyTest()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        sample = Path(__file__).parent / "fixtures/account_progress/trophies/cumulative-trophies.json"
        for table, rows in json.loads(sample.read_text("utf-8")).items():
            self.f.trophy_tables.setdefault(table, {}).update(rows)
        # Minimal TEST table for the sixth category; rewards deliberately reuse
        # an existing fixed fixture, not a claim about original story rewards.
        category = "storyQuestClearTimes"
        self.f.trophy_tables["trophy_setting"][category] = dict(id=category, maxLevel=2, access="mypage")
        for index, threshold in enumerate((1, 5), 1):
            tier = f"{category}_{index:03}"
            self.f.trophy_tables["mypage_trophy"][tier] = dict(id=tier, category=category,
                clearAmount=threshold, clearReward="reward06_playerLevel_001")
        self.trophies = AccountProgressTrophies(self.f.service)
        self.categories = (*self.trophies.CATEGORIES, *self.trophies.FACT_SOURCES)

    def save(self, player):
        self.f.states.save(player, self.f.session["playerId"])

    def score(self, category, amount):
        player = self.f.saved()
        if category == "storyQuestClearTimes":
            player[STORY_LEDGER] = dict(schemaVersion=2, events=[dict(type="areaRepeatClear",
                quest=1, chapter=1, area=1, runId=f"settled-{i}", createdAt=1234) for i in range(amount)])
        else:
            path = ("entity", "level") if category == "playerLevel" else self.trophies.SOURCES[category]
            target = player
            for key in path[:-1]:
                target = target.setdefault(key, {})
            target[path[-1]] = amount
        self.f.service._apply_limits(player)
        self.save(player)

    def acknowledge(self, category, **extra):
        return self.f.call("trophy/messageWindowTrophy", access="mypage", category=category, **extra)

    def claim(self, category, index=1):
        return self.f.claim(category=category, tierId=f"{category}_{index:03}",
                            operationId=md5(f"notice_{category}_{index:03}".encode()).hexdigest())

    def relogin(self):
        tables = deepcopy(self.f.trophy_tables)
        self.f.reload()
        self.f.trophy_tables.update(tables)
        self.f.session, _ = self.f.service._issue_login("H-account")
        self.trophies = AccountProgressTrophies(self.f.service)

    def test_six_categories_only_notify_at_authoritative_threshold_without_read_writes(self):
        self.assertEqual(len(self.categories), 6)
        for category in self.categories:
            with self.subTest(category=category):
                threshold = int(self.trophies.rules(category)[0]["clearAmount"])
                self.score(category, threshold - 1)
                self.assertEqual(self.f.progress()[category]["window"], 0.)
                self.score(category, threshold)
                before = self.f.saved()
                self.assertEqual(self.f.progress()[category], dict(level=1., status="complete", window=1.))
                self.assertEqual(self.f.saved(), before)

    def test_native_category_ack_is_idempotent_and_durable_for_all_six(self):
        for category in self.categories:
            self.score(category, int(self.trophies.rules(category)[0]["clearAmount"]))
            before = self.f.saved()
            self.assertTrue(self.acknowledge(category)["succeeded"])
            after = self.f.saved()
            self.assertEqual(after["resources"], before["resources"])
            self.assertEqual(after["items"], before["items"])
            self.assertEqual(after.get("accountProgress", {}).get("trophyClaims", {}), {})
            self.assertTrue(self.acknowledge(category)["succeeded"])
            self.assertEqual(self.f.saved(), after)
        self.relogin()
        for category in self.categories:
            self.assertEqual(self.f.progress()[category]["window"], 0.)
            self.assertEqual(self.f.progress()[category]["status"], "complete")

    def test_second_tier_uses_ordinal_and_late_ack_cannot_hide_next_tier(self):
        for category in self.categories:
            with self.subTest(category=category):
                self.score(category, int(self.trophies.rules(category)[1]["clearAmount"]))
                self.assertTrue(self.acknowledge(category, tierId=f"{category}_001")["succeeded"])
                result = self.claim(category)
                self.assertTrue(result["succeeded"], result)
                self.assertEqual(result["progress"][category]["window"], 2.)
                self.f.call("common/getPlayerParams")  # normalize newly awarded card/deck projection
                before = self.f.saved()
                self.assertTrue(self.acknowledge(category, tierId=f"{category}_001")["succeeded"])
                self.assertEqual(self.f.saved(), before)
                self.assertEqual(self.f.progress()[category]["window"], 2.)
                self.assertTrue(self.acknowledge(category, tierId=f"{category}_002")["succeeded"])
                self.assertEqual(self.f.progress()[category]["window"], 0.)
        self.relogin()
        self.assertTrue(all(self.f.progress()[category]["window"] == 0 for category in self.categories))

    def test_claim_without_ack_is_quiet_after_relogin_and_retry_preserves_receipts(self):
        for category in self.categories:
            self.score(category, int(self.trophies.rules(category)[0]["clearAmount"]))
            self.assertTrue(self.claim(category)["succeeded"])
        self.relogin()
        before = self.f.saved()
        for category in self.categories:
            self.assertEqual(self.f.progress()[category]["window"], 0.)
            self.assertTrue(self.claim(category)["succeeded"])
        self.assertEqual(self.f.saved(), before)

    def test_future_foreign_or_unqualified_tiers_cannot_suppress_notices(self):
        for category in self.categories:
            self.score(category, int(self.trophies.rules(category)[0]["clearAmount"]) - 1)
            before = self.f.saved()
            for tier in (f"{category}_001", f"{category}_002", "foreign_001", None):
                result = self.acknowledge(category, tierId=tier)
                self.assertFalse(result["succeeded"], result)
            self.assertEqual(self.f.saved(), before)

    def test_legacy_level_confirmation_only_suppresses_first_tier(self):
        self.score("playerLevel", 5)
        player = self.f.saved()
        player["accountProgress"] = {"levelTrophyNoticeSeen": True}
        self.save(player)
        self.assertEqual(self.f.progress()["playerLevel"]["window"], 0.)
        self.assertTrue(self.claim("playerLevel")["succeeded"])
        self.assertEqual(self.f.progress()["playerLevel"]["window"], 2.)

    def test_all_claimed_categories_stay_locked_and_quiet_after_relogin(self):
        for category in self.categories:
            rows = self.trophies.rules(category)
            self.score(category, int(rows[-1]["clearAmount"]))
            for index in range(1, len(rows) + 1):
                result = self.claim(category, index)
                self.assertTrue(result["succeeded"], result)
            self.assertEqual(self.f.progress()[category]["status"], "lock")
        self.relogin()
        for category in self.categories:
            before = self.f.saved()
            self.assertTrue(self.acknowledge(category)["succeeded"])
            self.assertEqual(self.f.saved(), before)
            self.assertEqual(self.f.progress()[category]["window"], 0.)

    def test_corrupt_notice_ledger_is_not_overwritten(self):
        for bad in ([], None, {"playerLevel_001": False}, {"playerLevel_001": 1}):
            player = self.f.saved()
            player["accountProgress"] = {"trophyNoticesV1": bad}
            self.save(player)
            before = self.f.saved()
            self.assertIn("errorReason", self.f.progress())
            self.assertEqual(self.f.saved(), before)

    def test_concurrent_ack_and_claim_keep_one_award_and_quiet_tier(self):
        self.score("playerLevel", 4)
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda i: self.claim("playerLevel") if i % 2 else
                self.acknowledge("playerLevel", tierId="playerLevel_001"), range(12)))
        self.assertTrue(all(reply["succeeded"] for reply in replies), replies)
        stored = self.f.saved()["accountProgress"]
        self.assertEqual(len(stored["trophyClaims"]), 1)
        self.assertEqual(len(stored["trophyOperationsV1"]), 1)
        self.assertEqual(self.f.progress()["playerLevel"]["window"], 0.)

    def test_full_inventory_parcel_and_notice_advance_commit_together(self):
        self.score("onikujiTimes", 1)
        before = self.f.saved()
        with patch.object(self.f.service, "_possession_limits", return_value={
                "character": {"result": len(before["characters"])}}):
            result = self.claim("onikujiTimes")
        self.assertTrue(result["succeeded"], result)
        self.assertEqual(result["rewards"], result["toInBox"])
        saved = self.f.saved()
        self.assertEqual(saved["characters"], before["characters"])
        self.assertEqual(len(saved["socialInbox"]["pending"]), 1)
        self.assertEqual(self.f.progress()["onikujiTimes"]["window"], 0.)
        self.assertTrue(self.claim("onikujiTimes")["succeeded"])
        self.assertEqual(self.f.saved(), saved)
