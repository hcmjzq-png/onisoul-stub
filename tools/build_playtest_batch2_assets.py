"""Assemble Item 65 PC media from checked local archives. Writes only offline output."""
from __future__ import annotations

import argparse
import csv
import hashlib
from io import BytesIO
import json
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_gacha_raid_media_assets import load_source, scan_sources, validate_output
from tools.build_quest_collection_icons import asset_id, build as rebuild_textures, table
from tools.port_legacy_media import ogg_frames, pack_pc, unpack_pc
from tools.repair_unityweb_lzma import layout

VOICE = "vse014_2_010201"
SILENCE = "vse000_0_000000_00_01"
VOICE_TEMPLATE = "vse016_2_010201"
CONVERSION_REPORT = Path(__file__).resolve().parents[1] / "docs/analysis/full-media-20261115/media.tsv"
MISSION_TEMPLATES = {
    **dict.fromkeys((3, 4, 5, 6, 7, 22, 28, 30, 31, 32, 33, 34, 35, 36, 37, 38), 29),
    15: 2, 17: 20, 19: 2, 25: 2,
}
REQUIRED_ITEMS = ("item02_0000298", "item11_0001501", "item04_0200081")
PORTRAITS = {"cch1_00445_01_3_01": "chara1_00445_01_3_01", "cch2_00298_01_3_01": "chara2_00298_01_3_01"}
BACKGROUNDS = tuple(f"pbg_0012_{i:02}" for i in range(5, 13))


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def relative(group: str, name: str) -> str:
    return f"{group}/{asset_id(name)}.unity3d"


def missions(tables: Path) -> dict[str, list[str]]:
    icons = {}
    for key, row in table(tables, "politicMission").items():
        name = row["iconFileName"]
        if name != "none" and row["bootCheckFunc"] != "disable":
            icons.setdefault(name, []).append(key)
    return icons


def wanted(tables: Path) -> set[str]:
    names = set(missions(tables)) | set(PORTRAITS) | set(PORTRAITS.values()) | set(BACKGROUNDS)
    return names | {name + suffix for name in REQUIRED_ITEMS for suffix in ("", "_01", "_91")}


def pc_objects(blob: bytes, kind: str, *, legacy_voice_template: bool = False) -> tuple:
    import UnityPy

    if legacy_voice_template:
        # Original Unity streams without EOS can expose an extra byte when
        # read past the declared output size. Read only their native table.
        offset, _, _ = layout(blob)
        if struct.unpack_from(">I", blob, 9)[0] != 3:
            raise ValueError("voice template must be original PC UnityWeb v3")
        header = blob[:offset]
    else:
        header, _, node = unpack_pc(blob)
    env = UnityPy.load(blob)
    objects = list(env.objects)
    index, = [obj for obj in objects if obj.type.name == "AssetBundle"]
    if legacy_voice_template:
        node = bytes(index.assets_file.reader.bytes)
    media = {name: ref.get_obj() for name, ref in env.container.items()}
    if (not media or any(obj.type.name != kind for obj in media.values())
            or {obj.path_id for obj in objects} != {index.path_id, *(obj.path_id for obj in media.values())}
            or any(int(obj.platform) != 7 for obj in objects) or index.assets_file.externals
            or any(name != obj.read().m_Name for name, obj in media.items())):
        raise ValueError(f"expected standalone PC {kind} bundle")
    return header, node, index, media


