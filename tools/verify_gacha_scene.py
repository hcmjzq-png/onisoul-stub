"""Build/audit the offline lottery asset scene; never mounts a running client."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
import json
import math
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_gacha_skillplates import MANIFEST, sha
from tools.port_building_bundle import read_tree
from tools.port_ps3_lottery_scene import (
    LotteryScenePort, POST_PROCESS, particle_colors_to_pc, post_process_shader, validate_post_process_shader,
)
from tools.port_ps3_quest_scene import load, read_managed

SCENE = "4e70b111df605cff46bdd3d6f775c150"
NON_NATIVE_LABELS = {"Color", "Vector2", "Vector3", "Rect"}
NATIVE_LABELS = {"ColorRGBA", "Vector2f", "Vector3f", "Rectf"}
# Measured from the 112 original PC ColorRGBA nodes, independently of the port.
PC_COLOR_SIGNATURE = (16, 0x200800, 0, 1)
COLOR_FIELDS = {
    3911: (490, "GlowEffect", "glowTint", 12, (0.09, 0.09, 0.09, 0.0)),
    4007: (502, "OnikujiResultPrizeObj", "rareColor_", 32, (1.0, 0.560784, 0.207843, 1.0)),
}


def objects(path: Path, platform: int) -> dict:
    return {(file.name, obj.path_id): obj for file in load(path, platform).files.values()
            for obj in file.objects.values()}


def texture_proof(obj) -> dict:
    image = obj.read().image.convert("RGBA")
    return dict(name=obj.read().m_Name, size=list(image.size), pixel_sha256=sha(image.tobytes()))


def native_managed_types(scene: dict) -> dict:
    """Independently inspect the exported TypeTrees, never converter.managed()."""
    managed = [(key, obj) for key, obj in scene.items() if obj.type.name == "MonoBehaviour"]
    if len(managed) != 247:
        raise ValueError(f"expected all 247 MonoBehaviour objects, got {len(managed)}")
    labels = Counter()
    for key, obj in managed:
        for n in obj.get_typetree_nodes():
            if n.m_Type in NON_NATIVE_LABELS:
                raise ValueError(f"non-native PC managed label {n.m_Type}: {key}, field {n.m_Name}")
            if n.m_Type in NATIVE_LABELS:
                labels[n.m_Type] += 1
            if n.m_Type == "ColorRGBA":
                signature = (n.m_ByteSize, n.m_MetaFlag, n.m_TypeFlags, n.m_Version)
                if signature != PC_COLOR_SIGNATURE:
                    raise ValueError(f"PC ColorRGBA flags/layout differ: {key}, field {n.m_Name}")
    return dict(mono_behaviours=247, non_native_labels=0, native_labels=dict(sorted(labels.items())),
                color_signature=dict(byte_size=16, meta_flag=0x200800, type_flags=0, version=1))


def original_color_fields(before: dict, after: dict) -> list[dict]:
    """Read the two pinned PS3 float colors directly from raw bytes.

    The MonoBehaviour header ends after its aligned m_Name. GlowEffect has
    three 4-byte fields before glowTint; the prize has four 8-byte pointers
    before rareColor_. No generated schema or production value reader is used.
    """
    result = []
    for pid, (script_pid, name, field, skip, expected) in COLOR_FIELDS.items():
        matches = [(key, obj) for key, obj in before.items() if key[1] == pid and obj.type.name == "MonoBehaviour"]
        if len(matches) != 1:
            raise ValueError("missing original color component: " + name)
        key, obj = matches[0]
        raw = obj.get_raw_data()
        if struct.unpack_from(">ii", raw, 12) != (0, script_pid):
            raise ValueError("unexpected original color script pointer")
        script = before[key[0], script_pid]
        if read_tree(script)[0]["m_ClassName"] != name:
            raise ValueError("unexpected original color script class")
        name_length, = struct.unpack_from(">i", raw, 20)
        if name_length < 0 or 24 + name_length > len(raw):
            raise ValueError("invalid original component name length")
        offset = ((24 + name_length + 3) & ~3) + skip
        source = struct.unpack_from(">4f", raw, offset)
        if not all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(source, expected)):
            raise ValueError("pinned original color differs: " + name)
        tree = after[key].read_typetree()
        actual = tuple(tree[field][axis] for axis in "rgba")
        if actual != source:
            raise ValueError("PC color differs from original PS3 float values: " + name)
        result.append(dict(file=key[0], path_id=pid, name=name, field=field,
                           source_rgba=list(source), pc_rgba=list(actual)))
    return result


def scene_record(manifest: dict) -> dict:
    row = manifest.get("scene")
    if not isinstance(row, dict):
        raise ValueError("lottery scene delivery is missing; build the scene before installation")
    return row


def post_process_components(source: Path, candidate: Path, converter: LotteryScenePort) -> list[dict]:
    before, after = objects(source, 10), objects(candidate, 7)
    scripts = {key: read_tree(obj)[0]["m_ClassName"] for key, obj in before.items()
               if obj.type.name == "MonoScript"}
    result = []
    for key, obj in before.items():
        if obj.type.name != "MonoBehaviour":
            continue
        file_id, path_id = struct.unpack_from(">ii", obj.get_raw_data(), 12)
        name = scripts.get((key[0], path_id)) if file_id == 0 else None
        if name not in {"GlowEffect", "MotionBlur"}:
            continue
        expected, schema = converter.managed(obj, name)
        if read_managed(after[key], schema) != expected:
            raise ValueError("post-process component, enabled state or settings changed")
        result.append(dict(file=key[0], path_id=key[1], name=name, enabled=expected["m_Enabled"],
                           pc_raw_sha256=sha(after[key].get_raw_data())))
    if {r["name"] for r in result} != {"GlowEffect", "MotionBlur"} or not all(r["enabled"] for r in result):
        raise ValueError("missing or disabled original long-camera post-process component")
    return result


def verify_source(source: Path, candidate: Path) -> dict:
    before, after = objects(source, 10), objects(candidate, 7)
    textures, shaders, particles, preserved = [], [], [], Counter()
    for key, obj in before.items():
        kind = obj.type.name
        if kind not in {"Texture2D", "Shader", "ParticleSystem", "Transform", "AnimationClip", "Camera"}:
            continue
        dest = after[key]
        if dest.type.name != kind:
            raise ValueError("scene object type changed")
        if kind == "Texture2D":
            proof = texture_proof(obj)
            if texture_proof(dest) != proof:
                raise ValueError("original texture pixels changed: " + str(key))
            textures.append(dict(file=key[0], path_id=key[1], **proof))
        elif kind == "Shader":
            original = read_tree(obj)[0]
            if original["m_Name"] not in POST_PROCESS:
                continue
            value = read_tree(dest)[0]
            if value != post_process_shader(original):
                raise ValueError("original post-process fallback changed")
            shaders.append(dict(file=key[0], path_id=key[1], **validate_post_process_shader(value)))
        elif kind == "ParticleSystem":
            value = deepcopy(read_tree(obj)[0])
            changed = particle_colors_to_pc(value)
            if value != read_tree(dest)[0]:
                raise ValueError("particle graph differs from endian conversion")
            particles.append(dict(file=key[0], path_id=key[1], changed_colors=changed))
        else:
            if read_tree(obj)[0] != read_tree(dest)[0]:
                raise ValueError("camera/animation/transform changed: " + str(key))
            preserved[kind] += 1
    if len(textures) != 87 or {s["name"] for s in shaders} != POST_PROCESS or len(shaders) != 4:
        raise ValueError("incomplete original lottery texture/shader coverage")
    return dict(source_sha256=sha(source.read_bytes()), output_sha256=sha(candidate.read_bytes()),
                textures=textures, shaders=shaders, particles=particles, preserved=dict(preserved),
                managed_types=native_managed_types(after), color_fields=original_color_fields(before, after),
                native_player_verified=False, findings=0)


def verify_delivery(root: Path) -> dict:
    manifest = json.loads((root / MANIFEST).read_text("utf-8"))
    row = scene_record(manifest)
    if row["path"] != "bundles/scene/"+SCENE+".unity3d":
        raise ValueError("unexpected lottery delivery path")
    path = root / row["path"]
    if not path.is_file():
        raise ValueError("lottery scene bundle is missing: " + row["path"])
    if sha(path.read_bytes()) != row["sha256"] or row["sha256"] != row["validation"]["output_sha256"]:
        raise ValueError("scene output checksum changed")
    actual = objects(path, 7)
    proof = row["validation"]
    types = native_managed_types(actual)
    if types != proof["managed_types"]:
        raise ValueError("PC managed TypeTree proof differs")
    colors = proof["color_fields"]
    if len(colors) != 2 or {r["path_id"] for r in colors} != set(COLOR_FIELDS):
        raise ValueError("incomplete original color proof")
    for color in colors:
        _, name, field, _, expected = COLOR_FIELDS[color["path_id"]]
        tree = actual[color["file"], color["path_id"]].read_typetree()
        rgba = [tree[field][axis] for axis in "rgba"]
        if (color["name"] != name or color["field"] != field or rgba != color["source_rgba"]
                or rgba != color["pc_rgba"] or len(rgba) != 4
                or not all(math.isclose(a, b, abs_tol=1e-6) for a, b in zip(rgba, expected))):
            raise ValueError("original color proof differs: " + name)
    if len(proof["textures"]) != 87 or len(proof["shaders"]) != 4 or {s["name"] for s in proof["shaders"]} != POST_PROCESS:
        raise ValueError("incomplete scene audit")
    for texture in proof["textures"]:
        expected = {k: texture[k] for k in ("name", "size", "pixel_sha256")}
        if texture_proof(actual[texture["file"], texture["path_id"]]) != expected:
            raise ValueError("scene texture proof mismatch")
    for shader in proof["shaders"]:
        value = read_tree(actual[shader["file"], shader["path_id"]])[0]
        if validate_post_process_shader(value) != {k: v for k, v in shader.items() if k not in {"file", "path_id"}}:
            raise ValueError("scene shader proof mismatch")
    for component in proof["post_process_components"]:
        if not component["enabled"] or sha(actual[component["file"], component["path_id"]].get_raw_data()) != component["pc_raw_sha256"]:
            raise ValueError("original post-process component differs")
    return dict(textures=87, shaders=4, changed_particle_colors=sum(p["changed_colors"] for p in proof["particles"]),
                preserved=proof["preserved"], mono_behaviours=types["mono_behaviours"],
                non_native_labels=types["non_native_labels"], original_colors=len(colors), findings=0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--verify", type=Path)
    parser.add_argument("--rebuild-scene", action="store_true", help="replace only the manifest-matching offline scene, saving its previous revision")
    for name in ("ps3-scene-dir", "ps3-layout", "pc-layout", "pc-quest", "pc-global", "pc-app", "out", "previous-scene"):
        parser.add_argument("--"+name, type=Path)
    args = parser.parse_args()
    if args.verify:
        print(json.dumps(verify_delivery(args.verify)))
        return
    if any(getattr(args, name.replace("-", "_")) is None for name in (
            "ps3-scene-dir", "ps3-layout", "pc-layout", "pc-quest", "pc-global", "pc-app", "out", "previous-scene")):
        parser.error("building requires all scene paths and existing skillplate delivery --out")
    manifest_path = args.out / MANIFEST
    manifest = json.loads(manifest_path.read_text("utf-8"))
    previous = manifest.get("scene")
    if previous is not None and not args.rebuild_scene:
        raise ValueError("scene delivery is create-only")
    converter = LotteryScenePort(args)
    source = args.ps3_scene_dir / (SCENE+".unity3d")
    data = converter.convert(source)
    relative = "bundles/scene/"+SCENE+".unity3d"
    output = args.out / relative
    output.parent.mkdir(parents=True, exist_ok=True)
    if previous is not None and (previous["path"] != relative or sha(output.read_bytes()) != previous["sha256"]):
        raise ValueError("refusing to rebuild a changed offline scene")
    candidate = output.with_suffix(".unity3d.pending")
    with candidate.open("xb") as stream:
        stream.write(data)
    validation = verify_source(source, candidate)
    validation["post_process_components"] = post_process_components(source, candidate, converter)
    if previous is not None:
        history = args.out / "history" / (previous["sha256"]+".unity3d")
        history.parent.mkdir(parents=True, exist_ok=True)
        with history.open("xb") as stream:
            stream.write(output.read_bytes())
        candidate.replace(output)
    else:
        # Create-only first export; preserve an unexpected existing destination.
        import os
        os.link(candidate, output)
        candidate.unlink()
    manifest["scene"] = dict(path=relative, sha256=sha(data), bytes=len(data), source="original_ps3_portable_fallback",
        install=True, previous_sha256=sha(args.previous_scene.read_bytes()), validation=validation)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n", "utf-8")
    print(json.dumps(verify_delivery(args.out)))


if __name__ == "__main__":
    main()
