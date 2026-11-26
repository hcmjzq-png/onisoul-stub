"""Patrol rewards preflight on production manifests, review assets and existing local MySQL.

No runtime files are installed. QA writes require --live-local --confirm-live-local,
a private consistent snapshot and a disposable account removed in finally.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import io
import os
from contextlib import contextmanager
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
    engine = StoryRewards(GameplayService(catalog=catalog))
    # Each supported area must have all three rewards, independently of which
    # random event/seed happens to exercise them in a play-through.
    for chapter in (1, 2):
        for area in range(1, 11):
            row = rows.get(f"{chapter}_{area}_1", {})
            for key in ("firstClearReward", "clearReward", "itemComplete"):
                code = row.get(key)
                if not isinstance(code, str) or not code.strip() or code == "none":
                    raise ValueError(f"missing required patrol reward {chapter}_{area}: {key}")
                try:
                    engine.source(code)
                except ValueError as exc:
                    raise ValueError(f"invalid required patrol reward {chapter}_{area}: {key}={code}") from exc
                sources.add(code)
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
                runtimeRewardSources=len(sources), requiredAreaRewards=60, possibleItems=len(items), groups=dict(groups),
                unsupported=0, missingReferences=0, manifestBypassed=False), items


@contextmanager
def local_icon_identity():
    """Declare only this offline review process; never start or switch a service."""
    values = dict(ONI_ENVIRONMENT="local-test", ONI_INSTANCE_ID="stage22-icon-review", ONI_BUILD_ID="stage22-icons")
    previous = {key: os.environ.get(key) for key in values}
    os.environ.update(values)
    try:
        yield
    finally:
        for key, value in previous.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


class DownloadCapture:
    """Feed the actual native HTTP response writer without another listener."""
    def __init__(self):
        self.headers, self.response_headers, self.wfile = {}, {}, io.BytesIO()
        self.status = None

    def send_response(self, status):
        self.status = status

    def send_header(self, key, value):
        self.response_headers[key.lower()] = value

    def end_headers(self):
        pass


def icon_check(catalog, assets, items, release=None, review_icons=None, fallback_icons=None, fallback_policy=None):
    with local_icon_identity():
        return _icon_check(catalog, assets, items, release, review_icons, fallback_icons, fallback_policy)


def _icon_check(catalog, assets, items, release, review_icons, fallback_icons, fallback_policy):
    from tools.build_patrol_story import key
    import UnityPy
    from app.transport.static import StaticFiles
    from app.transport.local_library_assets import LibraryOverlay
    from app.transport.http_server import _static_response
    from tools.build_story_reward_fallback import OriginalIcons, source_for, label, POLICY
    policy_path = fallback_policy or POLICY
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    manifest = json.loads((fallback_icons/"manifest.json").read_bytes()) if fallback_icons else None
    recorded = {row["item"]:row for row in manifest["items"]} if manifest else {}
    originals = OriginalIcons(catalog, assets, release, review_icons)
    repacked = StaticFiles(assets/"web", assets/"bundles", review_icons) if review_icons else None

    class ReviewFiles(StaticFiles):
        def _bundle(self, parts):
            return super()._bundle(parts) or (repacked._bundle(parts) if repacked else None)

    static = ReviewFiles(assets/"web", assets/"bundles", assets/"cache",
        library_overlay=LibraryOverlay.load(assets, release) if release else None,
        reward_icon_fallback_dir=fallback_icons, reward_icon_policy_path=policy_path)
    rows, missing = [], []
    coverage, categories, downloads = Counter(), Counter(), Counter()
    cached = {}
    for item in sorted(items):
        row = catalog.load(item[:6])[item]
        icon = row["iconName"]
        relative = "item/"+key(icon)
        resource = static.resolve("/client/pc/jp/assets/"+relative)
        bundle = resource.path if resource else None
        valid = False
        record = dict(item=item, icon=icon, loadable=False)
        if bundle and bundle.is_file() and bundle.stat().st_size:
            if icon not in cached:
                content = bundle.read_bytes()
                env = UnityPy.load(content)
                ptr = env.container.get(icon+"_01")
                if ptr is None or int(ptr.get_obj().platform) != 7:
                    raise ValueError("invalid native PC icon binding: "+icon)
                texture = ptr.read()
                bitmap = texture.image.convert("RGBA")
                if bitmap.width <= 0 or bitmap.height <= 0 or texture.m_Name != icon+"_01":
                    raise ValueError("invalid reward icon texture: "+icon)
                cached[icon] = dict(bundleSha256=hashlib.sha256(content).hexdigest(),
                    textureSha256=hashlib.sha256(bitmap.tobytes()).hexdigest())
            proof = cached[icon]
            if fallback_icons and bundle.resolve() == (fallback_icons/relative).resolve():
                asset_class = "visual_fallback"
            elif review_icons and bundle.resolve() == (review_icons/key(icon)).resolve():
                asset_class = "repacked_original"
            else:
                asset_class = "original_asset"
            if manifest:
                expected = recorded[item]
                # Repacked originals keep their provenance after installation
                # into the normal bundle directory; location is not authorship.
                if expected["assetClass"] in {"original_asset", "repacked_original"} and expected["bundleSha256"] == proof["bundleSha256"]:
                    asset_class = expected["assetClass"]
                if expected["assetClass"] != asset_class or any(expected[k] != proof[k] for k in proof):
                    raise ValueError("reward icon provenance/readback mismatch: "+icon)
                record.update(expected)
            if asset_class == "visual_fallback":
                source_item, source_icon, info = source_for(catalog, policy, item)
                source = originals.get(source_icon)
                if expected["source"]["item"] != source_item or any(expected["source"][k] != v for k,v in info.items()):
                    raise ValueError("fallback category/faction provenance mismatch: "+item)
                if expected["source"]["bundleSha256"] != source["bundleSha256"]:
                    raise ValueError("fallback original source changed: "+source_item)
                marked = label(source["image"], policy["visualLabel"])
                if hashlib.sha256(marked.tobytes()).hexdigest() != proof["textureSha256"]:
                    raise ValueError("fallback visible compatibility label missing: "+icon)
                categories[row["category"]] += 1
            # Exercise both original asset namespaces through the real response
            # writer, checking status, content length and every downloaded byte.
            for namespace in ("assets", "assets2"):
                resolved = static.resolve(f"/client/pc/jp/{namespace}/"+relative)
                if resolved is None:
                    raise ValueError("reward icon URL not found: "+icon)
                response = DownloadCapture()
                if not _static_response(response, resolved) or response.status != 200:
                    raise ValueError("reward icon HTTP download failed: "+icon)
                body = response.wfile.getvalue()
                if len(body) != int(response.response_headers["content-length"]) or hashlib.sha256(body).hexdigest() != proof["bundleSha256"]:
                    raise ValueError("reward icon HTTP body truncated/changed: "+icon)
                downloads[str(response.status)] += 1
            valid = True
            record.update(assetClass=asset_class, **proof)
            coverage[asset_class] += 1
        if not valid:
            missing.append(item)
        record["loadable"] = valid
        rows.append(record)
    return dict(checked=len(rows), uniqueIconBindings=len(cached), missing=len(missing), missingItems=missing, coverage=dict(coverage),
        fallbackCategories=dict(categories), downloads=dict(downloads), http404=2*len(missing), corruptBundles=0,
        liveListenerStarted=False, visibleFallbackLabelsVerified=categories.total(), items=rows)


def client_check(root):
    # Detailed source references are kept in the report; token checks catch a
    # changed decompile rather than purporting to prove rendered UI acceptance.
    previous = previous_client_check(root/"story-stage21")
    checks = {
        "QuestScriptCommand.cs": ["quest_playItemGainDemo", "quest_hasReward", "onEventCharactor", '"bonusInfo"', "playQuestButtonWait", "Layouter.IsSkip"],
        "QuestHUDController.cs": ["fullAutoSkipCallbackInside", "onCautionResult", "Layouter.isFullAutoSkip_"],
        "QuestShowItemBinder.cs": ["collections_.Remove(id)", "collections_.Count == 0", "getAreaItemOpenFlag"],
        "BattleResultManager.cs": ["result.payment.items", "result.bonus.items", "Result_SkillCount"],
        "QuestStorySelector.cs": ["getQuestRewardOpenFlags", "!(bool)questRewardOpenFlags[key]", "flag2 = array2[m]", "type2 = QuestSelect.CompliteType.complite"],
        "QuestSelect.cs": ["case CompliteType.none:", "type != CompliteType.finish", 'compliteBoxNodeName_g = "complite"', 'finishkBoxNodeName_g = "finish"'],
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
                fullAutoOriginalPotionRefill=True, localPolicy="stop before shortage; never auto-use potion or currency",
                questRewardOpenFlags=dict(falseWithClear="finish", true="complite", localProjection="permanent issued chapter receipt"))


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
    p.add_argument("--fallback-icons", type=Path, help="labelled visual fallback review directory")
    p.add_argument("--fallback-policy", type=Path)
    a = p.parse_args()
    if a.live_local != a.confirm_live_local or (a.live_local and not (a.profiles and a.backup_dir)):
        p.error("local writes require both confirmation flags, profiles and private backup directory")
    catalog = TableCatalog(a.tables, overlay_dir=a.review_tables)
    tables, items = table_check(catalog)
    result = dict(tables=tables, icons=icon_check(catalog, a.assets, items, a.library_release, a.review_icons, a.fallback_icons, a.fallback_policy), client=client_check(a.client_source),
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
