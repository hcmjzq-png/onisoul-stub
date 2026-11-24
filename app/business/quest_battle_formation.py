"""Build the owned quest deck and its replay data for PvE resolvers."""
from __future__ import annotations

from copy import deepcopy

from app.business.combat_rules import Fighter, POSITIONS, STATS
from app.business.decks import character_id
from app.business.player_services import PlayerServices, integer
from app.business.player_skill_effects import skill_description

MAX_DURABLE_STAT = 2**63 - 1


class QuestBattleFormation(PlayerServices):
    def definition(self, table: str, code: str) -> dict:
        row = self.table(table).get(code)
        if not isinstance(row, dict):
            raise ValueError(f"stub has no assets: missing {table} entry {code}")
        return row

    def message(self, table: str, code: str) -> str:
        row = self.definition(table + ".json", code)
        name = row.get("tw") or row.get("jp")
        if not name:
            raise ValueError(f"stub has no assets: missing {table} message {code}")
        return name

    def formation(self, player: dict, kind: str = "quest", index: int = 0,
                  side: str = "attacker") -> tuple[list[Fighter], dict]:
        deck = player["decks"].get(kind, {}).get(str(index))
        if not deck:
            raise ValueError(f"no stub response: {kind} combat deck is missing")
        names: dict[str, set[str]] = {}
        for row in self.table("item01").values():
            if row.get("nameId"):
                names.setdefault(row.get("parameterId"), set()).add(row["nameId"])
        fighters, cards, owned = [], {}, set()
        for slot, order in enumerate(POSITIONS):
            instance = deck["ids"].get(str(slot), "empty")
            if instance == "empty":
                continue
            instance = character_id(instance)
            if instance in owned or instance not in player["characters"]:
                raise ValueError("no stub response: invalid battle formation ownership")
            owned.add(instance)
            card = player["characters"][instance]
            grade = integer(card["grade"], 1, 10)
            base_id = card["baseId"]
            base = self.definition("character", base_id)
            label = sorted(names.get(base_id, ()))
            if not label:
                raise ValueError(f"stub has no assets: missing card name {base_id}")
            name = self.message("item01Message", label[0])
            # Inventory totals already include stones; *Add tracks the part
            # removable by a bell. Adding it again doubles the same upgrade.
            stats = {stat: integer(card[stat], 0, MAX_DURABLE_STAT) for stat in STATS.values()}
            fighter = Fighter(side, order, stats, base["attribute"], troop=base["troopClass"],
                              sex=base["sex"], country=player.get("entity", {}).get("country", ""), grade=grade)
            skills = card.get("skills", {})
            # Skill slots define activation order; learning is only the grade
            # gate. The native Skill stores the numeric dictionary key as its
            # index, including when a local debug card uses a different gate.
            for _, skill in sorted(skills.items(), key=lambda item: int(item[0])):
                if skill.get("id") not in (None, "", "none") and skill.get("learning", 0) <= grade:
                    definition = self.definition("skill", skill["id"])
                    if definition.get("type") == "battle":
                        description = skill_description(self.table("skillMessage.json"), definition)
                        fighter.skills.append((dict(definition, _description=description), integer(skill["level"], 1)))
            # The native defense panel stores one shared book in slot zero.
            # A zero-stock defense book stays assigned but cannot activate;
            # running out must not make the owner impossible to challenge.
            tactic_slot = "0" if kind == "defense" else str(slot)
            tactic_id = str(deck.get("tactics", {}).get(tactic_slot, "empty"))
            if tactic_id != "empty":
                if player.get("tactics", {}).get(tactic_id, {}).get("amount", 0) <= 0:
                    if kind != "defense":
                        raise ValueError("no stub response: selected tactic is not owned")
                else:
                    fighter.tactics = self.definition("tactics", tactic_id)
            fighters.append(fighter)
            cards[order] = dict(stats, name=name, characterCode=str(base["characterCode"]),
                                troopClass=base["troopClass"], attribute=base["attribute"], sex=base["sex"],
                                baseId=base_id, grade=grade, level=card["level"], voice=card["voice"],
                                skills=deepcopy(skills), bonus={})
        if not fighters:
            raise ValueError("no stub response: empty battle formation")
        return fighters, cards
