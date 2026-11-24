"""Ordinary VS formation and combat; table sources are recorded in normal-vs.md."""
from __future__ import annotations

from fractions import Fraction
from random import Random
from typing import Any

from app.business.combat_rules import Combat, Fighter, SkillBattleMode, activation_chance, allows_battle_mode, condition_supported
from app.business.player_services import integer
from app.business.player_skill_effects import POSITIONS, STATS, skill_description
from app.business.quest_battle_formation import MAX_DURABLE_STAT, QuestBattleFormation
from app.business.vs_skill_effects import compile_vs_effects, prepare_equipment_condition


def country_rank(service: QuestBattleFormation, player: dict) -> dict:
    code = player.get("countryRankId")
    return service.definition("countryRank", code) if code and code != "none" else {}


class VsFormation(QuestBattleFormation):
    def formation(self, player: dict, kind: str = "attack", index: int = 0,
                  side: str = "attacker") -> tuple[list[Fighter], dict]:
        fighters, cards = super().formation(player, kind, index, side)
        deck = player["decks"][kind][str(index)]
        if kind == "defense" and any(value != "empty" and slot != "0"
                for slot, value in deck.get("tactics", {}).items()):
            raise ValueError("VS defense uses one shared tactic in slot 0")
        rank = country_rank(self, player)
        used_equipment = set()
        for fighter in fighters:
            slot = str(POSITIONS.index(fighter.position))
            equipment = deck.get("equip", {}).get(slot, "empty")
            if equipment != "empty":
                equipment = str(equipment)
                if equipment in used_equipment or equipment not in player.get("equips", {}):
                    raise ValueError("invalid VS equipment ownership or duplicate assignment")
                used_equipment.add(equipment)
                owned = player["equips"][equipment]
                definition = self.definition("equip", owned["baseId"])
                grade = integer(owned["grade"], 1, 10)
                # EquipStatus.EquipGrade comes from equip.equipGrade, and the
                # native panel compares it to CharacterStatus.Grade. This is
                # separate from the equipment's own evolution grade. Below the
                # requirement it remains assigned but grants no stats or skills.
                if fighter.grade >= integer(definition.get("equipGrade"), 1, 10):
                    for stat in STATS.values():
                        # EquipStatus reads the stored total separately from
                        # its removable *Add bookkeeping.
                        fighter.stats[stat] += integer(owned[stat], 0, MAX_DURABLE_STAT)
                    for skill in sorted(owned.get("skills", {}).values(), key=lambda s: s.get("learning", 0)):
                        if skill.get("id") in (None, "", "none") or skill.get("learning", 0) > grade:
                            continue
                        row = self.definition("equipSkill", skill["id"])
                        if row.get("type") == "battle":
                            fighter.skills.append((dict(row, _equipment=True,
                                _description=skill_description(self.table("equipSkillMessage.json"), row)),
                                integer(skill["level"], 1)))
            base = dict(fighter.stats)
            for stat in STATS.values():
                percent = integer(rank.get(kind + "Deck" + stat.capitalize(), 0))
                fighter.stats[stat] = base[stat] * (100 + percent) // 100
            cards[fighter.position].update(base)
            if rank:
                cards[fighter.position]["bonus"] = dict(countryRank={
                    stat: fighter.stats[stat] - base[stat] for stat in STATS.values()})
            for ability_index, (row, level) in enumerate(fighter.skills):
                messages = self.table("equipSkillMessage.json" if row.get("_equipment") else "skillMessage.json")
                label = messages.get(row.get("name"), {})
                fighter.skills[ability_index] = (dict(row, _name=label.get("tw") or label.get("jp") or row.get("name", row["id"])), level)
        # Empty character slots must not hide an assigned piece of equipment.
        occupied = {str(POSITIONS.index(f.position)) for f in fighters}
        if any(value != "empty" and slot not in occupied for slot, value in deck.get("equip", {}).items()):
            raise ValueError("VS equipment requires a character in the same slot")
        return fighters, cards


