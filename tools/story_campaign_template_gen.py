"""Generate 400 editable dialogue templates and verified real-raster substitutions.

No bundle/runtime writes. Story prose is explicitly template_generated, never
claimed as recovered original dialogue. Pillow is only needed for --art audit.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.business.story_campaign_rules import ChapterKey, candidates, digest, script_name
from tools.story_campaign_manifest_gen_s32 import SourceTables, expand_sections

THEMES = {
    1: ("领内巡检", ["巡视村道", "查访异动", "保护行旅", "追查幻魔", "稳固领地"]),
    2: ("京都美妃", ["追寻京中传闻", "寻访宫苑线索", "辨清美妃疑云", "护送证人", "揭开幕后危机"]),
    3: ("近畿神剑·壹", ["寻访神剑踪迹", "穿行近畿古道", "调查封印异变", "守住古社", "追踪夺剑者"]),
    4: ("近畿神剑·贰", ["循剑气前行", "探查古战场", "护送寻剑同伴", "截断幻魔援军", "辨认封印线索"]),
    5: ("近畿神剑·参", ["集结守剑之力", "突破幻魔封锁", "清查祭坛周边", "追寻神剑真相", "守护归途"]),
    6: ("龙虎冲突·壹", ["侦察两军动向", "护卫战线村落", "调查军情", "疏通补给路", "查明冲突缘起"]),
    7: ("龙虎冲突·贰", ["穿过交锋战线", "寻找失散同伴", "核实前线情报", "牵制敌军", "护住撤离通道"]),
    8: ("龙虎冲突·参", ["收拢前线情报", "守护避难人群", "阻止战火扩散", "清除追兵", "结束这段征途"]),
}
PHASES = ["先确认来路与退路", "沿着留下的足迹前进", "向沿途居民核实消息", "避开敌方哨戒",
          "检查刚发现的线索", "与同伴交换沿途见闻", "守住通往前方的路口", "阻止敌人扰乱行程",
          "整理抵达终点前的情报", "确认这一程的结果"]
FORBIDDEN = ("剧情生成中", "TODO", "TBD", "待填", "PLACEHOLDER")


def audit_raster(path: Path, asset_name: str) -> dict:
    from PIL import Image
    raw = path.read_bytes()
    with Image.open(path) as source:
        rgba = source.convert("RGBA")
        alpha = rgba.getchannel("A")
        visible = sum(alpha.histogram()[1:])
        if min(rgba.size) < 16 or visible < rgba.width*rgba.height//100:
            raise ValueError("transparent/tiny image cannot be a real visual substitute")
        if all(lo == hi for lo, hi in rgba.convert("RGB").getextrema()):
            raise ValueError("flat image cannot be a real visual substitute")
        return dict(asset=asset_name, sourceFile=path.name, sha256=hashlib.sha256(raw).hexdigest(),
                    width=rgba.width, height=rgba.height, visiblePixels=visible,
                    alphaExtrema=list(alpha.getextrema()), source_status="raster_verified")


def visual_inventory(art: Path, requested: set[str]) -> dict[str, dict]:
    """Only probe requested originals + small real fallback pool, no full-image scan."""
    paths: dict[str, Path] = {}
    for path in sorted(art.rglob("*")):
        if path.suffix.lower() in {".tga", ".png", ".jpg", ".jpeg"}:
            if path.stem in paths:
                if paths[path.stem].read_bytes() != path.read_bytes():
                    raise ValueError("ambiguous same-name raster; use an unambiguous art root")
            else:
                paths[path.stem] = path
    pool = set(requested)
    for prefix in ("qbg", "cch"):
        pool.update(sorted(n for n in paths if n.startswith(prefix))[:16])
    result = {}
    for name in sorted(pool & paths.keys()):
        try:
            result[name] = audit_raster(paths[name], name)
        except (ValueError, OSError):
            continue  # rejected source may only use another verified real raster
    for prefix in ("qbg", "cch"):
        if not any(n.startswith(prefix) for n in result):
            raise ValueError(f"no verified {prefix} source rasters; never create transparent placeholders")
    return result


def required_visuals(manifest: dict) -> set[str]:
    images = {row[4] for c in manifest["chapters"] for row in c["sections"] if row[4] not in ("", "none")}
    images.update(m["images"] + "_01_3_01" for m in manifest["monsters"].values())
    return images


def generate(manifest: dict, inventory: dict[str, dict], overrides: dict | None = None) -> dict:
    overrides = overrides or {}
    keys = {c["key"] for c in manifest["chapters"]}
    if not set(overrides) <= keys:
        raise ValueError("override names unknown chapter")
    substitutions = {}
    for target in sorted(required_visuals(manifest)):
        prefix = "qbg" if target.startswith("qbg") else "cch"
        preferred = sorted(n for n in inventory if n.startswith(prefix))
        # Prefer the same series before broad visual fallback; preserve honest provenance.
        series = [n for n in preferred if n.startswith(target.split("_",1)[0] + "_")]
        source = target if target in inventory else (series or preferred or [None])[0]
        if source is None:
            raise ValueError("missing verified real raster category")
        proof = inventory[source]
        if proof.get("source_status") != "raster_verified" or proof.get("visiblePixels",0) < 1:
            raise ValueError("unverified visual proof")
        substitutions[target] = dict(target=target, replacement=source, originalMatched=source==target,
            source_status="template_generated", proof=deepcopy(proof))
    chapters = []
    for chapter in manifest["chapters"]:
        key = ChapterKey.parse(chapter["key"])
        rows = expand_sections(manifest, chapter)
        monster_ids = sorted({e[3] for r in rows.values() for _,e in candidates(r) if e[1] in {6,7}})
        enemy = "、".join(manifest["monsters"][m]["displayName"] for m in monster_ids[:2]) or "沿途的异动"
        theme, objectives = THEMES[key.quest]
        objective = objectives[key.episode-1]
        phase = PHASES[key.chapter-1]
        if chapter["terminalMode"] == "no_boss_all_steps":
            ending = "此处并无必须击败的首领。确认沿途每段道路安全，再把查访所得带回。"
        elif chapter["terminalMode"] == "mid_boss_then_finish":
            ending = f"第{chapter['bossSteps'][0]}步的首领只是途中阻碍。击破后仍须走完余下路程，留心追兵。"
        else:
            ending = "前方首领挡住终点。先站稳阵脚，与同伴合力突破最后的阻碍。"
        pages = [dict(id="arrival", stage="before", speaker="引路人", text=f"来到{theme}第{key.episode}话第{key.chapter}章。此行要{objective}，{phase}。"),
                 dict(id="resolve", stage="before", speaker="玩家", text=f"就从眼前这段路查起。遇到{enemy}时保持队形，不让同伴落单。"),
                 dict(id="encounter", stage="encounter", speaker="同伴", text=f"前方动静有异。我们一边{objective}，一边确认通路；{phase}。"),
                 dict(id="terminal", stage="before_finish", speaker="引路人", text=ending),
                 dict(id="return", stage="after", speaker="玩家", text=f"这一程已经走完，关于{objective}又有了新的见闻。把沿途收获整理好，再决定下一程。")]
        record = dict(key=str(key), script=script_name(key), source_status="template_generated",
            originalDialogueRecovered=False, theme=theme, objective=objective, pages=pages,
            terminalMode=chapter["terminalMode"], bossSteps=chapter["bossSteps"], finishStep=chapter["steps"],
            monsters=monster_ids, backgrounds=sorted({r[4] for r in chapter["sections"] if r[4] not in ("", "none")}),
            resumeScripts={s:script_name(key,s) for s in ("pending","explore","completed")})
        if str(key) in overrides:
            override = deepcopy(overrides[str(key)])
            if set(override) - {"pages", "authorNote"} or not isinstance(override.get("pages"), list) or not override["pages"]:
                raise ValueError("override only accepts nonempty pages and authorNote")
            if not {"before", "after"} <= {p.get("stage") for p in override["pages"]}:
                raise ValueError("override needs before and after pages")
            record.update(override, source_status="author_completed")
        for page in record["pages"]:
            if any(not isinstance(page.get(field), str) or not page[field].strip() for field in ("id", "stage", "speaker", "text")):
                raise ValueError("empty dialogue page")
            if any(token.casefold() in page["text"].casefold() for token in FORBIDDEN):
                raise ValueError("placeholder dialogue is forbidden")
        if len({p["id"] for p in record["pages"]}) != len(record["pages"]):
            raise ValueError("duplicate dialogue page id")
        chapters.append(record)
    return dict(schemaVersion=32, source_status="template_generated", nativePlaytested=False,
        manifestDigest=digest(manifest), visualPolicy="verified real raster; never all-transparent/flat substitutes",
        summary=dict(chapters=len(chapters), pages=sum(len(c["pages"]) for c in chapters),
            visualTargets=len(substitutions), exactVisuals=sum(v["originalMatched"] for v in substitutions.values()),
            substitutes=sum(not v["originalMatched"] for v in substitutions.values()), transparentPlaceholders=0),
        chapters=chapters, visuals=substitutions)


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--tables", type=Path, required=True, help="real-table revisions must match manifest")
    p.add_argument("--art", type=Path, required=True, help="existing original raster source; read only")
    p.add_argument("--overrides", type=Path)
    p.add_argument("--output", type=Path, required=True)
    args = p.parse_args()
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    sources = SourceTables(args.tables)
    for name, sha in manifest["sourceFiles"].items():
        sources.load(name[:-5])
        if sources.hashes[name] != sha:
            raise ValueError("table revision changed; regenerate manifest")
    overrides = json.loads(args.overrides.read_text(encoding="utf-8")) if args.overrides else None
    result = generate(manifest, visual_inventory(args.art, required_visuals(manifest)), overrides)
    with args.output.open("x", encoding="utf-8", newline="\n") as output:
        json.dump(result, output, ensure_ascii=False, indent=2)
        output.write("\n")
    print(json.dumps(result["summary"], ensure_ascii=False))


if __name__ == "__main__":
    main()