def compact_objects(raw: bytes, serialized, replacements: dict[int, bytes]) -> bytes:
    """Keep native v9 type trees and only the retained PC audio object rows."""
    if serialized.big_id_enabled or serialized.header.version != 9 or serialized.header.endian != "<":
        raise ValueError("unexpected serialized object table layout")
    rows = sorted(serialized.objects.values(), key=lambda obj: obj.byte_start_offset[0])
    offsets = [obj.byte_start_offset[0] - obj.byte_base_offset - 4 for obj in rows]
    table_start, table_end = offsets[0] - 4, offsets[-1] + 20
    metadata_end = 20 + struct.unpack_from(">I", raw)[0]
    if (offsets != list(range(table_start + 4, table_end, 20))
            or struct.unpack_from("<I", raw, table_start)[0] != len(rows)
            or not 20 <= table_start < table_end <= metadata_end <= serialized.header.data_offset
            or not replacements.keys() <= serialized.objects.keys()):
        raise ValueError("invalid PC voice template table")
    metadata = bytearray(raw[20:table_start] + struct.pack("<I", len(replacements)))
    data = bytearray()
    for obj, position in zip(rows, offsets):
        if obj.path_id not in replacements:
            continue
        payload = replacements[obj.path_id]
        data.extend(bytes(-len(data) % 8))
        metadata.extend(struct.pack("<iII", obj.path_id, len(data), len(payload)) + raw[position + 12:position + 20])
        data.extend(payload)
    metadata.extend(raw[table_end:metadata_end])
    offset = (20 + len(metadata) + 15) & ~15
    header = bytearray(raw[:20])
    struct.pack_into(">4I", header, 0, len(metadata), offset + len(data), 9, offset)
    return (bytes(header) + bytes(metadata)).ljust(offset, b"\0") + bytes(data)


def pack_voice(bundles: Path, ps3: Path, tables: Path) -> tuple[bytes, dict]:
    import UnityPy

    group_path = ps3 / relative("vse", VOICE)
    silence_path = ps3 / relative("vse", SILENCE)
    source = UnityPy.load(group_path.read_bytes()).container
    silence = UnityPy.load(silence_path.read_bytes()).container
    row = table(tables, "navigatorVoice")[VOICE]
    expected = {name for names in row.values() if isinstance(names, list) for name in names}
    if set(source) != expected - {SILENCE} or set(silence) != {SILENCE}:
        raise ValueError("PS3 original voice lookup names do not match the PC navigator table")
    originals = {**source, **silence}
    voice_template = (bundles / relative("vse", VOICE_TEMPLATE)).read_bytes()
    header, raw, index, slots = pc_objects(voice_template, "AudioClip", legacy_voice_template=True)
    if len(slots) < len(expected):
        raise ValueError("PC voice layout has insufficient AudioClip slots")
    with CONVERSION_REPORT.open(encoding="utf-8", newline="") as stream:
        proof = {(row["name"], row["source_object_sha256"], row["output_sha256"]) for row in
                 csv.DictReader(stream, delimiter="\t") if row["kind"] == "AudioClip" and row["family"] == "PS3"
                 and row["status"] in {"converted", "reused"} and row["native_loaded"] == "True"}
    tree = index.read_typetree()
    tree.update(m_Container=[], m_PreloadTable=[])
    if tree["m_MainAsset"]["asset"] != {"m_FileID": 0, "m_PathID": 0}:
        raise ValueError("unexpected main asset dependency in PC voice template")
    replacements, details = {}, {}
    for name, slot in zip(sorted(expected), slots.values()):
        original = originals[name].get_obj()
        converted = (bundles / relative("vse", name)).read_bytes()
        identity = (name, sha(original.get_raw_data()), sha(converted))
        if int(original.platform) != 10 or identity not in proof:
            raise ValueError(f"standalone PC audio does not match a verified PS3 conversion: {name}")
        _, _, _, clips = pc_objects(converted, "AudioClip")
        clip = clips[name].read_typetree()
        audio = bytes(clip["m_AudioData"])
        if clip["m_Type"] != 14 or clip["m_Stream"] != 0:
            raise ValueError(f"expected embedded Ogg audio: {name}")
        replacements[slot.path_id] = slot.save_typetree(clip)
        pointer = {"m_FileID": 0, "m_PathID": slot.path_id}
        tree["m_Container"].append((name, {"preloadIndex": len(tree["m_PreloadTable"]), "preloadSize": 1, "asset": pointer}))
        tree["m_PreloadTable"].append(pointer)
        details[name] = {"ps3_object_sha256": identity[1], "pc_bundle_sha256": identity[2],
                         "audio_sha256": sha(audio), "ogg_frames": ogg_frames(audio)}
    replacements[index.path_id] = index.save_typetree(tree)
    node = compact_objects(raw, index.assets_file, replacements)
    result = pack_pc(header, "CustomAssetBundle-" + hashlib.md5(node).hexdigest(), node)
    _, _, checked_index, checked = pc_objects(result, "AudioClip")
    if checked_index.read_typetree()["m_Container"] != tree["m_Container"] or {
        name: sha(bytes(obj.read().m_AudioData)) for name, obj in checked.items()
    } != {name: info["audio_sha256"] for name, info in details.items()}:
        raise ValueError("PC voice object bindings or bytes changed during packing")
    return result, {"ps3_group_sha256": sha(group_path.read_bytes()), "ps3_silence_sha256": sha(silence_path.read_bytes()),
                    "pc_template_sha256": sha(voice_template), "clips": details}


