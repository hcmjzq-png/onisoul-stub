"""Build a labelled, reversible local visual fallback from genuine same-kind icons.

No runtime directory, original table, reward or candidate pool is modified.
The generated manifest is the per-item runtime configuration and provenance list.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.tables import TableCatalog
from app.transport.static import StaticFiles
from tools.build_patrol_story import key
from tools.build_quest_collection_icons import build
from tools.story_stage22_preflight import table_check

POLICY = Path(__file__).resolve().parents[1]/"config/story-reward-icon-fallback.json"


class OriginalIcons:
    def __init__(self, catalog, assets, release, repacked):
        self.catalog, self.assets, self.repacked = catalog, assets, repacked
        self.static = StaticFiles(assets/"web", assets/"bundles", assets/"cache")
        self.release = release
        self.published = json.loads((assets/release/"active.json").read_bytes())["bundles"] if release else {}
        self.rep = json.loads((repacked/"manifest.json").read_bytes()) if repacked is not None else {}
        if self.rep and self.rep.get("substitutedArt") is not False:
            raise ValueError("repacked-original source must explicitly exclude substituted artwork")
        self.repacked_rows = {r["icon"]:r for r in self.rep.get("icons", [])}
        self.cache = {}

    def path(self, icon):
        relative = "item/"+key(icon)
        if relative in self.published:
            return self.assets/self.release/relative, "original_asset"
        resource = self.static._bundle(["client", "pc", "jp", "assets", "item", key(icon)])
        if resource is not None:
            return resource.path, "original_asset"
        if icon in self.repacked_rows:
            path = self.repacked/key(icon)
            if sha(path.read_bytes()) != self.repacked_rows[icon]["bundleSha256"]:
                raise ValueError("repacked-original source changed: "+icon)
            return path, "repacked_original"
        return None, None

    def get(self, icon):
        import UnityPy
        if icon in self.cache:
            return self.cache[icon]
        path, asset_class = self.path(icon)
        if path is None:
            return None
        blob = path.read_bytes()
        env = UnityPy.load(blob)
        ptr = env.container.get(icon+"_01")
        if ptr is None or int(ptr.get_obj().platform) != 7:
            raise ValueError("invalid original PC icon: "+icon)
        texture = ptr.read()
        image = texture.image.convert("RGBA")
        if image.width <= 0 or image.height <= 0 or texture.m_Name != icon+"_01":
            raise ValueError("invalid original texture: "+icon)
        result = dict(blob=blob, image=image, names=set(env.container), path=path,
            assetClass=asset_class, bundleSha256=sha(blob), pixelSha256=sha(image.tobytes()))
        self.cache[icon] = result
        return result


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def source_for(catalog, policy, target):
    row = catalog.load(target[:6])[target]
    category = row["category"]
    info = dict(category=category)
    if category == "character":
        attribute = catalog.load("character")[row["parameterId"]]["attribute"]
        source = policy["sources"][category][attribute]
        info["attribute"] = attribute
    elif category == "draft":
        source = policy["sources"][category]
    elif category == "consumable":
        potion = catalog.load("potion")[row["parameterId"]]
        kind = potion["category"]+":"+",".join(potion["uses"])
        source = policy["sources"][category][kind]
        info["potionKind"] = kind
    else:
        raise ValueError("unapproved visual fallback category: "+category)
    original = catalog.load(source[:6])[source]
    if original["category"] != category:
        raise ValueError("fallback must use the same original category")
    if category == "character" and catalog.load("character")[original["parameterId"]]["attribute"] != info["attribute"]:
        raise ValueError("fallback character faction mismatch")
    if category == "consumable":
        potion = catalog.load("potion")[original["parameterId"]]
        if potion["category"]+":"+",".join(potion["uses"]) != info["potionKind"]:
            raise ValueError("fallback consumable function mismatch")
    return source, original["iconName"], info


def label(image, text):
    from PIL import ImageDraw, ImageFont
    image = image.copy().convert("RGBA")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default()
    bounds = draw.textbbox((0, 0), text, font=font)
    height = max(12, bounds[3]-bounds[1]+3)
    draw.rectangle((0, image.height-height, image.width-1, image.height-1), fill=(28, 20, 0, 255))
    draw.text(((image.width-(bounds[2]-bounds[0]))//2, image.height-height-bounds[1]+1), text,
              font=font, fill=(255, 211, 72, 255))
    return image


def build_review(catalog, assets, release, repacked, out, policy):
    _, items = table_check(catalog)
    names = ("quest_1_0001", "quest_1_0001_reward", "quest_1_index", "reward03_questIndex", "reward99_country",
             "item01", "item04", "item07", "item08", "item11", "character", "draft", "potion")
    digests = {name:sha(catalog.path_for(name).read_bytes()) for name in names}
    originals = OriginalIcons(catalog, assets, release, repacked)
    template = None
    for item in sorted(items):
        icon = catalog.load(item[:6])[item]["iconName"]
        record = originals.get(icon)
        if record and record["names"] == {icon+"_01"}:
            template = icon, record["blob"]
            break
    if template is None:
        raise ValueError("missing verified single-texture PC template")
    out.mkdir(parents=True, exist_ok=False)
    (out/"item").mkdir()
    (out/"labelled-source").mkdir()
    rows, built = [], {}
    for item in sorted(items):
        definition = catalog.load(item[:6])[item]
        icon = definition["iconName"]
        row = dict(item=item, icon=icon, category=definition["category"], file="item/"+key(icon),
                   originalUrl="/client/pc/jp/assets/item/"+key(icon))
        original = originals.get(icon)
        if original is not None:
            row.update(assetClass=original["assetClass"], bundleSha256=original["bundleSha256"],
                       textureSha256=original["pixelSha256"])
        else:
            source_item, source_icon, attributes = source_for(catalog, policy, item)
            source = originals.get(source_icon)
            if source is None or source["assetClass"] != "original_asset":
                raise ValueError("fallback source must be an existing genuine original: "+source_item)
            row.update(assetClass="visual_fallback", originalMissingUrl=row["originalUrl"], visualLabel=policy["visualLabel"],
                source=dict(item=source_item, icon=source_icon, texture=source_icon+"_01", assetClass="original_asset",
                    originalUrl="/client/pc/jp/assets/item/"+key(source_icon), bundleSha256=source["bundleSha256"],
                    textureSha256=source["pixelSha256"], **attributes))
            if icon not in built:
                bitmap = label(source["image"], policy["visualLabel"])
                art = out/"labelled-source"/(icon+"_01.png")
                bitmap.save(art)
                blob, proof = build(template[1], template[0], icon, {icon+"_01":art})
                (out/row["file"]).write_bytes(blob)
                built[icon] = dict(bundleSha256=sha(blob), textureSha256=proof[icon+"_01"][1],
                                   sourceItem=source_item)
            if built[icon]["sourceItem"] != source_item:
                raise ValueError("one icon has conflicting fallback sources")
            row.update({k:v for k,v in built[icon].items() if k != "sourceItem"})
        rows.append(row)
    if digests != {name:sha(catalog.path_for(name).read_bytes()) for name in names}:
        raise ValueError("original table changed during icon build")
    result = dict(schemaVersion=1, policyVersion=policy["policyVersion"], enabled=True,
        visualLabel=policy["visualLabel"], precedence=policy["precedence"], replacement=policy["replacement"],
        tableDigests=digests, originalTablesChanged=False, rewardCandidatesChanged=False, runtimeModified=False,
        coverage=dict(Counter(row["assetClass"] for row in rows)),
        fallbackCategories=dict(Counter(row["category"] for row in rows if row["assetClass"] == "visual_fallback")),
        uniqueFallbackBundles=len(built), items=rows)
    (out/"manifest.json").write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("tables", "review-tables", "assets", "repacked-original", "out"):
        p.add_argument("--"+name, type=Path, required=True)
    p.add_argument("--policy", type=Path, default=POLICY)
    p.add_argument("--library-release")
    p.add_argument("--manifest-output", type=Path)
    a = p.parse_args()
    # A review build cannot install itself into the source runtime or its server.
    runtime = a.assets.resolve().parents[1]
    for target in (a.out, a.manifest_output):
        if target is not None and target.resolve().is_relative_to(runtime):
            p.error("output must be outside the existing runtime")
    policy = json.loads(a.policy.read_text(encoding="utf-8"))
    c = TableCatalog(a.tables, overlay_dir=a.review_tables)
    result = build_review(c, a.assets, a.library_release, a.repacked_original, a.out, policy)
    if a.manifest_output:
        a.manifest_output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({k:result[k] for k in ("coverage", "fallbackCategories", "uniqueFallbackBundles", "runtimeModified")}))


if __name__ == "__main__":
    main()
