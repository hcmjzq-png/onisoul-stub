"""Ordinary VS formation and combat; table sources are recorded in normal-vs.md."""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from fractions import Fraction
from random import Random
import re

from app.business.combat_rules import (
    Combat, DUEL_MODES, Fighter, KOKUGI_ID, MAX_BATTLE_STAT, SkillBattleMode, activation_chance,
    allows_battle_mode, battle_skill_rule, condition_supported, effect_rule_status,
)
from app.business.decks import character_id
from app.business.player_services import integer
from app.business.player_skill_effects import POSITIONS, STATS, skill_description
from app.business.quest_battle_formation import MAX_DURABLE_STAT, QuestBattleFormation
from app.business.vs_skill_effects import prepare_equipment_condition

RESOURCES = ("gold", "food", "wood", "iron")


def duel_operation(params: dict) -> str:
    value = params.get("operationId")
    if not isinstance(value, str) or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", value):
        raise ValueError("stable operationId required; update the local client compatibility bundle")
    return value


def check_duel_resources(player: dict, costs: dict) -> None:
    for key, count in costs.items():
        if player["resources"][key]["amount"] < count:
            raise ValueError("insufficient battle resource: " + key)


def consume_duel_resources(player: dict, other: dict, costs: dict, feed: dict) -> None:
    for key, count in costs.items():
        player["resources"][key]["amount"] -= count
    feed["information"]["attacker"]["resources"] = {
        key: {field: player["resources"][key][field] for field in ("amount", "maxAmount")}
        for key in RESOURCES}
    for side, target in (("attacker", player), ("defender", other)):
        activated = feed["information"]["battle"]["usedTactics"][side].values()
        # Defense shares one assigned book across its deployed members.
        used = Counter(set(activated) if side == "defender" else activated)
        for tactic, count in used.items():
            if integer(target["tactics"][tactic]["amount"]) < count:
                raise ValueError("insufficient tactics for the deployed formation")
            target["tactics"][tactic]["amount"] -= count


def country_rank(service: QuestBattleFormation, player: dict) -> dict:
    code = player.get("countryRankId")
    return service.definition("countryRank", code) if code and code != "none" else {}


def defense_deck_preview(player: dict) -> dict:
    """The five public preview slots shared by the PC's two VS lists."""
    cards = player["characters"]
    slots = player["decks"]["defense"]["0"]["ids"]
    deck = {}
    for index in range(5):
        slot = str(index)
        card_id = slots.get(slot, "empty")
        if card_id == "empty":
            deck[slot] = {"baseId": "empty", "grade": 1}
        else:
            card = cards[character_id(card_id)]
            deck[slot] = {"baseId": card["baseId"], "grade": card["grade"]}
    return deck


