"""Translate supported effect clauses from the installed PC skill messages."""
from __future__ import annotations

import re
from functools import lru_cache
from unicodedata import normalize

STATS = {"attack": "atk", "defense": "def", "intelligence": "int"}
POSITIONS = ("1st", "2nd", "3rd", "4th", "5th")
FORMATION_NAMES = ("先锋", "次锋", "中坚", "副将", "大将")
STAT_NAMES = {"攻击": "attack", "防御": "defense", "智略": "intelligence"}
TARGET_NAMES = {
    "自身": "self", "自己": "self", "对方": "rival", "对手": "rival",
    "部队": "friends", "部队全员": "friends", "己方部队": "friends", "我方部队": "friends",
    "对方部队": "rivals", "对手部队": "rivals", "双方部队": "all",
    "接受效果的对象": "conditionTarget", "接受效果对象": "conditionTarget",
    "效果对象": "conditionTarget", "接受效果之对象": "conditionTarget",
    "自身以外的己方武将": "friendsExceptSelf",
    "除自身以外,双方部队": "allExceptSelf",
}
TRAITS = {
    "鬼阵营": "countOni", "幻魔阵营": "countEvil", "人阵营": "countHuman",
    "男性": "countMale", "女性": "countFemale",
    "兵科:刀": "countBlade", "兵科:枪": "countSpear", "兵科:弓": "countBow",
    "兵科:铁炮": "countGun", "兵科:水军": "countNavy", "兵科:骑马": "countTroop",
}
TRANSLATION = str.maketrans("撃擊禦對隊鋒鋭將雙減發動昇傷陣營槍砲鐵軍馬數員會產戰",
                           "击击御对队锋锐将双减发动升伤阵营枪炮铁军马数员会产战")
UP = ("上升", "增加", "提高")
DIRECTION = "|".join((*UP, "减少", "下降", "降低"))
STAT = "|".join(STAT_NAMES)
TEAM = r"(?:(?:对方|对手)?部队)的?(?:" + "|".join(FORMATION_NAMES) + r")(?:、(?:" + "|".join(FORMATION_NAMES) + "))*"
RELATIVE_OWNER = r"自身与自身|自身|对方"
RELATIVE = re.compile(rf"({RELATIVE_OWNER})的?「(前方|后方)」([1-4])名武将")
TARGET = ("|".join(sorted(TARGET_NAMES, key=len, reverse=True)) + "|" + TEAM
          + rf"|(?:{RELATIVE_OWNER})的?「(?:前方|后方)」[1-4]名武将")
MODIFIER = re.compile(
    rf"(?:让)?({TARGET})(?:的|之)?({STAT}|致命一击发动率|致命一击效果|技能发动率|造成的伤害)"
    rf"({DIRECTION})([0-9]+(?:,[0-9]{{3}})*)(%|万)?"
)
STAT_LIST = re.compile(rf"({TARGET})(?:的|之)?((?:{STAT})(?:(?:、|和|及)(?:{STAT}))+)"
                       rf"({DIRECTION})([0-9]+)(%)?")
SWAP = re.compile(rf"({TARGET})的?({STAT})(?:和|与|与其)({STAT})互换")
TRANSFER = re.compile(
    rf"(?:将)?({TARGET})的?({STAT})的?([0-9]+)%(追加|吸收)(?:至|到)({TARGET})?(?:的|之)?({STAT})?"
)
PREFIX_TRANSFER = re.compile(
    rf"(追加|吸收)({TARGET})的?({STAT})的?([0-9]+)%(?:至|到|追加至)({TARGET})(?:的|之)?({STAT})"
)
RECEIVER_FIRST = re.compile(rf"({TARGET})吸收({TARGET})的?(?:({STAT})的?([0-9]+)%|([0-9]+)%的?({STAT}))")
PER_MEMBER = re.compile(
    rf"({TARGET})的?({STAT})依(对方部队|双方部队|部队)(?:里|中|当中)?的?「([^」]+)」的?"
    rf"(?:武将)?(?:人|人数|武将数|数)(?:×|x)([0-9]+)%({DIRECTION})"
)
SEAL = re.compile(rf"(?:封住|封锁|封印)({TARGET})的技能")
UNSEAL = re.compile(rf"解除({TARGET})所(?:受|遭受)(?:之|的)?技能(?:封锁|封印)(?:的)?效果")
RESET_CHANCE = re.compile(rf"({TARGET})(?:的技能发动率回复至战斗开始时|恢复战斗开始时的技能发动率)")
NO_EFFECT = re.compile(r"无(?:效果)?")


def skill_description(messages: dict, row: dict) -> str:
    entry = messages.get(row.get("desc")) or {}
    return entry.get("tw") or entry.get("jp") or ""


def clauses(description: str) -> tuple[str, ...]:
    text = normalize("NFKC", description).translate(TRANSLATION)
    parts = re.split(r"[。！!、]?(?:\r?\n)+|[。；;]|,(?=\s*(?:自身|对方|部队|接受效果))", text)
    return tuple(part.strip(" \t,.") for part in parts if part.strip(" \t,."))


def target_code(name: str) -> str:
    if name in TARGET_NAMES:
        return TARGET_NAMES[name]
    relative = RELATIVE.fullmatch(name)
    if relative:
        who, direction, count = relative.groups()
        side = "rival" if who == "对方" else "self"
        step = -1 if direction == "前方" else 1
        start = int(who in ("自身", "对方"))
        offsets = ",".join(str(step * n) for n in range(start, int(count) + 1))
        return f"relative_{side}_{offsets}"
    side = "rival" if name.startswith(("对方", "对手")) else "self"
    slots = "".join(str(FORMATION_NAMES.index(slot) + 1) for slot in FORMATION_NAMES if slot in name)
    return f"deck_{side}_{slots}"


