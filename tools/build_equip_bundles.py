"""Plan, build and verify the Sprint 13 PC equipment media batch offline."""
from __future__ import annotations

import argparse
from collections import Counter
from hashlib import md5
from importlib.metadata import version
import json
import os
from pathlib import Path
import re
import sys

import UnityPy
from PIL import Image, features

from app.assets.legacy_pc import header_info, pack_pc, repack_serialized, request_file, unpack
from tools.build_gacha_skillplates import build_plate, sha
from tools.equip_bundle_art import CARD_SIZE, PLATE_SIZES, TIERS, card, motif, plate
from tools.skillplate_calligraphy import classify
from tools.skillplate_fonts import coverage, font_chain, provenance

MANIFEST = "manifest.json"
ROOT = Path(__file__).resolve().parents[1]
SPEC = {"equip": {"": (CARD_SIZE, 12)},
        "eskillplate": {suffix: (size, 4) for suffix, size in PLATE_SIZES.items()}}
LOGICAL = {"equip": r"equip_[0-9]{5}_01", "eskillplate": r"eskill[0-9]_[0-9]{5}_[0-9]{2}"}
TABLES = {"equip": "equip", "item16": "item16", "item16Message": "message",
          "equipSkill": "equipSkill", "equipSkillMessage": "message"}
TEMPLATE_HASHES = {
    "equip": "0f094c65464bc3aedf8579a59bcbecaf902ae434ad66fdc3413bd6f07fc04678",
    "eskillplate": "d7414262648ca7c73e5a5ccf6fc6e3874a5564e51b491608f61ab2158bd87a57",
}


def route(kind: str, name: str) -> str:
    if kind not in LOGICAL or not re.fullmatch(LOGICAL[kind], name):
        raise ValueError(f"invalid {kind} logical name: {name}")
    return f"bundles/{kind}/{request_file(name)}"


def plan(tables: Path) -> tuple[list[dict], dict[str, str]]:
    source, hashes = {}, {}
    for name, key in TABLES.items():
        data = (tables / f"{name}.json").read_bytes()
        source[name] = json.loads(data.decode("utf-8-sig"))[key]
        hashes[f"{name}.json"] = sha(data)
    items = {row["parameterId"]: row for row in source["item16"].values()
             if row["category"] == "equip"}
    result = []
    for ident, row in sorted(source["equip"].items()):
        logical = f'{row["images"]}_01'
        item = items.get(ident, {})
        message = item.get("nameId", "")
        name = source["item16Message"].get(message, {}).get("tw") or logical
        if logical != ident or row["id"] != ident or row["rarity"] not in TIERS:
            raise ValueError(f"unexpected grade 1 equipment row: {ident}")
        result.append(dict(kind="equip", id=ident, logical=logical, path=route("equip", logical),
                           label=name, label_key=message, rarity=row["rarity"], motif=motif(name, row),
                           label_source="待验证" if name == logical else "bundle:item16/item16Message/tw",
                           art_source="COMPAT"))
    for ident, row in sorted(source["equipSkill"].items()):
        logical = row["images"]
        name = source["equipSkillMessage"][row["name"]]["tw"]
        if not name.strip() or row["id"] != ident:
            raise ValueError(f"invalid equipment skill row: {ident}")
        result.append(dict(kind="eskillplate", id=ident, logical=logical, path=route("eskillplate", logical),
                           label=name, label_key=row["name"], label_source="bundle:equipSkillMessage/tw",
                           palette=classify(row, name)["palette"], art_source="COMPAT"))
    if len({r["path"] for r in result}) != len(result):
        raise ValueError("table rows collide at an equipment bundle URL")
    return result, hashes


