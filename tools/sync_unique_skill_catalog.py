"""Build server approvals and owner review from a pinned PC snapshot."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
if __package__ in (None, ""):
    sys.path.insert(0, str(ROOT))

from app.business.character_skill_eligibility import issuance_rule_status
from app.business.character_skill_policy import CharacterSkillPolicy
from app.business.character_unique_skills import (
    CARD_ID, CATALOG_CHANNELS, CATALOG_PATH, CLASSIC_REFERENCE, CONFIG_PATH, SKILL_ID,
    SLOT_NAMES, catalog_approvals, catalog_reference, validate_config,
)
from app.business.player_skill_effects import skill_description

ANALYSIS = ROOT / "docs" / "analysis"
ARCHIVE = ANALYSIS / "character_unique_skills_wiki_catalog.json"
OWNER_REVIEW = ANALYSIS / "unique-skills-pending-owner-review.md"
TABLE_ROOTS = {"character": "character", "skill": "skill", "skillMessage": "message",
               "item01": "item01", "item01Message": "message"}
CLASSIC_SHEET = "booster_tenkafubu_001_pack.json#"
FACTIONS = {"human": "人", "oni": "鬼", "evil": "幻魔"}
CLASSES = {"blade": "刀", "spear": "枪", "bow": "弓", "gun": "铁炮", "navy": "水军", "troop": "骑马"}
REASONS = {
    "closed_source": "普通魂签、开局、物语、内政或旅行的来源按当前规则只发通用技",
    "unsupported_source": "档案未锁定可用的特殊发卡渠道",
    "missing_source_date": "档案未锁定来源日期",
    "ambiguous_binding": "归属或槽位与待定记录重叠",
    "bad_identity": "原表的卡面、技能或显示文字与档案对不上",
    "material": "该卡是素材或不可编进出战队伍",
    "not_battle": "原表为非战斗技能",
    "restricted_battle_mode": "原表允许的战斗类型暂无可用计算器",
    "inactive": "原表一级技能无可用发动率",
    "unsupported_effect": "本服战斗引擎尚不能完整执行效果",
    "unsupported_action": "战斗引擎还不支持这一动作",
    "unsupported_note": "本服还不能执行这项特殊说明",
    "unsupported_condition": "本服还不能执行这项发动条件",
    "unsupported_target": "本服还不能执行这项目标选择",
    "unsupported_mode_effect": "原表许可场景缺少该效果的结算能力",
    "unsupported_mode_condition": "原表许可场景没有该发动条件所需的状态",
    "unsupported_vs_action": "本服对战还不支持这一动作",
    "unimplemented_reward_base": "战斗奖励基数还未实现",
    "unimplemented_resource_cost": "技能资源扣费与战斗结算尚未接通",
    "invalid_skill_definition": "原表定义无法由战斗引擎执行",
    "no_effect": "战斗引擎未解析出可执行效果",
    "legacy_slot_conflict": "同一卡面同一技能与旧兼容配置的槽位不一致",
    "source_slot_conflict": "同一期同一卡面同一技能有多个槽位记载",
    "incomplete_slot_group": "同槽择一组里有成员未通过校验，整组暂缓",
}
CLOSED_KINDS = {"starter_card", "domestic_mission", "story_clear", "story_drop", "story_relic",
                "travel_trade", "soul_lottery"}


def read_tables(directory: Path, archive: dict) -> dict:
    tables = {}
    for name, root in TABLE_ROOTS.items():
        filename = name + ".json"
        content = (directory / filename).read_bytes()
        if sha256(content).hexdigest() != archive["pc_table_sha256"][filename]:
            raise ValueError(f"PC snapshot differs from the archive: {filename}")
        tables[name] = json.loads(content)[root]
    return tables


def source_parts(row: dict) -> tuple[str, str, str, str]:
    return row["source_region"], row["source_kind"], row["source_scope"], row["source_date"]


def card_skill(row: dict) -> tuple[str, str]:
    return row["character_id"], row["skill_id"]


def material_catalog(archive: dict, tables: dict) -> dict:
    cards, skills, messages, items, item_messages = (tables[name] for name in TABLE_ROOTS)
    materials = {}
    predecessors = {row.get("changeId") for row in skills.values()}
    for row in archive.get("inheritance_material_bindings", ()):
        card_id, skill_id = card_skill(row)
        item_id = row["item_id"]
        card, skill, item = cards[card_id], skills[skill_id], items[item_id]
        grades = row["allowed_grades"]
        if (card.get("id") != card_id or card.get("characterCode") != 60001
                or card.get("rarity") != row["card_rarity"]
                or item.get("parameterId") != card_id or item.get("category") != "character"
                or item.get("enable") is not row["item_enabled"]
                or item_messages[item["nameId"]].get("tw") != row["character_name_zh"]
                or skill.get("id") != skill_id or skill.get("inheritFlag") is not True
                or skill.get("rarity") != row["rarity_raw"] or skill_id in predecessors
                or messages[skill["name"]].get("tw") != row["skill_name_zh"]
                or not grades or len(set(grades)) != len(grades) or set(grades) - SLOT_NAMES.keys()):
            raise ValueError(f"inheritance material differs from the PC snapshot: {card_id} {skill_id}")
        chain = []
        code = skill_id
        while code != "none":
            if code in chain or code not in skills or skills[code]["id"] != code:
                raise ValueError(f"invalid inheritance material skill chain: {skill_id}")
            chain.append(code)
            code = skills[code]["changeId"]
        if chain != row["skill_chain"]:
            raise ValueError(f"inheritance material skill chain differs: {skill_id}")
        preset = row["preset"]
        if type(preset) is not bool or preset and (
                item.get("enable") is not True or len(grades) != 1
                or issuance_rule_status(skill, messages) != "ready"):
            raise ValueError(f"invalid inheritance material preset: {card_id} {skill_id}")
        entry = materials.setdefault(card_id, {"item_id": item_id, "preset": preset, "candidates": {}})
        if entry["item_id"] != item_id or entry["preset"] != preset or skill_id in entry["candidates"]:
            raise ValueError(f"inconsistent inheritance material bindings: {card_id} {skill_id}")
        entry["candidates"][skill_id] = [SLOT_NAMES[grade] for grade in grades]
    return materials


def generate(archive: dict, tables: dict, legacy: dict, archive_digest: str) -> tuple[dict, list]:
    cards, skills, messages, items, item_messages = (tables[name] for name in TABLE_ROOTS)
    card_names = defaultdict(set)
    for row in items.values():
        if row.get("category") == "character":
            card_names[row.get("parameterId")].add(item_messages.get(row.get("nameId"), {}).get("tw"))

    @cache
    def status(code: str) -> str:
        return issuance_rule_status(skills[code], messages).partition(":")[0]

    def next_ids(code: str):
        seen = set()
        while code not in seen and code in skills:
            yield code
            seen.add(code)
            code = skills[code].get("changeId")

    old_slots = {}
    for cid, entry in validate_config(legacy)["characters"].items():
        if cards[cid]["id"] != cid:
            raise ValueError(f"legacy card identity differs: {cid}")
        for slot, rule in entry["slots"].items():
            for item in rule["pool"]:
                code = item["skill_id"]
                if skills[code]["id"] != code or status(code) != "ready":
                    raise ValueError(f"legacy skill is invalid: {cid} {code}")
                old_slots[cid, code] = slot

    unslotted = {card_skill(row) for row in archive["unslotted"]}
    ambiguous = {
        (card, skill, row["reported_unlock_grade"])
        for row in archive["unresolved_claims"]
        for card in row["character_id_candidates"]
        for skill in row["skill_id_candidates"]
    }
    rows = archive["entries"]
    grade_sets = defaultdict(set)
    slot_groups = defaultdict(set)
    for i, row in enumerate(rows):
        key = source_parts(row)
        grade_sets[key, card_skill(row)].add(row["unlock_grade"])
        if row.get("slot_group"):
            slot_groups[row["slot_group"]].add(i)

    def reject(row: dict) -> str | None:
        cid, code = card_skill(row)
        card, skill = cards.get(cid, {}), skills.get(code, {})
        grade = row["unlock_grade"]
        if (row["confidence"] not in {"high", "medium"} or grade not in SLOT_NAMES
                or row["slot_index"] != (grade - 2) // 2
                or not CARD_ID.fullmatch(cid) or not SKILL_ID.fullmatch(code)
                or card.get("id") != cid or card.get("attribute") != row["faction"]
                or card.get("characterCode") != row["character_code"] or card.get("images") != row["card_art_id"]
                or row["character_name_zh"] not in card_names[cid]
                or skill.get("id") != code or skill.get("inheritFlag") is not row["inherit_flag"]
                or skill.get("rarity") != row["rarity_raw"]
                or messages.get(skill.get("name"), {}).get("tw") != row["skill_name_zh"]
                or not skill_description(messages, skill)):
            return "bad_identity"
        if ((cid, code) in unslotted or (cid, code, grade) in ambiguous
                or (cid, code, None) in ambiguous):
            return "ambiguous_binding"
        slot = SLOT_NAMES[grade]
        if (cid, code) in old_slots and old_slots[cid, code] != slot:
            return "legacy_slot_conflict"
        if len(grade_sets[source_parts(row), (cid, code)]) > 1:
            return "source_slot_conflict"
        if CharacterSkillPolicy.material(card):
            return "material"
        if status(code) != "ready":
            return status(code)
        kind = row["source_kind"]
        if kind not in CATALOG_CHANNELS:
            return "closed_source" if kind in CLOSED_KINDS else "unsupported_source"
        if not all(isinstance(value, str) and value for value in source_parts(row)):
            return "missing_source_date"
        return None

    rejected = {i: reason for i, row in enumerate(rows) if (reason := reject(row))}
    known_groups = {group["id"] for group in archive["slot_groups"]}
    if slot_groups.keys() != known_groups:
        raise ValueError("slot group membership differs from the archive index")
    for members in slot_groups.values():
        scopes_and_slots = {(source_parts(rows[i]), rows[i]["character_id"], rows[i]["unlock_grade"]) for i in members}
        if members.intersection(rejected) or len(scopes_and_slots) != 1:
            for i in members:
                rejected.setdefault(i, "incomplete_slot_group")

    scopes = {}
    classic = {}
    for i, row in enumerate(rows):
        if i in rejected:
            continue
        cid, code = card_skill(row)
        region, kind, scope, date = source_parts(row)
        reference = catalog_reference(region, kind, scope, date)
        entry = scopes.setdefault(reference, {"channel": CATALOG_CHANNELS[kind], "region": region,
                                               "kind": kind, "scope": scope, "date": date, "cards": {}})
        slots = entry["cards"].setdefault(cid, {})
        slots.setdefault(SLOT_NAMES[row["unlock_grade"]], set()).add(code)
        if reference != CLASSIC_REFERENCE:
            continue
        for ref in row["local_refs"]:
            if not ref.startswith(CLASSIC_SHEET):
                continue
            item = ref.removeprefix(CLASSIC_SHEET)
            definition = items.get(item, {})
            if (definition.get("enable") is True and definition.get("category") == "character"
                    and definition.get("parameterId") == cid):
                if cid in classic and classic[cid] != item:
                    raise ValueError(f"multiple local prize items for {cid}")
                classic[cid] = item

    for entry in scopes.values():
        for slots in entry["cards"].values():
            for slot, codes in slots.items():
                slots[slot] = sorted(codes)

    # Observed identities and their original upgrades are excluded from ordinary
    # issuance, even when their historical source cannot issue cards here.
    observed = {row["skill_id"] for row in (*rows, *archive["unslotted"])}
    observed.update(code for row in archive["unresolved_claims"] for code in row["skill_id_candidates"])
    blocked = sorted({successor for code in observed for successor in next_ids(code)})
    approved = [row for i, row in enumerate(rows) if i not in rejected]
    materials = material_catalog(archive, tables)
    sync = {
        "schema_version": 1,
        "source": "compat",
        "chance": 0.35,
        "catalog_sha256": archive_digest,
        "pc_table_sha256": {name + ".json": archive["pc_table_sha256"][name + ".json"] for name in TABLE_ROOTS},
        "counts": {
            "cards": len({row["character_id"] for row in approved}),
            "card_skill_pairs": len({card_skill(row) for row in approved}),
            "card_skill_slot_tuples": len({(*card_skill(row), row["unlock_grade"]) for row in approved}),
            "source_rows": len(approved),
            "sources": len(scopes),
            "classic_test_cards": len(classic),
            "blocked_skill_ids": len(blocked),
            "unslotted": len(archive["unslotted"]),
            "unresolved_claims": len(archive["unresolved_claims"]),
            "inheritance_material_cards": len(materials),
            "inheritance_material_bindings": sum(len(entry["candidates"]) for entry in materials.values()),
            "inheritance_material_presets": sum(entry["preset"] for entry in materials.values()),
            "skipped_source_rows": dict(Counter(rejected.values())),
        },
        "local_classic_items": classic,
        "research_blocklist": blocked,
        "scopes": scopes,
        "inheritance_materials": materials,
    }
    validate_config(dict(legacy, catalog_sync=sync))
    return sync, [(rows[i], rejected[i]) for i in sorted(rejected)]


def pending_review(archive: dict, tables: dict, skipped: list) -> str:
    cards, skills, messages = (tables[name] for name in ("character", "skill", "skillMessage"))
    names = {row["character_id"]: (row["character_name_zh"], row["card_expansion"])
             for row in (*archive["entries"], *archive["unslotted"])}
    item_names = {
        row["parameterId"]: tables["item01Message"].get(row.get("nameId"), {}).get("tw")
        for row in tables["item01"].values() if row.get("category") == "character"
    }

    def card_label(cid: str, name: str = "待确认") -> str:
        card = cards.get(cid, {})
        known_name, expansion = names.get(cid, (item_names.get(cid) or name, ""))
        notes = [FACTIONS.get(card.get("attribute")), expansion, CLASSES.get(card.get("troopClass"))]
        if card:
            notes.append(f'{card["atk"]}/{card["def"]}/{card["int"]}')
        return known_name + ("（" + " · ".join(filter(None, notes)) + "）" if any(notes) else "")

    def skill_label(code: str) -> str:
        return messages.get(skills.get(code, {}).get("name"), {}).get("tw", "原表未锁定")

    def effect(code: str) -> str:
        description = skill_description(messages, skills.get(code, {}))
        lines = [line.strip().rstrip("。") for line in description.splitlines()
                 if line.strip() and "{0}" not in line]
        # Keep the headline effects and omit the original UI's odds placeholder.
        effects = [line for line in lines if not line.startswith(("※", "注意"))]
        return "，".join((effects or lines)[:2]) or "原表无可读效果"

    def line(values) -> str:
        return "| " + " | ".join(str(value).replace("|", "｜").replace("\n", " ") for value in values) + " |"

    def section(title: str, rows: list) -> list[str]:
        return ["", f"## {title}", "",
                "| 武将和卡面 | 技能 | 原表效果简述 | 待核实或跳过原因 | ID 备查 |",
                "| --- | --- | --- | --- | --- |", *(line(values) for values in rows)]

    def observed_row(row: dict, reason: str) -> tuple:
        cid, code = card_skill(row)
        return (card_label(cid), skill_label(code), effect(code), reason, f"`{cid}` / `{code}`")

    out = ["# 固有技待核实清单", "",
           "若记得是哪版卡、哪一期活动、开眼写着 G2、G4 或 G6，或能找到卡面或开眼截图，请按条补上。三围顺序为攻／防／智。",
           "效果取 PC 技能说明的主要句子，卡技原始概率仍待验证。"]
    if archive.get("provenance_supplement_20261129"):
        out += ["", "11 月 29 日补充包的逐行核对及材料卡发放限制见"
                "[补充包核验](skill-provenance-supplement-20261129.md)。"]
    out += section(f"{len(archive['unslotted'])} 条槽位待定", [
        observed_row(row, f"已有持有记录，缺 G2／G4／G6 证据（{row['source_scope']}）")
        for row in archive["unslotted"]
    ])
    claims = []
    for row in archive["unresolved_claims"]:
        name, skill = row["source_character_name"], row["source_skill_name"]
        cids, codes = row["character_id_candidates"], row["skill_id_candidates"]
        grade = row["reported_unlock_grade"]
        claims.append(("；".join(card_label(cid, name) for cid in cids) or name or "武将待确认",
                       skill + ("（" + "／".join(dict.fromkeys(skill_label(code) for code in codes)) + "）" if codes else ""),
                       "／".join(dict.fromkeys(effect(code) for code in codes)) or "对应 PC 技能待确认",
                       (f"G{grade}。 " if grade else "槽位也待核实。 ") + row["reason"],
                       " / ".join(f"`{code}`" for code in (*cids, *codes)) or "待确认"))
    out += section(f"{len(claims)} 组卡面或技能身份待锁", claims)

    coverage = archive["round_eight_coverage"]
    census = coverage["non_inheritable_skill_census"]
    by_reason = census["remaining_candidate_ids_by_evidence"]
    candidate_reasons = {
        "enemy_name_hit_only": "只找到敌方的同名技能",
        "historical_edition_unresolved": "有旧服记录，具体对应哪一版卡面待核实",
        "no_retained_direct_evidence": "已查存档，缺直接持有证据",
        "same_name_or_other_effect": "只找到同名或效果不同的记录",
        "regional_snapshot_gap": "旧服与 PC 卡面存在版本差异",
    }
    candidates = []
    leads = {
        "skill1_03012_01": "上杉谦信（同名线索）",
        "skill1_03060_01": "May'n（歌姬活动版待分辨）",
        "skill1_03100_01": "真田幸村（历史人 BP，两版待分辨）",
        "skill1_03985_01": "柴田胜家（仅见敌方同名）",
        "skill1_06053_01": "风魔小太郎（鬼武者2，两版待分辨）",
        "skill1_08137_01": "安国寺惠琼（鬼武者2，两版待分辨）",
        "skill1_73133_01": "山本勘助（台服人阵营剛版）",
        "skill1_78077_01": "太原雪斋（台服幻魔阵营剛版）",
    }
    for reason, codes in by_reason.items():
        for code in codes:
            followup = coverage["candidate_followups"].get(code, {}).get("note", "")
            candidates.append((leads.get(code, "归属待确认"), skill_label(code), effect(code),
                               candidate_reasons[reason] + ("。 " + followup if followup else ""), f"`{code}`"))
    out += section(f"{len(candidates)} 个不可继承技归属待定", candidates)

    rejected = defaultdict(set)
    examples = {}
    for row, reason in skipped:
        key = *card_skill(row), row["unlock_grade"], reason
        rejected[key].add(f"{row['source_scope']}（{row['source_date'] or '日期待核实'}）")
        examples[key] = row
    out += section(f"本次同步跳过的 {len(rejected)} 项卡技槽位核对", [
        observed_row(examples[key], f"G{key[2]} · {REASONS.get(key[3], '战斗规则待补')}。出处："
                     + "／".join(sorted(sources)))
        for key, sources in sorted(rejected.items())
    ])
    return "\n".join(out) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tables", type=Path, required=True, help="installed PC TextAsset JSON table directory")
    parser.add_argument("--check", action="store_true", help="fail if either committed output differs")
    args = parser.parse_args()
    text = ARCHIVE.read_text(encoding="utf-8")
    archive = json.loads(text)
    tables = read_tables(args.tables, archive)
    legacy = json.loads(CONFIG_PATH.read_bytes())
    sync, skipped = generate(archive, tables, legacy, sha256(text.encode("utf-8")).hexdigest())
    outputs = {
        CATALOG_PATH: json.dumps(sync, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        OWNER_REVIEW: pending_review(archive, tables, skipped),
    }
    for path, output in outputs.items():
        if args.check:
            if not path.is_file() or path.read_text(encoding="utf-8") != output:
                parser.exit(1, f"stale generated file: {path.relative_to(ROOT)}\n")
        else:
            path.write_text(output, encoding="utf-8", newline="\n")
    print(json.dumps(sync["counts"], ensure_ascii=False, sort_keys=True))


if __name__ == "__main__":
    main()
