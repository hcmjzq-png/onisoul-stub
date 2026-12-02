"""Build and verify the S12.2 PC tactic texture bundles offline."""
from __future__ import annotations

import argparse
import csv
from dataclasses import dataclass
from hashlib import sha256
from io import BytesIO, StringIO
import json
from pathlib import Path
import re

import UnityPy
from PIL import Image, ImageDraw, ImageFont

from app.assets.legacy_pc import header_info, pack_pc, rebuild_v9_objects, request_file, unpack
from tools.optimize_pc_media import encode_bc3, qa_passes, visual_metrics


MAPPING = Path(__file__).resolve().parents[1] / "docs/analysis/tactic-bundles-map-20261202.tsv"
MANIFEST = "tactic-compat.json"
SIZE = (128, 256)
SLOT = (0, 0, 120, 160)
ART_BOUNDS = (SLOT[0] + 4, SLOT[1] + 4, SLOT[2] - 4, SLOT[3] - 4)
DONOR_TEXTURE = "item04_0200087_91"
DONOR_SHA = "bbd62574300789e7fe63f7832f1f611cfede0c6c5f26814e55f7f6c6ce9c53bb"
IMAGE_KEY = re.compile(r"card1_[0-9]{5}")
PALETTE = {
    "attack": ("#e18679", "ATK"),
    "defense": ("#83bedc", "DEF"),
    "intelligence": ("#b8a6e7", "INT"),
    "situation": ("#edc486", "COND"),
    "etc": ("#9bd7b5", "ETC"),
}
TARGETS = {"self": "SELF", "friends": "TEAM", "rival": "RIVAL", "none": ""}
COLUMNS = ("id", "images", "category", "name_key", "cbtimages", "bundle", "texture")


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def texture_name(images: str) -> str:
    if not IMAGE_KEY.fullmatch(images):
        raise ValueError(f"invalid tactic image key: {images}")
    return images + "_01"


def bundle_name(images: str) -> str:
    texture_name(images)
    return request_file(images)


def mapping_rows(tables: Path) -> list[dict[str, str]]:
    table = json.loads((tables / "tactics.json").read_text("utf-8-sig"))["tactics"]
    rows = []
    for key, row in sorted(table.items()):
        images = row["images"]
        if key != row["id"] or not re.fullmatch(r"card[0-9]_[0-9]{5}_[0-9]{2}", key):
            raise ValueError(f"invalid tactic record: {key}")
        rows.append(dict(zip(COLUMNS, (key, images, row["category"], row["name"], row["cbtimages"],
                                       f"bundles/card/{bundle_name(images)}", texture_name(images)))))
    return rows


