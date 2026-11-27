"""Batch 2 wire regressions; production tables are read-only, never a live DB.

Production coverage uses ONI_TABLE_DIR or the existing local installation and
skips explicitly when neither is available (e.g. a clean CI checkout).
"""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timezone
import os
from pathlib import Path
from random import Random
from types import SimpleNamespace
from unittest import SkipTest, TestCase
from unittest.mock import patch

from app.business import contract
from app.business.adventure_battles import FACTION_BONUS
from app.business.combat_rules import Combat, Fighter, POSITIONS
from app.business.gigantic_raids import GiganticRaids
from app.business.normal_vs import NormalVs, SEQUENCE, TZ
from app.business.raid_battles import RaidBattles, RAID
from app.business.registry import Registry
from app.tables import TableCatalog

NOW = int(datetime(2026, 11, 27, 12, tzinfo=TZ).timestamp())


def ability(code, **values):
    return dict(id=code, type="battle", timing="round", ratio=100, multiple=True,
                conditionType="normal", sign="none", battleType=[1, 7, 9],
                desc=code, **values)


def player(pid="actor", count=2):
    cards = {str(i + 1): dict(baseId="hero", grade=3, level=1, voice="none",
        atk=100, **{"def": 100, "int": 100},
        skills={str(j): dict(id="skill_batch_" + str(j), learning=1, level=1) for j in (2, 0, 1)})
        for i in range(count)}
    deck = dict(ids={str(i): str(i + 1) for i in range(count)}, equip={}, tactics={})
    return dict(entity=dict(playerId=pid, username=pid, country="c1", created=True, level=10),
        characters=cards, equips={}, tactics={}, decks={k: {"0": deepcopy(deck)}
            for k in ("quest", "attack", "defense")}, souls={"purple": 0}, resources={},
        actionPoints={"battlePoint": dict(point=100, maxPoint=100)})


def fixture_tables():
    skills = {"skill_batch_" + str(i): ability("skill_batch_" + str(i)) for i in range(3)}
    return dict(character={"hero": dict(characterCode=1, attribute="human", troopClass="blade", sex="female")},
        item01={"hero_item": dict(parameterId="hero", nameId="hero_name")},
        item01Message={"hero_name": {"tw": "hero"}}, skill=skills,
        skillMessage={key: {"tw": "自身的攻击上升10%。"} for key in skills},
        equip={"sword": dict(equipGrade=3)},
        equipSkill={"eskill_batch": dict(id="eskill_batch", type="battle", timing="round", ratio=100,
            multiple=True, battleType=[1, 7, 9], desc="gear_desc")},
        equipSkillMessage={"gear_desc": {"tw": "自身的攻击上升3～6%。"}},
        monsterMessage={"boss_name": {"tw": "boss"}}, monsterSkill={},
        country_setting={"c1": dict(attribute="human", neighboringCountries=["c2"]),
                         "c2": dict(attribute="evil", neighboringCountries=["c1"])},
        commonEffect={FACTION_BONUS: dict(id=FACTION_BONUS, effect1Target="self",
            effect1Action="paramUpRatio", effect1ValueA="attack", effect1ValueB=20)},
        defines={key: {"value": value} for key, value in dict(critical_activate_ratio=0,
            critical_effect_ratio=1.5, skill_activate_up_max=30, skill_activate_down_max=30,
            skill_activate_min=100, skill_activate_max=100, equip_skill_activate_up_max=30,
            equip_skill_activate_down_max=30, equip_skill_activate_min=100, equip_skill_activate_max=100).items()},
        raidBossLevel={str(n): dict(param_normal=n, param_d=n, payment_fast=n) for n in range(1, 101)})


def boss(**changes):
    row = dict(id="raid_test", name="boss_name", minHp=1000000, maxHp=1000000,
        minAtk=1, maxAtk=1, minDef=1, maxDef=1, minInt=1, maxInt=1,
        attribute="evil", category="class4", voice="none", skills=[], paramUpType="normal", phase=1)
    return dict(row, **changes)


def gear(p):
    p["equips"]["9"] = dict(baseId="sword", grade=1, atk=50, **{"def": 20, "int": 10},
        atkAdd=999, skills={"0": dict(id="eskill_batch", learning=1, level=1)})
    for kind in p["decks"]:
        p["decks"][kind]["0"]["equip"] = {"0": "9"}