def exact_image(found: dict, name: str):
    import UnityPy
    from PIL import Image

    records = sorted(found.get(name, ()), key=lambda row: (
        row["kind"] != "Texture2D", Path(row["path"]).suffix.lower() != ".tga", row["path"]))
    for record in records:
        blob = load_source(record)
        if record["kind"] == "raster":
            with Image.open(BytesIO(blob)) as image:
                return image.convert("RGBA"), record
        if record["kind"] == "Texture2D" and record.get("platform") in (7, 10, 13):
            matches = [obj for obj in UnityPy.load(blob).objects if obj.type.name == "Texture2D"
                       and obj.path_id == record["path_id"] and obj.read().m_Name == name
                       and sha(obj.get_raw_data()) == record["raw_sha256"]]
            if len(matches) != 1:
                raise ValueError(f"verified texture object changed: {name}")
            texture = matches[0].read()
            if record["platform"] == 10 and texture.m_Width < 1:
                raise ValueError(f"unsupported PS3 texture: {name}")
            # Read via UnityPy's platform-specific texture decoder. Only RGBA
            # pixels cross platforms. No shaders, scripts or scene graphs enter the PC bundle.
            return texture.image.convert("RGBA"), record
    return None


def texture_pack(bundles: Path, group: str, name: str, donor: str, images: dict, scratch: Path) -> tuple[bytes, dict]:
    template = (bundles / relative(group, donor)).read_bytes()
    _, _, _, objects = pc_objects(template, "Texture2D")
    paths = {}
    for target, image in images.items():
        previous = donor + target[len(name):]
        if previous not in objects or image.size != objects[previous].read().image.size or image.getbbox() is None:
            raise ValueError(f"unexpected source canvas for {target}: {image.size}")
        paths[target] = scratch / (target + ".png")
        image.save(paths[target])
    blob, details = rebuild_textures(template, donor, name, paths)
    pc_objects(blob, "Texture2D")
    return blob, {"template": donor, "template_sha256": sha(template), "textures": details}


