"""Report the current implementation status for every installed player skill."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.business.combat_rules import SkillBattleMode, battle_skill_rule
from app.business.player_skill_effects import compile_politic_effects, skill_description
from app.tables import TableCatalog

MODES = (
    ("vs", SkillBattleMode.VS),
    ("siege_calculator", SkillBattleMode.SIEGE),
    ("story_monster", SkillBattleMode.STORY_MONSTER),
    ("ordinary_raid", SkillBattleMode.RAID_BOSS),
    ("strategy_calculator", SkillBattleMode.STRATEGY),
    ("gigantic_raid", SkillBattleMode.GIGANTIC_RAID_BOSS),
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tables", type=Path, help="Directory containing the original PC tables")
    parser.add_argument("--output", type=Path, required=True, help="Per-skill UTF-8 TSV")
    args = parser.parse_args()
    catalog = TableCatalog(args.tables)
    skills = catalog.load("skill")
    messages = catalog.load("skillMessage.json")
    statuses: Counter[tuple[str, str]] = Counter()
    eligible: Counter[str] = Counter()
    with args.output.open("w", encoding="utf-8", newline="") as output:
        writer = csv.writer(output, delimiter="\t", lineterminator="\n")
        fields = ("timing", "conditionType", "condition1A", "condition1B", "sign", "condition2A", "condition2B",
                  "effect1Target")
        writer.writerow(("id", "type", "desc", *fields, "battle_modes", "rule_status", "effect_operations",
                         "effect_targets", *(label for label, _ in MODES)))
        for skill_id, row in sorted(skills.items()):
            description = skill_description(messages, row)
            kind = row["type"]
            mode_results = {}
            targets = []
            if kind == "battle":
                rule = dict(row, _description=description)
                compiled = {label: battle_skill_rule(rule, mode=mode) for label, mode in MODES}
                mode_results = {label: status for label, (_, status) in compiled.items()}
                effects, status = next((result for result in compiled.values() if result[1] == "ready"),
                    next((result for result in compiled.values() if result[1] != "restricted_battle_mode"),
                         ((), "restricted_battle_mode")))
                operations = [action for _, action, _, _ in effects]
                targets = [target for target, _, _, _ in effects]
            elif kind == "politic":
                effects, status = compile_politic_effects(description)
                operations = [effect[0] for effect in effects]
            else:
                status, operations = "unsupported_type", []
            eligible.update(label for label, result in mode_results.items() if result == "ready")
            statuses[kind, status.partition(":")[0]] += 1
            writer.writerow((skill_id, kind, row["desc"], *(row.get(field, "") for field in fields),
                             ",".join(map(str, row["battleType"])), status, ",".join(operations), json.dumps(targets),
                             *(mode_results.get(label, "") for label, _ in MODES)))
    for (kind, status), count in sorted(statuses.items()):
        print(f"{kind} {status}: {count}")
    for label, _ in MODES:
        print(f"{label} eligible: {eligible[label]}")
    print(f"total: {sum(statuses.values())}")


if __name__ == "__main__":
    main()
