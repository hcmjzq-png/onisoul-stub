"""Story-only replay adapters; PC field evidence is in the animation-engine report.

Inventory skill slots are zero based; BattleLogManager.Character reads 1..3.
Equipment has no separate character field in that consumer: its owned stats are
included in ADI and its activations use native eskill IDs in the event stream.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from app.business.combat_rules import Combat, Fighter, POSITIONS, STATS, battle_skill_rule
from app.business.decks import character_id
from app.business.player_services import integer
from app.business.player_skill_effects import skill_description
from app.business.quest_battle_formation import MAX_DURABLE_STAT, QuestBattleFormation
from app.business.vs_skill_effects import compile_vs_effects, prepare_equipment_condition


class StoryFormation(QuestBattleFormation):
    def formation(self, player: dict, kind: str = "quest", index: int = 0,
                  side: str = "attacker") -> tuple[list[Fighter], dict]:
        fighters, cards = super().formation(player, kind, index, side)
        deck = player["decks"][kind][str(index)]
        used, occupied = set(), set()
        for fighter in fighters:
            slot = str(POSITIONS.index(fighter.position))
            occupied.add(slot)
            owned_card = player["characters"][character_id(deck["ids"][slot])]
            card = cards[fighter.position]
            card["skills"] = {str(int(i) + 1): deepcopy(skill)
                              for i, skill in owned_card.get("skills", {}).items()}
            for stat in STATS.values():
                card[stat + "Add"] = integer(owned_card.get(stat + "Add", 0), 0, MAX_DURABLE_STAT)
            equipment = deck.get("equip", {}).get(slot, "empty")
            if equipment == "empty":
                continue
            equipment = str(equipment)
            if equipment in used or equipment not in player.get("equips", {}):
                raise ValueError("invalid story equipment ownership or duplicate assignment")
            used.add(equipment)
            owned = player["equips"][equipment]
            definition = self.definition("equip", owned["baseId"])
            if fighter.grade < integer(definition.get("equipGrade"), 1, 10):
                continue
            grade = integer(owned["grade"], 1, 10)
            for stat in STATS.values():
                fighter.stats[stat] += integer(owned[stat], 0, MAX_DURABLE_STAT)
            for _, skill in sorted(owned.get("skills", {}).items(), key=lambda item: int(item[0])):
                if skill.get("id") in (None, "", "none", "empty") or skill.get("learning", 0) > grade:
                    continue
                row = self.definition("equipSkill", skill["id"])
                if row.get("type") == "battle":
                    row = prepare_equipment_condition(dict(row, _equipment=True,
                        _description=skill_description(self.table("equipSkillMessage.json"), row)))
                    fighter.skills.append((row, integer(skill["level"], 1)))
            card.update(fighter.stats)
        if any(value != "empty" and slot not in occupied for slot, value in deck.get("equip", {}).items()):
            raise ValueError("story equipment requires a character in the same slot")
        return fighters, cards


class StoryReplayCombat(Combat):
    """Keep shared mode semantics untouched; observe the peak *troop* attack."""
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.max_attack = self.total("attacker")["atk"]

    def add(self, event: str, **value: Any) -> None:
        if event == "updateTotalParam" and value.get("type") == "attacker":
            self.max_attack = max(self.max_attack, value["param"]["atk"])
        super().add(event, **value)

    def effects(self, row: dict) -> tuple:
        if row.get("_equipment") and not row.get("_conditionPrepared"):
            return ()
        if not row["id"].startswith(("skill", "eskill")):
            return super().effects(row)
        effects, status = battle_skill_rule(row, pve=True)
        if status != "ready":
            effects, status = compile_vs_effects(row)
        # The text compiler is shared read-only. Unsupported effects remain
        # inactive rather than silently executing a partial ability or a VS rule.
        return effects if status == "ready" and all(self.supports(e) for e in effects) else ()


def battle_record(player: dict, feed: dict, max_attack: int) -> dict:
    """Derive account records from immutable story receipts, without save writes.

    Count each encounter once (legacy run copies can also exist). Historical
    record.value may already be cumulative, so aggregate actual battle events.
    This local story record policy is explicitly separate from original rules.
    """
    saved = player.get("storyQuestMvpV1", {})
    history, seen = [], set()
    for encounter, record in saved.get("encounterRecords", {}).items():
        battle = record.get("battle", {}).get("feed")
        if battle:
            history.append(battle)
            seen.add(str(encounter))
    for run in saved.get("runs", {}).values():
        battle = run.get("battle", {}).get("feed")
        if battle and str(run.get("encounterId")) not in seen:
            history.append(battle)
            seen.add(str(run.get("encounterId")))
    # Legacy run-only receipts can predate encounterRecords. Their storage
    # location must not turn an old loss into the latest streak decision.
    history.sort(key=lambda battle: float(battle["log"].get("time", 0)))
    values = dict(skillCount=0, comboCount=0, totalDamage=0, maxAttack=0, totalWin=0, consecutiveWin=0)
    previous = dict(values)
    for battle in [*history, feed]:
        if battle is feed:
            previous = dict(values)
        events = battle.get("process", {}).values()
        values["skillCount"] += sum(e["event"] == "execSkill" and bool(e["value"].get("owner", {}).get("attacker")) for e in events)
        attacker = battle["information"]["attacker"]
        values["totalDamage"] += attacker["totalDamage"]
        peak = max_attack if battle is feed else max(
            [attacker.get("defaultTotal", {}).get("atk", 0)] + [
                e["value"]["param"]["atk"] for e in battle.get("process", {}).values()
                if e["event"] == "updateTotalParam" and e["value"].get("type") == "attacker"])
        values["maxAttack"] = max(values["maxAttack"], peak)
        won = battle["log"]["winner"] == "attacker"
        values["totalWin"] += int(won)
        values["consecutiveWin"] = values["consecutiveWin"] + 1 if won else 0
    return {key: dict(update=value > previous[key], value=value) for key, value in values.items()}
