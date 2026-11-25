"""Read-only ordinary VS rule coverage for an installed original table set."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from app.tables import TableCatalog
from app.business.combat_rules import allows_battle_mode, condition_supported
from app.business.player_skill_effects import skill_description
from app.business.vs_combat import VsCombat, tactics_rule_status
from app.business.vs_skill_effects import INFERRED_TEXT_REPAIRS, compile_vs_effects, prepare_equipment_condition


def rule_status(row: dict) -> str:
    row = prepare_equipment_condition(row)
    effects, status = compile_vs_effects(row)
    if status != "ready":
        return status.split(":", 1)[0]
    if not all(VsCombat.supports(effect) for effect in effects):
        return "unsupported_action"
    if VsCombat.needs_reward_base(effects):
        return "unimplemented_reward_base"
    if not condition_supported(row) and row.get("condition1B") not in (
            "playerAttribute", "winCount", "loseCount", "prevDecision") and not str(row.get("condition1B", "")).startswith("kokugi_"):
        return "unsupported_condition"
    return "ready"


def reward_sources(catalog: TableCatalog) -> dict:
    """Recovered reward amounts do not prove an ordinary VS row selector."""
    rewards = catalog.load("reward02_battle")
    parameter_rows = Counter()
    for row in rewards.values():
        # Count each parameter once per reward row, including alternative slots.
        parameter_rows.update({row.get(f"itemId{i}") for i in range(1, 11)} & {
            "item11_0000101", "item11_0000501", "item11_0000601"})

    def references(value):
        if isinstance(value, dict):
            for child in value.values():
                yield from references(child)
        elif isinstance(value, list):
            for child in value:
                yield from references(child)
        elif isinstance(value, str) and value.startswith("reward02_"):
            yield value

    verified_uses = {}
    for source in ("turf_war_battlefield", "raidBoss"):
        refs = set(references(catalog.load(source)))
        missing = refs - rewards.keys()
        if missing:
            raise ValueError("battle reward reference missing: " + ", ".join(sorted(missing)))
        verified_uses[source] = len(refs)
    return dict(table="reward02_battle", rows=len(rewards),
                rows_with_parameter=dict(sorted(parameter_rows.items())),
                referenced_reward_rows=verified_uses,
                ordinary_vs_selection="unresolved: outcome, role, level and row mapping not recovered")


def audit(catalog: TableCatalog) -> dict:
    catalogs, unresolved, inferred = {}, [], []
    for source in ("skill", "equipSkill", "skillRefreshG2", "skillRefreshG4", "skillRefreshG6"):
        equipment = source == "equipSkill"
        definitions = catalog.load("equipSkill" if equipment else "skill")
        messages = catalog.load("equipSkillMessage.json" if equipment else "skillMessage.json")
        rows = definitions.values() if source in ("skill", "equipSkill") else (
            definitions[item["id"]] for item in catalog.load(source).values())
        counts = Counter()
        for row in rows:
            if row.get("type") != "battle" or not allows_battle_mode(row, 1):
                continue
            description = skill_description(messages, row)
            status = rule_status(dict(row, _equipment=equipment, _description=description))
            counts[status] += 1
            repair = INFERRED_TEXT_REPAIRS.get(row["id"])
            if source == "skill" and repair and repair[0] in description and status == "ready":
                inferred.append(dict(id=row["id"], original_clause=repair[0], repaired_clause=repair[1],
                    source="group 9066 evolution peers explicitly reduce intelligence; direction inferred, 待验证"))
            if source in ("skill", "equipSkill") and status not in ("ready", "no_effect"):
                unresolved.append(dict(table=source, id=row["id"], status=status,
                    category={"missing_description": "规则描述缺失", "unimplemented_reward_base": "服务端收益未实现"}
                    .get(status, "代码未实现或原文不完整")))
        catalogs[source] = dict(sorted(counts.items()))
    counts = Counter()
    for row in catalog.load("tactics").values():
        if not allows_battle_mode(row, 1):
            continue
        status = tactics_rule_status(row)
        counts[status] += 1
        if status not in ("ready", "inactive"):
            unresolved.append(dict(table="tactics", id=row["id"], status=status, category="服务端兵法书规则未实现"))
    catalogs["tactics"] = dict(sorted(counts.items()))
    files = ("defines.json", "countryRank.json", "commonEffect.json", "equip.json", "skill.json",
             "skillMessage.json", "equipSkill.json", "equipSkillMessage.json", "tactics.json", "vsBattle_trophy.json")
    reward_proof = reward_sources(catalog)
    files += ("reward02_battle.json", "turf_war_battlefield.json", "raidBoss.json")
    return dict(scope="static rule coverage; not evidence of settlement completeness or original server parity",
                catalogs=catalogs, unresolved=unresolved, inferred_rules=inferred,
                reward_sources=reward_proof,
                source_sha256={name: hashlib.sha256((catalog.table_dir / name).read_bytes()).hexdigest() for name in files},
                unresolved_settlement=["original hierarchy threshold combination and equality boundaries", "ordinary VS reward row/outcome/role/level selection",
                    "battle skill experience base awards",
                    "battle gold base awards", "national skill grant production", "original equipment ordering and cross-source priority",
                    "original random-range and alternative-selection probability distribution",
                    *(["independent confirmation of inferred source-text repairs"] if inferred else [])])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tables", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    proof = audit(TableCatalog(args.tables))
    args.output.write_text(json.dumps(proof, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(proof["catalogs"], ensure_ascii=False))


if __name__ == "__main__":
    main()