def bundle_objects(blob: bytes) -> tuple[dict, str, list, object]:
    outer = header_info(blob)
    if outer["signature"] != "UnityWeb":
        raise ValueError("expected UnityWeb v3")
    _, archive, node = unpack(blob)
    objects = list(UnityPy.load(blob).objects)
    containers = [obj for obj in objects if obj.type.name == "AssetBundle"]
    if len(containers) != 1:
        raise ValueError("expected exactly one AssetBundle object")
    container = containers[0]
    sf = container.assets_file
    if (sf.header.version, sf.header.endian, int(sf.target_platform), sf.version[:2]) != (9, "<", 7, (3, 5)) or sf.externals:
        raise ValueError("expected self-contained Unity 3.5 PC v9 serialization")
    outer["content_archive"] = "CustomAssetBundle-" + md5(node).hexdigest()
    return outer, archive, objects, container


def inspect(blob: bytes, kind: str, logical: str, *, generated: bool = True) -> dict:
    """Independently account for every Unity object, binding and decoded texture."""
    sizes = SPEC[kind]
    outer, archive, objects, container = bundle_objects(blob)
    textures = [obj for obj in objects if obj.type.name == "Texture2D"]
    if len(objects) != 1 + len(sizes) or len(textures) != len(sizes):
        raise ValueError("unexpected objects (Texture2D-only bundle required)")
    tree = container.read_typetree()
    bindings = dict(tree["m_Container"])
    preload = tree["m_PreloadTable"]
    names = {logical + suffix: spec for suffix, spec in sizes.items()}
    null = {"m_FileID": 0, "m_PathID": 0}
    if (len(preload) != len(names) or len(tree["m_Container"]) != len(names)
            or set(bindings) != {name.lower() for name in names}
            or tree["m_MainAsset"] != {"preloadIndex": 0, "preloadSize": 0, "asset": null}):
        raise ValueError("container lookup, main asset or preload count mismatch")
    if generated and archive != outer["content_archive"]:
        raise ValueError("generated archive identity differs from content")
    source = "COMPAT" if generated else "historical COMPAT template"
    proof = [dict(type="AssetBundle", path_id=container.path_id, name=tree["m_Name"], source=source)]
    used = set()
    for obj in textures:
        tex = obj.read_typetree()
        name = tex["m_Name"]
        if name not in names:
            raise ValueError("unexpected Texture2D export name: " + name)
        size, texture_format = names.pop(name)
        image = obj.read().image.convert("RGBA")
        settings = tex["m_TextureSettings"]
        ptr = {"m_FileID": 0, "m_PathID": obj.path_id}
        binding = bindings[name.lower()]
        index = binding["preloadIndex"]
        if (index not in range(len(preload)) or index in used or preload[index] != ptr
                or binding != {"preloadIndex": index, "preloadSize": 1, "asset": ptr}):
            raise ValueError("container or preload pointer mismatch: " + name)
        used.add(index)
        payload_size = size[0] * size[1] * (4 if texture_format == 4 else 1)
        if (image.size != size or (tex["m_Width"], tex["m_Height"]) != size
                or tex["m_TextureFormat"] != texture_format or tex["m_MipMap"]
                or (settings["m_FilterMode"], settings["m_WrapMode"]) != (0, 1)
                or len(tex["image data"]) != payload_size or tex["m_CompleteImageSize"] != payload_size):
            raise ValueError("texture dimensions, format or sampler mismatch: " + name)
        alpha = image.getchannel("A")
        box = alpha.getbbox()
        if box is None or all(a == b for a, b in image.convert("RGB").getextrema()):
            raise ValueError("empty or flat texture: " + name)
        if kind == "eskillplate":
            scale = size[0] // 256
            if not (box[0] >= 12 * scale and box[2] <= size[0] - 12 * scale
                    and box[1] >= 3 * scale and box[3] <= size[1] - 3 * scale):
                raise ValueError("nameplate texture crosses safe margins: " + name)
            flipped = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
            if flipped != bytes(tex["image data"]):
                raise ValueError("RGBA texture orientation or payload mismatch: " + name)
        proof.append(dict(type="Texture2D", path_id=obj.path_id, name=name, lookup=name.lower(),
                          preload_index=index, size=list(size), format=texture_format, mipmap=False,
                          filter="Point", wrap="Clamp", alpha_bbox=list(box), pixel_sha256=sha(image.tobytes()),
                          source=source))
    return dict(archive=archive, engine=outer["engine_version"], platform=7, serialized_version=9,
                objects=sorted(proof, key=lambda obj: obj["path_id"]))


