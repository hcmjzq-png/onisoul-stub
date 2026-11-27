"""Build all 501 approved Zhi Mang Xing skillplates with pinned Wave 2 preimages.

Only the real G2/G4/G6 union and nine audited local-test placeholders are in
scope, plus the c7d5b600 early AI plate (not an original asset). Every plate is
compatibility art. There are no scene, database, server or runtime operations.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_gacha_skillplates import candidates, table, request_hash, sha, build_plate, validate_plate
from tools.skillplate_calligraphy import (
    AI_HASH, AI_IMAGES, AI_SHA256, AI_PATH, LEGACY_SHA256, EXPECTED_COLORS,
    font_chain, face, classify, render,
)
from tools.skillplate_fonts import coverage, provenance

MANIFEST = "skillplates-v2-manifest.json"


def plan(tables: Path, existing: Path, previous: Path) -> list[dict]:
    """Require the exact audited static inventory and hash-verified PR #150 files."""
    skills, messages = table(tables, "skill"), table(tables, "skillMessage")
    rows = {r["path"]: r for r in candidates(tables)}
    if len(rows) != 494:
        raise ValueError("expected 494 real gacha candidates")
    prior = json.loads((previous/"gacha-fix-manifest.json").read_text("utf-8"))
    old_rows = {r["path"]: r for r in prior["skillplates"]}
    if len(prior["skillplates"]) != 494 or len(old_rows) != 494 or set(rows) != set(old_rows):
        raise ValueError("PR #150 candidate set differs from original tables")
    # Labels from PR #150 are intentionally NOT trusted as provenance.
    for path, row in rows.items():
        old = old_rows[path]
        if old["images"] != row["images"] or sha((previous/path).read_bytes()) != old["sha256"]:
            raise ValueError("PR #150 preimage changed: " + path)
        row.update(preimages=[old["sha256"]], previous_source="compat_generated_pr150")
    found = {p.stem: p for p in existing.glob("*.unity3d")}
    if set(found) != set(LEGACY_SHA256) | {AI_HASH}:
        raise ValueError("static skillplate inventory differs from audited 9+1")
    by_image = {}
    for ident, row in skills.items():
        by_image.setdefault(row["images"], []).append(ident)
    for digest, expected in LEGACY_SHA256.items():
        blob = found[digest].read_bytes()
        if sha(blob) != expected:
            raise ValueError("legacy local-test preimage changed: " + digest)
        import UnityPy
        names = {o.read().m_Name[:-2] for o in UnityPy.load(blob).objects if o.type.name == "Texture2D"}
        if len(names) != 1:
            raise ValueError("ambiguous legacy texture name")
        images = names.pop()
        ids = by_image.get(images, [])
        if len(ids) != 1 or request_hash(images) != digest:
            raise ValueError("legacy image/table request identity differs")
        ident = ids[0]
        original = skills[ident]
        path = f"bundles/skillplate/{digest}.unity3d"
        row = rows.setdefault(path, dict(id=ident, images=images, name=messages[original["name"]]["tw"],
            grades=[], path=path, name_source="bundle:skillMessage/message/tw", field_source="bundle", preimages=[]))
        row.update(previous_source="legacy_local_test_placeholder")
        row["preimages"] = sorted(set(row["preimages"]+[expected]))
    ai_blob = found[AI_HASH].read_bytes()
    if sha(ai_blob) != AI_SHA256:
        raise ValueError("early AI placeholder differs from audited preimage")
    validate_plate(ai_blob, AI_IMAGES)
    ai = skills[AI_IMAGES]
    rows[AI_PATH] = dict(id=AI_IMAGES, images=AI_IMAGES, name=messages[ai["name"]]["tw"], grades=[],
        path=AI_PATH, name_source="bundle:skillMessage/message/tw", field_source="bundle",
        preimages=[AI_SHA256], previous_source="legacy_ai_placeholder")
    if len(rows) != 501:
        raise ValueError("expected 494+6+1 generated plates")
    for row in rows.values():
        row["style"] = classify(skills[row["id"]], row["name"])
    if dict(Counter(row["style"]["palette"] for row in rows.values())) != EXPECTED_COLORS:
        raise ValueError("approved 220/254/27 palette distribution differs")
    return sorted(rows.values(), key=lambda r:r["path"])


