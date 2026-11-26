"""Build a private, standalone browser catalog from the PC skill TextAssets."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
from typing import Any

from skill_catalog_sources import SOURCE_TABLES, collect_sources


REFRESH_TABLES = {grade: f"skillRefreshG{grade}.json" for grade in (2, 4, 6)}
PACK_SKILL = "skill1_06254_01"
PINK_ARTICLE = "https://games.sina.com.cn/w/n/2014-09-12/1117814208.shtml"
SCREENSHOT = "原版武将战截图（对手明智左马介），2026-11-20 提供"
OBSERVED_COLORS = {
    "skill1_09004_01": ("gold", "金黄字", "引诱"),
    "skill1_08025_01": ("gold", "金黄字", "真田丸"),
    "skill1_15100_01": ("red", "深红字·金边", "幕切乃阵"),
    "skill1_15101_01": ("red", "深红字·金边", "纷纭趋势"),
}
PINK_BATTLE = "用户提供的原版战斗截图，左一武将栏。"
OBSERVED_PINK = {
    "skill1_06167_01": ("尼御台【极】", PINK_BATTLE + " PC 原表可追溯至百花缭乱‧壹今川寿桂尼的「尼御台【壹】」。"),
    "skill1_08470_01": ("武断戡定术", PINK_BATTLE + " 同栏显示「尼御台【极】」，原始发卡渠道待验证。"),
    "skill1_07109_01": ("姬将决河", "用户提供的成田甲斐出卡截图，第三行。三围 2062／1348／1590 对上 PC 原表的百花缭乱‧壹卡 chara1_00173_01。"),
}


def read_tables(bundle: bytes) -> tuple[dict[str, dict], dict[str, str], dict[str, dict]]:
    import UnityPy

    required = {"skill.json", "skillMessage.json", *REFRESH_TABLES.values()}
    wanted = required | SOURCE_TABLES
    tables, texts, proof = {}, {}, {}
    for obj in UnityPy.load(bundle).objects:
        if obj.type.name != "TextAsset":
            continue
        item = obj.read()
        if item.m_Name not in wanted:
            continue
        raw = item.m_Script
        content = raw.encode("utf-8", errors="surrogateescape") if isinstance(raw, str) else bytes(raw)
        name = item.m_Name
        key = "message" if name in {"skillMessage.json", "item01Message.json"} else name.removesuffix(".json")
        text = content.decode("utf-8-sig")
        tables[name] = json.loads(text)[key]
        texts[name] = text
        proof[name] = {"pathId": obj.path_id, "sha256": hashlib.sha256(content).hexdigest()}
    if missing := required - tables.keys():
        raise ValueError(f"PC bundle is missing TextAssets: {', '.join(sorted(missing))}")
    return tables, texts, proof


def message_lines(text: str) -> dict[str, int]:
    return {
        match[1]: line_no
        for line_no, line in enumerate(text.splitlines(), 1)
        if (match := re.match(r'\s*"([A-Z0-9_]+)"\s*:\s*\{', line))
    }


def palette_for(skill_id: str, skill: dict, name: str | None, from_pack: bool) -> dict:
    if pink := OBSERVED_PINK.get(skill_id):
        expected_name, proof = pink
        if name == expected_name:
            return {"color": "pink", "label": "桃花粉字·白边", "status": "截图", "proof": proof}
    if observed := OBSERVED_COLORS.get(skill_id):
        color, title, expected_name = observed
        if name == expected_name:
            return {"color": color, "label": title, "status": "截图", "proof": SCREENSHOT}
    if skill_id == PACK_SKILL and from_pack:
        return {"color": "pink", "label": "桃花粉候选", "status": "待验证",
                "proof": "卡包固有技来源已核对。同期国服资料描述了粉色方案，这条技能的原牌配色待验证。",
                "url": PINK_ARTICLE}
    if skill_id == "skill1_04011_01":
        return {"color": "red", "label": "深红棕·暖金边", "status": "本服样图",
                "proof": "本地马善政版测试字图，提交 891ba45。原版字图配色待验证。"}
    rarity = skill.get("rarity")
    if rarity == 1:
        return {"color": "red", "label": "连盾样式候选", "status": "待验证",
                "proof": "用户提供的普通技样式规则，这条技能的原牌待验证。"}
    if isinstance(rarity, int) and rarity > 1:
        return {"color": "gold", "label": "金色高亮候选", "status": "待验证",
                "proof": "用户提供的稀有技样式规则，这条技能的原牌待验证。"}
    return {"color": "unknown", "label": "原牌配色", "status": "待验证", "proof": "待验证"}


def build_catalog(bundle: bytes, bundle_name: str) -> dict[str, Any]:
    tables, texts, proof = read_tables(bundle)
    skills = tables["skill.json"]
    messages = tables["skillMessage.json"]
    lines = message_lines(texts["skillMessage.json"])
    predecessors: dict[str, list[dict]] = defaultdict(list)
    for skill_id, row in skills.items():
        successor = row.get("changeId")
        if successor in skills and successor != skill_id:
            predecessors[successor].append({"id": skill_id, "level": row.get("changeLevel")})

    sources, pools = collect_sources(tables)
    records = []
    for skill_id, row in sorted(skills.items()):
        if row.get("type") != "battle" or row.get("images") in (None, "", "none"):
            continue
        name = messages.get(row.get("name"), {}).get("tw")
        description = messages.get(row.get("desc"), {}).get("tw")
        origins = sources.get(skill_id, [])
        refresh = []
        for grade, table in REFRESH_TABLES.items():
            if entry := tables[table].get(skill_id):
                refresh.append({"grade": grade, "table": table, "rate": entry.get("rate"),
                                "credit": entry.get("rate_credit")})
        records.append({
            "id": skill_id,
            "name": name,
            "description": description,
            "nameLine": lines.get(row.get("name")),
            "descriptionLine": lines.get(row.get("desc")),
            "definition": row,
            "refresh": refresh,
            "predecessors": sorted(predecessors[skill_id], key=lambda entry: entry["id"]),
            "origins": origins,
            "palette": palette_for(skill_id, row, name, any(source["kind"] == "pack" for source in origins)),
        })
    return {
        "bundle": {"name": bundle_name, "sha256": hashlib.sha256(bundle).hexdigest(), "tables": proof},
        "counts": {
            "total": len(records),
            "described": sum(bool((entry["description"] or "").strip()) for entry in records),
            "rarity": dict(Counter(entry["definition"].get("rarity") for entry in records)),
            "growth": sum(bool(entry["refresh"] or entry["predecessors"]) for entry in records),
            "acquisition": sum(any("candidate" not in source for source in entry["origins"]) for entry in records),
        },
        "lottery": {label: {"table": pool["table"], "count": len(pool["items"])} for label, pool in pools.items()},
        "lotteryCards": len({item for pool in pools.values() for item in pool["items"]}),
        "skills": records,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True, help="Original PC scene containing the skill tables")
    parser.add_argument("--out", type=Path, required=True, help="Output directory for the standalone index.html")
    args = parser.parse_args()
    data = build_catalog(args.bundle.read_bytes(), args.bundle.name)
    template = Path(__file__).with_name("skill_catalog_page.html").read_text(encoding="utf-8")
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    args.out.mkdir(parents=True, exist_ok=True)
    output = args.out / "index.html"
    output.write_text(template.replace("__SKILL_CATALOG_DATA__", payload, 1), encoding="utf-8")
    print(f"{data['counts']} -> {output}")


if __name__ == "__main__":
    main()
