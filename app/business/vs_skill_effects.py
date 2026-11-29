"""Compile battle and equipment effects from the installed skill descriptions."""
from __future__ import annotations

import re
from functools import lru_cache

from app.business.player_skill_effects import STAT_LIST, STAT_NAMES, TARGET, TRANSLATION, clauses, parse_effect, target_code

RANGE = re.compile(rf"({TARGET})(?:的|之)?({'|'.join(STAT_NAMES)})"
                   r"(上升|增加|提高|减少|下降|降低)(\d+)[~〜～](\d+)%")
LOSS = re.compile(rf"({TARGET})?(?:的)?故意战败")
RESTORE = re.compile(rf"({TARGET})(?:的|之)?({'|'.join(STAT_NAMES)})力?(?:恢复|回复)至战斗开始时")
COUNT = re.compile(rf"({TARGET})(?:的|之)?({'|'.join(STAT_NAMES)})依(部队|自身)「([^」]+)」的发动数[×x](\d+)%上升")
REWARD = re.compile(r"(?:报酬(?:当中)?所获得(?:之|的)|获得报酬的)「(金钱|技能经验值)」(?:增加|上升)(\d+)%")
CROSS_SWAP = re.compile(rf"(自身|对方)的?({'|'.join(STAT_NAMES)})(?:跟|和|与)(自身|对方)的?({'|'.join(STAT_NAMES)})互换")
PREFIX_AMOUNT = re.compile(rf"(追加|吸收)({TARGET})(\d+)%的?({'|'.join(STAT_NAMES)})(?:至|到)({TARGET})的?({'|'.join(STAT_NAMES)})")
POSTFIX_AMOUNT = re.compile(rf"({TARGET})的?(\d+)%的?({'|'.join(STAT_NAMES)})(追加|吸收)(?:至|到)({TARGET})的?({'|'.join(STAT_NAMES)})")
COPY_PARAM = re.compile(rf"复制({TARGET})的?({'|'.join(STAT_NAMES)})数值成为({TARGET})的?({'|'.join(STAT_NAMES)})")
NEIGHBORS = re.compile(rf"自身(与自身)?「前方」(?:与|、)「后方」各([1-4])名武将的?({'|'.join(STAT_NAMES)})(上升|减少)(\d+)%")
BLOCK_SWAP = re.compile(rf"避免({TARGET})遭受能力互换效果的攻击")
BLOCK_SEAL = re.compile(rf"避免({TARGET})遭受技能(?:封锁|封印)效果(?:的攻击)?")
HEAL = re.compile(rf"({TARGET})的?体力(?:回复|恢复)(\d+)%")
DONOR_FIRST = re.compile(rf"({TARGET})的?({'|'.join(STAT_NAMES)})的(\d+)%让({TARGET})吸收")
REQUIRES_SKILL = re.compile(r"自身发动「([^」]+)」时")
ADD_TO_SELF = re.compile(rf"自身的?({'|'.join(STAT_NAMES)})的(\d+)%(?:追加|加)至({'|'.join(STAT_NAMES)})")
RESOURCE_COST = re.compile(r"(?:消耗|消费).*\d.*")
GIGANTIC_CHAIN = re.compile(r"攻击巨大恶鬼罗刹时连锁数增加(\d+)")

# The four other stages in group 9066 all explicitly reduce intelligence.
# This is a documented inference for one malformed source clause, not a
# general guess for descriptions that omit an action or a numerical value.
INFERRED_TEXT_REPAIRS = {
    "skill1_09067_01": ("对方的智略58%", "对方的智略减少58%"),
}


def prepare_equipment_condition(row: dict) -> dict:
    if not row.get("_equipment"):
        return row
    text = row.get("_description", "")
    condition = dict(conditionType="normal", condition1A="none", condition1B="none",
                     condition2A="none", condition2B="none", sign="none")
    conditions = {
        "自身的智略比对手高时发动": dict(condition1A="self", condition1B="intelligence",
            condition2A="rival", condition2B="intelligence", sign="higher"),
        "自身攻击减少时发动": dict(condition1A="self", condition1B="activeEffect",
            condition2A="attackRatio", condition2B="down"),
        "自身技能被封住时发动": dict(condition1A="self", condition1B="activeEffect",
            condition2A="skillCancel", condition2B="active"),
    }
    notes = [clause.removeprefix("※") for clause in clauses(text) if clause.startswith("※")]
    prepared = not notes or len(notes) == 1 and notes[0] in conditions
    if prepared and notes:
        condition.update(conditions[notes[0]])
    if match := re.search(r"自身发动「([^」]+)」时", text):
        condition["_activationName"] = match[1]
    return dict(row, **condition, _conditionPrepared=prepared, group="equip:" + str(row.get("group", row["id"])))


