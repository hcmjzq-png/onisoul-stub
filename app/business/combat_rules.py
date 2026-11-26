"""Server-side calculations backed by the PC tables and recorded combat."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from fractions import Fraction
from random import Random
import re
from struct import pack, unpack
from typing import Any

from app.business.player_skill_effects import POSITIONS, STATS, compile_effects

MEMBER_TRAITS = {
    "countOni": ("attribute", "oni"), "countEvil": ("attribute", "evil"),
    "countHuman": ("attribute", "human"), "countMale": ("sex", "male"),
    "countFemale": ("sex", "female"), "countGun": ("troop", "gun"),
    "countSpear": ("troop", "spear"), "countBlade": ("troop", "blade"),
    "countBow": ("troop", "bow"), "countNavy": ("troop", "navy"),
    "countTroop": ("troop", "troop"),
}
ROSTER_FIELDS = {"countAttribute": "attribute", "countTroopClass": "troop"}
MATCH_TEAMS = {"match_friends": "friends", "match_rivals": "rivals", "match_all": "all"}
SINGLE_FIELDS = {"deckPosition": "position", "attribute": "attribute",
                 "characterAttribute": "attribute", "playerCountry": "country", "grade": "grade"}
COMPARISONS = {"equal", "higher", "higherEqual", "lower", "lowerEqual"}
DECOY_SKILL = "skill1_09004_01"
SLOTS = re.compile(r"deck_(self|rival)_([1-5]+)")
RELATIVE_SLOTS = re.compile(r"relative_(self|rival)_\(?(-?[0-4](?:,-?[0-4])*)\)?")
RATIO_EFFECTS = {*(stat + "Ratio" for stat in STATS), "criticalRatio", "criticalEffect", "skillRatio"}


class SkillBattleMode(IntEnum):
    # CharacterConflatePreviewSkillType.vsSkilEnableType in the PC client.
    VS = 1
    STORY_MONSTER = 4
    RAID_BOSS = 7
    STRATEGY = 8
    GIGANTIC_RAID_BOSS = 9


def allows_battle_mode(row: dict, mode: int) -> bool:
    modes = row.get("battleType")
    return not modes or modes == [0] or mode in modes


def hp_damage(attack: int, defense: int, *, critical: bool = False,
              critical_bonus: int = 0, damage_bonus: int = 0) -> int:
    base = max(3 * attack, min(6 * attack, 7 * attack - 2 * defense)) // 6
    if critical:
        base = base * max(0, 150 + critical_bonus) // 100
    return base * max(0, 100 + damage_bonus) // 100


@dataclass
class Fighter:
    side: str
    position: str
    stats: dict[str, int]
    attribute: str
    category: str = "troops"
    troop: str = ""
    skills: list[tuple[dict, int]] = field(default_factory=list)
    tactics: dict | None = None
    critical_chance: int = 0
    critical_bonus: int = 0
    damage_bonus: int = 0
    sealed: bool = False
    skill_chance_modifier: int = 0
    sex: str = ""
    country: str = ""
    grade: int = 0
    effect_flags: set[tuple[str, str]] = field(default_factory=set)

    def hit(self, rival: Fighter, rng: Random) -> tuple[int, bool]:
        # The original default critical probability is unknown. In the local
        # rules only a verified skill can add a chance to the zero baseline.
        critical = self.critical_chance > 0 and rng.randrange(100) < self.critical_chance
        damage = hp_damage(self.stats["atk"], rival.stats["def"], critical=critical,
                           critical_bonus=self.critical_bonus, damage_bonus=self.damage_bonus)
        self.damage_bonus = 0
        return damage, critical


def single_precision(value: float) -> float:
    return unpack("<f", pack("<f", value))[0]


def activation_chance(row: dict, level: int) -> Fraction:
    if "ratio" in row or "activateRatio" in row:
        return Fraction(row.get("ratio", row.get("activateRatio", 0)))
    low, high = row["minActivateRatio"], row["maxActivateRatio"]
    if low > high:
        return Fraction(-1)
    span = row["changeLevel"] - 1
    if low == high or span <= 0:
        return Fraction(low)
    progress = min(1.0, max(0.0, single_precision((level - 1) / span)))
    return Fraction(single_precision(low + single_precision((high - low) * progress)))


def condition_supported(row: dict) -> bool:
    kind, sign = row.get("conditionType"), row.get("sign")
    source, attr = row.get("condition1A"), row.get("condition1B")
    reference, value = row.get("condition2A"), row.get("condition2B")
    if kind not in ("normal", *MATCH_TEAMS):
        return False
    if attr == "activeEffect":
        return kind == "normal" and source in ("self", "rival") and sign == "none" and (
            reference in RATIO_EFFECTS and value in ("up", "down")
            or reference in ("paramSwapSelf", "skillCancel") and value == "active"
        )
    if sign == "none":
        return kind == "normal" and attr in (None, "none")
    if sign not in COMPARISONS or source not in ("self", "rival", "friends", "rivals"):
        return False
    if reference == "struct":
        return attr in ROSTER_FIELDS and source in ("friends", "rivals") and isinstance(value, str) and all(
            key and count.isdigit() for key, _, count in (part.partition("_") for part in value.split(",")))
    if reference == "values":
        return attr == "playerCountry" and sign == "equal" and isinstance(value, str)
    if reference == "value":
        return attr in (*STATS, *SINGLE_FIELDS, *MEMBER_TRAITS, "monsterClass", "hpRatio")
    if reference in ("self", "rival", "friends", "rivals"):
        return attr in STATS and value in STATS
    return False


def compare(sign: str, left: Any, right: Any) -> bool:
    if left is None or type(left) is not type(right):
        return False
    if sign == "equal":
        return left == right
    if isinstance(left, int):
        return {"higher": left > right, "higherEqual": left >= right,
                "lower": left < right, "lowerEqual": left <= right}.get(sign, False)
    return False


class Combat:
    def __init__(self, attackers: list[Fighter], defenders: list[Fighter], rng: Random, mode: int,
                 *, pve: bool = False):
        self.teams = {"attacker": attackers, "defender": defenders}
        self.rng = rng
        self.mode = mode
        self.pve = pve
        self.fired: set[tuple[str, str, str, int | str]] = set()
        self.used_tactics: dict[str, dict[str, str]] = {"attacker": {}, "defender": {}}
        self.process: dict[str, dict] = {}
        self.skill_count = 0
        self.skill_counts = dict.fromkeys(self.teams, 0)
        self.max_attack = self.total("attacker")["atk"]
        self.health: dict[str, tuple[int, int]] = {}

    def add(self, event: str, **value: Any) -> None:
        self.observe_attack()
        self.process[str(len(self.process))] = {"event": event, "value": value}

    def observe_attack(self) -> None:
        self.max_attack = max(self.max_attack, self.total("attacker")["atk"])

    def total(self, side: str) -> dict[str, int]:
        return {stat: sum(card.stats[stat] for card in self.teams[side]) for stat in STATS.values()}

    def apply_faction_bonus(self, attribute: str, row: dict) -> None:
        if row.get("effect1Action") != "paramUpRatio" or row.get("effect1ValueA") != "attack":
            return
        for fighter in self.teams["attacker"]:
            if fighter.attribute == attribute:
                self.apply(fighter, fighter, row, "CommonEffect", self.effects(row))

    def phase(self, timing: str, attackers: list[Fighter], defenders: list[Fighter]) -> None:
        for team, opponents in ((attackers, defenders), (defenders, attackers)):
            for fighter in team:
                if fighter.tactics:
                    self.try_ability(fighter, self.opponent(fighter, opponents), fighter.tactics, 1, timing, "Tactics")
        for team, opponents in ((attackers, defenders), (defenders, attackers)):
            for fighter in team:
                self.skills(timing, fighter, self.opponent(fighter, opponents))

    def skills(self, timing: str, fighter: Fighter, rival: Fighter) -> None:
        for row, level in fighter.skills:
            reacts_to_seal = (row.get("condition1A") == "self" and row.get("condition1B") == "activeEffect"
                              and row.get("condition2A") == "skillCancel")
            if not fighter.sealed or reacts_to_seal:
                self.try_ability(fighter, rival, row, level, timing, "Skill")

    def turn(self, fighter: Fighter, rival: Fighter) -> None:
        if fighter.tactics:
            self.try_ability(fighter, rival, fighter.tactics, 1, "round", "Tactics")
        self.skills("round", fighter, rival)

    @staticmethod
    def opponent(fighter: Fighter, opponents: list[Fighter]) -> Fighter:
        return next((item for item in opponents if item.position == fighter.position), opponents[0])

    def operand(self, source: str, attr: Any, fighter: Fighter, rival: Fighter) -> Any:
        if source == "value":
            if isinstance(attr, str) and attr.startswith("class") and attr[5:].isdigit():
                return int(attr[5:])
            return attr
        cards = self.targets(source, fighter, rival)
        if attr in STATS:
            return sum(card.stats[STATS[attr]] for card in cards)
        if attr in MEMBER_TRAITS:
            field, value = MEMBER_TRAITS[attr]
            return sum(card.category == "troops" and getattr(card, field) == value for card in cards)
        if source not in ("self", "rival"):
            return None
        card = cards[0]
        if attr == "monsterClass":
            return self.operand("value", card.category, fighter, rival)
        field = SINGLE_FIELDS.get(attr)
        return getattr(card, field) if field else None

    def matches(self, row: dict, fighter: Fighter, rival: Fighter) -> bool:
        sign = row.get("sign")
        attr = row.get("condition1B")
        if attr == "activeEffect":
            card = fighter if row["condition1A"] == "self" else rival
            effect, direction = row["condition2A"], row["condition2B"]
            return card.sealed if effect == "skillCancel" else (effect, direction) in card.effect_flags
        if sign == "none":
            return True
        source = row["condition1A"]
        reference, value = row["condition2A"], row["condition2B"]
        if attr == "hpRatio":
            side = fighter.side if source in ("self", "friends") else rival.side
            current, maximum = self.health.get(side, (0, 0))
            return maximum > 0 and compare(sign, 100 * current, value * maximum)
        if reference == "struct":
            cards = self.targets(source, fighter, rival)
            return all(compare(sign, sum(card.category == "troops" and
                                        getattr(card, ROSTER_FIELDS[attr]) == name for card in cards), int(count))
                       for name, count in (part.split("_", 1) for part in value.split(",")))
        left = self.operand(source, attr, fighter, rival)
        if reference == "values":
            return left in value.split(",")
        return compare(sign, left, self.operand(reference, value, fighter, rival))

    def effects(self, row: dict) -> tuple:
        if row["id"].startswith("skill"):
            return battle_skill_rule(row, pve=self.pve)[0]
        return self.structured_effects(row)

    @staticmethod
    def structured_effects(row: dict) -> tuple:
        return tuple((row.get(f"effect{i}Target"), row.get(f"effect{i}Action"),
                      row.get(f"effect{i}ValueA"), row.get(f"effect{i}ValueB"))
                     for i in (1, 2) if row.get(f"effect{i}Action") not in (None, "none"))

    @staticmethod
    def supports(effect: tuple) -> bool:
        target, action, a, b = effect
        if not Combat.supports_target(target):
            return False
        if action in ("paramUp", "paramDown", "paramUpRatio", "paramDownRatio"):
            return a in STATS and type(b) is int
        if action == "paramSwap":
            return a in STATS and b in STATS
        if action in ("criticalRatio", "criticalEffect", "damageUpRatio", "skillDownRatio", "skillRatio"):
            return type(a) is int
        if action in ("paramAdd", "paramAbsorb"):
            if a not in STATS or not isinstance(b, tuple):
                return False
            source, stat, percent = b
            slots = SLOTS.fullmatch(target)
            single_target = target in ("self", "rival") or bool(slots and len(slots[2]) == 1)
            return (Combat.supports_target(source) and source != "conditionTarget"
                    and stat in STATS and type(percent) is int
                    and (action == "paramAdd" or (single_target and 0 <= percent <= 100)))
        if action == "paramPerMemberRatio":
            return (a in STATS and isinstance(b, tuple) and b[0] in ("friends", "rivals", "all")
                    and b[1] in MEMBER_TRAITS and type(b[2]) is int)
        if action == "paramAddAtk":
            return a in ("self", "rival") and isinstance(b, str) and any(
                b.startswith(stat + "_") and b[4:].isdigit() for stat in STATS.values())
        if action == "changeParam":
            return a == "attribute" and b in ("oni", "evil", "human")
        return action in ("seal", "unseal", "resetSkillRatio")

    @staticmethod
    def supports_target(target: str) -> bool:
        if target in ("self", "rival", "friends", "rivals", "all", "conditionTarget",
                      "friendsExceptSelf", "allExceptSelf"):
            return True
        return isinstance(target, str) and bool(SLOTS.fullmatch(target) or RELATIVE_SLOTS.fullmatch(target))

    def try_ability(self, fighter: Fighter, rival: Fighter, row: dict, level: int,
                    timing: str, kind: str) -> None:
        if row.get("timing") != timing or not condition_supported(row):
            return
        if not allows_battle_mode(row, self.mode):
            return
        if kind == "Tactics" and fighter.position in self.used_tactics[fighter.side]:
            return
        effects = self.effects(row)
        if not effects or not all(self.supports(effect) for effect in effects):
            return
        matching = []
        if row["conditionType"] == "normal":
            if not self.matches(row, fighter, rival):
                return
        else:
            matching = [card for card in self.targets(MATCH_TEAMS[row["conditionType"]], fighter, rival)
                        if card.category == "troops" and self.matches(row, card, rival)]
            if not matching:
                return
        targets = [self.targets(effect[0], fighter, rival, matching) for effect in effects]
        if not any(targets):
            return
        group = row.get("group") or row["id"]
        # skill and equipSkill assign independent numeric group IDs. Only
        # same-source evolutions are duplicate skills; an equipment skill must
        # not be blocked by an unrelated character skill with the same number.
        source = "equipSkill" if row.get("_equipment") else "skill"
        key = (fighter.side, kind, source, group)
        if not row.get("multiple") and key in self.fired:
            return
        chance = self.chance(row, level, fighter, kind)
        if chance < 0:
            return
        if self.rng.randrange(100 * chance.denominator) >= chance.numerator:
            return
        self.fired.add(key)
        if kind == "Tactics":
            self.used_tactics[fighter.side][fighter.position] = row["id"]
        elif kind == "Skill":
            self.skill_count += 1
            self.skill_counts[fighter.side] += 1
        self.apply(fighter, rival, row, kind, effects, targets)

    def chance(self, row: dict, level: int, fighter: Fighter, kind: str) -> Fraction:
        chance = activation_chance(row, level)
        if chance >= 0 and kind == "Skill":
            chance += fighter.skill_chance_modifier
        return chance

    def targets(self, target: str, fighter: Fighter, rival: Fighter,
                matching: list[Fighter] | None = None) -> list[Fighter]:
        friends, rivals = self.teams[fighter.side], self.teams[rival.side]
        slots = SLOTS.fullmatch(target)
        if slots:
            side, indexes = slots.groups()
            positions = {POSITIONS[int(index) - 1] for index in indexes}
            return [card for card in (friends if side == "self" else rivals) if card.position in positions]
        relative = RELATIVE_SLOTS.fullmatch(target)
        if relative:
            side, offsets = relative.groups()
            owner, team = (fighter, friends) if side == "self" else (rival, rivals)
            if owner.position not in POSITIONS:
                return []
            indexes = {POSITIONS.index(owner.position) + int(offset) for offset in offsets.split(",")}
            positions = {POSITIONS[index] for index in indexes if 0 <= index < len(POSITIONS)}
            return [card for card in team if card.position in positions]
        if target == "friendsExceptSelf":
            return [card for card in friends if card is not fighter]
        if target == "allExceptSelf":
            return [card for card in friends + rivals if card is not fighter]
        return {"self": [fighter], "rival": [rival], "friends": friends, "rivals": rivals,
                "all": friends + rivals, "conditionTarget": matching or []}.get(target, [])

    @staticmethod
    def selection(cards: list[Fighter]) -> dict:
        result: dict = {}
        for card in cards:
            group = result.setdefault(card.side, {})
            if card.position not in group.values():
                group[str(len(group))] = card.position
        return result

    def apply(self, fighter: Fighter, rival: Fighter, row: dict, kind: str, effects: tuple,
              by_effect: list[list[Fighter]] | None = None) -> None:
        if by_effect is None:
            by_effect = [self.targets(effect[0], fighter, rival) for effect in effects]
        self.add("exec" + kind, id=row["id"], owner=self.selection([fighter]),
                 target={"target1": self.selection(by_effect[0]),
                         "target2": self.selection([card for cards in by_effect[1:] for card in cards])})
        changed = []
        touched: dict[str, dict[str, Fighter]] = {}
        for (_, action, a, b), cards in zip(effects, by_effect):
            if not cards:
                continue
            if action in ("paramAdd", "paramAbsorb"):
                source, stat, percent = b
                sources = self.targets(source, fighter, rival)
                stat = STATS[stat]
                if action == "paramAbsorb":
                    b = 0
                    for member in sources:
                        amount = self.absorb(member, stat, percent)
                        b += amount
                        changed.append(member)
                    self.observe_attack()
                else:
                    b = sum(member.stats[stat] for member in sources) * percent // 100
                action = "paramUp"
            elif action == "paramPerMemberRatio":
                side, trait, percent = b
                action, b = ("paramUpRatio" if percent >= 0 else "paramDownRatio",
                             abs(percent) * self.operand(side, trait, fighter, rival))
            for card in cards:
                self.apply_effect(card, fighter, rival, action, a, b)
                self.observe_attack()
                changed.append(card)
        for card in changed:
            touched.setdefault(card.side, {})[card.position] = card
        for side, cards in touched.items():
            for card in cards.values():
                self.add("changeParam", type=side, position=card.position, param=dict(card.stats))
            self.add("updateTotalParam", type=side, param=self.total(side))
        self.add("endExec" + kind)

    def absorb(self, member: Fighter, stat: str, percent: int) -> int:
        amount = member.stats[stat] * percent // 100
        member.stats[stat] -= amount
        return amount

    def apply_effect(self, card: Fighter, owner: Fighter, rival: Fighter, action: str, a: Any, b: Any) -> None:
        if action in ("paramUp", "paramDown"):
            delta = b if action == "paramUp" else -b
            card.stats[STATS[a]] = max(0, card.stats[STATS[a]] + delta)
        elif action in ("paramUpRatio", "paramDownRatio"):
            delta = b if action == "paramUpRatio" else -b
            card.stats[STATS[a]] = card.stats[STATS[a]] * max(0, 100 + delta) // 100
            if delta:
                card.effect_flags.add((a + "Ratio", "up" if delta > 0 else "down"))
        elif action == "paramSwap":
            card.stats[STATS[a]], card.stats[STATS[b]] = card.stats[STATS[b]], card.stats[STATS[a]]
            card.effect_flags.add(("paramSwapSelf", "active"))
        elif action == "paramAddAtk":
            source = owner if a == "self" else rival
            stat, percent = b.split("_", 1)
            card.stats["atk"] += source.stats[stat] * int(percent) // 100
        elif action == "criticalRatio":
            card.critical_chance += a
            if a:
                card.effect_flags.add((action, "up" if a > 0 else "down"))
        elif action == "criticalEffect":
            card.critical_bonus += a
            if a:
                card.effect_flags.add((action, "up" if a > 0 else "down"))
        elif action == "damageUpRatio":
            card.damage_bonus += a
        elif action in ("skillDownRatio", "skillRatio"):
            # Use a percentage-point modifier until the original odds formula is verified.
            delta = -a if action == "skillDownRatio" else a
            card.skill_chance_modifier += delta
            if delta:
                card.effect_flags.add(("skillRatio", "up" if delta > 0 else "down"))
        elif action == "changeParam":
            card.attribute = b
            self.add("changeStaticParam", type=card.side, position=card.position, paramName="attribute", value=b)
        elif action == "seal":
            card.sealed = True
        elif action == "unseal":
            card.sealed = False
        elif action == "resetSkillRatio":
            card.skill_chance_modifier = 0
            card.effect_flags.difference_update({("skillRatio", "up"), ("skillRatio", "down")})


def battle_skill_rule(row: dict, *, pve: bool = False) -> tuple[tuple, str]:
    # Decoy buffs the team in PvE while its owner still takes a normal turn.
    effects, status = compile_effects(row.get("_description", ""),
                                      omit_intentional_loss=pve and row["id"] == DECOY_SKILL)
    if status != "ready":
        return (), status
    if not condition_supported(row):
        return (), "unsupported_condition"
    if not all(Combat.supports(effect) for effect in effects):
        return (), "unsupported_action"
    if row["conditionType"] == "normal" and any(target == "conditionTarget" for target, *_ in effects):
        return (), "unsupported_target"
    return effects, "ready"
