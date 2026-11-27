"""Story-only replay adapters; PC field evidence is in the animation-engine report.

Inventory skill slots are zero based; BattleLogManager.Character reads 1..3.
Equipment has no separate character field in that consumer: its owned stats are
included in ADI and its activations use native eskill IDs in the event stream.
"""
from __future__ import annotations

from copy import deepcopy
from math import isfinite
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


def _mapping(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _historical_outcome(feed: Any) -> tuple[float, str] | None:
    """Ignore malformed legacy receipts rather than breaking a new settlement."""
    feed = _mapping(feed)
    log = _mapping(feed.get("log"))
    attacker = _mapping(_mapping(feed.get("information")).get("attacker"))
    timestamp = log.get("time")
    if isinstance(timestamp, bool) or not isinstance(timestamp, (str, int, float)):
        return None
    try:
        timestamp = float(timestamp)
        integer(attacker.get("totalDamage"), 0, 2**53)
    except (TypeError, ValueError, OverflowError):
        return None
    winner = log.get("winner")
    if not isfinite(timestamp) or winner not in ("attacker", "defender"):
        return None
    return timestamp, winner


def battle_record(player: dict, feed: dict, max_attack: int) -> dict:
    """Report this battle's metrics; only wins/streak use unique valid receipts."""
    saved = _mapping(player.get("storyQuestMvpV1"))
    history, seen = [], set()
    for order, (encounter, record) in enumerate(_mapping(saved.get("encounterRecords")).items(), 1):
        outcome = _historical_outcome(_mapping(_mapping(record).get("battle")).get("feed"))
        if outcome:
            history.append((outcome[0], _mapping(record).get("historySequence", order), outcome[1]))
            seen.add(str(encounter))
    for run in _mapping(saved.get("runs")).values():
        run = _mapping(run)
        encounter = run.get("encounterId")
        outcome = _historical_outcome(_mapping(run.get("battle")).get("feed"))
        if outcome and encounter is not None and str(encounter) not in seen:
            history.append((outcome[0], len(history)+1, outcome[1]))
            seen.add(str(encounter))
    for encounter, outcome in _mapping(saved.get("archivedBattleOutcomes")).items():
        if str(encounter) not in seen and isinstance(outcome, (list, tuple)) and len(outcome) == 3:
            history.append(tuple(outcome))
    # Legacy run-only receipts can predate encounterRecords. Their storage
    # location must not turn an old loss into the latest streak decision.
    history.sort(key=lambda outcome: outcome[:2])
    archived = _mapping(saved.get("archivedBattles"))
    total_win, consecutive_win = archived.get("totalWin", 0), archived.get("consecutiveWin", 0)
    for _, _, winner in [*history, (0, 0, feed["log"]["winner"])]:
        won = winner == "attacker"
        total_win += int(won)
        consecutive_win = consecutive_win + 1 if won else 0
    attacker = feed["information"]["attacker"]
    values = dict(skillCount=attacker["skillCount"], comboCount=attacker["comboCount"],
                  totalDamage=attacker["totalDamage"], maxAttack=max_attack)
    record = {key: dict(update=False, value=value) for key, value in values.items()}
    record.update(totalWin=dict(update=won, value=total_win),
                  consecutiveWin=dict(update=won, value=consecutive_win))
    return record