def battle_deck_costs(player: dict, index: int, load_rows: Callable[[], dict], *, category: int) -> dict:
    deck = player["decks"].get("attack", {}).get(str(index))
    if deck is None:
        raise ValueError("invalid attack deck index")
    result, seen = dict.fromkeys(RESOURCES, 0), set()
    rows = None
    for value in deck["ids"].values():
        if value == "empty":
            continue
        cid = character_id(value)
        if cid in seen or cid not in player["characters"]:
            raise ValueError("invalid attack formation ownership")
        seen.add(cid)
        card = player["characters"][cid]
        if rows is None:
            rows = load_rows()
        matches = [row for row in rows.values() if row["category"] == category
                   and row["index"] == card["grade"] and row["range"][0] <= card["level"]
                   and (row["range"][1] < 0 or card["level"] < row["range"][1])]
        if len(matches) != 1:
            raise ValueError("stub has no assets: missing or ambiguous battleCost")
        for key in RESOURCES:
            result[key] = integer(result[key] + integer(matches[0][key]))
    return result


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

    def resolve_duel(self, player: dict, other: dict, index: int, rng: Random, now: float,
                     kokugi: dict[str, dict[str, int]] | None = None,
                     reward_ratios: dict[str, int] | None = None, *,
                     attack_kind: str = "attack", defense_kind: str = "defense",
                     mode: SkillBattleMode = SkillBattleMode.VS) -> dict:
        attackers, acards = self.formation(player, attack_kind, index)
        defenders, dcards = self.formation(other, defense_kind, 0, "defender")
        attributes = {side: self.definition("country_setting", owner["entity"]["country"])["attribute"]
                      for side, owner in (("attacker", player), ("defender", other))}
        combat = VsCombat(attackers, defenders, rng, self.table("defines"), attributes,
                          mode=mode, kokugi=kokugi, reward_ratios=reward_ratios)
        initial = {side: combat.total(side) for side in combat.teams}
        combat.add("beginBattle")
        effects = self.table("commonEffect")
        combat.apply_factions(effects)
        for side, levels in (kokugi or {}).items():
            for code, level in levels.items():
                national = self.definition("kokugi", code)
                if not national.get("param"):
                    continue  # This entry unlocks skills without a common effect.
                effect = self.definition("commonEffect", national["param"])
                if effect.get("rule") != "kokugi" or effect.get("effect1ValueB") != "refValue":
                    raise ValueError("invalid VS Kokugi common effect")
                combat.apply_kokugi(side, dict(effect, effect1ValueB=integer(national.get(f"lv{level}"))))
        combat.phase("battle", attackers, defenders)
        decisions, win_counts = {}, dict(attacker=0, defender=0)
        for order in POSITIONS:
            a = next((f for f in attackers if f.position == order), None)
            d = next((f for f in defenders if f.position == order), None)
            if not a and not d:
                decisions[order] = ""
                continue
            combat.add("beginRound", roundNumber=order)
            if a and d:
                combat.phase("round", [a], [d])
            ap, dp = dict(a.stats) if a else dict.fromkeys(("atk", "def", "int"), 0), dict(d.stats) if d else dict.fromkeys(("atk", "def", "int"), 0)
            if a and d:
                winner, ap, dp = combat.compare_round(a, d)
            else:
                winner = "attacker" if a else "defender"
                ap["critical"], dp["critical"] = False, False
                combat.record_decision(winner)
            win_counts[winner] += 1
            decisions[order] = winner
            combat.add("endRound", roundNumber=order, winner=winner,
                       attackerParam=ap, defenderParam=dp)
        winner = "attacker" if win_counts["attacker"] > win_counts["defender"] else "defender"
        combat.add("endBattle", winner=winner)
        info = {}
        for side, owner, cards, fighters in (("attacker", player, acards, attackers), ("defender", other, dcards, defenders)):
            for f in fighters:
                cards[f.position]["work"] = dict(f.stats, tactics=f.tactics["id"] if f.tactics else "empty")
            e = owner["entity"]
            info[side] = dict(category="troops", name=e["username"], level=e["level"], country=e["country"],
                honor=owner.get("countryRankId") or "none",
                attribute=self.definition("country_setting", e["country"])["attribute"],
                leaderPosition=fighters[-1].position, winCount=win_counts[side], characters=cards,
                defaultTotal=initial[side], totalParameter=combat.total(side), positions={o: o for o in POSITIONS})
        info["battle"] = dict(isSettled=True, prevWinner="none", roundDecision=decisions, effects={}, usedTactics=combat.used_tactics)
        a, d = player["entity"], other["entity"]
        return dict(log=dict(time=str(int(now)), isBot=False, attackerId=a["playerId"], attackerName=a["username"],
            attackerCountryId=a["country"], defenderId=d["playerId"], defenderName=d["username"], defenderCountryId=d["country"],
            winner=winner, decision=decisions), information=info, process=combat.process,
            result=dict(payment={}, bonus={}, record={
                "skillCount": dict(value=combat.skill_counts["attacker"], update=False),
                "maxAttack": dict(value=combat.max_attack, update=False)}, skill={}))


