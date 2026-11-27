"""Native PC skillplate primitives and historical PR #150 delivery readback.

V1 generation is retired: its existence-based provenance mislabelled three
local-test placeholders. Use tools.build_skillplates_v2 for new deliveries.
Requires requirements-media.txt for rebuilding/readback, not table planning.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

MANIFEST = "gacha-fix-manifest.json"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def request_hash(images: str) -> str:
    # SkillTableAccessor.getAssetName: images.ToLower(), UTF-16LE, MD5.
    return hashlib.md5(images.lower().encode("utf-16le")).hexdigest()


def table(root: Path, name: str) -> dict:
    return json.loads((root / (name + ".json")).read_text("utf-8-sig"))[
        "message" if name == "skillMessage" else name]


def candidates(tables: Path) -> list[dict]:
    skills, messages = table(tables, "skill"), table(tables, "skillMessage")
    selected: dict[str, list[int]] = {}
    for grade in (2, 4, 6):
        for row in table(tables, f"skillRefreshG{grade}").values():
            selected.setdefault(row["id"], []).append(grade)
    result, paths = [], set()
    for ident, grades in sorted(selected.items()):
        row = skills[ident]
        images = row["images"]
        name = messages[row["name"]]["tw"]
        if not re.fullmatch(r"[a-zA-Z0-9_]+", images) or not name.strip():
            raise ValueError("invalid original skill image/name: " + ident)
        path = "bundles/skillplate/" + request_hash(images) + ".unity3d"
        if path in paths:
            raise ValueError("ambiguous shared skillplate: " + images)
        paths.add(path)
        result.append(dict(id=ident, images=images, name=name, grades=sorted(set(grades)), path=path,
                           name_source="bundle:skillMessage/message/tw", field_source="bundle"))
    return result


def failed_requests(logs: list[Path]) -> dict:
    hashes, requests = set(), 0
    for log in logs:
        for line in log.read_text("utf-8", errors="replace").splitlines():
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                if not re.search(r'\b404\b|Not Found', line):
                    continue
                path = line
            else:
                if record.get("status") != 404:
                    continue
                path = record.get("path", "")
            if match := re.search(r'skillplate/([0-9a-f]{32})\.unity3d', path):
                hashes.add(match[1])
                requests += 1
    return dict(failed_request_hashes=sorted(hashes), failed_request_count=requests)


def render_name(name: str, size: tuple[int, int], font: Path):
    from tools.skillplate_calligraphy import render
    return render(name, size, [font])


def validate_plate(blob: bytes, images: str) -> dict:
    import UnityPy

    objects = list(UnityPy.load(blob).objects)
    containers = [o for o in objects if o.type.name == "AssetBundle"]
    textures = [o for o in objects if o.type.name == "Texture2D"]
    if len(containers) != 1 or len(textures) != 2 or len(objects) != 3:
        raise ValueError("expected native AssetBundle + two textures")
    sf = textures[0].assets_file
    if sf.header.endian != "<" or int(sf.target_platform) != 7 or sf.externals or sf.version[:2] != (3, 5):
        raise ValueError("expected self-contained PC Unity 3.5 skillplate")
    container = containers[0].read_typetree()
    entries = dict(container["m_Container"])
    if len(container["m_Container"]) != 2 or set(entries) != {images.lower()+"_s", images.lower()+"_l"}:
        raise ValueError("client LoadAsset container names differ")
    proof = {}
    for obj in textures:
        item = obj.read()
        name = item.m_Name
        if name not in {images+"_S", images+"_L"} or name in proof:
            raise ValueError("client Texture2D name differs")
        entry = entries[name.lower()]
        preload = container["m_PreloadTable"][entry["preloadIndex"]:entry["preloadIndex"]+entry["preloadSize"]]
        ptr = {"m_FileID": 0, "m_PathID": obj.path_id}
        if entry["asset"] != ptr or preload != [ptr]:
            raise ValueError("invalid native container/preload pointer")
        pixels = item.image.convert("RGBA")
        expected = (256, 64) if name.endswith("_S") else (512, 128)
        visible = sum(pixels.getchannel("A").histogram()[1:])
        if pixels.size != expected or visible < expected[0]*expected[1]*.05:
            raise ValueError("empty or incorrectly sized skillplate")
        if all(a == b for a, b in pixels.convert("RGB").getextrema()):
            raise ValueError("flat skillplate")
        proof[name] = dict(size=list(pixels.size), visible_pixels=visible, pixel_sha256=sha(pixels.tobytes()))
    if set(proof) != {images+"_S", images+"_L"}:
        raise ValueError("missing client texture")
    return dict(pc_platform=7, objects=proof, structural_readback=True)


def build_plate(template: bytes, images: str, rendered: dict) -> bytes:
    import UnityPy
    from PIL import Image
    from tools.port_legacy_media import unpack_pc, pack_pc, repack_serialized

    objects = list(UnityPy.load(template).objects)
    original_name = next(o.read().m_Name[:-2] for o in objects if o.type.name == "Texture2D")
    validate_plate(template, original_name)
    header, _, raw = unpack_pc(template)
    replacements, rename = {}, {}
    for obj in objects:
        if obj.type.name != "Texture2D":
            continue
        tree = obj.read_typetree()
        suffix = tree["m_Name"][-2:]
        image = rendered[suffix]
        pixels = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
        tree.update(m_Name=images+suffix, m_Width=image.width, m_Height=image.height,
                    m_TextureFormat=4, m_MipMap=False, m_CompleteImageSize=len(pixels))
        tree["image data"] = pixels
        tree["m_TextureSettings"].update(m_FilterMode=0, m_WrapMode=1)
        # Container/preload structure stays intact; enforce native Point/Clamp.
        replacements[obj.path_id] = obj.save_typetree(tree)
        rename[obj.path_id] = (images+suffix).lower()
    container, = [o for o in objects if o.type.name == "AssetBundle"]
    tree = deepcopy(container.read_typetree())
    tree["m_Container"] = [(rename[v["asset"]["m_PathID"]], v) for _, v in tree["m_Container"]]
    replacements[container.path_id] = container.save_typetree(tree)
    node = repack_serialized(raw, container.assets_file, replacements)
    return pack_pc(header, "CustomAssetBundle-" + hashlib.md5(node).hexdigest(), node)


def validate_delivery(root: Path) -> dict:
    """Historical v1 byte integrity only; preserved labels are not authenticity.

    PR #150's three original_preserved labels were false local-test provenance.
    New 501-package deliveries use verify_skillplates_v2 and zero originals.
    """
    manifest = json.loads((root / MANIFEST).read_text("utf-8"))
    seen, generated, original = set(), 0, 0
    for row in manifest["skillplates"]:
        expected = "bundles/skillplate/" + request_hash(row["images"]) + ".unity3d"
        if row["path"] != expected or expected in seen:
            raise ValueError("skillplate request hash/path mismatch")
        seen.add(expected)
        blob = (root / expected).read_bytes()
        if sha(blob) != row["sha256"] or validate_plate(blob, row["images"]) != row["validation"]:
            raise ValueError("skillplate delivery changed: " + row["id"])
        if row["source"] == "compat_generated":
            generated += 1
            for suffix, proof in row["rendering"].items():
                if (not proof["glyphs_verified"] or proof["text"] != row["name"]
                        or proof["pixel_sha256"] != row["validation"]["objects"][row["images"]+suffix]["pixel_sha256"]):
                    raise ValueError("readable text pixel proof differs")
        elif row["source"] == "original_preserved":
            original += 1
        else:
            raise ValueError("unlabelled skillplate provenance")
    if set(manifest["failed_request_hashes"]) - {Path(p).stem for p in seen}:
        raise ValueError("a reported 404 is outside the delivered candidate union")
    return dict(total=len(seen), generated=generated, original_preserved=original,
                failed_requests_covered=len(manifest["failed_request_hashes"]), findings=0)


def build(tables: Path, existing: Path, template: Path, font: Path, out: Path, failed_logs: list[Path]) -> dict:
    # Historical verification remains available for PR #150 receipts. Never
    # create another v1 manifest that calls "file exists" original provenance.
    raise ValueError("v1 generation retired; use tools.build_skillplates_v2 with --previous-delivery for audited preimages")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path)
    for arg in ("tables", "existing", "template", "font", "out"):
        parser.add_argument("--"+arg, type=Path)
    parser.add_argument("--failed-log", type=Path, action="append", default=[])
    args = parser.parse_args()
    if args.verify:
        result = validate_delivery(args.verify)
    else:
        if any(getattr(args, k) is None for k in ("tables", "existing", "template", "font", "out")):
            parser.error("building requires --tables --existing --template --font --out")
        result = build(args.tables, args.existing, args.template, args.font, args.out, args.failed_log)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