class VsCombat(Combat):
    def __init__(self, attackers: list[Fighter], defenders: list[Fighter], rng: Random,
                 defines: dict, attributes: dict[str, str]):
        super().__init__(attackers, defenders, rng, mode=SkillBattleMode.VS)
        self.defines = defines
        self.attributes = attributes
        self.decisions = {side: dict(won=0, lost=0, previous="none") for side in self.teams}
        self.forced_losses: set[tuple[str, str]] = set()
        self.initial_stats = {id(f): dict(f.stats) for team in self.teams.values() for f in team}
        self.activations: dict[tuple[str, str, str], int] = {}
        self.unsupported: dict[str, str] = {}
        self.reward_bonuses = {side: {} for side in self.teams}
        for team in self.teams.values():
            for fighter in team:
                for index, (row, level) in enumerate(fighter.skills):
                    if not allows_battle_mode(row, self.mode):
                        continue
                    if activation_chance(row, level) < 0:
                        continue
                    row = prepare_equipment_condition(row)
                    effects, status = compile_vs_effects(row)
                    if status != "ready":
                        if status != "no_effect":
                            self.unsupported[row["id"]] = status
                        continue
                    if not all(self.supports(effect) for effect in effects):
                        self.unsupported[row["id"]] = "unsupported_action"
                        continue
                    if self.needs_reward_base(effects):
                        self.unsupported[row["id"]] = "unimplemented_reward_base"
                        continue
                    defaults = dict(conditionType="normal", condition1A="none", condition1B="none",
                                    condition2A="none", condition2B="none", sign="none")
                    fighter.skills[index] = (dict(defaults, **row, _effects=effects), level)
                    if not condition_supported(row) and row.get("condition1B") not in (
                            "playerAttribute", "winCount", "loseCount", "prevDecision") and not str(row.get("condition1B", "")).startswith("kokugi_"):
                        self.unsupported[row["id"]] = "unsupported_condition"
                if fighter.tactics:
                    status = tactics_rule_status(fighter.tactics)
                    if status not in ("ready", "inactive"):
                        self.unsupported[fighter.tactics["id"]] = status
        if self.unsupported:
            ids = "; ".join(key + " (" + value + ")" for key, value in self.unsupported.items())
            raise ValueError("no stub response: unimplemented VS skill rules: " + ids)

    def number(self, name: str) -> Fraction:
        row = self.defines.get(name)
        if not row or not isinstance(row.get("value"), (int, float)):
            raise ValueError("stub has no assets: missing VS define " + name)
        return Fraction(str(row["value"]))

    def operand(self, source: str, attr: Any, fighter: Fighter, rival: Fighter) -> Any:
        if source in ("self", "rival"):
            target = fighter if source == "self" else rival
            if attr == "playerAttribute":
                return self.attributes[target.side]
            if attr in ("winCount", "loseCount", "prevDecision"):
                return self.decisions[target.side][{"winCount": "won", "loseCount": "lost", "prevDecision": "previous"}[attr]]
            if isinstance(attr, str) and attr.startswith("kokugi_"):
                return 0  # No national-skill grants have been produced by this service.
            if target.category == "empty":
                return 0 if attr in STATS or attr in ("grade", "winCount", "loseCount") else ""
        return super().operand(source, attr, fighter, rival)

    @staticmethod
    def opponent(fighter: Fighter, opponents: list[Fighter]) -> Fighter:
        return next((card for card in opponents if card.position == fighter.position),
                    Fighter("defender" if fighter.side == "attacker" else "attacker", fighter.position,
                            {"atk": 0, "def": 0, "int": 0}, "", category="empty"))

    def targets(self, target: str, fighter: Fighter, rival: Fighter, matching: list[Fighter] | None = None) -> list[Fighter]:
        return [card for card in super().targets(target, fighter, rival, matching) if card.category != "empty"]

    def effects(self, row: dict) -> tuple:
        if "_effects" in row:
            return row["_effects"]
        return super().effects(row)

    @staticmethod
    def needs_reward_base(effects: tuple) -> bool:
        return any(effect[1] == "rewardRatio" or effect[1] == "randomChoice" and any(
            VsCombat.needs_reward_base(alternative) for alternative in effect[2]) for effect in effects)

    @staticmethod
    def supports(effect: tuple) -> bool:
        target, action, a, b = effect
        if action == "skillUpRatio":
            return Combat.supports_target(target) and type(a) is int
        if action == "changeParam" and a in ("troop", "sex"):
            choices = ("blade", "spear", "bow", "gun", "navy", "troop") if a == "troop" else ("male", "female", "none")
            return Combat.supports_target(target) and b in choices
        if action == "paramAbsorb":
            return (Combat.supports_target(target) and a in STATS and isinstance(b, tuple)
                    and Combat.supports_target(b[0]) and b[0] != "conditionTarget"
                    and b[1] in STATS and type(b[2]) is int and b[2] >= 0)
        if action == "randomChoice":
            return bool(a) and all(all(VsCombat.supports(effect) for effect in alternative) for alternative in a)
        if action in ("forceDefeat", "randomParamRatio", "restoreParam", "activationParamRatio", "rewardRatio", "crossSwap", "blockSwap", "copyParam"):
            return Combat.supports_target(target)
        return Combat.supports(effect)

    def absorb(self, member: Fighter, stat: str, percent: int) -> int:
        amount = member.stats[stat] * percent // 100
        member.stats[stat] = max(0, member.stats[stat] - amount)
        return amount

    def chance(self, row: dict, level: int, fighter: Fighter, kind: str) -> Fraction:
        base = activation_chance(row, level)
        if base < 0 or kind != "Skill":
            return base
        prefix = "equip_skill_activate_" if row.get("_equipment") else "skill_activate_"
        modifier = max(-self.number(prefix + "down_max"), min(self.number(prefix + "up_max"), fighter.skill_chance_modifier))
        return max(self.number(prefix + "min"), min(self.number(prefix + "max"), base + modifier))

    def apply(self, fighter: Fighter, rival: Fighter, row: dict, kind: str, effects: tuple,
              by_effect: list[list[Fighter]] | None = None) -> None:
        if len(effects) == 1 and effects[0][1] == "randomChoice":
            effects, by_effect = self.rng.choice(effects[0][2]), None
        if kind == "Skill":
            key = (fighter.side, fighter.position, row.get("_name", row.get("name", row["id"])))
            self.activations[key] = self.activations.get(key, 0) + 1
        super().apply(fighter, rival, row, kind, effects, by_effect)

    def apply_effect(self, card: Fighter, owner: Fighter, rival: Fighter, action: str, a: Any, b: Any) -> None:
        if action == "skillUpRatio":
            super().apply_effect(card, owner, rival, "skillRatio", a, b)
        elif action == "changeParam" and a in ("troop", "sex"):
            setattr(card, a, b)
            # The original tactic table says "troop"; the native battle event
            # consumes "troopClass" (BattleFullTest.ProcessGenerator).
            self.add("changeStaticParam", type=card.side, position=card.position,
                     paramName="troopClass" if a == "troop" else "sex", value=b)
        elif action == "forceDefeat":
            self.forced_losses.add((card.side, card.position))
        elif action == "randomParamRatio":
            low, high, sign = b
            super().apply_effect(card, owner, rival, "paramUpRatio" if sign > 0 else "paramDownRatio", a, self.rng.randint(low, high))
        elif action == "restoreParam":
            card.stats[STATS[a]] = self.initial_stats[id(card)][STATS[a]]
            card.effect_flags.difference_update({(a + "Ratio", "up"), (a + "Ratio", "down")})
        elif action == "activationParamRatio":
            source, name, percent = b
            members = self.targets(source, owner, rival)
            count = sum(self.activations.get((f.side, f.position, name), 0) for f in members)
            super().apply_effect(card, owner, rival, "paramUpRatio", a, count * percent)
        elif action == "rewardRatio":
            bonuses = self.reward_bonuses[card.side]
            bonuses[a] = bonuses.get(a, 0) + b
        elif action == "blockSwap":
            card.effect_flags.add(("blockSwap", "active"))
        elif action == "copyParam":
            source, stat = b
            sources = self.targets(source, owner, rival)
            if sources:
                card.stats[STATS[a]] = sum(target.stats[STATS[stat]] for target in sources)
        elif action == "crossSwap":
            source, stat = b
            sources = self.targets(source, owner, rival)
            if not sources:
                return
            target = sources[0]
            if ("blockSwap", "active") not in card.effect_flags and ("blockSwap", "active") not in target.effect_flags:
                card.stats[STATS[a]], target.stats[STATS[stat]] = target.stats[STATS[stat]], card.stats[STATS[a]]
                card.effect_flags.add(("paramSwapSelf", "active"))
                target.effect_flags.add(("paramSwapSelf", "active"))
                self.add("changeParam", type=target.side, position=target.position, param=dict(target.stats))
                self.add("updateTotalParam", type=target.side, param=self.total(target.side))
        elif action == "paramSwap" and ("blockSwap", "active") in card.effect_flags:
            return
        else:
            super().apply_effect(card, owner, rival, action, a, b)

    def try_ability(self, fighter: Fighter, rival: Fighter, row: dict, level: int,
                    timing: str, kind: str) -> None:
        category = row.get("category")
        # Skill/tactics category classifies its effect for the UI; battleType
        # gates the combat mode. Common effects alone use category as the side.
        if kind == "CommonEffect" and category in ("attack", "defense") and category != {"attacker": "attack", "defender": "defense"}[fighter.side]:
            return
        if row.get("_activationName") and not self.activations.get((fighter.side, fighter.position, row["_activationName"]), 0):
            return
        if row.get("condition1B") in ("playerAttribute", "winCount", "loseCount", "prevDecision") or str(row.get("condition1B", "")).startswith("kokugi_"):
            if not self.matches(row, fighter, rival):
                return
            row = dict(row, sign="none", condition1A="none", condition1B="none")
        super().try_ability(fighter, rival, row, level, timing, kind)

    def apply_factions(self, rows: dict) -> None:
        for side, team in self.teams.items():
            for fighter in team:
                rival = self.opponent(fighter, self.teams["defender" if side == "attacker" else "attacker"])
                for row in rows.values():
                    if row.get("rule") == "none" and row.get("condition1B") == "playerAttribute" and row.get("type") in ("none", "versusBattle"):
                        self.try_ability(fighter, rival, row, 1, "battle", "CommonEffect")

    def compare_round(self, attacker: Fighter, defender: Fighter) -> tuple[str, dict, dict]:
        values, criticals = {}, {}
        for fighter, stat in ((attacker, "atk"), (defender, "def")):
            chance = max(Fraction(0), min(Fraction(100), self.number("critical_activate_ratio") * 100 + fighter.critical_chance))
            critical = self.rng.randrange(100 * chance.denominator) < chance.numerator
            values[fighter.side] = dict(fighter.stats)
            if critical:
                ratio = max(Fraction(0), self.number("critical_effect_ratio") + Fraction(fighter.critical_bonus, 100))
                values[fighter.side][stat] = int(values[fighter.side][stat] * ratio)
            criticals[fighter.side] = critical
        if (attacker.side, attacker.position) in self.forced_losses:
            winner = "defender"
        elif (defender.side, defender.position) in self.forced_losses:
            winner = "attacker"
        else:
            winner = "attacker" if values["attacker"]["atk"] > values["defender"]["def"] else "defender"
        for side in self.teams:
            won = winner == side
            self.decisions[side]["won" if won else "lost"] += 1
            self.decisions[side]["previous"] = "win" if won else "lose"
        return winner, dict(values["attacker"], critical=criticals["attacker"]), dict(values["defender"], critical=criticals["defender"])


def tactics_rule_status(row: dict) -> str:
    if not allows_battle_mode(row, SkillBattleMode.VS) or activation_chance(row, 1) <= 0:
        return "inactive"
    effects = Combat.structured_effects(row)
    if not effects:
        return "missing_effects"
    if not condition_supported(row):
        return "unsupported_condition"
    return "ready" if all(VsCombat.supports(effect) for effect in effects) else "unsupported_action"