class Batch2CombatTests(TestCase):
    def setUp(self):
        self.tables = fixture_tables()
        self.service = SimpleNamespace(catalog=SimpleNamespace(load=lambda name: self.tables[name.removesuffix(".json")]))

    def raid_feed(self, cls=RaidBattles, p=None, row=None, hp=1000000):
        service = cls(self.service, clock=lambda: NOW)
        return service.resolve(p or player(), dict(level=1, hp=hp, maxHp=1000000, limitDate=NOW + 100),
                               row or boss(), NOW, Random(1))[0]

    def test_all_three_modes_project_one_based_slots_without_changing_inventory_or_execution_order(self):
        p, other = player(), player("rival")
        before = deepcopy(p)
        feeds = [self.raid_feed(p=p), self.raid_feed(GiganticRaids, p=p),
                 NormalVs(self.service).resolve(p, other, 0, Random(1))]
        for feed in feeds:
            with self.subTest(mode=feed["information"]["defender"]["category"]):
                for card in feed["information"]["attacker"]["characters"].values():
                    self.assertEqual(set(card["skills"]), {"1", "2", "3"})
                    self.assertEqual([card["skills"][str(i + 1)]["id"] for i in range(3)],
                                     ["skill_batch_" + str(i) for i in range(3)])
                events = [e["value"]["id"] for e in feed["process"].values() if e["event"] == "execSkill"]
                self.assertEqual(events[:3], ["skill_batch_" + str(i) for i in range(3)])
        self.assertEqual(p, before)

    def test_raid_equipment_totals_and_native_eskill_activation(self):
        p = player()
        gear(p)
        before = deepcopy(p)
        service = RaidBattles(self.service)
        fighters, cards = service.formation(p)
        self.assertEqual(fighters[0].stats, {"atk": 150, "def": 120, "int": 110})
        self.assertEqual(cards["1st"]["atk"], 150)
        self.assertEqual([r["id"] for r, _ in fighters[0].skills],
                         ["skill_batch_0", "skill_batch_1", "skill_batch_2", "eskill_batch"])
        feed = self.raid_feed(p=p)
        events = [e["value"] for e in feed["process"].values() if e["event"] == "execSkill"]
        self.assertIn("eskill_batch", [e["id"] for e in events])
        self.assertEqual(next(e for e in events if e["id"] == "eskill_batch")["owner"], {"attacker": {"0": "1st"}})
        self.assertGreater(feed["result"]["record"]["maxAttack"]["value"], 300)
        self.assertEqual(p, before)

    def test_equipment_gates_ownership_duplicates_and_legacy_empty_slots(self):
        p = player()
        gear(p)
        service = RaidBattles(self.service)
        p["decks"]["quest"]["0"]["equip"]["4"] = "unowned-on-empty-slot"
        self.assertEqual(service.formation(p)[0][0].stats["atk"], 150)
        p["characters"]["1"]["grade"] = 2
        f = service.formation(p)[0][0]
        self.assertEqual(f.stats["atk"], 100)
        self.assertNotIn("eskill_batch", [r["id"] for r, _ in f.skills])
        p["characters"]["1"]["grade"] = 3
        p["equips"]["9"]["skills"]["0"]["learning"] = 2
        self.assertNotIn("eskill_batch", [r["id"] for r, _ in service.formation(p)[0][0].skills])
        p["decks"]["quest"]["0"]["equip"]["1"] = "9"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            service.formation(p)
        p["decks"]["quest"]["0"]["equip"].pop("1")
        p["decks"]["quest"]["0"]["equip"]["0"] = "foreign"
        with self.assertRaisesRegex(ValueError, "ownership"):
            service.formation(p)

    def test_gigantic_equipment_and_office_are_applied_once(self):
        p = player()
        gear(p)
        p["countryRankId"] = "officer"
        self.tables["countryRank"] = {"officer": dict(questDeckAtk=10)}
        fighters, cards = GiganticRaids(self.service).formation(p)
        self.assertEqual(fighters[0].stats["atk"], 165)
        self.assertEqual(cards["1st"]["atk"], 150)
        self.assertEqual(sum(r.get("_equipment", False) for r, _ in fighters[0].skills), 1)
        feed = self.raid_feed(GiganticRaids, p=p)
        self.assertEqual(sum(e["event"] == "execSkill" and e["value"]["id"] == "eskill_batch"
                             for e in feed["process"].values()), 1)

    def test_dependent_or_unknown_equipment_conditions_never_activate_unconditionally(self):
        p = player(count=1)
        gear(p)
        for text in ("自身发动「尚未发动的技能」时。\n自身的攻击上升10%。",
                     "※尚未支持的条件时发动。\n自身的攻击上升10%。"):
            with self.subTest(text=text):
                self.tables["equipSkillMessage"]["gear_desc"]["tw"] = text
                feed = self.raid_feed(p=p)
                self.assertNotIn("eskill_batch", [e["value"]["id"] for e in feed["process"].values()
                                                 if e["event"] == "execSkill"])

    def test_shared_statistics_retain_peak_before_enemy_debuff_and_separate_sides(self):
        a = Fighter("attacker", "1st", {"atk": 100, "def": 1, "int": 1}, "human")
        b = Fighter("attacker", "2nd", {"atk": 200, "def": 1, "int": 1}, "human")
        d = Fighter("defender", "monster", {"atk": 1, "def": 1, "int": 1}, "evil")
        a.skills = [(dict(ability("skill_peak"), _description="自身的攻击上升100%。"), 1)]
        d.skills = [(dict(ability("monster_down"), effect1Target="rivals", effect1Action="paramDownRatio",
                         effect1ValueA="attack", effect1ValueB=50), 1)]
        combat = Combat([a, b], [d], Random(1), mode=7)
        combat.apply_faction_bonus("human", self.tables["commonEffect"][FACTION_BONUS])
        combat.turn(a, d)
        combat.turn(d, a)
        self.assertEqual(combat.max_attack, 480)
        self.assertEqual(combat.total("attacker")["atk"], 240)
        self.assertEqual(combat.skill_counts, {"attacker": 1, "defender": 1})
        self.assertEqual(combat.skill_count, 2)  # Legacy aggregate stays compatible.

    def test_each_mode_records_only_player_skills_and_whole_team_peak(self):
        self.tables["monsterSkill"]["mskill_batch"] = dict(ability("mskill_batch"),
            effect1Target="self", effect1Action="paramUpRatio", effect1ValueA="defense", effect1ValueB=10)
        p, other = player(), player("rival")
        feeds = [self.raid_feed(p=p, row=boss(skills=["mskill_batch"])),
                 self.raid_feed(GiganticRaids, p=p, row=boss(skills=["mskill_batch"])),
                 NormalVs(self.service).resolve(p, other, 0, Random(1))]
        for feed in feeds:
            events = [e["value"] for e in feed["process"].values() if e["event"] == "execSkill"]
            mine = sum("attacker" in e["owner"] for e in events)
            self.assertGreater(len(events), mine)
            self.assertEqual(feed["result"]["record"]["skillCount"]["value"], mine)
            totals = [e["value"]["param"]["atk"] for e in feed["process"].values()
                      if e["event"] == "updateTotalParam" and e["value"]["type"] == "attacker"]
            self.assertEqual(feed["result"]["record"]["maxAttack"]["value"], max([200, *totals]))
            self.assertGreater(feed["result"]["record"]["maxAttack"]["value"],
                               max(c["atk"] for c in feed["information"]["attacker"]["characters"].values()))

    def test_raid_and_gigantic_stop_immediately_at_kill_without_story_overkill(self):
        for cls in (RaidBattles, GiganticRaids):
            feed = self.raid_feed(cls, p=player(count=5), hp=1)
            events = list(feed["process"].values())
            self.assertEqual(sum(e["event"] == "playerAttack" for e in events), 1)
            self.assertEqual(sum(e["event"] == "beginRound" for e in events), 1)
            self.assertFalse(any("overkill" in str(e).lower() for e in events))
            self.assertEqual(feed["information"]["defender"]["hp"], 0)


