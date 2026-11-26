"""Stage missing patrol reward icons from matching original art; never substitute.

Uses a verified PC single-texture container and the original iconName_01 bitmap.
Writes only a new review directory, never the running bundles or release manifest.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.tables import TableCatalog
from tools.build_patrol_story import key
from tools.build_quest_collection_icons import build
from tools.story_stage22_preflight import icon_check, table_check


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("tables", "review-tables", "assets", "art", "out"):
        p.add_argument("--"+name, type=Path, required=True)
    p.add_argument("--library-release")
    a = p.parse_args()
    c = TableCatalog(a.tables, overlay_dir=a.review_tables)
    _, items = table_check(c)
    audit = icon_check(c, a.assets, items, a.library_release)
    missing = {c.load(item[:6])[item]["iconName"] for item in audit["missingItems"]}
    found = {}
    for path in a.art.rglob("*"):
        if path.suffix.lower() in {".tga", ".png"} and path.stem.endswith("_01") and path.stem[:-3] in missing:
            found.setdefault(path.stem[:-3], []).append(path)
    a.out.mkdir(parents=True, exist_ok=False)
    import UnityPy
    from app.transport.static import StaticFiles
    static = StaticFiles(a.assets/"web", a.assets/"bundles", a.assets/"cache")
    published = json.loads((a.assets/a.library_release/"active.json").read_bytes())["bundles"] if a.library_release else {}
    template = None
    for row in audit["items"]:
        if not row["loadable"]:
            continue
        relative = "item/"+key(row["icon"])
        resource = static.resolve("/client/pc/jp/assets/"+relative)
        path = a.assets/a.library_release/relative if a.library_release and relative in published else (resource.path if resource else None)
        if path is not None:
            blob = path.read_bytes()
            if set(UnityPy.load(blob).container) == {row["icon"]+"_01"}:
                template_name, template = row["icon"], blob
                break
    if template is None:
        raise ValueError("no verified single-texture PC template")
    from PIL import Image
    rows = []
    for icon, candidates in sorted(found.items()):
        originals = [x for x in candidates if x.suffix.lower() == ".tga"] or candidates
        signatures = set()
        for path in originals:
            with Image.open(path) as bitmap:
                bitmap = bitmap.convert("RGBA")
                signatures.add((bitmap.size, hashlib.sha256(bitmap.tobytes()).hexdigest()))
        if len(signatures) != 1:
            raise ValueError("conflicting original icon art: " + icon)
        original = sorted(originals)[0]
        blob, textures = build(template, template_name, icon, {icon+"_01": original})
        (a.out/key(icon)).write_bytes(blob)
        rows.append(dict(icon=icon, file=key(icon), originalName=original.name,
            originalSha256=hashlib.sha256(original.read_bytes()).hexdigest(),
            bundleSha256=hashlib.sha256(blob).hexdigest(), textures=textures))
    report = dict(recoveredIcons=len(rows), unresolvedIcons=len(missing)-len(rows),
                  runtimeModified=False, substitutedArt=False, icons=rows)
    (a.out/"manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({k:v for k,v in report.items() if k != "icons"}))


if __name__ == "__main__":
    main()