def mapping_text(rows: list[dict[str, str]]) -> str:
    stream = StringIO()
    writer = csv.DictWriter(stream, COLUMNS, delimiter="\t", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return stream.getvalue()


@dataclass(frozen=True)
class Card:
    images: str
    title: str
    category: str
    target: str
    records: int


def load_cards(tables: Path) -> list[Card]:
    rows = mapping_rows(tables)
    if mapping_text(rows) != MAPPING.read_text("utf-8"):
        raise ValueError("tactics.json differs from the 595-record delivery mapping")
    raw = json.loads((tables / "tactics.json").read_text("utf-8-sig"))["tactics"]
    messages = json.loads((tables / "item03Message.json").read_text("utf-8-sig"))["message"]
    groups: dict[str, list[dict[str, str]]] = {}
    for row in rows:
        groups.setdefault(row["images"], []).append(row)
    cards = []
    for images, members in sorted(groups.items()):
        primary, = [row for row in members if row["id"] == texture_name(images)]
        translation = messages[primary["name_key"]]
        title = (translation.get("tw") or translation.get("jp") or "").strip()
        if not title or any(ord(char) < 32 for char in title):
            raise ValueError(f"invalid localized label: {images}")
        category, target = primary["category"], raw[primary["id"]]["effect1Target"]
        if category not in PALETTE or target not in TARGETS:
            raise ValueError(f"unknown display category or effect target: {images}")
        cards.append(Card(images, title, category, target, len(members)))
    return cards


def render(card: Card, font_bytes: bytes, font_index: int) -> Image.Image:
    """Draw new COMPAT art in the deck prefab's top-left sampling rectangle."""
    accent, category = PALETTE[card.category]
    art = Image.new("RGBA", SIZE)
    pen = ImageDraw.Draw(art)
    left, top, right, bottom = ART_BOUNDS
    pen.rounded_rectangle((left, top, right - 1, bottom - 1), radius=11, fill="#17232e", outline=accent, width=2)
    pen.line((17, 27, 102, 27), fill=accent)
    pen.text((60, 17), category, anchor="mm", fill=accent)

    # A team-slot symbol. The marked group/side conveys the table's effect target.
    points = [(32, 51), (46, 64), (60, 77), (74, 64), (88, 51)]
    pen.line(points, fill="#5c6f80", width=2)
    for i, (x, y) in enumerate(points):
        selected = card.target == "friends" or (card.target == "self" and i == 2)
        pen.ellipse((x - 4, y - 4, x + 4, y + 4), outline=accent, fill=accent if selected else "#17232e")
    if card.target == "rival":
        pen.polygon([(60, 39), (66, 45), (60, 51), (54, 45)], fill=accent)
    pen.text((60, 93), TARGETS[card.target], anchor="mm", fill=accent)

    pen.rectangle((10, 104, 109, 131), fill="#253544")
    for size in range(22, 9, -1):
        font = ImageFont.truetype(BytesIO(font_bytes), size, index=font_index, layout_engine=ImageFont.Layout.BASIC)
        left, top, right, bottom = font.getbbox(card.title)
        if right - left <= 96 and bottom - top <= 25:
            break
    else:
        raise ValueError(f"title does not fit: {card.images}")
    missing = font.getmask("\U0010ffff")
    for char in set(card.title):
        glyph = font.getmask(char)
        if glyph.size == missing.size and bytes(glyph) == bytes(missing):
            raise ValueError(f"font lacks U+{ord(char):04X} for {card.images}")
    pen.text((60 - (left + right) // 2, 118 - (top + bottom) // 2), card.title, font=font, fill="#f7f2e8")
    pen.text((15, 142), "COMPAT", fill=accent, anchor="lm")
    return art


def read_objects(blob: bytes) -> tuple[bytes, str, bytes, dict]:
    info = header_info(blob)
    if (info["signature"], info["engine_version"], info["player_version"]) != ("UnityWeb", "3.5.6f4", "3.x.x"):
        raise ValueError("expected PC UnityWeb v3 / 3.5.6f4")
    header, archive, node = unpack(blob)
    objects = {obj.path_id: obj for obj in UnityPy.load(blob).objects}
    if not objects:
        raise ValueError("empty Unity bundle")
    sf = next(iter(objects.values())).assets_file
    if (sf.header.version, sf.header.endian, int(sf.target_platform), sf.version) != (9, "<", 7, (3, 5, 6, 4)):
        raise ValueError("expected PC WebPlayerStreamed serialized file v9")
    if sf.externals or any(obj.assets_file is not sf for obj in objects.values()):
        raise ValueError("expected standalone PC objects")
    return header, archive, node, objects


def asset_tree(name: str) -> dict:
    ptr = {"m_FileID": 0, "m_PathID": 3}
    return {
        "m_Name": "COMPAT",
        "m_PreloadTable": [ptr],
        "m_Container": [(name, {"preloadIndex": 0, "preloadSize": 1, "asset": ptr})],
        "m_MainAsset": {"preloadIndex": 0, "preloadSize": 0, "asset": {"m_FileID": 0, "m_PathID": 0}},
        "m_ScriptCompatibility": [],
        "m_ClassCompatibility": [],
    }


def texture_fields(name: str) -> dict:
    width, height = SIZE
    return {
        "m_Name": name, "m_Width": width, "m_Height": height,
        "m_CompleteImageSize": width * height, "m_TextureFormat": 12, "m_MipMap": False,
        "m_IsReadable": False, "m_ReadAllowed": True, "m_ImageCount": 1, "m_TextureDimension": 2,
        "m_TextureSettings": {"m_FilterMode": 0, "m_Aniso": 1, "m_MipBias": 0.0, "m_WrapMode": 0},
        "m_LightmapFormat": 0, "m_ColorSpace": 1,
    }


class BundleWriter:
    def __init__(self, donor: bytes) -> None:
        if digest(donor) != DONOR_SHA:
            raise ValueError("original PC item donor SHA-256 differs")
        self.header, _, self.node, self.objects = read_objects(donor)
        if self.objects[3].read_typetree()["m_Name"] != DONOR_TEXTURE:
            raise ValueError("PC item donor texture missing")

    def build(self, images: str, art: Image.Image) -> bytes:
        name = texture_name(images)
        texture = texture_fields(name)
        texture["image data"] = encode_bc3(art)
        bundle_obj, texture_obj = self.objects[1], self.objects[3]
        replacements = {
            1: bundle_obj.save_typetree(asset_tree(name)),
            3: texture_obj.save_typetree(texture),
        }
        node = rebuild_v9_objects(self.node, bundle_obj.assets_file, self.objects,
                                  replacements, additions={}, keep={1, 3})
        return pack_pc(self.header, archive_name(images), node)


def archive_name(images: str) -> str:
    return "CustomAssetBundle-" + bundle_name(images).removesuffix(".unity3d")


def validate_pixels(blob: bytes, images: str, source: Image.Image) -> dict:
    _, archive, _, objects = read_objects(blob)
    name = texture_name(images)
    if archive != archive_name(images) or {i: o.type.name for i, o in objects.items()} != {
        1: "AssetBundle", 3: "Texture2D"
    }:
        raise ValueError(f"{images}: archive or objects differ")
    if objects[1].read_typetree() != asset_tree(name):
        raise ValueError(f"{images}: container key or preload closure differs")
    fields = objects[3].read_typetree()
    data = fields.pop("image data")
    if fields != texture_fields(name) or len(data) != SIZE[0] * SIZE[1]:
        raise ValueError(f"{images}: texture format/settings differ")
    decoded = objects[3].read().image
    for art in (source, decoded):
        if art.mode != "RGBA" or art.size != SIZE or art.getchannel("A").getbbox() != ART_BOUNDS:
            raise ValueError(f"{images}: pixels outside the card layout or missing artwork")
    metrics = visual_metrics(source, decoded)
    if not qa_passes(metrics, max_alpha=0):
        raise ValueError(f"{images}: BC3 pixel readback differs: {metrics}")
    return {
        "sha256": digest(blob), "source_rgba_sha256": digest(source.tobytes()),
        "pixel_sha256": digest(decoded.tobytes()), "metrics": metrics,
    }


def entries(root: Path, filename: str) -> tuple[Path, ...]:
    """Canonical and cache-compatible placements for the same request."""
    return (root / "card" / filename, root / filename,
            root / "card" / ("card__" + filename), root / ("card__" + filename))


def occupied(path: Path) -> bool:
    # Include dangling symlinks and non-files when deciding where we can write.
    return path.exists() or path.is_symlink()


def build_delivery(tables: Path, donor: Path, font: Path, font_index: int,
                   output: Path, existing_roots: list[Path]) -> dict:
    cards = load_cards(tables)
    font_bytes = font.read_bytes()
    writer = BundleWriter(donor.read_bytes())
    if any(output.resolve().is_relative_to(root.resolve()) for root in existing_roots):
        raise ValueError("offline output overlaps a protected bundle/cache root")
    output.mkdir(parents=True)  # create-only, even if an earlier build was incomplete
    target = output / "bundles" / "card"
    target.mkdir(parents=True)
    sources = output / "source"
    sources.mkdir()
    generated, preserved = {}, []
    for card in cards:
        filename = bundle_name(card.images)
        if any(occupied(p) for root in existing_roots for p in entries(root, filename)):
            preserved.append(card.images)
            continue
        art = render(card, font_bytes, font_index)
        blob = writer.build(card.images, art)
        proof = validate_pixels(blob, card.images, art)
        (target / filename).write_bytes(blob)
        art.save(sources / (card.images + ".png"))
        generated[card.images] = {"provenance": "COMPAT", "records": card.records, **proof}
    manifest = {
        "schema": 1, "provenance": "COMPAT", "donor_sha256": DONOR_SHA,
        "font_sha256": digest(font_bytes), "font_index": font_index,
        "mapping_sha256": digest(mapping_text(mapping_rows(tables)).encode("utf-8")),
        "generated": generated, "preserved": preserved,
    }
    (output / MANIFEST).write_bytes((json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8"))
    return manifest


def verify_delivery(output: Path) -> dict[str, str]:
    manifest = json.loads((output / MANIFEST).read_bytes())
    rows = list(csv.DictReader(StringIO(MAPPING.read_text("utf-8")), delimiter="\t"))
    counts: dict[str, int] = {}
    for row in rows:
        images = row["images"]
        counts[images] = counts.get(images, 0) + 1
    generated, preserved = manifest["generated"], manifest["preserved"]
    if (manifest["schema"] != 1 or manifest["provenance"] != "COMPAT"
            or manifest["donor_sha256"] != DONOR_SHA
            or manifest["mapping_sha256"] != digest(MAPPING.read_text("utf-8").encode("utf-8"))
            or len(preserved) != len(set(preserved)) or generated.keys() & set(preserved)
            or generated.keys() | set(preserved) != counts.keys()):
        raise ValueError("delivery manifest does not partition the tactic mapping")
    checked = {}
    target = output / "bundles" / "card"
    sources = output / "source"
    if ({p.name for p in target.iterdir()} != {bundle_name(images) for images in generated}
            or {p.name for p in sources.iterdir()} != {images + ".png" for images in generated}):
        raise ValueError("delivery contents differ from the manifest")
    for images, record in sorted(generated.items()):
        filename = bundle_name(images)
        with Image.open(sources / (images + ".png")) as source:
            proof = validate_pixels((target / filename).read_bytes(), images, source)
        if record != {"provenance": "COMPAT", "records": counts[images], **proof}:
            raise ValueError(f"{images}: manifest differs from bundle or PNG readback")
        checked[filename] = proof["sha256"]
    return checked


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    build = commands.add_parser("build")
    for arg in ("tables", "donor", "font", "output"):
        build.add_argument("--" + arg, type=Path, required=True)
    build.add_argument("--font-index", type=int, default=0)
    build.add_argument("--existing-root", type=Path, action="append", required=True)
    verify = commands.add_parser("verify")
    verify.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.command == "build":
        result = build_delivery(args.tables, args.donor, args.font, args.font_index, args.output, args.existing_root)
        rows = result["generated"].values()
        print(f"COMPAT {len(rows)} bundles / {sum(row['records'] for row in rows)} records; "
              f"preserved {len(result['preserved'])} existing paths")
    else:
        print(f"COMPAT {len(verify_delivery(args.output))} bundles verified")


if __name__ == "__main__":
    main()