class Batch2RankingTests(TestCase):
    def setUp(self):
        self.now = NOW
        self.rows = {pid: player(pid) for pid in ("actor", "tied", "winner", "foreign")}
        self.rows["foreign"]["entity"]["country"] = "c2"
        for pid, days in {"actor": {"2026-11-27": 5, "2026-11-26": 7, "2026-11-20": 2},
                          "tied": {"2026-11-27": 5, "2026-11-26": 7, "2026-11-20": 1},
                          "winner": {"2026-11-27": 20, "2026-11-26": 1, "2026-11-20": 3},
                          "foreign": {"2026-11-27": 999}}.items():
            self.rows[pid]["localVsV1"] = dict(days=days)
        self.tables = fixture_tables()
        self.service = SimpleNamespace(_player_id=lambda s: (s or {}).get("playerId"),
            _prepare_state=lambda p, pid: deepcopy(p), _failure=lambda api, msg: {"errorReason": msg},
            catalog=SimpleNamespace(load=lambda name: self.tables[name.removesuffix(".json")]))
        self.vs = NormalVs(self.service, clock=lambda: self.now, atomic=self.atomic,
                           discover=lambda: tuple(self.rows), local_bots=False)
        self.registry = Registry().register_contract_defaults()
        self.vs.register(self.registry)

    @contextmanager
    def atomic(self, *, player_ids, shared_keys):
        self.assertEqual(shared_keys, (SEQUENCE,))
        unit = SimpleNamespace(players={pid: deepcopy(self.rows[pid]) for pid in player_ids}, records={SEQUENCE: None})
        yield unit
        self.rows.update(unit.players)

    def test_three_registered_briefs_match_detail_current_and_last_and_authenticate(self):
        for suffix, daily, national in (("Battle", False, False), ("BattleDaily", True, False),
                                        ("CountryBattle", False, True)):
            api = "ranking/getBriefOf" + suffix
            self.assertEqual(contract.endpoints()[api]["request_params"], ["token"])
            self.assertIn("errorReason", self.registry.dispatch(api, {}, None)[1])
            code, body = self.registry.dispatch(api, {"token": "session-token"}, {"playerId": "actor"})
            self.assertEqual(code, 200)
            self.assertTrue(body["succeeded"])
            for term in ("current", "last"):
                detail = self.vs.ranking(self.rows["actor"], dict(term=term, startIndex=0, endIndex=99),
                                         rows=self.rows, daily=daily, national=national)
                self.assertEqual(body["brief"]["rank" if term == "current" else "lastRank"], detail["myRecord"]["rank"])
                if term == "current":
                    self.assertEqual(body["brief"]["score"], detail["myRecord"].get("score", 0))
            timestamp = datetime.strptime(body["timestamp"], "%Y-%m-%dT%H:%M:%S+0000").replace(tzinfo=timezone.utc)
            self.assertEqual(timestamp.timestamp(), self.now)
        self.assertEqual(self.vs.brief(self.rows["actor"], {}, rows=self.rows, daily=True, national=False)["brief"],
                         dict(score=5, rank=2, lastRank=1))

    def test_country_brief_counts_real_unique_receipts_and_prior_day_is_not_fabricated(self):
        log = dict(time=str(NOW), battleId="1", winner="attacker", attackerId="actor", defenderId="foreign",
                   attackerCountryId="c1", defenderCountryId="c2")
        for pid in ("actor", "foreign"):
            self.rows[pid]["localVsV1"]["battles"] = {"1": {"log": deepcopy(log)}}
        body = self.registry.dispatch("ranking/getBriefOfCountryBattle", {}, {"playerId": "actor"})[1]
        self.assertEqual(body["brief"], dict(score=1.0, rank=1, lastRank=-1))
        self.now += 86400
        body = self.registry.dispatch("ranking/getBriefOfCountryBattle", {}, {"playerId": "actor"})[1]
        self.assertEqual(body["brief"]["score"], 0)

    def test_empty_personal_ranking_returns_unranked_and_daily_weekly_rollovers_match(self):
        self.now += 3 * 86400  # Monday: fresh week and fresh day.
        for daily in (False, True):
            body = self.vs.brief(self.rows["actor"], {}, rows=self.rows, daily=daily, national=False)
            self.assertEqual(body["brief"]["rank"], -1)
            self.assertEqual(body["brief"]["score"], 0)
            last = self.vs.ranking(self.rows["actor"], dict(term="last", startIndex=0, endIndex=0),
                                   rows=self.rows, daily=daily, national=False)
            self.assertEqual(body["brief"]["lastRank"], last["myRecord"]["rank"])