class VsCombat(Combat):
    def __init__(self, attackers: list[Fighter], defenders: list[Fighter], rng: Random,
                 defines: dict, attributes: dict[str, str], *, mode: SkillBattleMode = SkillBattleMode.VS,
                 kokugi: dict[str, dict[str, int]] | None = None, reward_ratios: dict[str, int] | None = None):
        if mode not in DUEL_MODES:
            raise ValueError("VS resolver requires a duel battle mode")
        super().__init__(attackers, defenders, rng, mode, attributes=attributes)
        self.defines = defines
        self.kokugi = kokugi or {}
        self.reward_ratios = reward_ratios
        self.unsupported: dict[str, str] = {}
        for team in self.teams.values():
            for fighter in team:
                for index, (row, level) in enumerate(fighter.skills):
                    if not allows_battle_mode(row, self.mode):
                        continue
                    if activation_chance(row, level) < 0:
                        continue
                    row = prepare_equipment_condition(row)
                    defaults = dict(conditionType="normal", condition1A="none", condition1B="none",
                                    condition2A="none", condition2B="none", sign="none")
                    row = dict(defaults, **row)
                    attr = row["condition1B"]
                    if isinstance(attr, str) and KOKUGI_ID.fullmatch(attr):
                        if not condition_supported(row) or not self.national_condition(row, fighter):
                            continue
                    effects, status = battle_skill_rule(row, mode=self.mode, vs_rewards=reward_ratios is not None,
                                                        vs_kokugi=kokugi is not None)
                    if status == "ready":
                        fighter.skills[index] = (dict(row, _effects=effects), level)
                    elif status != "no_effect":
                        self.unsupported[row["id"]] = status
                if fighter.tactics:
                    status = tactics_rule_status(fighter.tactics, mode=self.mode)
                    if status not in ("ready", "inactive"):
                        self.unsupported[fighter.tactics["id"]] = status
        if self.unsupported:
            ids = "; ".join(key + " (" + value + ")" for key, value in self.unsupported.items())
            raise ValueError("no stub response: unimplemented VS skill rules: " + ids)

    def national_condition(self, row: dict, fighter: Fighter) -> bool:
        return self.kokugi.get(fighter.side, {}).get(row["condition1B"], 0) >= row["condition2B"]

    def matches(self, row: dict, fighter: Fighter, rival: Fighter) -> bool:
        attr = row.get("condition1B")
        if isinstance(attr, str) and KOKUGI_ID.fullmatch(attr):
            return self.national_condition(row, fighter)
        return super().matches(row, fighter, rival)

    def supports(self, effect: tuple) -> bool:
        if effect[1] == "rewardRatio":
            return (self.reward_ratios is not None and self.mode == SkillBattleMode.VS
                    and effect[0] == "self" and effect[2] in ("gold", "skillExp") and type(effect[3]) is int)
        return super().supports(effect)

    def apply_effect(self, card: Fighter, owner: Fighter, rival: Fighter, action: str, a, b) -> None:
        if action == "rewardRatio":
            if card.side == "attacker" and self.reward_ratios is not None:
                self.reward_ratios[a] = self.reward_ratios.get(a, 0) + b
            return
        super().apply_effect(card, owner, rival, action, a, b)

    def apply_kokugi(self, side: str, row: dict) -> None:
        for fighter in self.teams[side]:
            opponent = self.opponent(fighter, self.teams["defender" if side == "attacker" else "attacker"])
            self.try_ability(fighter, opponent, row, 1, "battle", "CommonEffect")

    def number(self, name: str) -> Fraction:
        row = self.defines.get(name)
        if not row or not isinstance(row.get("value"), (int, float)):
            raise ValueError("stub has no assets: missing VS define " + name)
        return Fraction(str(row["value"]))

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

    def chance(self, row: dict, level: int, fighter: Fighter, kind: str) -> Fraction:
        base = activation_chance(row, level)
        if base < 0 or kind != "Skill":
            return base
        prefix = "equip_skill_activate_" if row.get("_equipment") else "skill_activate_"
        modifier = max(-self.number(prefix + "down_max"), min(self.number(prefix + "up_max"), fighter.skill_chance_modifier))
        return max(self.number(prefix + "min"), min(self.number(prefix + "max"), base + modifier))

    def try_ability(self, fighter: Fighter, rival: Fighter, row: dict, level: int,
                    timing: str, kind: str) -> None:
        category = row.get("category")
        # Skill/tactics category classifies its effect for the UI; battleType
        # gates the combat mode. Common effects alone use category as the side.
        if kind == "CommonEffect" and category in ("attack", "defense") and category != {"attacker": "attack", "defender": "defense"}[fighter.side]:
            return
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
                values[fighter.side][stat] = min(MAX_BATTLE_STAT, int(values[fighter.side][stat] * ratio))
            criticals[fighter.side] = critical
        if attacker.forced_defeat:
            winner = "defender"
        elif defender.forced_defeat:
            winner = "attacker"
        else:
            winner = "attacker" if values["attacker"]["atk"] > values["defender"]["def"] else "defender"
        self.record_decision(winner)
        return winner, dict(values["attacker"], critical=criticals["attacker"]), dict(values["defender"], critical=criticals["defender"])


def tactics_rule_status(row: dict, *, mode: SkillBattleMode = SkillBattleMode.VS) -> str:
    if not allows_battle_mode(row, mode) or activation_chance(row, 1) <= 0:
        return "inactive"
    effects = Combat.structured_effects(row)
    if not effects:
        return "missing_effects"
    if not condition_supported(row):
        return "unsupported_condition"
    return next((status for effect in effects
                 if (status := effect_rule_status(effect, mode, has_match=row["conditionType"] != "normal"))
                 != "ready"), "ready")
