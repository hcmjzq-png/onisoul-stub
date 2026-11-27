"""Offline original-table subset reader and reward-reference validation.

No DB, runtime directories or client binaries are accessed. The compact source
snapshot contains audited bundle index/reward rows and collection IDs; section
geometry/event arrays remain in the existing PR131 campaign manifest.
"""
from __future__ import annotations

import json
from pathlib import Path

from app.business.story_campaign_rules import ChapterKey, parse_layout, candidates
from tools.story_campaign_manifest_gen_s32 import expand_sections

ROOT = Path(__file__).resolve().parents[1]


def load_tables() -> dict[str, dict]:
    manifest = json.loads((ROOT / "config/story-campaign-manifest-s32.json").read_text(encoding="utf-8"))
    evidence = json.loads((ROOT / "config/story-campaign-evidence-s32.json").read_text(encoding="utf-8"))
    tables = {name: dict(rows) for name, rows in evidence["tables"].items()}
    tables["monster_story_1"] = {m: {k: v for k, v in row.items() if k != "displayName"}
                                 for m, row in manifest["monsters"].items()}
    tables["monsterMessage"] = {row["name"]: {"tw": row["displayName"]}
                                for row in manifest["monsters"].values()}
    for chapter in manifest["chapters"]:
        rows = expand_sections(manifest, chapter)
        first = rows[f"{chapter['episodeNo']}_{chapter['chapterNo']}_1"]
        first.update(firstClearReward=chapter["firstClearReward"], clearReward=chapter["clearReward"],
                     itemComplete=chapter["collectionReward"])
        first.update({f"item{i}": item for i, item in enumerate(evidence["collections"][chapter["key"]], 1)})
        tables.setdefault(chapter["table"], {}).update(rows)
    return tables


def validate(tables: dict[str, dict]) -> dict:
    sections, bosses, exceptions, refs = 0, 0, {}, set()
    for q in range(1, 9):
        for c in range(1, 6):
            index = tables["quest_1_index"][f"{q}_{c}"]
            if index["nextId"] != (f"{q}_{c+1}" if c < 5 else f"{q+1}_1"):
                raise ValueError("broken original cross-quest chain")
            for reward in (index["chapterReward"], index["questReward"]):
                if reward not in ("", "none"):
                    if reward not in tables["reward03_questIndex"]:
                        raise ValueError("missing aggregate reward")
                    refs.add(reward)
            for a in range(1, 11):
                key = ChapterKey(q, c, a)
                layout = parse_layout(tables["quest_1_index"], tables[f"quest_1_{q:04}"], key)
                sections += len(layout["sections"])
                bosses += len(layout["bossSteps"])
                if layout["terminalMode"] != "terminal_boss":
                    exceptions[str(key)] = layout["bossSteps"]
                for row in layout["sections"]:
                    rewards = [row.get(f) for f in ("firstClearReward", "clearReward", "itemComplete")]
                    for _, event in candidates(row):
                        if event[1] in (6, 7):
                            if event[3] not in tables["monster_story_1"]:
                                raise ValueError("missing original monster")
                            rewards.extend(event[4:])
                        elif event[1] in (2, 3):
                            rewards.append(event[3])
                    for reward in rewards:
                        if reward in (None, "", "none") or reward.startswith("stq"):
                            continue  # Original failure-script slot; not an item pool.
                        if reward not in tables[f"quest_1_{q:04}_reward"]:
                            raise ValueError("missing original section reward")
                        refs.add(reward)
    return dict(chapters=400, sections=sections, bosses=bosses, exceptions=exceptions, rewardIds=len(refs))


if __name__ == "__main__":
    print(json.dumps(validate(load_tables()), ensure_ascii=False))
