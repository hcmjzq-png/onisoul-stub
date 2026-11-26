"""Stage quest/0 authored scripts and lossless media in a NEW review directory.

Offline tool; UnityPy/Pillow are optional asset-authoring dependencies. Never
installs, patches app/main, sends requests, or opens a database/game instance.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path, PurePosixPath
import sys
from typing import Any
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CONTENT = ROOT / "config/story-tutorial-q0-dialogue-s24.json"
MANIFEST = ROOT / "config/story-tutorial-q0-assets-s24.json"


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def bundle_name(logical_name: str) -> str:
    return hashlib.md5(logical_name.encode("utf-16le")).hexdigest() + ".unity3d"


def relative_path(value: str) -> Path:
    path = PurePosixPath(value)
    if (not value or "\\" in value or ":" in value or path.is_absolute()
            or any(part in {".", ".."} for part in value.split("/"))):
        raise ValueError("manifest path must be a safe relative POSIX path")
    return Path(*path.parts)


def source_file(root: Path, value: str) -> Path:
    path = (root / relative_path(value)).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError("source symlink escapes its supplied root")
    return path


def review_destination(assets: Path, art: Path, out: Path) -> Path:
    """Reject runtime siblings as well as descendants and resolved symlinks."""
    assets, art, out = assets.resolve(), art.resolve(), out.resolve()
    runtime = assets.parent.parent if assets.name.lower() == "pc" and assets.parent.name.lower() == "assets" else assets
    for protected in (runtime, art):
        if out.is_relative_to(protected) or protected.is_relative_to(out):
            raise ValueError("review output overlaps a protected source/runtime root")
    if out.exists():
        raise ValueError("review output must be a new directory")
    return out


def entry_name(entry: dict[str, Any]) -> str:
    if entry["phase"] in {"opening", "event", "before_battle", "ending"}:
        return entry["script"]
    return entry["script"] + "_s24_" + entry["phase"]


def compile_entry(entry: dict[str, Any], roles: dict[str, Any]) -> tuple[str, dict[str, dict[str, str]]]:
    """Compile one independently loadable native XML/JP pair; no gameplay RPCs."""
    name = entry_name(entry)
    root = ET.Element("root")
    sequence = ET.SubElement(root, name)
    messages: dict[str, dict[str, str]] = {}

    def value(kind: str, text: Any) -> ET.Element:
        node = ET.Element(kind)
        node.text = str(text).lower() if isinstance(text, bool) else str(text)
        return node

    def call(function: str, *args: ET.Element) -> ET.Element:
        node = ET.Element("call", id=function)
        if args:
            ET.SubElement(node, "value_list").extend(args)
        return node

    handles = []
    layers = [("s24bg", call("loadObject", value("string", "layer3"), value("string", entry["background"])))]
    for index, role in enumerate(entry["actors"]):
        layers.append((f"s24actor{index}", call("loadChara", value("string", "player" if index == 0 else "target"),
                                               value("string", roles[role]["image"]))))
    for handle, expression in layers:
        assign = ET.Element("assign", id=handle)
        assign.append(expression)
        sequence.extend((assign, call("waitLoad"), call("setVisible", value("var", handle), value("boolean", True))))
        handles.append(handle)
    sequence.append(call("setVisibleMessage", value("boolean", True)))
    for index, page in enumerate(entry["pages"], 1):
        mid = f"{name}:{index}"
        messages[mid] = {"JP": page["text"] + "@"}
        narration = page["speaker"] == "旁白"
        sequence.append(call("quest_setVisibleMessageName", value("boolean", not narration)))
        if not narration:
            sequence.append(call("quest_setMessageName", value("string", page["speaker"])))
        sequence.append(ET.Element("message", id=mid))
    sequence.extend((call("clearMessage"), call("setVisibleMessage", value("boolean", False)),
                     call("quest_setVisibleMessageName", value("boolean", False))))
    sequence.extend(call("removeObject", value("var", handle)) for handle in reversed(handles))
    for line, instruction in enumerate(sequence, 1):
        for node in instruction.iter():
            node.set("line", str(line))
            node.set("prefix", name)
    return ET.tostring(root, encoding="unicode"), messages


def pack_scripts(template: bytes, scripts: dict[str, tuple[str, dict]]) -> bytes:
    """Each prefix needs TWO TextAssets: Interpreter.load(prefix), not one group XML."""
    import UnityPy
    from tools.port_legacy_media import pack_pc, unpack_pc
    from tools.port_ps3_quest_scene import serialize

    header, _, _ = unpack_pc(template)
    env = UnityPy.load(template)
    container, = [obj for obj in env.objects if obj.type.name == "AssetBundle"]
    text_assets = [obj for obj in env.objects if obj.type.name == "TextAsset"]
    if len(text_assets) != 2 or len(list(env.objects)) != 3:
        raise ValueError("two-TextAsset PC template required")
    sf = container.assets_file
    if int(sf.target_platform) != 7 or sf.header.version != 9 or sf.externals:
        raise ValueError("self-contained v9 PC script template required")
    base = text_assets[0]
    base_tree = base.read_typetree()
    index = container.read_typetree()
    index.update(m_Name="", m_PreloadTable=[], m_Container=[])
    objects = []
    expected = {}
    path_id = max(obj.path_id for obj in env.objects) + 1
    for name, (xml, messages) in sorted(scripts.items()):
        table = json.dumps({"message": messages}, ensure_ascii=False, separators=(",", ":"))
        for member, body in ((name, xml), (name + "_stringtable.json", table)):
            tree = deepcopy(base_tree)
            tree.update(m_Name=member, m_Script=body, m_PathName="")
            raw = base.save_typetree(tree)
            objects.append((path_id, base.type_id, base.class_id, base.get_typetree_nodes(), raw))
            pointer = {"m_FileID": 0, "m_PathID": path_id}
            index["m_Container"].append((member, {"preloadIndex": len(index["m_PreloadTable"]),
                                                 "preloadSize": 1, "asset": pointer}))
            index["m_PreloadTable"].append(pointer)
            expected[member] = body
            path_id += 1
    objects.append((container.path_id, container.type_id, container.class_id,
                    container.get_typetree_nodes(), container.save_typetree(index)))
    # UnityPy's old v9 type-tree writer cannot add members reliably; use the
    # repository's bounded PC serializer with the original template schemas.
    raw = serialize(objects, [])
    blob = pack_pc(header, "CustomAssetBundle-" + hashlib.md5(raw).hexdigest(), raw)
    loaded = UnityPy.load(blob)
    actual = {name: bytes(ptr.read().m_Script).decode("utf-8") for name, ptr in loaded.container.items()}
    if actual != expected or any(int(obj.platform) != 7 for obj in loaded.objects):
        raise ValueError("native script members/platform/text failed readback")
    return blob


def inspect_textures(blob: bytes) -> list[dict[str, Any]]:
    import UnityPy

    result = []
    env = UnityPy.load(blob)
    if any(int(obj.platform) != 7 for obj in env.objects):
        raise ValueError("PC platform 7 required")
    for name, pointer in env.container.items():
        if pointer.get_obj().type.name != "Texture2D":
            raise ValueError("texture-only PC bundle required")
        texture = pointer.read()
        image = texture.image.convert("RGBA")
        if texture.m_Name != name:
            raise ValueError("container/texture names differ")
        result.append(dict(name=name, size=list(image.size), pixel_sha256=digest(image.tobytes())))
    if not result:
        raise ValueError("empty texture bundle")
    return sorted(result, key=lambda row: row["name"])


def index_art(art: Path, names: set[str]) -> dict[str, list[Path]]:
    found: dict[str, list[Path]] = {}
    for path in art.rglob("*"):
        if path.suffix.lower() in {".png", ".tga"} and path.stem in names:
            resolved = path.resolve()
            if not resolved.is_relative_to(art.resolve()):
                raise ValueError("art symlink escapes supplied root")
            found.setdefault(path.stem, []).append(resolved)
    return found


def load_originals(record: dict[str, Any], found: dict[str, list[Path]]) -> dict[str, Any]:
    from PIL import Image

    names = record.get("expected_members", [record["logical_name"]])
    fingerprints = {row["name"]: row for row in record["original_match"]["members"]}
    result = {}
    for name in names:
        choices = found.get(name, [])
        if not choices:
            raise ValueError("missing exact-name original: " + name)
        for path in sorted(choices):
            with Image.open(path) as raw:
                image = raw.convert("RGBA")
            if name in result and (image.size != result[name].size or image.tobytes() != result[name].tobytes()):
                raise ValueError("conflicting exact-name originals: " + name)
            proof = dict(name=name, size=list(image.size), pixel_sha256=digest(image.tobytes()))
            if name in fingerprints and proof != fingerprints[name]:
                raise ValueError("original fingerprint changed: " + name)
            result[name] = image
    return result


def stage(assets: Path, art: Path, out: Path, content: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    from tools.verify_story_s24_tutorial_content import validate_content, verify_assets

    out = review_destination(assets, art, out)
    issues = validate_content(content, manifest)
    if issues:
        raise ValueError("content/assets validation failed: " + "; ".join(issues))
    source_report = verify_assets(assets, content, manifest)
    if source_report["issues"]:
        raise ValueError("content/assets validation failed: " + "; ".join(source_report["issues"]))
    # Invalid paths/content need no optional media libraries. Import only after
    # preflight succeeds and this call is actually going to unpack/build assets.
    from tools.build_navigator_compat import rebuild
    import UnityPy

    records = manifest["visuals"] + manifest["reward_icons"]
    names = {name for row in records if row["action"] == "repack_named_original"
             for name in row.get("expected_members", [row["logical_name"]])}
    found = index_art(art, names)
    outputs: dict[str, bytes] = {}
    proofs = []
    for row in records:
        action = row["action"]
        if action == "reuse_existing":
            path = next((source_file(assets, c) for c in row["lookup_candidates"] if source_file(assets, c).is_file()), None)
            if path is None:
                raise ValueError("missing reusable bundle: " + row["logical_name"])
            blob = path.read_bytes()
        else:
            if action == "visual_fallback":
                fallback = row["visual_fallback"]
                donor = source_file(assets, "bundles/" + fallback["source_bundle_path"]).read_bytes()
                source_name = fallback["source_logical_name"]
                images = {name.replace(source_name, row["logical_name"], 1): ptr.read().image.convert("RGBA")
                          for name, ptr in UnityPy.load(donor).container.items()}
                template = donor
            else:
                images = load_originals(row, found)
                template_key = "portrait" if row["category"] == "cch" else "item_consumable"
                template = source_file(assets, manifest["templates"][template_key]).read_bytes()
            blob, _ = rebuild(template, images)
            expected = sorted([dict(name=n, size=list(im.size), pixel_sha256=digest(im.tobytes()))
                               for n, im in images.items()], key=lambda item: item["name"])
            if inspect_textures(blob) != expected:
                raise ValueError("lossless readback failed: " + row["logical_name"])
        proof = inspect_textures(blob)
        outputs[row["bundle_path"]] = blob
        proofs.append(dict(logical_name=row["logical_name"], bundle_path=row["bundle_path"], action=action,
                           sha256=digest(blob), textures=proof, visual_fallback=row["visual_fallback"]))
    groups: dict[str, dict] = {row["logical_name"]: {} for row in manifest["script_groups"]}
    entry_points = []
    for entry in content["entries"]:
        group = "_".join(entry["script"].split("_")[:2])
        name = entry_name(entry)
        groups[group][name] = compile_entry(entry, content["roles"])
        entry_points.append(dict(script=entry["script"], phase=entry["phase"], native_prefix=name,
                                 bundle_path="stq/" + bundle_name(group), trigger=entry["trigger"]))
    template = source_file(assets, manifest["templates"]["script"]).read_bytes()
    for group, scripts in groups.items():
        outputs["stq/" + bundle_name(group)] = pack_scripts(template, scripts)
    counts = dict(visuals=len(manifest["visuals"]), reward_icons=len(manifest["reward_icons"]),
                  reused=sum(p["action"] == "reuse_existing" for p in proofs),
                  repacked_original=sum(p["action"] == "repack_named_original" for p in proofs),
                  visual_fallback=sum(p["action"] == "visual_fallback" for p in proofs),
                  script_groups=len(groups), native_entries=len(entry_points), message_pages=sum(len(e["pages"]) for e in content["entries"]))
    report = dict(schema_version=1, counts=counts, runtime_modified=False, runtime_verified=False,
                  http_verified=False, content_sha256=digest(json.dumps(content, ensure_ascii=False, sort_keys=True).encode()),
                  media=proofs, scripts=[dict(bundle_path="stq/" + bundle_name(g), sha256=digest(outputs["stq/" + bundle_name(g)]),
                                            text_assets=2 * len(entries)) for g, entries in groups.items()])
    # Build and validate everything in memory before creating any destination.
    out.mkdir(parents=True, exist_ok=False)
    for name, blob in sorted(outputs.items()):
        target = out / relative_path(name)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as handle:
            handle.write(blob)
    for name, data in (("manifest.json", report), ("entry_points.json", entry_points)):
        with (out / name).open("x", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    for group, scripts in groups.items():
        for name, (xml, messages) in scripts.items():
            (out / (name + ".xml")).write_text(xml + "\n", encoding="utf-8")
            (out / (name + "_stringtable.json")).write_text(json.dumps({"message": messages}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", required=True, type=Path, help="existing pc root (tables + bundles); read only")
    parser.add_argument("--art", required=True, type=Path, help="named original artwork root; read only")
    parser.add_argument("--out", required=True, type=Path, help="NEW review directory outside runtime/art roots")
    args = parser.parse_args()
    try:
        report = stage(args.assets, args.art, args.out, json.loads(CONTENT.read_text(encoding="utf-8")),
                       json.loads(MANIFEST.read_text(encoding="utf-8")))
    except (ValueError, OSError, ImportError) as exc:
        # Keep private filesystem roots out of portable tool output.
        print(json.dumps(dict(ok=False, error_type=type(exc).__name__, detail=str(exc) if isinstance(exc, ValueError) else "source/dependency unavailable")))
        return 1
    print(json.dumps(dict(ok=True, **report["counts"], runtime_modified=False)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
