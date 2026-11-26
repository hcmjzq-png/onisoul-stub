"""Report the current implementation status for every installed player skill."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.business.combat_rules import SkillBattleMode, allows_battle_mode, battle_skill_rule
from app.business.player_skill_effects import compile_politic_effects, skill_description
from app.tables import TableCatalog

MODES = (
    ("ordinary_raid", SkillBattleMode.RAID_BOSS, True),
    ("vs", SkillBattleMode.VS, False),
    ("strategy", SkillBattleMode.STRATEGY, False),
    ("story_monster", SkillBattleMode.STORY_MONSTER, True),
    ("gigantic_raid", SkillBattleMode.GIGANTIC_RAID_BOSS, True),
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
        writer.writerow(("id", "type", "desc", "timing", "condition", "battle_modes",
                         "rule_status", "effect_operations", *(label for label, _, _ in MODES)))
        for skill_id, row in sorted(skills.items()):
            description = skill_description(messages, row)
            kind = row["type"]
            modes = row["battleType"]
            applicable = []
            if kind == "battle":
                rule = dict(row, _description=description)
                effects, status = battle_skill_rule(rule)
                if status != "ready":
                    pve_effects, pve_status = battle_skill_rule(rule, pve=True)
                    if pve_status == "ready":
                        effects, status = pve_effects, "ready_pve"
                applicable = [label for label, mode, pve in MODES if allows_battle_mode(row, mode)
                              and (status == "ready" or pve and status == "ready_pve")]
                operations = [effect[1] for effect in effects]
            elif kind == "politic":
                effects, status = compile_politic_effects(description)
                operations = [effect[0] for effect in effects]
            else:
                status, operations = "unsupported_type", []
            eligible.update(applicable)
            statuses[kind, status] += 1
            writer.writerow((skill_id, kind, row["desc"], row["timing"], row["condition1B"],
                             ",".join(map(str, modes)), status, ",".join(operations),
                             *("yes" if label in applicable else "" for label, _, _ in MODES)))
    for (kind, status), count in sorted(statuses.items()):
        print(f"{kind} {status}: {count}")
    for label, _, _ in MODES:
        print(f"{label} eligible: {eligible[label]}")
    print(f"total: {sum(statuses.values())}")


if __name__ == "__main__":
    main()
