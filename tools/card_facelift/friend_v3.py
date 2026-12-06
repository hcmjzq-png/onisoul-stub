"""Build the audited v3 character cards into native PC UnityWeb bundles."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import csv
import json
from pathlib import Path

from PIL import Image
import cv2
import UnityPy

from app.assets.card_bundle import NATIVE_PROFILE, texture_image
from app.assets.character_bundles import Source, _write
from app.assets.legacy_pc import request_file
from tools.card_facelift.batch import guard, write_json
from tools.card_facelift.batch_render import anchors
from tools.card_facelift.bundles import inspect_bundle, sha
from tools.card_facelift.friend_audit import EXPECTED, audit, load_portrait, read_json
from tools.card_facelift.friend_table import stage_table
from tools.card_facelift.pilot import image_check
from tools.card_facelift.render import compose
from tools.card_facelift.templates import native_templates

SCHEMA = "friend-art-v3"
SUFFIXES = ("_1_01", "_1_02", "_1_03", "_3_01")
CONTEXT = None


def initialize(friend: Path, recipe: dict, stage: Path) -> None:
    global CONTEXT
    cv2.setNumThreads(1)
    templates, _ = native_templates(Path(recipe["inventory"]), Path(recipe["native_large_dir"]),
                                    Path(recipe["crests"]), stage / "cache")
    brushes = [obj for obj in UnityPy.load(Path(recipe["brush_bundle"]).read_bytes()).objects
               if obj.type.name == "Texture2D" and obj.read_typetree()["m_Name"] == "eff3_100001"]
    if len(brushes) != 1:
        raise ValueError("native dry brush texture missing or ambiguous")
    brush = texture_image(brushes[0]).crop((192, 294, 505, 402))
    CONTEXT = friend, stage, recipe, templates, brush, Path(recipe["donor"]).read_bytes()


def avatar(large: Image.Image, rendered: dict) -> Image.Image:
    """Fit the v3 portrait around the composition anchor into the native avatar window."""
    x0, y0, x1, y1 = rendered["face_box"]
    left = max(28, min(103, round((x0 + x1) / 2) - 36))
    top = max(8, min(123, round((y0 + y1) / 2) - 36))
    face = large.crop((left, top, left + 72, top + 96)).resize((75, 100), Image.Resampling.LANCZOS)
    image = Image.new("RGBA", (128, 128))
    image.paste(face)
    return image


def pack_card(donor_blob: bytes, donor_name: str, logical: str, images: dict) -> tuple[bytes, dict]:
    donor = Source.read(donor_blob)
    textures = {logical + suffix: (donor.textures[donor_name + suffix], images[suffix])
                for suffix in SUFFIXES}
    if len({obj.path_id for obj, _ in textures.values()}) != len(SUFFIXES):
        raise ValueError("expected four independent donor objects")
    payload = _write(donor, textures)
    inspected = inspect_bundle(payload, logical, SUFFIXES)
    if set(inspected["container"]) != set(textures):
        raise ValueError("non-target export in rebuilt bundle")
    pixels = {suffix: sha(images[suffix].tobytes()) for suffix in SUFFIXES}
    for suffix, texture in inspected["textures"].items():
        if texture["name"] != logical + suffix or texture["rgba_sha256"] != pixels[suffix]:
            raise ValueError("Unity texture identity or pixels differ on readback")
        if texture["profile"] != NATIVE_PROFILE | {"m_TextureFormat": 4}:
            raise ValueError("rebuilt texture does not use v3 RGBA32 native sampling")
    return payload, pixels


def build_row(row: dict) -> dict:
    friend, stage, recipe, templates, brush, donor = CONTEXT
    logical = row["logical"]
    portrait = load_portrait(friend, row["source_sha256"])
    if portrait.size != (1024, 1024):
        raise ValueError("expected unframed 1024x1024 original portrait")
    spec, layer, placement = anchors(portrait, row)
    spec["grade"] = row["grade"]
    cards, rendered = compose(spec, layer, templates, brush, list(map(Path, recipe["fonts"])),
                              Path(recipe["digit_font"]))
    for suffix, image in cards.items():
        image_check(image, suffix)
    cards["_1_01"] = avatar(cards["_1_03"], rendered)
    cards["_3_01"] = portrait
    payload, pixels = pack_card(donor, recipe["donor_logical"], logical, cards)
    filename = request_file(logical)
    for suffix in ("_1_02", "_1_03"):
        cards[suffix].save(stage / "renders" / (logical + suffix + ".png"))
    (stage / "payload" / filename).write_bytes(payload)
    return row | dict(status="built", filename=filename, sha256=sha(payload), pixel_sha256=pixels,
                      placement=placement["anchor_method"], face_box=rendered["face_box"])


def safe_build(row: dict) -> dict:
    if row["status"] != "verified":
        return row
    try:
        return build_row(row)
    except (OSError, ValueError, KeyError, RuntimeError) as exc:
        return row | dict(status="build_rejected", error=str(exc))


def run_build(friend: Path, assets: Path, release: str, stage: Path,
              recipe: dict, source: dict, workers: int) -> dict:
    counts = Counter(row["grade"] for row in source["rows"])
    if counts != EXPECTED or len({row["logical"] for row in source["rows"]}) != sum(EXPECTED.values()):
        raise ValueError(f"candidate cohort differs from 565-slot audit: {dict(counts)}")
    active = assets / release / "active.json"
    previous_active = sha(active.read_bytes())
    rows = source["rows"] + source["supplemental"]
    if any((assets / root / "chara" / request_file(row["logical"])).exists()
           for root in (release, "bundles") for row in rows):
        raise ValueError("audit baseline changed: a target is already present")
    for folder in ("payload", "renders"):
        (stage / folder).mkdir(exist_ok=True)
    native_templates(Path(recipe["inventory"]), Path(recipe["native_large_dir"]),
                     Path(recipe["crests"]), stage / "cache")
    with ProcessPoolExecutor(workers, initializer=initialize,
                             initargs=(friend, recipe, stage)) as pool:
        results = []
        for result in pool.map(safe_build, rows, chunksize=2):
            results.append(result)
            if len(results) % 50 == 0:
                print(f"{len(results)}/{len(rows)}", flush=True)
    table = stage_table(assets, release, stage, [row for row in results if row["status"] == "built"])
    result = dict(schema=SCHEMA, release=release, active_before_sha256=previous_active,
                  rows=results, table=table)
    write_json(stage / "manifest.json", result)
    return result


def public_manifest(manifest: dict, destination: Path) -> None:
    columns = ("logical", "number", "name", "faction", "grade", "cohort", "status", "evidence", "viewer",
               "inliers", "source_sha256", "reference_sha256", "nearest_local", "g1_distance",
               "filename", "sha256", "large_rgba_sha256", "small_rgba_sha256", "published_image_key")
    edits = (manifest.get("table") or {}).get("edits", {})
    with destination.open("w", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=columns, delimiter="\t", lineterminator="\n")
        writer.writeheader()
        for row in manifest["rows"]:
            pixels = row.get("pixel_sha256", {})
            values = row | dict(large_rgba_sha256=pixels.get("_1_03"), small_rgba_sha256=pixels.get("_1_02"))
            values.update(cohort=row.get("cohort", "audit"), published_image_key=edits.get(row["card"]))
            writer.writerow({key: values.get(key) if values.get(key) is not None else "-"
                             for key in columns})


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--friend", type=Path, required=True)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--stage", type=Path, required=True)
    parser.add_argument("--recipe", type=Path)
    parser.add_argument("--public-manifest", type=Path)
    parser.add_argument("--workers", type=int, default=4)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--audit-only", action="store_true")
    mode.add_argument("--from-audit", action="store_true")
    args = parser.parse_args()
    if not args.audit_only and args.recipe is None:
        parser.error("--recipe is required for a v3 build")
    stage = guard(args.stage, [args.friend, args.assets], schema=SCHEMA)
    if args.from_audit:
        cohort = read_json(stage / "audit.json")
    else:
        cohort = audit(args.friend, args.assets, args.release, args.workers)
        write_json(stage / "audit.json", cohort)
    if args.audit_only:
        print(json.dumps(cohort["counts"]))
    else:
        manifest = run_build(args.friend, args.assets, args.release, stage,
                             read_json(args.recipe), cohort, args.workers)
        if args.public_manifest:
            public_manifest(manifest, args.public_manifest)
        print(dict(Counter((row["grade"], row["status"]) for row in manifest["rows"])))


if __name__ == "__main__":
    main()
