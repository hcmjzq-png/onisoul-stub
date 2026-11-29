"""Story replay contract regression, isolated from the other battle modes."""
from copy import deepcopy
import json

from app.business.combat_rules import POSITIONS
from app.business.story_battle_replay import battle_record
from app.business.story_combat import StoryCombat
from app.business.story_quest import KEY, StoryQuest
from app.business.story_rewards import LEDGER
from app.protocol.legacy_msgpack import pack, unpack
from tests.test_story_quest_mvp import StoryHarness
from tests.test_story_stage22 import RewardCatalog
from tools.story_battle_animation_preflight import pack_igbinary
from unittest.mock import patch


class StoryReplayTests(StoryHarness):
    def setUp(self):
        super().setUp()
        self.engine = StoryCombat(self.service)
        self.config = dict(self.story.config, monsterId="q_boss_0001_01")
        self.source = self.catalog.load("monster_story_1")[self.config["monsterId"]]
        self.player = self.saved()
        template = self.player["characters"]["1"]
        self.player["characters"] = {str(i+1): dict(deepcopy(template), atk=600, **{"def": 500, "int": 400}) for i in range(5)}
        self.player["decks"]["quest"]["0"] = dict(ids={str(i): i+1 for i in range(5)}, tactics={}, equip={})

    def skill(self, code="skill_replay", timing="round", description="自身的攻击上升10%。", **extra):
        self.catalog.rows.setdefault("skill", {})[code] = dict(id=code, type="battle", timing=timing,
            ratio=100, conditionType="normal", sign="none", multiple=True, battleType=[4], desc=code, **extra)
        self.catalog.rows.setdefault("skillMessage", {})[code] = dict(tw=description)
        return dict(id=code, learning=1, level=1, exp=0, visible=True)

    def resolve(self, **extra):
        return self.engine.resolve(self.player, dict(self.source, **extra), self.config, "replay-proof", self.now)

    @staticmethod
    def events(feed, name):
        return [e["value"] for e in feed["process"].values() if e["event"] == name]

    def test_all_five_slots_and_three_one_based_replay_skills_preserve_owned_state(self):
        skills = {str(i): self.skill(f"skill_replay_{i}") for i in range(3)}
        for card in self.player["characters"].values():
            card.update(skills=deepcopy(skills), atkAdd=12)
        before = deepcopy(self.player)
        feed = self.resolve(maxHp=12000)
        self.assertEqual(self.player, before)
        cards = feed["information"]["attacker"]["characters"]
        self.assertEqual(tuple(cards), POSITIONS)
        for card in cards.values():
            self.assertEqual(tuple(card["skills"]), ("1", "2", "3"))
            self.assertEqual([s["id"] for s in card["skills"].values()], [s["id"] for s in skills.values()])
            self.assertEqual(card["atkAdd"], 12)
            self.assertTrue(all(k in card for k in ("characterCode", "baseId", "level", "grade", "voice", "troopClass", "attribute", "work")))
        self.assertEqual(len(self.events(feed, "execSkill")), 15 * len(self.events(feed, "beginTurn")))

    def test_opening_and_round_skills_have_balanced_native_blocks_and_critical_hits(self):
        opening = self.skill("skill_open", "battle", "部队的致命一击发动率上升100%。")
        active = self.skill("skill_active")
        self.player["characters"]["1"]["skills"] = {"0": opening, "1": active}
        feed = self.resolve(maxHp=20000)
        events = list(feed["process"].values())
        self.assertLess(next(i for i,e in enumerate(events) if e["event"] == "execSkill"),
                        next(i for i,e in enumerate(events) if e["event"] == "beginTurn"))
        stack = []
        for e in events:
            name = e["event"]
            if name.startswith("exec"):
                stack.append(name)
                value = e["value"]
                self.assertTrue(value["owner"]["attacker"])
                self.assertIn("target1", value["target"])
                self.assertIn("target2", value["target"])
            elif name.startswith("endExec"):
                self.assertEqual(stack.pop(), "exec" + name[7:])
        self.assertEqual(stack, [])
        self.assertTrue(all(e["critical"] for e in self.events(feed, "playerAttack")))
        self.assertGreater(feed["result"]["record"]["skillCount"]["value"], 0)
        self.assertEqual(feed["result"]["record"]["maxAttack"]["value"], max(
            e["param"]["atk"] for e in self.events(feed, "updateTotalParam") if e["type"] == "attacker"))

    def test_equipment_grade_gate_skill_and_ownership_are_story_only(self):
        ability = dict(id="eskill_fixture", type="battle", timing="round", ratio=100,
                       desc="equipDesc", battleType=[4], multiple=True)
        self.catalog.rows["equip"] = {"equip_fixture": dict(equipGrade=1)}
        self.catalog.rows["equipSkill"] = {ability["id"]: ability}
        self.catalog.rows["equipSkillMessage"] = {"equipDesc": dict(tw="自身的攻击上升20%。")}
        self.player["equips"] = {"7": dict(baseId="equip_fixture", grade=1, atk=100, **{"def": 50, "int": 40},
            skills={"0": dict(id=ability["id"], level=1, learning=1)})}
        self.player["decks"]["quest"]["0"]["equip"] = {"0": "7"}
        before = deepcopy(self.player)
        feed = self.resolve()
        self.assertEqual(self.player, before)
        self.assertEqual(feed["information"]["attacker"]["characters"]["1st"]["atk"], 700)
        self.assertIn("eskill_fixture", [e["id"] for e in self.events(feed, "execSkill")])
        self.catalog.rows["equip"]["equip_fixture"]["equipGrade"] = 2
        feed = self.resolve()
        self.assertEqual(feed["information"]["attacker"]["characters"]["1st"]["atk"], 600)
        self.assertNotIn("eskill_fixture", [e["id"] for e in self.events(feed, "execSkill")])
        self.player["decks"]["quest"]["0"]["equip"]["1"] = "7"
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.resolve()

    def test_mode_restrictions_and_unlearned_skills_do_not_fake_activations(self):
        restricted = self.skill("skill_vs")
        self.catalog.rows["skill"]["skill_vs"]["battleType"] = [1, 7, 9]
        unlearned = self.skill("skill_grade")
        unlearned["learning"] = 2
        self.player["characters"]["1"]["skills"] = {"0": restricted, "1": unlearned}
        self.assertEqual(self.events(self.resolve(), "execSkill"), [])

    def test_loss_and_repair_match_native_attack_and_hp_events(self):
        self.config["maxTurns"] = 1
        loss = self.skill("skill_loss", "battle", "故意战败。\n部队的攻击上升20%。")
        heal = self.skill("skill_heal", description="部队的体力回复70%。")
        self.player["characters"]["1"]["skills"] = {"0": loss}
        self.player["characters"]["2"]["skills"] = {"0": heal}
        feed = self.resolve(maxHp=9000, atk=500)
        self.assertEqual(self.events(feed, "playerAttack")[0]["damage"], 0)
        self.assertGreater(self.events(feed, "playerAttack")[1]["damage"], 0)
        self.assertEqual(feed["information"]["battle"]["roundDecision"]["1st"], "defender")
        initial_hp = feed["information"]["attacker"]["initHp"]
        self.assertEqual(self.events(feed, "updateHp"), [{"type": "attacker", "param": initial_hp}])
        counters = self.events(feed, "monsterAction")[1:]
        self.assertEqual(feed["information"]["attacker"]["hp"],
                         initial_hp - sum(sum(e["detail"].get(p, 0) for p in POSITIONS) for e in counters))

    def test_overkill_finishes_current_five_member_pass_without_dead_monster_counter(self):
        feed = self.resolve(maxHp=1)
        self.assertEqual(len(self.events(feed, "playerAttack")), 5)
        self.assertEqual(len(self.events(feed, "beginTurn")), 1)
        self.assertEqual(self.events(feed, "monsterAction"), [])
        self.assertGreater(feed["information"]["attacker"]["totalDamage"], 2)
        self.assertEqual(feed["information"]["defender"]["hp"], 0)
        self.assertEqual(feed["log"]["winner"], "attacker")

    def test_each_counter_and_attack_replays_to_exact_final_hp_in_multiple_turns(self):
        feed = self.resolve(maxHp=12000)
        self.assertGreater(len(self.events(feed, "beginTurn")), 1)
        monster_hp, player_hp = 12000, feed["information"]["attacker"]["initHp"]
        phase = None
        for e in feed["process"].values():
            name, value = e["event"], e["value"]
            if name in ("beginPlayer", "beginMonster"):
                self.assertIsNone(phase)
                phase = name
            elif name == "playerAttack":
                self.assertEqual(phase, "beginPlayer")
                monster_hp -= value["damage"]
            elif name == "monsterAction":
                self.assertEqual(phase, "beginMonster")
                self.assertGreater(monster_hp, 0)
                self.assertEqual(value["detail"]["action"], "attack")
                player_hp = max(0, player_hp-sum(value["detail"].get(p, 0) for p in POSITIONS))
            elif name in ("endPlayer", "endMonster"):
                self.assertEqual(phase, "beginPlayer" if name == "endPlayer" else "beginMonster")
                phase = None
        self.assertIsNone(phase)
        self.assertEqual(max(0, monster_hp), feed["information"]["defender"]["hp"])
        self.assertEqual(player_hp, feed["information"]["attacker"]["hp"])
        self.assertGreater(len(self.events(feed, "monsterAction")), 0)

    def test_weak_defeat_closes_every_block_and_stops_at_zero_player_hp(self):
        for card in self.player["characters"].values():
            card.update(atk=1, **{"def": 1, "int": 1})
        feed = self.resolve()
        self.assertEqual(feed["log"]["winner"], "defender")
        self.assertEqual(feed["information"]["attacker"]["hp"], 0)
        self.assertEqual([e["event"] for e in list(feed["process"].values())[-4:]],
                         ["endMonster", "endRound", "endTurn", "endBattle"])

    def test_record_keeps_current_metrics_while_wins_accumulate_once_per_encounter(self):
        self.player["characters"]["1"]["skills"] = {
            "0": self.skill("skill_old_battle", "battle", "部队的攻击上升100%。"),
            "1": self.skill("skill_old_round")}
        feed = self.resolve(maxHp=1)
        self.assertEqual(feed["result"]["record"]["skillCount"]["value"], 2)
        self.player[KEY] = dict(encounterRecords={"7": dict(battle=dict(feed=feed))},
            runs={"legacy": dict(encounterId=7, battle=dict(feed=deepcopy(feed)))})
        for card in self.player["characters"].values():
            card.update(atk=100, skills={})
        other = self.resolve(maxHp=1)
        record = other["result"]["record"]
        self.assertEqual(record["totalWin"]["value"], 2)
        self.assertEqual(record["consecutiveWin"]["value"], 2)
        self.assertEqual(record["skillCount"]["value"], 0)
        self.assertEqual(record["totalDamage"]["value"], other["information"]["attacker"]["totalDamage"])
        self.assertLess(record["totalDamage"]["value"], feed["result"]["record"]["totalDamage"]["value"])
        peak = max([other["information"]["attacker"]["defaultTotal"]["atk"]] + [
            e["param"]["atk"] for e in self.events(other, "updateTotalParam") if e["type"] == "attacker"])
        self.assertEqual(record["maxAttack"]["value"], peak)
        self.assertLess(peak, feed["result"]["record"]["maxAttack"]["value"])
        self.assertFalse(record["maxAttack"]["update"])
        loss = deepcopy(other)
        loss["log"]["winner"] = "defender"
        self.assertEqual(battle_record(self.player, loss, 3000)["consecutiveWin"]["value"], 0)
        loss["log"]["time"] = str(self.now-1)
        self.player[KEY]["runs"]["older"] = dict(encounterId=6, battle=dict(feed=loss))
        self.assertEqual(battle_record(self.player, other, 3000)["consecutiveWin"]["value"], 2)

    def test_record_skips_malformed_history_without_mutating_old_receipts(self):
        valid = self.resolve(maxHp=1)
        invalid = [None, "old", {}, dict(log=None), dict(log=[], information={})]
        for field in ("time", "damage", "winner"):
            values = ([None, "yesterday", True, [], {}, float("nan"), float("inf"), 10**1000]
                      if field == "time" else [None, "42", True, [], {}, -1, 1.5, float("nan"), float("inf")]
                      if field == "damage" else [None, "none", [], {}])
            for value in values:
                bad = deepcopy(valid)
                target, key = (bad["log"], field) if field != "damage" else (bad["information"]["attacker"], "totalDamage")
                target[key] = value
                invalid.append(bad)
        missing_damage = deepcopy(valid)
        del missing_damage["information"]["attacker"]["totalDamage"]
        invalid.append(missing_damage)
        for bad in invalid:
            with self.subTest(bad_type=type(bad).__name__):
                history = dict(encounterRecords={"7": dict(battle=dict(feed=valid)), "8": dict(battle=dict(feed=bad)),
                    "9": dict(battle=[]), "10": None}, runs={"bad": dict(encounterId=8, battle=dict(feed=bad)), "null": None})
                self.player[KEY] = history
                # NaN is deliberately present in some invalid entries; compare
                # serialized bytes rather than NaN's non-reflexive equality.
                before = json.dumps(history, sort_keys=True)
                result = self.resolve(maxHp=1)["result"]["record"]
                self.assertEqual((result["totalWin"]["value"], result["consecutiveWin"]["value"]), (2, 2))
                self.assertEqual(json.dumps(history, sort_keys=True), before)
        for bad in (None, [], "old"):
            self.player[KEY] = dict(encounterRecords=bad, runs=bad)
            self.assertEqual(self.resolve(maxHp=1)["result"]["record"]["totalWin"]["value"], 1)

    def test_five_member_followups_control_actual_overkill_bonus_qualification(self):
        self.service.catalog = self.catalog = RewardCatalog()
        for attack, qualifies in ((3000, True), (600, False)):
            with self.subTest(attack=attack):
                player = deepcopy(self.player)
                for card in player["characters"].values():
                    card.update(atk=attack, skills={})
                self.states.save(player, self.pid)
                run = self.advance()
                encounter = str(run["encounterId"])
                source = self.saved()[KEY]["encounterRecords"][encounter]["event"]["source"]
                self.assertNotEqual(source[6], "none")
                with patch.object(StoryQuest, "full_rewards", new=property(lambda _: True)):
                    feed = self.okay(self.battle())
                    frozen = self.saved()
                    self.assertEqual(self.battle(), feed)
                    self.assertEqual(self.saved(), frozen)
                hp = feed["information"]["defender"]["maxHp"]
                multiplier = run["config"].get("overkillMultiplier", 2)
                attacks = self.events(feed, "playerAttack")
                self.assertEqual(feed["log"]["winner"], "attacker")
                self.assertEqual(len(attacks), 5)
                if qualifies:
                    self.assertGreaterEqual(attacks[0]["damage"], hp)
                    self.assertLess(attacks[0]["damage"], multiplier * hp)
                damage = feed["information"]["attacker"]["totalDamage"]
                self.assertEqual(damage >= multiplier * hp, qualifies)
                self.assertEqual(bool(feed["result"]["bonus"]), qualifies)
                bonus = frozen.get(LEDGER, {}).get(f"battle:{encounter}:bonus")
                self.assertEqual(bonus is not None, qualifies)
                if qualifies:
                    self.assertEqual(bonus["sourceId"], source[6])

    def test_monster_source_skills_and_stats_keep_enemy_activation_out_of_player_record(self):
        self.catalog.rows["monsterSkill"] = {"mskill_fixture": dict(id="mskill_fixture", timing="round",
            ratio=100, conditionType="normal", sign="none", multiple=True,
            effect1Target="self", effect1Action="paramUpRatio", effect1ValueA="attack", effect1ValueB=20)}
        feed = self.resolve(maxHp=12000, atk=300, level=3, skills=["mskill_fixture"])
        monster = feed["information"]["defender"]["characters"]["monster"]
        self.assertEqual((monster["atk"], monster["level"], monster["skills"]), (300, 3, {"0": "mskill_fixture"}))
        self.assertGreater(feed["information"]["defender"]["skillCount"], 0)
        self.assertEqual(feed["information"]["attacker"]["skillCount"], 0)
        self.assertEqual(feed["result"]["record"]["skillCount"]["value"], 0)

    def test_replay_is_deterministic_compact_and_serializes_full_structure(self):
        first, second = self.resolve(maxHp=40748), self.resolve(maxHp=40748)
        self.assertEqual(first, second)
        self.assertEqual(json.loads(json.dumps(first)), first)
        encoded = pack(first)
        self.assertEqual(unpack(encoded), first)
        self.assertLess(len(encoded), 120000)
        self.assertLess(len(pack_igbinary(first)), 60000)

    def test_igbinary_matches_original_decoder_tags_and_rejects_lossy_numbers(self):
        # Original Unserializer: version 2, array8, string8, true (tags
        # 20/17/5); repeated strings reference the first key (tag 14).
        self.assertEqual(pack_igbinary({"ok": True}), bytes.fromhex("00000002 1401 1102 6f6b 05"))
        self.assertEqual(pack_igbinary({"id": "id"}), bytes.fromhex("00000002 1401 1102 6964 0e00"))
        for value in (2**53+1, float("nan"), float("inf")):
            with self.assertRaisesRegex(ValueError, "double range"):
                pack_igbinary({"value": value})
