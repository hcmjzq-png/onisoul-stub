"""Local enrollment is persisted and projected through the PC routes."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from copy import deepcopy
from pathlib import Path
from threading import Barrier, RLock
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from app import auth, environment, state
from app.business.local_compat import local_turf_campaign as turf
from app.business.gameplay import GameplayService
from app.business.local_compat.local_turf_history import LOGS, REPLAY, REPLAY_ALIAS
from app.business.local_compat.local_turf_rankings import BRIEF, DAILY, DAILY_BRIEF, RANKS, TOP
from app.business.local_compat.local_turf_results import RECEIPTS, RECEIVE_REWARD, RED_SOUL, RESULT_LOG, red_soul_award
from app.business.local_compat.local_turf_trophies import ACCESS, CATEGORY, CLAIM, PROGRESS
from app.business.registry import Registry
from app.business.social_inbox_services import SocialInboxServices
from app.business.war_campaigns_events import replay_turf_roster, replay_turf_war
from app.tables import TableCatalog


END_REWARD_DEFINES = {key: {"value": value} for key, value in {
    "turf_war_reward_won_ratio": 2, "turf_war_reward_lost_ratio": 1,
    "turf_war_reward_adjust_ratio": 2, "turf_war_reward_limit": 40000,
    "turfwar_total_ranking_bonus_limit": 100, "soul_limit": 60000,
}.items()}


class LocalTurfCampaignTest(unittest.TestCase):
    def setUp(self):
        self.now = 100
        self.records = {}
        self.transaction_lock = RLock()
        self.players = {name: {"entity": {"created": True, "playerId": name, "country": country}}
                        for name, country in (("local", "country01"), ("other", "country02"))}
        tables = Path(__file__).parent / "fixtures" / "research331" / "f-war"
        catalog = TableCatalog(tables)
        load = catalog.load
        self.gameplay = GameplayService(catalog=catalog)
        self.session = {"playerId": "local"}
        self.registry = self.gameplay.register(Registry())
        self.base = lambda params, session: {"succeeded": True, "strategy": {"status": "closed"}}
        self.registry.register(turf.STATUS, self.base)
        self.registry.register(turf.RIVALS, lambda params, session: {"mode": params.get("matchingType")})
        self.registry.register(turf.SELF_RECORD, lambda params, session: {"mode": params.get("matchingType")})
        self.registry.register(turf.EXECUTE, lambda params, session: {"mode": "previous"})
        for modification in (
            patch.object(environment, "identity", return_value={"environment": "local-test"}),
            patch.object(state, "atomic", self.atomic),
            patch.object(state, "snapshot", self.snapshot),
            patch.object(turf.db, "connection", self.connection),
            patch.object(turf, "read_record", lambda _cursor, key: deepcopy(self.records.get(key, {}))),
            patch.object(catalog, "load", side_effect=lambda name: END_REWARD_DEFINES if name == "defines" else load(name)),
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
        with self.transaction_lock:
            players = {pid: deepcopy(self.players[pid]) for pid in player_ids}
            records = {key: deepcopy(self.records.get(key)) for key in shared_keys}
            draft = SimpleNamespace(players=players, records=records)
            yield draft
            self.players.update(draft.players)
            self.records.update(draft.records)

    @contextmanager
    def snapshot(self, *, player_ids=(), shared_keys=()):
        yield SimpleNamespace(players={pid: deepcopy(self.players[pid]) for pid in player_ids},
                              records={key: deepcopy(self.records.get(key)) for key in shared_keys})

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
        self.assertEqual(self.call(turf.STATUS)["turfWar"]["status"], "close")
        self.assertEqual(self.call(turf.turf_war.API)["selfBelong"], {"team": "east", "battlefield": field})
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
            self.assertNotIn(TOP, other.known())
            self.assertNotIn(RECEIVE_REWARD, other.known())
            self.assertFalse(auth.check(turf.WITHDRAW, self.session)["succeeded"])
            self.assertIsNone(self.campaign.active())
            with self.assertRaisesRegex(ValueError, "仅可在本地"):
                self.campaign.start()

    def test_detail_rankers_are_empty_read_only_and_scoped_to_active_campaign(self):
        event = self.campaign.start()
        field = min(event["plan"]["battlefields"].values())
        request = {"battlefield": field, "team": "east"}
        self.assertFalse(self.call(TOP, request)["succeeded"])
        self.now = 103
        before = deepcopy(self.records)
        for team in ("east", "west"):
            self.assertEqual(self.call(TOP, {**request, "team": team})["rankers"], {})
        self.assertFalse(self.call(TOP, request, session=None)["succeeded"])
        self.assertFalse(self.call(TOP, {**request, "battlefield": "none"})["succeeded"])
        self.assertFalse(self.call(TOP, {**request, "team": "none"})["succeeded"])
        self.assertEqual(self.records, before)

    def test_turf_rivals_require_an_opposite_team_in_the_same_selected_field(self):
        for pid, country in {"ally": "country01", "other-field": "country02", "unselected": "country02",
                             "empty": "country02", "moved": "country02"}.items():
            self.players[pid] = {"entity": {"created": True, "playerId": pid, "country": country}}
        for pid, player in self.players.items():
            player["entity"].update(username=pid, level=19)
            player["characters"] = {"42": {"baseId": "chara_0001", "grade": 4, "atk": 123}}
            slots = {"0": 42} if pid != "empty" else {"0": "empty"}
            player["decks"] = {"defense": {"0": {"ids": slots}}}

        params = {"matchingType": "turfWar"}
        self.assertFalse(self.call(turf.RIVALS, params, session=None)["succeeded"])
        self.assertEqual(self.call(turf.RIVALS, {"matchingType": "vs"}), {"mode": "vs"})
        self.assertEqual(self.call(turf.RIVALS, params)["rivals"], {})
        event = self.campaign.start()
        field, other_field, _ = sorted(event["plan"]["battlefields"].values())
        self.now = 103
        for pid in self.players:
            session = {"playerId": pid}
            self.assertTrue(self.call("turfWar/entryWar", session=session)["succeeded"])
            if pid != "unselected":
                selected = other_field if pid == "other-field" else field
                self.assertTrue(self.call("turfWar/entryBattlefield", {"battlefield": selected}, session=session)["succeeded"])
        self.players["moved"]["entity"]["country"] = "country01"

        before = deepcopy((self.players, self.records))
        result = self.call(turf.RIVALS, params)
        self.assertEqual(result["updateTime"], 103)
        self.assertNotIn("bots", result)
        self.assertEqual(list(result["rivals"]), ["other"])
        preview = result["rivals"]["other"]
        self.assertEqual((preview["username"], preview["level"], preview["country"]), ("other", 19, "country02"))
        self.assertEqual(preview["deck"]["0"], {"baseId": "chara_0001", "grade": 4})
        self.assertEqual(preview["deck"]["4"], {"baseId": "empty", "grade": 1})
        self.assertEqual((self.players, self.records), before)
        self.assertEqual(self.call(turf.RIVALS, params, session={"playerId": "unselected"})["rivals"], {})
        self.assertTrue(self.call(turf.WITHDRAW, session={"playerId": "other"})["succeeded"])
        self.assertEqual(self.call(turf.RIVALS, params)["rivals"], {})

    def test_turf_self_record_uses_category_two_costs_without_saving(self):
        player = self.players["local"]
        player["characters"] = {"42": {"baseId": "chara_0001", "grade": 4, "level": 21}}
        player["decks"] = {"attack": {"0": {"ids": {"0": 42}}, "1": {"ids": {"0": "empty"}}}}
        rows = {
            "vs": {"category": 1, "index": 4, "range": [21, -1], "gold": 11, "food": 12, "wood": 13, "iron": 14},
            "turf": {"category": 2, "index": 4, "range": [21, -1], "gold": 21, "food": 22, "wood": 23, "iron": 24},
        }
        params = {"matchingType": "turfWar"}
        before = deepcopy((self.players, self.records))
        self.assertFalse(self.call(turf.SELF_RECORD, params, session=None)["succeeded"])
        self.assertEqual(self.call(turf.SELF_RECORD, {"matchingType": "vs"}), {"mode": "vs"})
        with patch.object(self.campaign, "table", return_value=rows) as table:
            result = self.call(turf.SELF_RECORD, params)
        table.assert_called_once_with("battleCost")
        self.assertEqual(result["costs"], {
            "0": {"gold": 21, "food": 22, "wood": 23, "iron": 24},
            "1": {"gold": 0, "food": 0, "wood": 0, "iron": 0},
        })
        self.assertEqual(result["record"], dict.fromkeys(("won", "lost", "average", "dailyAttackPoint",
                         "dailyDefensePoint", "totalAttackPoint", "totalDefensePoint"), 0))
        self.assertEqual(result["verificationCode"], "")
        self.assertEqual(result["bonus"], {"team": "none", "battlefield": "none", "endTime": -1.0})
        self.assertEqual(result["turfWarBattlePoint"], {"level": 1, "status": "lock"})
        self.assertEqual((self.players, self.records), before)

    def test_execute_turf_battle_spends_once_and_records_a_real_duel(self):
        event = self.campaign.start()
        field = event["plan"]["battlefields"]["battlefield03"]
        self.now = 103
        for pid, strength in (("local", 300), ("other", 80)):
            player = self.players[pid]
            player["entity"].update(username=pid, level=19)
            player["characters"] = {"42": dict(baseId="chara_0001", grade=4, level=21, voice="none",
                                             atk=strength, **{"def": strength, "int": strength})}
            player["decks"] = {side: {"0": {"ids": {"0": 42}}} for side in ("attack", "defense")}
            player["resources"] = {key: {"amount": 50, "maxAmount": 100} for key in ("gold", "food", "wood", "iron")}
            self.assertTrue(self.call("turfWar/entryWar", session={"playerId": pid})["succeeded"])

        originals = self.campaign.table
        tables = {
            "character": {"chara_0001": dict(attribute="human", troopClass="spear", sex="male", characterCode=1)},
            "item01": {"card": dict(parameterId="chara_0001", nameId="name")},
            "item01Message.json": {"name": {"tw": "武将"}},
            "defines": {**END_REWARD_DEFINES, "critical_activate_ratio": {"value": 0}, "critical_effect_ratio": {"value": 1.5},
                        "turf_war_log_max": {"value": 50}, "turf_war_detail_max": {"value": 3}},
            "commonEffect": {},
            "battleCost": {"cost": dict(category=2, index=4, range=[21, -1], gold=3, food=2, wood=1, iron=0)},
            "turfWarBattle_trophy": {"tier": {"id": "tier", "clearAmount": 5}},
        }
        info = {"battleType": "VS_BATTLE", "rivalId": "other", "itemId": "none", "isBot": False,
                "isTurfWar": True, "operationId": "operation_00000001", "deckIndex": {"attacker": 0, "defender": 0}}
        request = {"battleInformation": info}
        def table(name):
            return tables[name] if name in tables else originals(name)

        with (patch.object(self.campaign, "table", side_effect=table),
              patch.object(self.campaign.history, "table", side_effect=table),
              patch.object(self.campaign.trophies, "table", side_effect=table)):
            self.assertEqual(self.call(turf.EXECUTE, {"battleInformation": dict(info, isTurfWar=False)}), {"mode": "previous"})
            before = deepcopy((self.players, self.records))
            result = self.call(turf.EXECUTE, request, session=None)
            self.assertFalse(result["succeeded"])
            for changes in ({}, {"isBot": True}, {"operationId": ""}):
                result = self.call(turf.EXECUTE, {"battleInformation": dict(info, **changes)})
                self.assertIn("errorReason", result)
            self.assertEqual((self.players, self.records), before)
            for pid in self.players:
                self.assertTrue(self.call("turfWar/entryBattlefield", {"battlefield": field},
                                          session={"playerId": pid})["succeeded"])
            player = self.players["local"]
            player["resources"]["gold"]["amount"] = 2
            before = deepcopy((self.players, self.records))
            result = self.call(turf.EXECUTE, request)
            self.assertIn("insufficient battle resource", result["errorReason"])
            self.assertEqual((self.players, self.records), before)
            player["resources"]["gold"]["amount"] = 50

            feed = self.call(turf.EXECUTE, request)
            self.assertTrue(feed["succeeded"], feed)
            self.assertEqual(feed["log"]["winner"], "attacker")
            self.assertEqual(feed["information"]["attacker"]["resources"], self.players["local"]["resources"])
            self.assertEqual({key: wallet["amount"] for key, wallet in self.players["local"]["resources"].items()},
                             {"gold": 47, "food": 48, "wood": 49, "iron": 50})
            self.assertEqual(feed["result"]["points"], {"attacker": 1, "defender": 0})
            self.assertNotIn("localVsV1", self.players["local"])
            self.assertEqual(self.call(turf.SELF_RECORD, {"matchingType": "turfWar"})["record"]["won"], 1)
            self.assertEqual(self.call(turf.SELF_RECORD, {"matchingType": "turfWar"}, {"playerId": "other"})["record"]["lost"], 1)
            self.assertEqual(self.call(PROGRESS, {"access": ACCESS})[CATEGORY], {"level": 1, "status": "accept"})
            self.assertFalse(self.call(RESULT_LOG)["succeeded"])
            situation = self.call(turf.turf_war.API)["situation"]
            self.assertEqual(situation["battlefields"][field], {"advantage": "east", "eastPoint": 1,
                             "westPoint": 0, "east": 100.0, "west": 0.0})
            self.assertEqual(situation["global"]["advantage"], "east")
            ranking = {"battlefield": field, "team": "east"}
            row = self.call(TOP, ranking)["rankers"]["0"]
            self.assertEqual((row["rank"], row["score"], row["avatar"]["baseId"]), (1, 1, "chara_0001"))
            for api in (RANKS, DAILY):
                query = {**ranking, "team": "all", "battlefield": "global", "term": "current", "startIndex": 0, "endIndex": 0}
                result = self.call(api, query)
                self.assertEqual(result["myRecord"]["rank"], 1)
                self.assertEqual(result["rankers"]["0"]["playerId"], "local")
                self.assertEqual(self.call(api, {**query, "term": "last"})["entries"], 0)
            for api in (BRIEF, DAILY_BRIEF):
                self.assertEqual(self.call(api, ranking)["brief"], {"score": 1, "rank": 1, "lastRank": -1})
            self.players["outsider"] = {"entity": {"created": True, "playerId": "outsider", "country": "country01"}}
            before = deepcopy((self.players, self.records))
            self.assertEqual(self.call(turf.EXECUTE, request)["log"], feed["log"])
            changed = dict(info, deckIndex={"attacker": 1, "defender": 0})
            self.assertIn("operationId was reused", self.call(turf.EXECUTE, {"battleInformation": changed})["errorReason"])
            self.assertEqual((self.players, self.records), before)
            self.campaign.stop(event["plan"]["eventId"])
            self.assertEqual(self.call(turf.EXECUTE, request)["process"], feed["process"])
            new = dict(info, operationId="operation_00000002")
            self.assertFalse(self.call(turf.EXECUTE, {"battleInformation": new})["succeeded"])
            self.assertEqual(self.players, before[0])
            after_close = deepcopy(self.records)
            bid = feed["log"]["battleId"]
            for pid, force, expected in (("local", "attacker", "win"), ("other", "defender", "lose")):
                session = {"playerId": pid}
                logs = self.call(LOGS, {"type": "turfWar", "force": force}, session)
                self.assertEqual(logs["details"], {"0": int(bid)})
                self.assertEqual(logs["turfWarResultLogCount"], 1)
                self.assertEqual(logs["logs"][bid]["field"], field)
                self.assertEqual(logs["logs"][bid]["battleType"], "TurfWar")
                self.assertEqual(logs["logs"][bid]["decision"]["1st"], expected)
                for api in (REPLAY, REPLAY_ALIAS):
                    replay = self.call(api, {"type": "turfWar", "battleId": int(bid)}, session)
                    self.assertEqual(replay["process"], feed["process"])
            self.assertFalse(self.call(REPLAY, {"type": "turfWar", "battleId": int(bid)}, {"playerId": "outsider"})["succeeded"])
            summary = self.call(RESULT_LOG)
            self.assertEqual(summary["global"]["end"], {"score": 1, "rank": 1, "defenseScore": 0})
            self.assertEqual(summary["battlefield"]["end"][field], {"score": 1, "rank": 1})
            self.assertEqual(summary["gainRedSoul"], 9)
            self.assertFalse(self.call(RESULT_LOG, session={"playerId": "outsider"})["succeeded"])
            self.assertEqual((self.players, self.records), (before[0], after_close))

    def reward_campaign(self):
        plan = self.campaign.start()["plan"]
        self.now = plan["opensAt"]
        first, second, third = plan["battlefields"].values()
        for pid, battlefield in (("local", first), ("other", third)):
            session = {"playerId": pid}
            self.assertTrue(self.call("turfWar/entryWar", session=session)["succeeded"])
            self.assertTrue(self.call("turfWar/entryBattlefield", {"battlefield": battlefield}, session)["succeeded"])
        self.assertTrue(self.call(turf.MOVE, {"battlefield": second})["succeeded"])
        record = self.records[(turf.NAMESPACE, plan["eventId"])]
        # East wins two fields despite West scoring more points overall.
        wins = [("local", "east", first, "attacker"), ("local", "east", second, "defender")]
        wins += [("other", "west", third, "attacker")] * 5
        record["victories"] = {str(i): dict(playerId=pid, username=pid, country=self.players[pid]["entity"]["country"],
            at=self.now, team=team, battlefield=field, force=force, avatar={})
            for i, (pid, team, field, force) in enumerate(wins)}
        return plan

    def test_end_rewards_link_history_last_rank_and_both_sides(self):
        plan = self.reward_campaign()
        other = {"playerId": "other"}
        self.assertFalse(self.call(RECEIVE_REWARD)["succeeded"])
        self.now = plan["closesAt"]
        before = deepcopy((self.records, self.players))
        summary = self.call(RESULT_LOG)
        self.assertEqual(summary["schedule"], {"open": plan["opensAt"], "close": self.now})
        self.assertEqual(summary["global"]["end"], {"score": 1, "rank": 2, "defenseScore": 1})
        self.assertEqual(summary["global"]["daily"]["0"], summary["global"]["end"])
        self.assertEqual(summary["bonuses"], {"fieldWon": 2, "teamWon": 2})
        self.assertEqual(summary["gainRedSoul"], 22)
        self.assertEqual(self.call(RESULT_LOG, session=other)["bonuses"], {"fieldWon": 2})
        for session, team, score in ((self.session, "east", 1), (other, "west", 5)):
            slot = "battlefield02" if team == "east" else "battlefield03"
            last = self.call(RANKS, {"team": team, "battlefield": slot, "term": "last", "startIndex": 0, "endIndex": 0}, session)
            self.assertEqual(last["myRecord"]["score"], score)
        self.assertFalse(self.call(RECEIVE_REWARD, {"eventId": plan["eventId"], "playerId": "other"})["succeeded"])
        self.assertFalse(self.call(RECEIVE_REWARD, session=None)["succeeded"])
        self.assertFalse(self.call(RECEIVE_REWARD, session={"playerId": "outsider"})["succeeded"])
        self.assertEqual((self.records, self.players), before)
        self.assertEqual(self.call(RECEIVE_REWARD, {"token": "opaque"})["gainRedSoul"], 22)
        self.assertEqual(self.call(RECEIVE_REWARD, session=other)["gainRedSoul"], 45)
        self.assertEqual(self.players["local"]["souls"]["red"], 22)
        self.assertEqual(self.players["other"]["souls"]["red"], 45)
        self.assertNotIn("turfWar", self.call(turf.STATUS))
        prior = self.records[(turf.NAMESPACE, plan["eventId"])][RECEIPTS]["local"]
        self.assertEqual({k: summary[k] for k in prior}, prior)
        self.campaign.start()
        self.now += 3
        self.assertEqual(self.call(RECEIVE_REWARD)["gainRedSoul"], 22)
        self.assertEqual(self.players["local"]["souls"]["red"], 22)

    def test_end_reward_concurrent_full_wallet_is_mailed_and_redeemed_once(self):
        plan = self.reward_campaign()
        self.campaign.stop(plan["eventId"])
        self.players["local"].update(souls={"red": 60000}, resources={})
        contenders = 8
        gate = Barrier(contenders)

        def claim(_):
            gate.wait(timeout=10)
            return self.call(RECEIVE_REWARD)

        # Simulate multiple worker processes sharing only the transactional store.
        with patch.object(self.gameplay, "_lock_for", side_effect=lambda _pid: nullcontext()):
            with ThreadPoolExecutor(max_workers=contenders) as pool:
                results = list(pool.map(claim, range(contenders)))
        self.assertTrue(all(result["succeeded"] and result["gainRedSoul"] == 22 for result in results))
        player = self.players["local"]
        self.assertEqual(player["souls"]["red"], 60000)
        inbox = SocialInboxServices(self.gameplay)
        (parcel_id, parcel), = inbox.parcels(player, {"start": 0, "end": 0})["parcels"].items()
        self.assertEqual(parcel["rewards"], {RED_SOUL: 22})
        request = {"responses": {parcel_id: "accept"}}
        self.assertIn(parcel_id, inbox.resolve(player, request)["failed"])
        player["souls"]["red"] -= 22
        self.assertEqual(inbox.resolve(player, request)["successful"][parcel_id]["rewards"], {RED_SOUL: 22})
        self.assertEqual(inbox.resolve(player, request)["successful"][parcel_id]["rewards"], {})
        self.assertEqual(self.call(RECEIVE_REWARD)["gainRedSoul"], 22)
        self.assertEqual(self.players["local"]["souls"]["red"], 60000)
        self.assertEqual(inbox.parcels(self.players["local"], {"start": 0, "end": 0})["totalCount"], 0)

    def test_end_reward_rollback_and_lost_commit_reply_can_be_retried(self):
        plan = self.reward_campaign()
        self.campaign.stop(plan["eventId"])

        @contextmanager
        def interrupted(*, player_ids, shared_keys):
            with self.atomic(player_ids=player_ids, shared_keys=shared_keys) as unit:
                yield unit
                if not commit:
                    raise state.StateConflictError("test rollback")
            raise state.StateConflictError("test lost acknowledgement")

        before = deepcopy((self.players, self.records))
        with patch.object(state, "atomic", interrupted):
            commit = False
            self.assertFalse(self.call(RECEIVE_REWARD)["succeeded"])
            self.assertEqual((self.players, self.records), before)
            commit = True
            self.assertFalse(self.call(RECEIVE_REWARD)["succeeded"])
        self.assertEqual(self.players["local"]["souls"]["red"], 22)
        self.assertEqual(self.call(RECEIVE_REWARD)["gainRedSoul"], 22)
        self.assertEqual(self.players["local"]["souls"]["red"], 22)

    def test_end_reward_rejects_a_request_racing_into_a_new_closed_term(self):
        first = self.reward_campaign()
        self.campaign.stop(first["eventId"])
        second = self.reward_campaign()
        last_closed = self.campaign.last_closed_record

        def cross_close():
            old = last_closed()
            self.now = second["closesAt"]
            return old

        with patch.object(self.campaign, "last_closed_record", side_effect=cross_close):
            self.assertIn("结果已切换", self.call(RECEIVE_REWARD)["errorReason"])
        self.assertNotIn("souls", self.players["local"])
        self.assertEqual(self.call(RECEIVE_REWARD)["schedule"]["close"], second["closesAt"])
        self.assertNotIn(RECEIPTS, self.records[(turf.NAMESPACE, first["eventId"])])

    def test_end_reward_cap_rank_boundary_and_no_points(self):
        member = {"team": "east", "battlefield": "a"}
        tie = {field: {"advantage": "even"} for field in ("a", "b", "c")}
        self.assertEqual(red_soul_award(END_REWARD_DEFINES, 1, 100, member, tie, 1), (5, {}))
        self.assertEqual(red_soul_award(END_REWARD_DEFINES, 1, 101, member, tie, 1), (4, {}))
        self.assertEqual(red_soul_award(END_REWARD_DEFINES, 30000, 1, member, tie, 1), (40000, {}))
        plan = self.campaign.start()["plan"]
        self.now = plan["opensAt"]
        self.call("turfWar/entryWar")
        self.now = plan["closesAt"]
        self.assertEqual(self.call(RECEIVE_REWARD)["gainRedSoul"], 0)
        self.assertNotIn("souls", self.players["local"])

    def test_one_move_is_persisted_and_uses_no_resources(self):
        event = self.campaign.start()
        first, second, third = event["plan"]["battlefields"].values()
        self.now = 103
        dst = {"battlefield": second}
        self.assertFalse(self.call(turf.MOVE, dst)["succeeded"])
        self.call("turfWar/entryWar")
        self.call("turfWar/entryBattlefield", {"battlefield": first})
        before = deepcopy(self.players)
        self.assertTrue(self.call(turf.turf_war.API)["isMovable"])
        self.assertFalse(self.call(turf.MOVE, dict(dst, playerId="other"))["succeeded"])
        self.assertTrue(self.call(turf.MOVE, dst)["succeeded"])
        self.assertTrue(self.call(turf.MOVE, dst)["succeeded"])
        self.assertFalse(self.call(turf.MOVE, {"battlefield": third})["succeeded"])
        situation = self.call(turf.turf_war.API)
        self.assertEqual(situation["selfBelong"]["battlefield"], second)
        self.assertFalse(situation["isMovable"])
        self.assertEqual([row["kind"] for row in self.campaign.active()["journal"]], ["entered", "selected", "moved"])
        self.assertEqual(self.players, before)

    def test_earned_attack_trophy_retries_do_not_grant_twice(self):
        event = self.campaign.start()
        key = (turf.NAMESPACE, event["plan"]["eventId"])
        self.now = 103
        player = self.players["local"]
        player.update(resources={"gold": {"amount": 100}}, actionPoints={})
        row = {"id": "tier1", "clearAmount": 5, "clearReward": "reward1"}

        def grant(service, player, rule, **kwargs):
            self.assertEqual(rule, row)
            player["resources"]["gold"]["amount"] += 7
            return {"rewards": {"item": 7}}

        with (patch.object(self.campaign.trophies, "table", return_value={"tier1": row}),
              patch("app.business.local_compat.local_turf_trophies.grant_trophy", side_effect=grant) as grant_mock):
            params = {"access": ACCESS, "category": CATEGORY, "operationId": "trophy_operation_01"}
            self.assertFalse(self.call(CLAIM, params)["succeeded"])
            win = dict(playerId="local", force="attacker", team="east", at=self.now,
                       battlefield=event["plan"]["battlefields"]["battlefield03"])
            self.records[key]["victories"] = {str(i): dict(win) for i in range(5)}
            self.assertEqual(self.call(PROGRESS, {"access": ACCESS})[CATEGORY]["status"], "complete")
            first = self.call(CLAIM, params)
            again = self.call(CLAIM, params)
            self.assertEqual(first["progress"], {CATEGORY: {"level": 1, "status": "lock"}})
            self.assertEqual(first["rewards"], again["rewards"])
            self.assertFalse(self.call(CLAIM, dict(params, operationId="trophy_operation_02"))["succeeded"])
            self.assertEqual(self.players["local"]["resources"]["gold"]["amount"], 107)
            self.assertEqual(grant_mock.call_count, 1)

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
