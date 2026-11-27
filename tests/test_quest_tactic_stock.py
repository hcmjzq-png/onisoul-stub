"""Exhausted PC quest assignments never activate, mutate decks or forge results."""
from copy import deepcopy
from unittest import TestCase

from app.business.adventure_battles import FACTION_BONUS
from app.business.gigantic_raids import BATTLE_RESULT, GiganticRaids, LEDGER
from app.business.quest_battle_formation import QuestBattleFormation
from app.business.raid_battles import RaidBattles
from app.business.story_combat import StoryCombat
from tests import test_gigantic_raids as fixture


TACTIC = "card_fixture_exhaustible"


class QuestTacticStockTests(TestCase):
    def setUp(self):
        self.f = f = fixture.GiantTests()
        f.setUp()
        self.addCleanup(f.doCleanups)
        # Use production formation, combat, transaction and consumption paths.
        f.giant = GiganticRaids(f.service, clock=lambda: f.now, atomic=f.atomic,
                               schedule=f.giant.schedule)
        f.tables["giganticRaidBoss"]["giant"] = dict(fixture.ROW, minHp=10000, maxHp=30000,
                                                       firstCost=[40, 20, 20])
        f.tables.update(
            character={"card": dict(attribute="human", troopClass="blade", sex="male", characterCode=1)},
            item01={"card_item": dict(parameterId="card", nameId="card_name")},
            **{"item01Message.json": {"card_name": dict(tw="owned card")},
               "monsterMessage.json": {"boss": dict(tw="boss")}},
            country_setting={"30": dict(attribute="human")},
            commonEffect={FACTION_BONUS: dict(id=FACTION_BONUS, timing="battle", ratio=0,
                                             conditionType="normal", sign="none")},
            tactics={TACTIC: dict(id=TACTIC, timing="battle", ratio=100, conditionType="normal",
                sign="none", multiple=True, battleType=[4, 7, 9], effect1Target="self",
                effect1Action="paramUpRatio", effect1ValueA="attack", effect1ValueB=10)})
        f.rows["alice"].update(
            characters={"1": dict(baseId="card", grade=1, level=1, voice="none", atk=10,
                                   **{"def": 500, "int": 20}, skills={})},
            decks={"quest": {"0": dict(ids={"0": "1"}, tactics={"0": TACTIC}, equip={})}},
            tactics={TACTIC: dict(amount=0)})
        f.enter()

    def assert_success(self, result):
        self.assertNotIn("errorReason", result, result)
        self.assertIsNot(result.get("succeeded"), False, result)

    def test_exhausted_gigantic_quest_keeps_assignment_then_automatically_reactivates(self):
        f = self.f
        deck = deepcopy(f.rows["alice"]["decks"])
        first = f.attack()
        self.assert_success(first)
        self.assertEqual(first["information"]["battle"]["usedTactics"]["attacker"], {})
        self.assertEqual(first["information"]["attacker"]["characters"]["1st"]["work"]["tactics"], "empty")
        self.assertEqual(f.rows["alice"]["tactics"][TACTIC]["amount"], 0)
        self.assertEqual(f.rows["alice"]["decks"], deck)
        self.assertEqual(f.rows["alice"]["actionPoints"]["battlePoint"]["point"], 80)
        self.assertIn(f.args()["operationId"], f.rows["alice"][LEDGER]["operations"])
        self.assert_success(f.call(f.giant.battle_result, {"operationId": f.args()["operationId"]}, api=BATTLE_RESULT))

        f.rows["alice"]["tactics"][TACTIC]["amount"] = 2
        second = f.attack(2)
        self.assert_success(second)
        self.assertEqual(second["information"]["battle"]["usedTactics"]["attacker"], {"1st": TACTIC})
        self.assertEqual(f.rows["alice"]["tactics"][TACTIC]["amount"], 1)
        self.assertEqual(f.rows["alice"]["decks"], deck)

    def test_owned_tactic_consumes_once_and_operation_replay_never_spends_again(self):
        f = self.f
        f.rows["alice"]["tactics"][TACTIC]["amount"] = 1
        first = f.attack()
        self.assert_success(first)
        self.assertEqual(first["information"]["battle"]["usedTactics"]["attacker"], {"1st": TACTIC})
        self.assertEqual(f.rows["alice"]["tactics"][TACTIC]["amount"], 0)
        before = deepcopy((f.rows, f.records))
        replay = f.attack()
        # The existing receipt projects current point timers in inventoryStatus.
        self.assertEqual({k: v for k, v in replay.items() if k != "inventoryStatus"},
                         {k: v for k, v in first.items() if k != "inventoryStatus"})
        self.assertEqual(f.records, before[1])
        for field in ("tactics", "decks", LEDGER, "souls"):
            self.assertEqual(f.rows["alice"][field], before[0]["alice"][field])
        self.assertEqual(f.rows["alice"]["actionPoints"]["battlePoint"]["point"],
                         before[0]["alice"]["actionPoints"]["battlePoint"]["point"])

    def test_missing_and_negative_stock_reject_without_bp_or_success_receipt(self):
        f = self.f
        for inventory in ({}, {TACTIC: dict(amount=-1)}, {TACTIC: {}}):
            with self.subTest(inventory=inventory):
                f.rows["alice"]["tactics"] = deepcopy(inventory)
                before = deepcopy((f.rows, f.records))
                result = f.attack()
                self.assertIn("selected tactic is not owned", result["errorReason"])
                self.assertEqual((f.rows, f.records), before)
                self.assertNotIn(f.args()["operationId"], f.rows["alice"][LEDGER]["operations"])
                result = f.call(f.giant.battle_result, {"operationId": f.args()["operationId"]}, api=BATTLE_RESULT)
                self.assertIn("committed gigantic battle required", result["errorReason"])
                self.assertEqual((f.rows, f.records), before)

    def test_uncommitted_result_id_cannot_fall_back_to_a_successful_battle(self):
        f = self.f
        self.assert_success(f.attack())
        before = deepcopy((f.rows, f.records))
        result = f.call(f.giant.battle_result, {"operationId": f.args(2)["operationId"]}, api=BATTLE_RESULT)
        self.assertIn("committed gigantic battle required", result["errorReason"])
        self.assertEqual((f.rows, f.records), before)

    def test_shared_quest_formation_skips_zero_and_binds_restock_without_writes(self):
        f = self.f
        for engine in (QuestBattleFormation(f.service), RaidBattles(f.service), StoryCombat(f.service)):
            with self.subTest(engine=type(engine).__name__):
                for amount in (0, 2):
                    f.rows["alice"]["tactics"][TACTIC]["amount"] = amount
                    before = deepcopy(f.rows["alice"])
                    fighters, _ = engine.formation(f.rows["alice"])
                    self.assertEqual(fighters[0].tactics, f.tables["tactics"][TACTIC] if amount else None)
                    self.assertEqual(f.rows["alice"], before)

    def test_attack_and_defense_semantics_remain_unchanged(self):
        f = self.f
        player = f.rows["alice"]
        player["decks"].update(attack=deepcopy(player["decks"]["quest"]),
                                defense=deepcopy(player["decks"]["quest"]))
        engine = QuestBattleFormation(f.service)
        for inventory in ({}, {TACTIC: dict(amount=0)}, {TACTIC: dict(amount=-1)}):
            with self.subTest(inventory=inventory):
                player["tactics"] = inventory
                before = deepcopy(player)
                with self.assertRaisesRegex(ValueError, "selected tactic is not owned"):
                    engine.formation(player, "attack")
                self.assertIsNone(engine.formation(player, "defense")[0][0].tactics)
                self.assertEqual(player, before)