def compile_vs_effects(row: dict) -> tuple[tuple, str]:
    if row.get("_equipment") and not row.get("_conditionPrepared"):
        row = prepare_equipment_condition(row)
        if not row["_conditionPrepared"]:
            return (), "unsupported_equipment_condition"
    return compile_description(row.get("_description", ""), row["id"], row.get("group"), row.get("changeId"),
                               bool(row.get("_equipment")), bool(row.get("_conditionPrepared")))


@lru_cache(maxsize=8192)
def compile_description(text: str, code: str, group: int | str | None, next_id: str | None,
                        equipment: bool, prepared: bool) -> tuple[tuple, str]:
    description = (text.translate(TRANSLATION)
        .replace("相手", "对手").replace("对象命一击", "对象致命一击")
        .translate(str.maketrans("與換敗後複", "和换败后复")).replace("智力", "智略").replace("攻击力", "攻击")
        .replace("攻击致命一击效果", "致命一击效果")
        .replace("致命一发动率", "致命一击发动率").replace("技能发度动率", "技能发动率")
        .replace("致命一击効果", "致命一击效果").replace(")n※", ")\n※")
        .replace("两部队", "双方部队").replace("的技发动率", "的技能发动率").replace("所得到的", "所获得的"))
    description = re.sub(r"(对方|对手)(先锋|次锋|中坚|副将|大将)", r"\1部队的\2", description)
    if not description.strip():
        return (), "missing_description"
    effects, alternatives = [], []
    choice, exclude_self = False, False
    for clause in clauses(description):
        clause = clause.translate(str.maketrans("為時裡堅勝場", "为时里坚胜场"))
        repair = INFERRED_TEXT_REPAIRS.get(code)
        if repair and clause == repair[0] and group == 9066 and next_id == "skill1_09068_01":
            clause = repair[1]
        if clause.startswith("发动率:"):
            # This prefix also carries inheritance notes; effects can follow it.
            clause = re.sub(r"^发动率:\{0\}(?:\([^)]*\))*\)*", "", clause)
            if re.fullmatch(r"\((?:仅限[男女]性继承|兵科:[^()]+可继承)", clause):
                continue  # Two original descriptions omit the last parenthesis.
            if not clause or clause == "无":
                continue
        if clause.startswith("※"):
            if re.fullmatch(r"※可?发动以下技能之一", clause):
                choice = True
                continue
            if equipment and prepared:
                continue
            if equipment:
                return (), "unsupported_equipment_condition"
            # Some original notes are actual effects (e.g. 故意战败).
            # Condition and target notes have their own clause below.
            clause = clause.removeprefix("※")
        if clause in ("无", "无效果"):
            continue
        if clause == "除自身以外":
            exclude_self = True
            continue
        clause = clause.removeprefix("除自身以外,") if exclude_self else clause
        if clause.startswith("除自身以外,"):
            exclude_self, clause = True, clause.removeprefix("除自身以外,")
        if choice:
            clause = re.sub(r"^[^:]+:", "", clause)
            alternative, status = compile_description(clause, code, group, next_id, equipment, prepared)
            if status != "ready":
                return (), status
            alternatives.append(alternative)
            continue
        if clause.startswith("自身和对方"):
            left = parse_effect("自身" + clause[len("自身和对方"):])
            right = parse_effect("对方" + clause[len("自身和对方"):])
            if left and right:
                effects.extend((left, right))
                continue
        clause = re.sub(r"(上升\d+%)上升$", r"\1", clause)
        clause = re.sub(r"上(?=\d+%)", "上升", clause)
        clause = re.sub(r"(「(?:前方|后方)」)的(?=[1-4]名武将)", r"\1", clause)
        clause = re.sub(r"「(先锋|次锋|中坚|副将|大将)」", r"\1", clause)
        if match := REQUIRES_SKILL.fullmatch(clause):
            effects.append(("self", "requiresSkill", match[1], None))
            continue
        if re.search(r"(?:时发动?|以上发动|产生效果|为对象|比.+高时)$", clause) and not equipment:
            continue  # The character table carries the condition separately.
        clause = re.sub(r"^(先锋|次锋|中坚|副将|大将)", r"部队的\1", clause)
        clause = re.sub(r"(至|到)(先锋|次锋|中坚|副将|大将)", r"\1部队的\2", clause)
        if match := CROSS_SWAP.fullmatch(clause):
            left, a, right, b = match.groups()
            effects.append((target_code(left), "crossSwap", STAT_NAMES[a], (target_code(right), STAT_NAMES[b])))
            continue
        if match := COPY_PARAM.fullmatch(clause):
            source, stat, target, destination = match.groups()
            effects.append((target_code(target), "copyParam", STAT_NAMES[destination], (target_code(source), STAT_NAMES[stat])))
            continue
        if match := POSTFIX_AMOUNT.fullmatch(clause):
            source, percent, stat, action, target, destination = match.groups()
            effects.append((target_code(target), "paramAdd" if action == "追加" else "paramAbsorb",
                            STAT_NAMES[destination], (target_code(source), STAT_NAMES[stat], int(percent))))
            continue
        if match := PREFIX_AMOUNT.fullmatch(clause):
            action, source, percent, stat, target, destination = match.groups()
            effects.append((target_code(target), "paramAdd" if action == "追加" else "paramAbsorb",
                            STAT_NAMES[destination], (target_code(source), STAT_NAMES[stat], int(percent))))
            continue
        if match := BLOCK_SWAP.fullmatch(clause):
            effects.append((target_code(match[1]), "blockSwap", None, None))
            continue
        if match := NEIGHBORS.fullmatch(clause):
            include_self, distance, stat, direction, percent = match.groups()
            distance = int(distance)
            offsets = [i for i in range(-distance, distance + 1) if i or include_self]
            target = "relative_self_" + ",".join(map(str, offsets))
            effects.append((target, "paramUpRatio" if direction == "上升" else "paramDownRatio", STAT_NAMES[stat], int(percent)))
            continue
        if match := ADD_TO_SELF.fullmatch(clause):
            source, amount, stat = match.groups()
            effects.append(("self", "paramAdd", STAT_NAMES[stat], ("self", STAT_NAMES[source], int(amount))))
        elif match := DONOR_FIRST.fullmatch(clause):
            source, stat, amount, target = match.groups()
            effects.append((target_code(target), "paramAbsorb", STAT_NAMES[stat],
                            (target_code(source), STAT_NAMES[stat], int(amount))))
        elif match := BLOCK_SEAL.fullmatch(clause):
            effects.append((target_code(match[1]), "blockSeal", None, None))
        elif match := HEAL.fullmatch(clause):
            effects.append((target_code(match[1]), "healRatio", int(match[2]), None))
        elif match := GIGANTIC_CHAIN.fullmatch(clause):
            effects.append(("self", "giganticChain", int(match[1]), None))
        elif RESOURCE_COST.fullmatch(clause):
            return (), "unimplemented_resource_cost"
        elif match := LOSS.fullmatch(clause):
            effects.append((target_code(match[1] or "自身"), "forceDefeat", None, None))
        elif match := RANGE.fullmatch(clause):
            who, stat, direction, low, high = match.groups()
            effects.append((target_code(who), "randomParamRatio", STAT_NAMES[stat],
                            (int(low), int(high), 1 if direction in ("上升", "增加", "提高") else -1)))
        elif match := RESTORE.fullmatch(clause):
            effects.append((target_code(match[1]), "restoreParam", STAT_NAMES[match[2]], None))
        elif match := COUNT.fullmatch(clause):
            who, stat, team, name, percent = match.groups()
            effects.append((target_code(who), "activationParamRatio", STAT_NAMES[stat],
                            ("friends" if team == "部队" else "self", name, int(percent))))
        elif match := REWARD.fullmatch(clause):
            effects.append(("self", "rewardRatio", "gold" if match[1] == "金钱" else "skillExp", int(match[2])))
        elif match := STAT_LIST.fullmatch(clause):
            who, names, direction, number, percent = match.groups()
            action = ("paramUp" if direction in ("上升", "增加", "提高") else "paramDown") + ("Ratio" if percent else "")
            effects.extend((target_code(who), action, STAT_NAMES[name], int(number)) for name in re.split("[、和及]", names))
        else:
            effect = parse_effect(clause)
            if effect is None:
                return (), "unsupported_effect: " + clause
            effects.append(effect)
        if exclude_self and effects:
            target, action, a, b = effects.pop()
            target = {"all": "allExceptSelf", "friends": "friendsExceptSelf"}.get(target, target)
            if action in ("paramAdd", "paramAbsorb") and b[0] in ("all", "friends"):
                b = ({"all": "allExceptSelf", "friends": "friendsExceptSelf"}[b[0]], *b[1:])
            effects.append((target, action, a, b))
            exclude_self = False
    if choice:
        return ((("self", "randomChoice", tuple(alternatives), None),), "ready") if len(alternatives) >= 2 else ((), "unsupported_random_choice")
    return (tuple(effects), "ready") if effects else ((), "no_effect")
