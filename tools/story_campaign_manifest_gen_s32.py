"""Read-only real-table preflight and reproducible, path-free Stage 3.2 manifest."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.business.story_campaign_rules import ChapterKey, all_keys, batch_id, candidates, digest, parse_layout, successor

SECTION_COLUMNS = ["id", "nextId", "stepCount", "cost", "bgImage", "startScriptId", "endScriptId", "eventSet"]
SPECIALS = {"story/3/4/10": ("mid_boss_then_finish", [10]),
            "story/3/5/3": ("no_boss_all_steps", []),
            "story/7/5/9": ("mid_boss_then_finish", [10]),
            "story/8/1/7": ("mid_boss_then_finish", [14])}


class SourceTables:
    """Independent offline content reader; no server manifest edits or runtime state."""
    def __init__(self, root: Path) -> None:
        self.root, self.cache, self.hashes = root, {}, {}

    def load(self, name: str) -> dict:
        if name not in self.cache:
            raw = (self.root / (name + ".json")).read_bytes()
            doc = json.loads(raw.decode("utf-8-sig"))
            expected = "message" if name.endswith("Message") else name
            if not isinstance(doc.get(expected), dict):
                raise ValueError(f"wrong table root: {name}")
            self.cache[name] = doc[expected]
            self.hashes[name + ".json"] = hashlib.sha256(raw).hexdigest()
        return self.cache[name]


def text(messages: dict, key: str) -> str:
    row = messages.get(key, {})
    return row.get("tw") or row.get("jp") or ""


def expand_sections(manifest: dict, chapter: dict) -> dict:
    rows = {}
    for values in chapter["sections"]:
        row = dict(zip(manifest["sectionColumns"], values, strict=True))
        for slot, event in manifest["eventSets"][row.pop("eventSet")]:
            row[f"event{slot}"] = event
        rows[row["id"]] = row
    return rows


def manifest_layout(manifest: dict, chapter: dict) -> dict:
    key = ChapterKey.parse(chapter["key"])
    index = dict(enable=True, clientEnable=True, areaCount=10, **{f"areaStep{key.chapter}": chapter["steps"]})
    result = parse_layout({f"{key.quest}_{key.episode}": index}, expand_sections(manifest, chapter), key)
    # Snapshot digest includes full original index/rows, while compact fixture carries their layout subset.
    result["layoutDigest"] = chapter["layoutDigest"]
    return result


def build_manifest(tables: SourceTables) -> dict:
    indexes = tables.load("quest_1_index")
    messages = tables.load("quest_1_indexMessage")
    monsters = tables.load("monster_story_1")
    monster_messages = tables.load("monsterMessage")
    chapters, episodes, campaigns, event_sets, fallback = [], [], [], {}, {}
    reward_ids, refs, counts = set(), 0, Counter()
    aggregate_ids, aggregate_refs, script_slots = set(), 0, []
    used_monsters = set()
    for q in range(1, 9):
        name = f"quest_1_{q:04}"
        rows, rewards = tables.load(name), tables.load(name + "_reward")
        qindex = indexes[f"{q}_1"]
        campaigns.append(dict(questNo=q, key=f"story/{q}", titleKey=qindex["questTitle"],
            title=text(messages, qindex["questTitle"]), detailKey=qindex["questDetail"]))
        for c in range(1, 6):
            idx = indexes[f"{q}_{c}"]
            expected_next = f"{q}_{c+1}" if c < 5 else f"{q+1}_1"
            if idx["nextId"] != expected_next:
                raise ValueError("unexpected episode unlock chain")
            desc = text(messages, idx["chapterDetail"])
            if not desc:
                if q < 6:
                    raise ValueError("unexpected missing episode detail")
                desc = f"【本服补全文案】{campaigns[-1]['title']}第{c}话：沿途查明军势动向，逐章排除阻碍，护送同伴走过战线。"
                fallback[idx["chapterDetail"]] = dict(text=desc, source_status="author_completed", original_missing=True)
            episodes.append(dict(key=f"{q}_{c}", questNo=q, episodeNo=c, titleKey=idx["chapterTitle"],
                title=text(messages, idx["chapterTitle"]), detailKey=idx["chapterDetail"], detail=desc,
                source_status="author_completed" if idx["chapterDetail"] in fallback else "bundle",
                nextId=idx["nextId"], enabledNextId=idx["nextId"] if q < 8 or c < 5 else None,
                prerequisite=f"{q}_{c-1}" if c > 1 else f"{q-1}_5" if q > 1 else None,
                chapterReward=idx["chapterReward"], questReward=idx["questReward"]))
            # Index keys are real; reward03 payload is absent in this source set.
            episodes[-1]["aggregateRewardPayloadStatus"] = "待验证"
            for reward in (idx["chapterReward"], idx["questReward"]):
                if reward not in ("", "none"):
                    aggregate_ids.add(reward)
                    aggregate_refs += 1
            for a in range(1, 11):
                key = ChapterKey(q, c, a)
                layout = parse_layout(indexes, rows, key)
                compact = []
                for row in layout["sections"]:
                    choices = candidates(row)
                    event_id = digest(choices)[:20]
                    if event_id in event_sets and event_sets[event_id] != [[s,e] for s,e in choices]:
                        raise ValueError("event set digest collision")
                    event_sets[event_id] = [[s,e] for s,e in choices]
                    compact.append([row[f] for f in SECTION_COLUMNS[:-1]] + [event_id])
                    for _, event in choices:
                        counts[event[1]] += 1
                        if event[1] in {6, 7}:
                            used_monsters.add(event[3])
                            if event[3] not in monsters or monsters[event[3]]["name"] not in monster_messages:
                                raise ValueError("missing monster/name")
                        references = event[4:] if event[1] in {6, 7} else [event[3]] if event[1] in {2, 3} else []
                        for reward in references:
                            if reward not in ("", "none"):
                                # Some original Boss slots hold an stq failure script,
                                # despite the accessor enum calling this a reward.
                                if isinstance(reward, str) and reward.startswith("stq"):
                                    script_slots.append(dict(key=str(key), section=row["id"], script=reward))
                                    continue
                                refs += 1
                                reward_ids.add(reward)
                                if reward not in rewards:
                                    raise ValueError(f"missing event reward {name}/{row['id']}/{reward}")
                    for field in ("firstClearReward", "clearReward", "itemComplete"):
                        reward = row.get(field)
                        if reward not in (None, "", "none"):
                            refs += 1
                            reward_ids.add(reward)
                            if reward not in rewards:
                                raise ValueError("missing chapter/collection reward")
                previous = all_keys()[key.ordinal-1] if key.ordinal else None
                chapters.append(dict(key=str(key), questNo=q, episodeNo=c, chapterNo=a,
                    table=name, indexKey=f"{q}_{c}", steps=layout["steps"], costs=layout["costs"],
                    prerequisite=str(previous) if previous else None, nextId=layout["sections"][-1]["nextId"],
                    enabledNextKey=str(successor(key)) if successor(key) else None,
                    terminalMode=layout["terminalMode"], bossSteps=layout["bossSteps"],
                    special=str(key) in SPECIALS, batchId=batch_id(key), chapterReward=idx["chapterReward"],
                    questReward=idx["questReward"], firstClearReward=layout["sections"][0]["firstClearReward"],
                    clearReward=layout["sections"][0]["clearReward"],
                    collectionReward=layout["sections"][0]["itemComplete"],
                    layoutDigest=layout["layoutDigest"], sections=compact))
    actual = {c["key"]: (c["terminalMode"], c["bossSteps"]) for c in chapters if c["terminalMode"] != "terminal_boss"}
    if actual != SPECIALS or len(fallback) != 15:
        raise ValueError("four terminal exceptions / fifteen missing details changed")
    return dict(schemaVersion=32, source_status="bundle", runtimeEnabled=False,
        provenance=dict(tableFields="bundle", batching="local_policy", terminalModes="derived_from_bundle",
            descriptions="bundle_or_explicit_author_completed", stateAndArchive="local_policy", nativePlaytested=False),
        sourceFiles=dict(sorted(tables.hashes.items())),
        counts=dict(campaigns=8, episodes=40, chapters=len(chapters), sections=sum(len(c["sections"]) for c in chapters),
            steps=sum(c["steps"] for c in chapters), rewardReferences=refs+aggregate_refs,
            uniqueRewardIds=len(reward_ids | aggregate_ids), resolvedSectionRewardReferences=refs,
            resolvedSectionRewardIds=len(reward_ids), aggregateRewardReferences=aggregate_refs,
            aggregateRewardPayloadsPending=len(aggregate_ids),
            positiveEventCounts={str(k):v for k,v in sorted(counts.items())}, monsters=len(used_monsters)),
        batches=[dict(batchId=b, chapterCount=sum(c["batchId"]==b for c in chapters), recommended=True)
                 for b in range(1,8)], campaigns=campaigns, episodes=episodes, missingDescriptions=fallback,
        sourceDisagreements=dict(aggregateRewardPayloads="待验证: index keys exist; reward03 payload table absent",
            rewardNamedSlotsContainingScripts=script_slots),
        terminalExceptions={k: dict(terminalMode=v[0], bossSteps=v[1], finishStep=15, source_status="bundle")
                            for k,v in SPECIALS.items()}, sectionColumns=SECTION_COLUMNS,
        eventSets=event_sets, monsters={m:dict(monsters[m], displayName=text(monster_messages, monsters[m]["name"]))
                                      for m in sorted(used_monsters)}, chapters=chapters)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tables", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = build_manifest(SourceTables(args.tables))
    with args.output.open("x", encoding="utf-8", newline="\n") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(json.dumps(result["counts"], ensure_ascii=False))


if __name__ == "__main__":
    main()