def build(tables: Path, bundles: Path, ps3: Path, audit: Path, output: Path) -> dict:
    validate_output(output, [tables, bundles, ps3, audit])
    found = json.loads(audit.read_bytes())["found"]
    files, unresolved, installed = [], [], []

    def emit(group, name, provenance, blob, proof):
        rel = relative(group, name)
        target = output / "bundles" / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(blob)
        files.append({"name": name, "relative": rel, "provenance": provenance, "bytes": len(blob),
                      "sha256": sha(blob), **proof})

    def existing(group, name):
        path = bundles / relative(group, name)
        if not path.is_file():
            return False
        pc_objects(path.read_bytes(), "AudioClip" if group == "vse" else "Texture2D")
        installed.append(name)
        return True

    with TemporaryDirectory(prefix="oni65-texture-") as tmp:
        scratch = Path(tmp)
        for name, rows in sorted(missions(tables).items()):
            if existing("mission", name):
                continue
            exact = exact_image(found, name)
            donor = f"mission_{MISSION_TEMPLATES.get(int(name.split('_')[1]), 2):06}"
            if exact is None:
                source_blob = (bundles / relative("mission", donor)).read_bytes()
                image = pc_objects(source_blob, "Texture2D")[3][donor].read().image
                source = {"original_pc_donor": donor, "bundle_sha256": sha(source_blob)}
            else:
                image, source = exact
            blob, proof = texture_pack(bundles, "mission", name, donor, {name: image}, scratch)
            emit("mission", name, "original_asset_repacked" if exact else "compat_generated", blob,
                 dict(proof, source=source, table_rows=rows))

        for group, name, donor, candidates in [
            *(("item", name, "item11_0000101", {name + suffix: (name + suffix,) for suffix in ("_01", "_91")})
              for name in REQUIRED_ITEMS),
            *(("cch", name, "cch1_80006_01_3_01", {name: (name, alias)}) for name, alias in PORTRAITS.items()),
            *(("pbg", name, "pbg_0012_04", {name: (name,)}) for name in BACKGROUNDS),
        ]:
            if existing(group, name):
                continue
            result = {target: next((match for key in names if (match := exact_image(found, key)) is not None), None)
                      for target, names in candidates.items()}
            if any(match is None for match in result.values()):
                unresolved.append({"name": name, "relative": relative(group, name), "required_objects": list(result)})
                continue
            images = {target: match[0] for target, match in result.items()}
            sources = {target: match[1] for target, match in result.items()}
            blob, proof = texture_pack(bundles, group, name, donor, images, scratch)
            emit(group, name, "original_asset_repacked", blob, dict(proof, sources=sources))

    if not existing("vse", VOICE):
        voice, proof = pack_voice(bundles, ps3, tables)
        emit("vse", VOICE, "original_ps3_audio_repacked", voice, proof)
    manifest = {"schema": 1, "files": files, "missing": unresolved, "already_available": installed,
                "audit_sha256": sha(audit.read_bytes())}
    output.mkdir(exist_ok=True)
    with (output / "manifest.json").open("x", encoding="utf-8") as stream:
        json.dump(manifest, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    return manifest


def verify(output: Path) -> dict:
    from app.transport.static import StaticFiles

    manifest = json.loads((output / "manifest.json").read_bytes())
    bundles = output / "bundles"
    resolver = StaticFiles(bundle_dir=bundles)
    for row in manifest["files"]:
        group, _ = row["relative"].split("/")
        if row["relative"] != relative(group, row["name"]) or group not in {"mission", "cch", "item", "pbg", "vse"}:
            raise ValueError("invalid asset manifest path")
        resource = resolver.resolve("/client/pc/jp/assets/" + row["relative"] + "?r=0")
        if resource is None or resource.path != (bundles / row["relative"]).resolve():
            raise ValueError(f"asset cannot be routed: {row['relative']}")
        blob = resource.path.read_bytes()
        if (len(blob), sha(blob)) != (row["bytes"], row["sha256"]):
            raise ValueError(f"asset differs from manifest: {row['relative']}")
        kind, key = ("AudioClip", "clips") if group == "vse" else ("Texture2D", "textures")
        if set(pc_objects(blob, kind)[3]) != row[key].keys():
            raise ValueError(f"asset container differs from manifest: {row['relative']}")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    audit = sub.add_parser("audit")
    audit.add_argument("--original-root", type=Path, action="append", required=True)
    audit.add_argument("--tables", type=Path, required=True)
    audit.add_argument("--output", type=Path, required=True)
    collect = sub.add_parser("build")
    for name in ("tables", "bundles", "ps3", "audit", "output"):
        collect.add_argument("--" + name, type=Path, required=True)
    sub.add_parser("verify").add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "audit":
        validate_output(args.output, [args.tables, *args.original_root])
        found, inventory = scan_sources(args.original_root, [], wanted(args.tables))
        with args.output.open("x", encoding="utf-8") as stream:
            json.dump({"found": found, "inventory": inventory}, stream, ensure_ascii=False)
        return
    result = (build(args.tables, args.bundles, args.ps3, args.audit, args.output)
              if args.command == "build" else verify(args.output))
    print(json.dumps({"files": len(result["files"]), "bytes": sum(row["bytes"] for row in result["files"]),
                      "missing": result["missing"]}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