def build_equip(template: bytes, logical: str, image: Image.Image) -> bytes:
    import etcpak

    header, _, raw = unpack(template)
    _, _, objects, bundle = bundle_objects(template)
    texture, = (obj for obj in objects if obj.type.name == "Texture2D")
    tree = texture.read_typetree()
    rgba = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
    pixels = etcpak.compress_bc3(rgba, *image.size)
    tree.update(m_Name=logical, m_CompleteImageSize=len(pixels))
    tree["image data"] = pixels
    container = bundle.read_typetree()
    (_, binding), = container["m_Container"]
    container["m_Container"] = [(logical.lower(), binding)]
    node = repack_serialized(raw, bundle.assets_file, {
        texture.path_id: texture.save_typetree(tree),
        bundle.path_id: bundle.save_typetree(container),
    })
    return pack_pc(header, "CustomAssetBundle-" + md5(node).hexdigest(), node)


def overlap(left: Path, right: Path) -> bool:
    return left.is_relative_to(right) or right.is_relative_to(left)


def protected_path(root: Path, relative: str) -> Path:
    """Reject indirection in each component, including Windows junctions."""
    if not re.fullmatch(r"bundles/(?:equip|eskillplate)/[a-f0-9]{32}\.unity3d", relative):
        raise ValueError("unsafe equipment bundle path")
    path = root
    for component in relative.split("/"):
        path = path / component
        if path.is_symlink() or path.resolve() != path:
            raise ValueError("redirected equipment bundle path: " + relative)
    return path


def build(tables: Path, existing: list[Path], templates: dict[str, Path],
          fonts: list[Path], font_dir: Path, out: Path) -> dict:
    if os.path.lexists(out):
        raise ValueError("output directory already exists")
    out = out.resolve()
    existing = [path.resolve(strict=True) for path in existing]
    if any(not path.is_dir() for path in existing):
        raise ValueError("existing locations must be PC asset roots")
    protected = [ROOT, tables, font_dir, *existing, *templates.values(), *fonts]
    if any(overlap(out, path.resolve()) for path in protected):
        raise ValueError("output must be a new offline directory outside all inputs and the repository")
    table_rows, table_hashes = plan(tables)
    template_proof, blobs = {}, {}
    for kind, template in templates.items():
        data = template.read_bytes()
        if sha(data) != TEMPLATE_HASHES[kind]:
            raise ValueError("known PC template checksum differs: " + kind)
        logical = "equip_00001_01" if kind == "equip" else "skill1_09014_01"
        template_proof[kind] = dict(sha256=sha(data), source="historical COMPAT", logical=logical,
                                    structure=inspect(data, kind, logical, generated=False))
        blobs[kind] = data
    font_proof = provenance(fonts, font_dir)
    glyphs = coverage([row["label"] for row in table_rows], fonts)
    glyphs["labels"] = glyphs.pop("skill_names")
    inputs = dict(tables=table_hashes, templates=template_proof, brush=font_proof,
                  font_chain=[dict(file=p.name, sha256=sha(p.read_bytes())) for p in fonts],
                  toolchain=dict(python=sys.version.split()[0],
                                 freetype=features.version("freetype2"),
                                 **{p: version(p) for p in ("Pillow", "UnityPy", "etcpak")}),
                  glyphs=glyphs)
    out.mkdir(parents=True)
    packages, preserved = [], []
    seen_archive = set()
    for row in table_rows:
        kind, logical, name = row["kind"], row["logical"], row["label"]
        stock = [path for root in existing if os.path.lexists(path := protected_path(root, row["path"]))]
        if stock:
            preserved.append(dict(kind=kind, logical=logical, path=row["path"],
                                  sha256=sorted({sha(p.read_bytes()) for p in stock})))
            continue
        if kind == "equip":
            image = card(name, logical, row["rarity"], row["motif"], fonts)
            payload = build_equip(blobs[kind], logical, image)
        else:
            rendered = {suffix: plate(name, suffix, fonts, row["palette"]) for suffix in PLATE_SIZES}
            payload = build_plate(blobs[kind], logical, rendered)
        structure = inspect(payload, kind, logical)
        if structure["archive"] in seen_archive:
            raise ValueError("duplicate packed archive: " + structure["archive"])
        seen_archive.add(structure["archive"])
        path = out / row["path"]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as stream:
            stream.write(payload)
        packages.append(dict(row, source="COMPAT", bytes=len(payload), sha256=sha(payload), structure=structure))
    manifest = dict(schema=1, inputs=inputs, preserved=preserved, packages=packages)
    (out / MANIFEST).write_text(encode_manifest(manifest), encoding="utf-8", newline="\n")
    return summary(manifest)


