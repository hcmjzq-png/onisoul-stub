"""Local enrollment is persisted and projected through the PC routes."""
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import auth, environment, state
from app.business import local_turf_campaign as turf
from app.business.gameplay import GameplayService
from app.business.registry import Registry
from app.business.war_campaigns_events import replay_turf_roster, replay_turf_war
from app.tables import TableCatalog


class LocalTurfCampaignTest(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.records = {}
        self.players = {name: {"entity": {"created": True, "playerId": name, "country": country}}
                        for name, country in (("local", "country01"), ("other", "country02"))}
        tables = Path(__file__).parent / "fixtures" / "research331" / "f-war"
        self.gameplay = GameplayService(catalog=TableCatalog(tables))
        self.session = {"playerId": "local"}
        self.registry = self.gameplay.register(Registry())
        self.base = lambda params, session: {"succeeded": True, "strategy": {"status": "closed"}}
        self.registry.register(turf.STATUS, self.base)
        for modification in (
            patch.object(environment, "identity", return_value={"environment": "local-test"}),
            patch.object(state, "atomic", self.atomic),
            patch.object(turf.db, "connection", self.connection),
            patch.object(turf, "read_record", lambda _cursor, key: deepcopy(self.records.get(key, {}))),
        ):
            modification.start()
            self.addCleanup(modification.stop)
        self.campaign = turf.LocalTurfCampaign(self.gameplay, clock=lambda: self.now)
        with patch.object(turf, "LocalTurfCampaign", return_value=self.campaign):
            turf.register(self.registry, self.gameplay)

    @contextmanager
    def connection(self):
        yield SimpleNamespace(cursor=self.cursor)

    @contextmanager
    def cursor(self):
        yield None

    @contextmanager
    def atomic(self, *, player_ids=(), shared_keys):
        players = {pid: deepcopy(self.players[pid]) for pid in player_ids}
        records = {key: deepcopy(self.records.get(key)) for key in shared_keys}
        draft = SimpleNamespace(players=players, records=records)
        yield draft
        self.players.update(draft.players)
        self.records.update(draft.records)

    def call(self, api, params=None, session=True):
        status, result = self.registry.dispatch(api, params or {}, self.session if session is True else session)
        self.assertEqual(status, 200, result)
        return result

    def test_schedule_and_journal_drive_the_normal_reads(self):
        self.assertNotIn("turfWar", self.call(turf.STATUS))
        self.assertFalse(self.call("turfWar/entryWar")["succeeded"])
        event = self.campaign.start()
        self.assertNotIn("turfWar", self.call(turf.STATUS))
        self.assertFalse(self.call("turfWar/entryWar")["succeeded"])
        self.now = 103
        status = self.call(turf.STATUS)
        self.assertEqual(status["strategy"], {"status": "closed"})
        self.assertEqual(status["turfWar"]["status"], "open")
        self.assertEqual(status["turfWar"]["endWarTime"], 1903)
        self.assertNotIn("turfWar", self.call(turf.STATUS, session=None))
        situation = self.call(turf.turf_war.API)
        self.assertEqual((situation["openWarTime"], situation["endWarTime"], situation["updateTime"]),
                         (103, 1903, 1903))
        self.assertLess(situation["bonus"]["endTime"], 0)
        fields = set(event["plan"]["battlefields"].values())
        self.assertEqual(set(situation["situation"]["battlefields"]), fields)
        self.assertEqual(set(situation["battleRules"]), fields)
        self.assertEqual(situation["selfBelong"], {"team": "none", "battlefield": "none"})
        field = min(fields)
        self.assertFalse(self.call("turfWar/entryBattlefield", {"battlefield": field})["succeeded"])
        self.assertFalse(self.call("turfWar/entryWar", session=None)["succeeded"])
        self.assertFalse(self.call("turfWar/entryWar", {"team": "west"})["succeeded"])
        self.assertEqual(self.call("turfWar/entryWar")["team"], "east")
        self.assertTrue(self.call("turfWar/entryBattlefield", {"battlefield": field})["succeeded"])
        self.assertTrue(self.call("turfWar/entryBattlefield", {"battlefield": field})["succeeded"])
        self.assertEqual(len(self.campaign.active()["journal"]), 2)
        self.assertEqual(self.call(turf.turf_war.API)["selfBelong"], {"team": "east", "battlefield": field})
        self.assertEqual(self.call(turf.turf_war.API, session={"playerId": "other"})["selfBelong"],
                         {"team": "none", "battlefield": "none"})
        self.now = 1903
        self.assertNotIn("turfWar", self.call(turf.STATUS))
        self.assertEqual(self.call(turf.turf_war.API)["selfBelong"]["team"], "none")
        self.assertFalse(self.call("turfWar/entryWar")["succeeded"])

    def test_stop_preserves_the_old_journal_and_cannot_change_new_event(self):
        one = self.campaign.start()
        event_id = one["plan"]["eventId"]
        self.now = 103
        self.call("turfWar/entryWar")
        with self.assertRaisesRegex(ValueError, "已有"):
            self.campaign.start()
        self.campaign.stop(event_id)
        self.assertEqual(replay_turf_war(self.records[(turf.NAMESPACE, event_id)]["event"])[0]["local"]["team"],
                         "east")
        self.assertNotIn("turfWar", self.call(turf.STATUS))
        two = self.campaign.start()
        with self.assertRaisesRegex(ValueError, "场次已切换"):
            self.campaign.stop(event_id)
        with self.assertRaisesRegex(ValueError, "场次已结束或切换"):
            with self.campaign.atomic_event(event_id, "local"):
                self.fail("stale event accepted")
        self.assertEqual(self.campaign.active(), two)

    def test_registration_and_operator_actions_are_local_only(self):
        with patch.object(environment, "identity", return_value={"environment": "cloud"}):
            other = self.gameplay.register(Registry())
            turf.register(other, self.gameplay)
            self.assertNotIn("turfWar/entryWar", other.known())
            self.assertNotIn(turf.WITHDRAW, other.known())
            self.assertNotIn(turf.TOP_RANKERS, other.known())
            self.assertFalse(auth.check(turf.WITHDRAW, self.session)["succeeded"])
            self.assertIsNone(self.campaign.active())
            with self.assertRaisesRegex(ValueError, "仅可在本地"):
                self.campaign.start()

    def test_detail_rankers_are_empty_read_only_and_scoped_to_active_campaign(self):
        event = self.campaign.start()
        field = min(event["plan"]["battlefields"].values())
        request = {"battlefield": field, "team": "east"}
        self.assertFalse(self.call(turf.TOP_RANKERS, request)["succeeded"])
        self.now = 103
        before = deepcopy(self.records)
        for team in ("east", "west"):
            self.assertEqual(self.call(turf.TOP_RANKERS, {**request, "team": team})["rankers"], {})
        self.assertFalse(self.call(turf.TOP_RANKERS, request, session=None)["succeeded"])
        self.assertFalse(self.call(turf.TOP_RANKERS, {**request, "battlefield": "none"})["succeeded"])
        self.assertFalse(self.call(turf.TOP_RANKERS, {**request, "team": "none"})["succeeded"])
        self.assertEqual(self.records, before)

    def test_player_can_withdraw_and_restore_their_own_enrollment(self):
        event = self.campaign.start()
        self.now = 103
        other = {"playerId": "other"}
        field = min(event["plan"]["battlefields"].values())
        self.assertIsNone(auth.check(turf.WITHDRAW, self.session))
        self.assertFalse(self.call(turf.WITHDRAW, session=None)["succeeded"])
        self.assertFalse(self.call(turf.WITHDRAW)["succeeded"])
        self.assertEqual(self.call("turfWar/entryWar")["team"], "east")
        self.assertEqual(self.call("turfWar/entryWar", session=other)["team"], "west")
        self.assertTrue(self.call("turfWar/entryBattlefield", {"battlefield": field})["succeeded"])
        self.assertFalse(self.call(turf.WITHDRAW, {"playerId": "other"})["succeeded"])
        for _ in range(2):
            self.assertTrue(self.call(turf.WITHDRAW)["succeeded"])
        after = self.campaign.active()
        self.assertEqual([row["kind"] for row in after["journal"]], ["entered", "entered", "selected", "withdrawn"])
        self.assertEqual(self.call(turf.STATUS), self.base({}, self.session))
        self.assertEqual(self.call(turf.STATUS, session=other)["turfWar"]["status"], "open")
        self.assertEqual(self.call(turf.turf_war.API)["selfBelong"], {"team": "none", "battlefield": "none"})
        self.assertEqual(self.call(turf.turf_war.API, session=other)["selfBelong"]["team"], "west")
        self.assertEqual(self.call("turfWar/entryWar")["team"], "none")
        self.assertFalse(self.call("turfWar/entryBattlefield", {"battlefield": field})["succeeded"])
        self.assertEqual(self.campaign.active(), after)
        receipt = replay_turf_roster(after).withdrawn["local"]
        self.campaign.restore_withdrawal(event["plan"]["eventId"], "local", receipt["seq"])
        self.assertEqual(self.call(turf.STATUS)["turfWar"]["status"], "open")
        self.assertEqual(self.call(turf.turf_war.API)["selfBelong"], {"team": "east", "battlefield": field})

    def test_restore_refuses_stale_withdrawal_and_ended_event(self):
        event = self.campaign.start()
        event_id = event["plan"]["eventId"]
        self.now = 103
        self.call("turfWar/entryWar")
        self.call(turf.WITHDRAW)
        first = replay_turf_roster(self.campaign.active()).withdrawn["local"]["seq"]
        self.campaign.restore_withdrawal(event_id, "local", first)
        self.call(turf.WITHDRAW)
        with self.assertRaisesRegex(ValueError, "退场记录已改变"):
            self.campaign.restore_withdrawal(event_id, "local", first)
        second = replay_turf_roster(self.campaign.active()).withdrawn["local"]["seq"]
        self.now = event["plan"]["closesAt"]
        with self.assertRaisesRegex(ValueError, "合战已结束"):
            self.campaign.restore_withdrawal(event_id, "local", second)
        self.assertFalse(self.call(turf.WITHDRAW)["succeeded"])
