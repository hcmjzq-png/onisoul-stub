"""Patrol rewards preflight on production manifests, review assets and existing local MySQL.

No runtime files are installed. QA writes require --live-local --confirm-live-local,
a private consistent snapshot and a disposable account removed in finally.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.business.gameplay import GameplayService
from app.business.reward_delivery import RewardDelivery
from app.business.story_rewards import StoryRewards, SKILL_EXP
from app.tables import TableCatalog
from tools.story_stage21_preflight import client_check as previous_client_check


def reward_sources(catalog):
    rows = catalog.load("quest_1_0001")
    sources = set()
    for row in rows.values():
        if row["chapterNo"] not in (1, 2):
            continue
        for key in ("firstClearReward", "clearReward", "itemComplete"):
            if row.get(key) not in (None, "", "none"):
                sources.add(row[key])
        for i in range(1, 16):
            e = row.get(f"event{i}", [0])
            if not e[0]:
                continue
            if e[1] in (2, 3):
                sources.add(e[3])
            elif e[1] in (6, 7):
                sources.update(code for code in e[4:] if code != "none")
    sources.update(catalog.load("quest_1_index")[f"1_{c}"]["chapterReward"] for c in (1, 2))
    return sources


def table_check(catalog):
    service = GameplayService(catalog=catalog)
    engine = StoryRewards(service)
    items, groups = set(), Counter()
    sources = reward_sources(catalog)
    for code in sorted(sources):
        row = engine.source(code)
        for group, slots in engine.groups(row).items():
            groups[group.split(":")[0]] += 1
            for slot in slots:
                item = row[f"itemId{slot}"]
                if item.startswith("country_"):
                    items.update(v for _, v in engine.countries(item))
                else:
                    items.add(item)
        for seed in ("check-1", "check-2"):
            assert engine.select(code, seed, "country01")["components"]
    refs = {"questReward": set(), "chapterReward": set()}
    for row in catalog.load("quest_1_index").values():
        if not 1 <= row["questNo"] <= 8:
            continue
        for key in refs:
            code = row.get(key)
            if code not in (None, "", "none"):
                engine.source(code)
                refs[key].add(code)
    assert (len(refs["questReward"]), len(refs["chapterReward"])) == (8, 40)
    for item in items - {SKILL_EXP}:
        RewardDelivery(service).validate({item: 1})
    return dict(rewardRows=len(catalog.load("reward03_questIndex")), references={k: len(v) for k,v in refs.items()},
                runtimeRewardSources=len(sources), possibleItems=len(items), groups=dict(groups),
                unsupported=0, missingReferences=0, manifestBypassed=False), items


def icon_check(catalog, assets, items, release=None, review_icons=None):
    from tools.build_patrol_story import key
    import UnityPy
    from app.transport.static import StaticFiles
    static = StaticFiles(assets/"web", assets/"bundles", assets/"cache")
    published = json.loads((assets/release/"active.json").read_bytes())["bundles"] if release else {}
    rows, missing = [], []
    for item in sorted(items):
        row = catalog.load(item[:6])[item]
        icon = row["iconName"]
        relative = "item/"+key(icon)
        resource = static.resolve("/client/pc/jp/assets/"+relative)
        bundle = assets/release/relative if release and relative in published else (resource.path if resource else None)
        if review_icons is not None and (review_icons/key(icon)).is_file():
            bundle = review_icons/key(icon)
        valid = False
        if bundle and bundle.is_file() and bundle.stat().st_size:
            env = UnityPy.load(bundle.read_bytes())
            if icon+"_01" in env.container:
                texture = env.container[icon+"_01"].read()
                valid = texture.m_Width > 0 and texture.m_Height > 0
        if not valid:
            missing.append(item)
        rows.append(dict(item=item, icon=icon, loadable=valid))
    return dict(checked=len(rows), missing=len(missing), missingItems=missing, items=rows)


def client_check(root):
    # Detailed source references are kept in the report; token checks catch a
    # changed decompile rather than purporting to prove rendered UI acceptance.
    previous = previous_client_check(root/"story-stage21")
    checks = {
        "QuestScriptCommand.cs": ["quest_playItemGainDemo", "quest_hasReward", "onEventCharactor", '"bonusInfo"', "playQuestButtonWait", "Layouter.IsSkip"],
        "QuestHUDController.cs": ["fullAutoSkipCallbackInside", "onCautionResult", "Layouter.isFullAutoSkip_"],
        "QuestShowItemBinder.cs": ["collections_.Remove(id)", "collections_.Count == 0", "getAreaItemOpenFlag"],
        "BattleResultManager.cs": ["result.payment.items", "result.bonus.items", "Result_SkillCount"],
        "QuestStorySelector.cs": ["getQuestRewardOpenFlags", "!(bool)questRewardOpenFlags[key]"],
        "RewardTableAccessor.cs": ["reward03_questIndex", "reward99_country", "getCountryToItemId"],
    }
    for file, tokens in checks.items():
        p = root/"country-select-20261115/pc"/file
        text = p.read_text(encoding="utf-8-sig")
        assert all(token in text for token in tokens), file
        previous[file] = dict(sha256=hashlib.sha256(p.read_bytes()).hexdigest(), checkedTokens=len(tokens))
    # This wrapper has no call site: native auto is a client loop over paid RPCs.
    callers = []
    for p in (root/"country-select-20261115/pc").rglob("*.cs"):
        if p.name != "WebApiClient.cs" and re.search(r"\.getAutoStep\s*\(", p.read_text(encoding="utf-8-sig")):
            callers.append(p.name)
    assert not callers, callers
    return dict(files=previous, getAutoStepCallers=callers, originalAutoEntitlementCheck=False,
                fullAutoOriginalPotionRefill=True, localPolicy="stop before shortage; never auto-use potion or currency")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("tables", "review-tables", "assets", "client-source", "report"):
        p.add_argument("--"+name, required=True, type=Path)
    p.add_argument("--live-local", action="store_true")
    p.add_argument("--confirm-live-local", action="store_true")
    p.add_argument("--profiles", type=Path)
    p.add_argument("--backup-dir", type=Path)
    p.add_argument("--library-release", help="existing local release overlay to include in icon resolution")
    p.add_argument("--resume-qa-checkpoint", type=Path, help="private disposable-QA checkpoint; never an owner save")
    p.add_argument("--review-icons", type=Path, help="candidate icons, without installing runtime assets")
    a = p.parse_args()
    if a.live_local != a.confirm_live_local or (a.live_local and not (a.profiles and a.backup_dir)):
        p.error("local writes require both confirmation flags, profiles and private backup directory")
    catalog = TableCatalog(a.tables, overlay_dir=a.review_tables)
    tables, items = table_check(catalog)
    result = dict(tables=tables, icons=icon_check(catalog, a.assets, items, a.library_release, a.review_icons), client=client_check(a.client_source),
                  runtimeModified=False, clientUiTested=False)
    if a.live_local:
        from tools.story_stage22_live import live_check
        from tools.story_stage21_preflight import local_connections
        with local_connections():
            result["protocol"] = live_check(catalog, a.profiles, a.backup_dir, a.resume_qa_checkpoint)
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if k in {"tables", "runtimeModified", "clientUiTested"}}))
    if result["icons"]["missing"]:
        raise SystemExit(f"icon gate failed: {result['icons']['missing']} of {result['icons']['checked']} reward items unavailable")


if __name__ == "__main__":
    main()