class Batch2ProductionTablesTests(TestCase):
    @classmethod
    def setUpClass(cls):
        if not os.environ.get("ONI_TABLE_DIR"):
            raise SkipTest("production PC tables unavailable; set ONI_TABLE_DIR")
        root = Path(os.environ["ONI_TABLE_DIR"])
        if not (root / "raidBoss.json").is_file():
            raise SkipTest("production PC tables unavailable; set ONI_TABLE_DIR")
        cls.catalog = TableCatalog(root)
        cls.service = SimpleNamespace(catalog=cls.catalog)
        cls.raids = RaidBattles(cls.service, clock=lambda: NOW)

    def test_all_147_bosses_and_99_real_jewel_pools_resolve_legal_items(self):
        bosses, rewards = self.catalog.load("raidBoss"), self.catalog.load("reward02_battle")
        refs = {r["jewelReward"] for r in bosses.values() if r.get("jewelReward") not in (None, "", "none")}
        self.assertEqual((len(bosses), len(refs)), (147, 99))
        for row in bosses.values():
            with self.subTest(boss=row["id"]):
                pool = self.raids.jewel_pool(row)
                if row.get("jewelReward") in (None, "", "none"):
                    self.assertEqual(pool, ())
                    continue
                items = self.catalog.load("item08")
                expected = {v for k, v in rewards[row["jewelReward"]].items() if k.startswith("itemId")
                            and items.get(v, {}).get("enable") is True and items[v].get("category") == "jewel"}
                self.assertEqual(set(pool), expected)
                forced = dict(row, jewelRatioBase=[100, 100], jewelCoefOwner=1)
                drop = self.raids.jewel_drop(forced, 1, "Owner", Random(1))
                if pool:
                    self.assertIn(drop, pool)
                else:
                    self.assertIn(row["jewelReward"], {"reward02_02_jewel_9002", "reward02_02_jewel_9003"})
                    self.assertIsNone(drop)
        self.assertEqual(sum(bool(self.raids.jewel_pool(dict(jewelReward=ref))) for ref in refs), 97)

    def test_kill_settlement_delivers_that_boss_jewel_and_retry_never_duplicates(self):
        class Guaranteed(Random):
            def randrange(self, *args):
                return 0

        p = player(count=1)
        p["decks"]["avatar"] = dict(id="1", grade=3)
        p["characters"]["1"].update(atk=1000000, skills={})
        # Use the original boss and its unchanged source chance/pool, only
        # control RNG and remaining encounter HP so a real kill is guaranteed.
        row = self.catalog.load("raidBoss")["raidBoss1_00002_01"]
        raid = RaidBattles(self.service, clock=lambda: NOW)
        with patch.object(raid, "formation", return_value=(
                [Fighter("attacker", "1st", {"atk": 1000000, "def": 100, "int": 100}, "human")],
                {"1st": dict(atk=1000000, **{"def": 100, "int": 100}, skills={})})):
            p["entity"]["country"] = next(iter(self.catalog.load("country_setting")))
            raid.spawn(p, row["id"])
            current = raid.ledger(p)["encounters"][row["id"]]
            current["hp"] = 1
            args = dict(battleInformation=dict(battleType=RAID, entry=dict(owner="actor", index=current["index"]),
                                              deckIndex=dict(attacker=0, defender=0)))
            with patch("app.business.raid_battles.Random", Guaranteed):
                feed = raid.execute(p, args)
            awarded = {k for k in feed["result"]["payment"] if k.startswith("item08_")}
            self.assertEqual(len(awarded), 1)
            self.assertTrue(awarded <= set(raid.jewel_pool(row)))
            item = next(iter(awarded))
            self.assertEqual(p["items"][item], 1)
            before = deepcopy(p)
            self.assertEqual(raid.execute(p, args), feed)
            self.assertEqual(p, before)

    def test_original_eskill_range_compiles_and_activates_in_raid(self):
        row = self.catalog.load("equipSkill")["eskill1_01001_01"]
        self.assertIn(7, row["battleType"])
        tables = fixture_tables()
        tables["equipSkill"]["eskill1_01001_01"] = row
        tables["equipSkillMessage"] = self.catalog.load("equipSkillMessage.json")
        p = player(count=1)
        gear(p)
        p["equips"]["9"]["skills"]["0"]["id"] = row["id"]
        raid = RaidBattles(SimpleNamespace(catalog=SimpleNamespace(load=lambda n: tables[n.removesuffix(".json")])))
        feed, _ = raid.resolve(p, dict(level=1, hp=1000000, limitDate=NOW + 100), boss(), NOW, Random(1))
        self.assertIn(row["id"], [e["value"]["id"] for e in feed["process"].values() if e["event"] == "execSkill"])


class Batch2JewelFallbackTests(TestCase):
    def test_empty_missing_or_invalid_pools_never_award_an_unrelated_jewel(self):
        tables = dict(reward02_battle={"pool": dict(itemId1="disabled", itemId2="not-jewel", itemId3="foreign")},
                      item08={"disabled": dict(enable=False, category="jewel"),
                              "not-jewel": dict(enable=True, category="character")})
        raid = RaidBattles(SimpleNamespace(catalog=SimpleNamespace(load=lambda n: tables[n])))
        self.assertEqual(raid.jewel_pool({}), ())
        self.assertEqual(raid.jewel_pool(dict(jewelReward="none")), ())
        self.assertEqual(raid.jewel_pool(dict(jewelReward="missing")), ())
        self.assertEqual(raid.jewel_pool(dict(jewelReward="pool")), ())