def transfer(source: str, source_stat: str, percent: str, target: str, target_stat: str,
             action: str) -> tuple:
    return (target_code(target), action, STAT_NAMES[target_stat],
            (target_code(source), STAT_NAMES[source_stat], int(percent)))


def parse_effect(clause: str) -> tuple | None:
    match = MODIFIER.fullmatch(clause)
    if match:
        target, stat, direction, number, unit = match.groups()
        number = int(number.replace(",", ""))
        increase = direction in UP
        if stat in STAT_NAMES:
            action = ("paramUp" if increase else "paramDown") + ("Ratio" if unit == "%" else "")
            return target_code(target), action, STAT_NAMES[stat], number * (10000 if unit == "万" else 1)
        action = {"致命一击发动率": "criticalRatio", "致命一击效果": "criticalEffect",
                  "技能发动率": "skillRatio", "造成的伤害": "damageUpRatio"}[stat]
        if unit == "%":
            return target_code(target), action, number * (1 if increase else -1), None
    match = SWAP.fullmatch(clause)
    if match:
        target, left, right = match.groups()
        return target_code(target), "paramSwap", STAT_NAMES[left], STAT_NAMES[right]
    match = PREFIX_TRANSFER.fullmatch(clause)
    if match:
        action, source, stat, percent, target, destination = match.groups()
        return transfer(source, stat, percent, target, destination, "paramAbsorb" if action == "吸收" else "paramAdd")
    match = TRANSFER.fullmatch(clause)
    if match:
        source, stat, percent, action, target, destination = match.groups()
        if target or destination:
            return transfer(source, stat, percent, target or "自身", destination or stat,
                            "paramAbsorb" if action == "吸收" else "paramAdd")
    match = RECEIVER_FIRST.fullmatch(clause)
    if match:
        target, source, stat, percent, alternate_percent, alternate_stat = match.groups()
        stat = stat or alternate_stat
        return transfer(source, stat, percent or alternate_percent, target, stat, "paramAbsorb")
    match = PER_MEMBER.fullmatch(clause)
    if match:
        target, stat, side, trait, percent, direction = match.groups()
        if trait in TRAITS:
            return (target_code(target), "paramPerMemberRatio", STAT_NAMES[stat],
                    (target_code(side), TRAITS[trait], int(percent) * (1 if direction in UP else -1)))
    match = SEAL.fullmatch(clause)
    if match:
        return target_code(match[1]), "seal", None, None
    match = UNSEAL.fullmatch(clause)
    if match:
        return target_code(match[1]), "unseal", None, None
    match = RESET_CHANCE.fullmatch(clause)
    if match:
        return target_code(match[1]), "resetSkillRatio", None, None
    return None


@lru_cache(maxsize=4096)
def compile_effects(description: str, *, omit_intentional_loss: bool = False) -> tuple[tuple, str]:
    if not description.strip():
        return (), "missing_description"
    effects = []
    for clause in clauses(description):
        if clause.startswith("发动率:"):
            if clause.endswith("无"):
                continue
            if not re.fullmatch(r"发动率:\{0\}(?:\([^()]*\))*", clause):
                return (), "unsupported_note"
            continue
        if re.search(r"(?:时发动|人以上发动|场以上发动|会?产生效果|为对象)$", clause):
            # The structured condition carries activation and target selection.
            continue
        clause = clause.removeprefix("※")
        if NO_EFFECT.fullmatch(clause):
            continue
        if omit_intentional_loss and clause == "故意战败":
            continue
        match = STAT_LIST.fullmatch(clause)
        if match:
            target, stats, direction, number, percent = match.groups()
            action = ("paramUp" if direction in UP else "paramDown") + ("Ratio" if percent else "")
            effects.extend((target_code(target), action, STAT_NAMES[stat], int(number))
                           for stat in re.split("[、和及]", stats))
            continue
        effect = parse_effect(clause)
        if effect is None:
            return (), "unsupported_effect"
        effects.append(effect)
    return (tuple(effects), "ready") if effects else ((), "no_effect")


RESOURCE_CODES = {"金钱": "gold", "粮食": "food", "食粮": "food", "木材": "wood", "铁矿": "iron"}
PRODUCTION_BONUS = re.compile(r"[「【](" + "|".join(RESOURCE_CODES) + r")[」】]的生产量上升([0-9]+(?:\.[0-9]+)?)%")
ROAD_BONUS = re.compile(r"[「【]道路[」】]的影响上升([0-9]+(?:\.[0-9]+)?)%")
BOOK_CHANCE = re.compile(r"(?:追加生产([0-9]+)本兵法书之机率上升|兵法书追加生产([0-9]+)册的机率上升)"
                         r"([0-9]+(?:\.[0-9]+)?)%")
BOOK_RANGE = re.compile(r"城以外的建筑物生产之兵法书追加生产([0-9]+)[~〜]([0-9]+)册")


@lru_cache(maxsize=256)
def compile_politic_effects(description: str) -> tuple[tuple, str]:
    if not description.strip():
        return (), "missing_description"
    effects = []
    for clause in clauses(description):
        if clause.startswith(("发动率:", "※")):
            continue
        if match := PRODUCTION_BONUS.search(clause):
            effects.append(("resource", RESOURCE_CODES[match[1]], float(match[2])))
        elif match := ROAD_BONUS.search(clause):
            effects.append(("road", None, float(match[1])))
        elif match := BOOK_CHANCE.search(clause):
            effects.append(("chance", int(match[1] or match[2]), float(match[3])))
        elif match := BOOK_RANGE.search(clause):
            effects.append(("range", int(match[1]), int(match[2])))
        else:
            return (), "unsupported_effect"
    return (tuple(effects), "ready") if effects else ((), "no_effect")
