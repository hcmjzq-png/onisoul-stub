#!/usr/bin/env python3
"""Index numeric evidence in the original PC skill descriptions without copying the text."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.minijson import parse_json_document  # noqa: E402
from tools.extract_tables_from_bundle import extract_assets  # noqa: E402

SOURCE_PROOF = ROOT / "docs/analysis/quest-contract-20261115/source-proof.json"
TABLES = {"skill.json": "skill", "skillMessage.json": "message"}
NUMBER = r"[0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?"
QUOTED = re.compile(r"「[^」]*」|『[^』]*』|\{[0-9]+\}")
NUMERIC = re.compile(rf"(?P<value>{NUMBER})\s*(?P<unit>[%倍人次级点回])?")
SCOPE = r"(?:部队|对方部队)(?:的)?(?:先锋|次锋|中坚|副将|大将)|自身|部队|对方部队|对手部队|双方部队|我方部队|对方|对手"
STAT = r"攻击力?|攻撃力?|防御力?|智略|技能发动率|致命一击发动率|致命一击效果"
DELTA = re.compile(
    rf"(?P<target>{SCOPE})的?(?P<stat>{STAT})(?P<action>上升|减少|提高|降低|下降)"
    rf"(?P<value>{NUMBER})(?P<unit>%?)"
)
TRANSFER = re.compile(
    rf"(?P<source>{SCOPE})的?(?P<source_stat>{STAT})的?(?P<value>{NUMBER})(?P<unit>%)"
    rf"(?P<action>追加|吸收)(?:至|到)(?P<target>{SCOPE})?的?(?P<stat>{STAT})"
)
PREFIX_TRANSFER = re.compile(
    rf"(?P<action>追加|吸收)(?P<source>{SCOPE})的?(?P<source_stat>{STAT})的?(?P<value>{NUMBER})(?P<unit>%)"
    rf"(?:至|到)(?P<target>{SCOPE})?的?(?P<stat>{STAT})"
)
PRODUCTION = re.compile(
    rf"「(?P<target>金钱|粮食|木材|铁矿)」的?(?P<stat>生产量)(?P<action>上升)(?P<value>{NUMBER})(?P<unit>%)"
)
EFFECT_PATTERNS = (DELTA, TRANSFER, PREFIX_TRANSFER, PRODUCTION)
STATUS = {"封住对方的技能": {"action": "封技", "target": "对方"}}


def direct_effect(clause: str) -> dict | None:
    for pattern in EFFECT_PATTERNS:
        match = pattern.fullmatch(clause)
        if match:
            return match.groupdict()
    return STATUS.get(clause)


def index_description(text: str) -> tuple[list[dict], list[dict]]:
    declared_effects = []
    numeric_mentions = []
    clauses = re.split(r"[。;!?\r\n]+", unicodedata.normalize("NFKC", text))
    for index, clause in enumerate(filter(None, map(str.strip, clauses)), 1):
        if clause.startswith(("发动率:", "發動率:")):
            section = "activation_header"
        elif clause.startswith("※"):
            section = "condition_text"
        else:
            section = "description_text"
        effect = direct_effect(clause) if section == "description_text" else None
        if effect:
            declared_effects.append({"clause": index, **effect})
        for token in NUMERIC.finditer(QUOTED.sub(" ", clause)):
            numeric_mentions.append({"clause": index, "section": section, **token.groupdict()})
    return declared_effects, numeric_mentions


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--container", type=Path, required=True, help="Original uncompressed PC tableAssets container")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    container = args.container.read_bytes()
    digest = hashlib.sha256(container).hexdigest()
    proof = json.loads(SOURCE_PROOF.read_text(encoding="utf-8"))
    if digest != proof["container_sha256"]:
        parser.error("container SHA-256 does not match the verified PC sample")
    assets = extract_assets(container, TABLES)
    if assets.keys() != TABLES.keys():
        parser.error("skill.json and skillMessage.json must both be present as original TextAssets")
    skills = parse_json_document(assets["skill.json"].raw)["skill"]
    messages = parse_json_document(assets["skillMessage.json"].raw)["message"]

    stats: Counter[str] = Counter()
    rows = []
    for skill_id, definition in sorted(skills.items()):
        desc_key = definition["desc"]
        message = messages.get(desc_key)
        text = message.get("tw", "") if message is not None else ""
        status = "missing" if message is None else "present" if text.strip() else "empty"
        effects, mentions = index_description(text)
        stats[f"description_{status}"] += 1
        stats["skills_with_indexed_effects"] += bool(effects)
        stats["skills_with_numeric_mentions"] += bool(mentions)
        stats["skills_with_description_percentages"] += any(
            m["section"] == "description_text" and m["unit"] == "%" for m in mentions
        )
        rows.append({
            "id": skill_id,
            "description_key": desc_key,
            "description_status": status,
            "timing": definition["timing"],
            "skill_type": definition["type"],
            "activation_range": [definition["minActivateRatio"], definition["maxActivateRatio"]],
            "multiple": definition["multiple"],
            "group": definition["group"],
            "priority_in_group": definition["priorityInGroup"],
            "stated_effects": effects,
            "numeric_mentions": mentions,
        })
    report = {
        "source": {
            "container_sha256": digest,
            "text_assets": [assets[name].evidence() for name in TABLES],
        },
        "counts": {"skills": len(rows), **stats},
        "skills": rows,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["counts"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