def build(tables: Path, existing: Path, previous: Path, out: Path, fonts: list[Path], font_dir: Path) -> dict:
    from tools.build_gacha_raid_media_assets import validate_output
    from tools.verify_skillplates_v2 import verify

    validate_output(out, [tables, existing, previous, *fonts])
    rows = plan(tables, existing, previous)
    font_source = provenance(fonts, font_dir)
    font_coverage = coverage([r["name"] for r in rows], fonts)
    if (font_coverage["unique_characters"],font_coverage["primary_covered"],font_coverage["resolved"]) != (891,876,891):
        raise ValueError("approved font coverage differs from 876/891 + glyph fallback")
    template = (existing/(AI_HASH+".unity3d")).read_bytes()
    out.mkdir(parents=True, exist_ok=True)
    manifest = dict(schema_version=2, art_revision=3, mounted=False, client_verified=False, scope="skillplates_only",
        originals=[], original_skillplates=0, skillplates=[], legacy_placeholders=[dict(path=f"bundles/skillplate/{h}.unity3d",
        sha256=v, source="legacy_local_test_placeholder") for h,v in sorted(LEGACY_SHA256.items())],
        legacy_ai_placeholders=[dict(path=AI_PATH,sha256=AI_SHA256,source="legacy_ai_placeholder")],
        preimage_source_counts=dict(Counter(r["previous_source"] for r in rows)),
        palette_counts=EXPECTED_COLORS, font_coverage=font_coverage, font_source=font_source,
        fonts=[dict(file=p.name, family=list(face(str(p),64).getname()), sha256=sha(p.read_bytes())) for p in fonts],
        table_proofs={n:sha((tables/(n+".json")).read_bytes()) for n in
                      ("skill", "skillMessage", "skillRefreshG2", "skillRefreshG4", "skillRefreshG6")},
        prior_manifest_sha256=sha((previous/"gacha-fix-manifest.json").read_bytes()),
        palette_source="owner-approved bright core/thin edge/dual glow compatibility art; no recovered original art",
        classification_note="rarity=3 or etc/situation => rose; otherwise round or rarity=2/100 => gold; otherwise ice",
        source_correction="c7d5b600 is early AI art per owner, not a Capcom original; rebuilt and installed")
    for index, row in enumerate(rows):
        rendered, proofs = {}, {}
        for suffix, size in (("_S", (256,64)), ("_L", (512,128))):
            rendered[suffix], proofs[suffix] = render(row["name"], size, fonts, row["style"]["palette"])
        blob = build_plate(template, row["images"], rendered)
        row.update(source="compat_generated_calligraphy", install=True, rendering=proofs,
                   sha256=sha(blob), bytes=len(blob))
        path = out/row["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(blob)
        manifest["skillplates"].append(row)
        if (index+1)%50 == 0:
            print(f"rendered {index+1}/{len(rows)}", flush=True)
    (out/MANIFEST).write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+"\n","utf-8")
    return verify(out, report=out/"validation-report.json")


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    for arg in ("tables", "existing", "previous-delivery", "out"):
        parser.add_argument("--"+arg,type=Path,required=True)
    parser.add_argument("--font-dir",type=Path,required=True,help="external approved font + licenses directory")
    parser.add_argument("--fallback-font",type=Path,action="append",default=[])
    parser.add_argument("--fonts-dir",type=Path,action="append",help="installed fallback font directory")
    args=parser.parse_args()
    print(json.dumps(build(args.tables,args.existing,args.previous_delivery,args.out,
                           font_chain(args.font_dir,args.fallback_font,args.fonts_dir),args.font_dir),ensure_ascii=False))


if __name__ == "__main__":
    main()
