"""Build the approved friend portraits into native PC bundles with v12 cards."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
import csv
from io import BytesIO
from pathlib import Path
import re

import cv2
from PIL import Image

from app.assets.card_bundle import NATIVE_PROFILE
from app.assets.character_bundles import Source, _write
from app.assets.legacy_pc import request_file
from tools.card_facelift.batch import guard, write_json
from tools.card_facelift.bundles import inspect_bundle, sha
from tools.card_facelift.friend_table import (
    DUMMY, TABLE_FILE, TABLE_RELATIVE, active_table, character_document, rebuild_table,
)
from tools.card_facelift.pilot import image_check
from tools.card_facelift.rollback import under, write
from tools.card_facelift.specs import SIZES
from tools.card_facelift.v12_paint import CREST_CENTER
from tools.card_facelift.v12_render import CardRenderer, glyph_path

SCHEMA = "friend-art-v12"
COUNTS = {1: 75, 3: 281, 5: 145, 7: 58}
TABLE_ROWS = 23
RELEASE = re.compile(r"local-library-captured-r\d+-\d{8}")
CARD = re.compile(r"(chara\d+_(\d{5}))_(01|03|05|07)")
DIGEST = re.compile(r"[0-9a-f]{64}")
_CONTEXT: tuple[Path, Path, CardRenderer, Source, str] | None = None


def read_cohort(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as stream:
        records = list(csv.DictReader(stream, delimiter="\t"))
    rows = []
    for row in records:
        if row["status"] != "approved":
            if row["status"] not in {"g1_pose_hold", "source_faction_conflict"}:
                raise ValueError(f"unknown approval status: {row['status']}")
            continue
        logical = row["logical"]
        match = CARD.fullmatch(logical)
        grade = int(row["grade"])
        if (not match or int(match[3]) != grade or row["faction"] not in CREST_CENTER
                or not row["name"].strip() or not DIGEST.fullmatch(row["source_sha256"])
                or not DIGEST.fullmatch(row["v3_sha256"])
                or row["published_image_key"] not in {"-", match[1]}):
            raise ValueError(f"invalid approved mapping: {logical}")
        rows.append(row | dict(grade=grade, number=int(match[2]), card=f"{match[1]}_01",
                               filename=request_file(logical)))
    if (Counter(row["grade"] for row in rows) != COUNTS
            or len({row["filename"] for row in rows}) != sum(COUNTS.values())
            or len(records) != len(rows) + 7
            or "chara1_01553_01" not in {row["logical"] for row in rows}):
        raise ValueError("approved cohort differs from the 559 slots and seven holds")
    return rows


def load_portrait(friend: Path, digest: str) -> Image.Image:
    data = under(friend, f"portable-character-art/{digest[:2]}/{digest}").read_bytes()
    if sha(data) != digest:
        raise ValueError("approved friend portrait SHA-256 differs")
    with Image.open(BytesIO(data)) as image:
        if image.size != SIZES["_3_01"]:
            raise ValueError("expected unframed 1024x1024 original art")
        return image.convert("RGBA")


def pack_card(donor: Source, donor_name: str, logical: str,
              images: dict[str, Image.Image]) -> tuple[bytes, dict[str, str]]:
    if set(images) != set(SIZES):
        raise ValueError("expected all four PC textures")
    textures = {logical + suffix: (donor.textures[donor_name + suffix], images[suffix]) for suffix in SIZES}
    if len({obj.path_id for obj, _ in textures.values()}) != len(SIZES):
        raise ValueError("expected independent donor objects for all four textures")
    payload = _write(donor, textures)
    inspected = inspect_bundle(payload, logical, tuple(SIZES))
    if (set(inspected["container"]) != set(textures) or inspected["serialized_version"] != 9
            or inspected["header"]["signature"] != "UnityWeb"
            or inspected["header"]["engine_version"] != "3.5.6f4"):
        raise ValueError("legacy PC bundle contract differs")
    pixels = {suffix: sha(images[suffix].tobytes()) for suffix in SIZES}
    for suffix, texture in inspected["textures"].items():
        if (texture["name"] != logical + suffix or texture["rgba_sha256"] != pixels[suffix]
                or texture["profile"] != NATIVE_PROFILE | {"m_TextureFormat": 4}):
            raise ValueError(f"Unity texture identity, pixels or sampling differ: {suffix}")
    return payload, pixels


def initialize(friend: Path, stage: Path, frames: Path, fonts: tuple[Path, ...],
               digit_font: Path, donor: Path, donor_name: str) -> None:
    global _CONTEXT
    cv2.setNumThreads(1)
    _CONTEXT = (friend, stage, CardRenderer.from_directory(frames, fonts, digit_font),
                Source.read(donor.read_bytes()), donor_name)


def build_row(row: dict) -> dict:
    if _CONTEXT is None:
        raise RuntimeError("worker not initialized")
    friend, stage, renderer, donor, donor_name = _CONTEXT
    logical = row["logical"]
    try:
        portrait = load_portrait(friend, row["source_sha256"])
        images = renderer.render(logical, row["name"], row["faction"], row["grade"], portrait)
        for suffix in ("_1_02", "_1_03"):
            image_check(images[suffix], suffix)
        payload, pixels = pack_card(donor, donor_name, logical, images)
        write(stage / "payload" / row["filename"], payload)
        return row | dict(sha256=sha(payload), pixel_sha256=pixels)
    except (OSError, ValueError, KeyError) as error:
        raise ValueError(f"{logical}: {error}") from error


def stage_table(assets: Path, release: str, stage: Path, rows: list[dict]) -> dict:
    approved = {row["card"]: row for row in rows if row["published_image_key"] != "-"}
    incoming = {row["card"] for row in rows if row["grade"] == 1}
    if len(approved) != TABLE_ROWS or approved.keys() - incoming:
        raise ValueError("expected 23 approved image keys, each paired with a v12 G1")
    source = active_table(assets, release).read_bytes()
    before = character_document(source)["character"]
    pending = {key for key in approved if before[key]["images"] == DUMMY}
    result, edits = rebuild_table(source, list(approved.values()), incoming)
    restored = {key: row["published_image_key"] for key, row in approved.items()}
    if edits != {key: restored[key] for key in pending}:
        raise ValueError("published image key edits differ from the approved list")
    after = character_document(result)["character"]
    if any(after[key]["images"] != image for key, image in restored.items()):
        raise ValueError("supply table readback differs from the 23 approved image keys")
    write(stage / "payload" / TABLE_FILE, result)
    return dict(relative=TABLE_RELATIVE, before_sha256=sha(source), sha256=sha(result),
                restored=restored, changed=len(edits))


def build(args: argparse.Namespace) -> dict:
    if not RELEASE.fullmatch(args.release) or not CARD.fullmatch(args.donor_logical):
        raise ValueError("invalid catalogue release or donor name")
    inputs = [args.friend, args.assets, args.frames, args.cohort, args.donor, args.digit_font, *args.font]
    stage = guard(args.stage, inputs, schema=SCHEMA)
    rows = read_cohort(args.cohort)
    fonts = tuple(args.font)
    for glyph in sorted(set("".join(row["name"] for row in rows))):
        if not glyph.isspace():
            glyph_path(fonts, glyph)
    previous = sha(under(args.assets, f"{args.release}/active.json").read_bytes())
    table = stage_table(args.assets, args.release, stage, rows)
    (stage / "manifest.json").unlink(missing_ok=True)
    with ProcessPoolExecutor(args.workers, initializer=initialize,
                             initargs=(args.friend, stage, args.frames, fonts, args.digit_font,
                                       args.donor, args.donor_logical)) as pool:
        built = []
        for result in pool.map(build_row, rows, chunksize=2):
            built.append(result)
            if len(built) % 50 == 0:
                print(f"{len(built)}/{len(rows)}", flush=True)
    manifest = dict(schema=SCHEMA, release=args.release, active_before_sha256=previous, rows=built, table=table)
    write_json(stage / "manifest.json", manifest)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("friend", "assets", "frames", "cohort", "stage", "donor", "digit-font"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--release", required=True)
    parser.add_argument("--donor-logical", required=True)
    parser.add_argument("--font", type=Path, required=True, action="append")
    parser.add_argument("--workers", type=int, default=4)
    result = build(parser.parse_args())
    print(f"{len(result['rows'])} PC bundles, {len(result['table']['restored'])} restored PC image keys")


if __name__ == "__main__":
    main()