def encode_manifest(manifest: dict) -> str:
    header = json.dumps({key: manifest[key] for key in ("schema", "inputs", "preserved")},
                        ensure_ascii=False, indent=2)
    packages = ",\n".join("    " + json.dumps(row, ensure_ascii=False) for row in manifest["packages"])
    return header[:-2] + ',\n  "packages": [\n' + packages + "\n  ]\n}\n"


def summary(manifest: dict) -> dict:
    packages = manifest["packages"]
    return dict(counts=dict(Counter(row["kind"] for row in packages)),
                objects=sum(len(row["structure"]["objects"]) for row in packages),
                bytes=sum(row["bytes"] for row in packages), preserved=len(manifest["preserved"]))


def read_manifest(delivery: Path, expected: Path | None = None) -> dict:
    data = (delivery / MANIFEST).read_bytes()
    manifest = json.loads(data)
    if expected is not None and manifest != json.loads(expected.read_bytes()):
        raise ValueError("delivery differs from the reviewed manifest")
    if manifest["schema"] != 1 or not manifest["packages"]:
        raise ValueError("unsupported or empty delivery manifest")
    seen = set()
    for row in [*manifest["packages"], *manifest["preserved"]]:
        if row["path"] != route(row["kind"], row["logical"]) or row["path"] in seen:
            raise ValueError("invalid or duplicate request path")
        seen.add(row["path"])
    return manifest


def verify(delivery: Path, expected: Path | None = None, *, asset_root: Path | None = None) -> dict:
    delivery = delivery.resolve(strict=True)
    manifest = read_manifest(delivery, expected)
    source = asset_root.resolve(strict=True) if asset_root else delivery
    seen, archives = set(), set()
    for row in manifest["packages"]:
        path = protected_path(source, row["path"])
        data = path.read_bytes()
        if len(data) != row["bytes"] or sha(data) != row["sha256"]:
            raise ValueError("bundle SHA-256 or length mismatch: " + row["path"])
        proof = inspect(data, row["kind"], row["logical"])
        if (row["source"] != "COMPAT" or row["art_source"] != "COMPAT"
                or row["structure"] != proof or proof["archive"] in archives):
            raise ValueError("Unity structure or object provenance mismatch: " + row["path"])
        seen.add(row["path"])
        archives.add(proof["archive"])
    if asset_root is None:
        paths = {path.relative_to(delivery).as_posix() for path in (delivery / "bundles").rglob("*.unity3d")}
        if paths != seen:
            raise ValueError("unlisted files in offline delivery")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    make = commands.add_parser("build")
    for arg in ("tables", "equip-template", "skill-template", "font-dir", "out"):
        make.add_argument("--" + arg, type=Path, required=True)
    make.add_argument("--existing", type=Path, action="append", required=True)
    make.add_argument("--fallback-font", type=Path, action="append")
    check = commands.add_parser("verify")
    check.add_argument("delivery", type=Path)
    check.add_argument("--expected", type=Path)
    check.add_argument("--asset-root", type=Path)
    args = parser.parse_args()
    if args.command == "build":
        fonts = font_chain(args.font_dir, args.fallback_font)
        result = build(args.tables, args.existing, {"equip": args.equip_template, "eskillplate": args.skill_template},
                       fonts, args.font_dir, args.out)
    else:
        result = summary(verify(args.delivery, args.expected, asset_root=args.asset_root))
    print(json.dumps(result))


if __name__ == "__main__":
    main()
