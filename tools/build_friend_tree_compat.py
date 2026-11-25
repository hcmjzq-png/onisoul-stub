"""Alias the installed PC forestry prefabs for five missing friend-tree grades.

This is a visual compatibility pack, not restored friend-tree artwork. Keeps
the prefab graph, texture/mesh data and external references intact; changes
exposed asset names, object names and their corresponding animation paths.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from tools.port_legacy_media import pack_pc, repack_serialized, unpack_pc


def build(source: bytes, checksum: str):
    import UnityPy
    if hashlib.sha256(source).hexdigest() != checksum:
        raise ValueError("PC forestry template checksum differs")
    env = UnityPy.load(source)
    container, = [o for o in env.objects if o.type.name == "AssetBundle"]
    tree = container.read_typetree()
    aliases = {f"building200_039_{grade:02}_01_1_1": f"building200_782_{grade:02}_01_1_1"
               for grade in range(1, 6)}
    aliases["building00001.bin"] = "building00002.bin"
    entries, changes = [], {}
    for name, binding in tree["m_Container"]:
        if name not in aliases:
            continue
        entries.append((aliases[name], binding))
    if {name for name, _ in entries} != set(aliases.values()):
        raise ValueError("five forestry grade roots required")
    def renamed(value):
        if isinstance(value, dict):
            return {k: renamed(v) for k, v in value.items()}
        if isinstance(value, list):
            return [renamed(v) for v in value]
        return aliases.get(value, value) if isinstance(value, str) else value
    for obj in env.objects:
        if obj.type.name in ("GameObject", "AnimationClip", "TextAsset"):
            old = obj.read_typetree()
            new = renamed(old)
            if old != new:
                changes[obj.path_id] = obj.save_typetree(new)
    tree["m_Container"] = entries
    changes[container.path_id] = container.save_typetree(tree)
    header, _, raw = unpack_pc(source)
    body = repack_serialized(raw, container.assets_file, changes)
    result = pack_pc(header, "CustomAssetBundle-" + hashlib.md5(body).hexdigest(), body)
    checked = UnityPy.load(result)
    if set(checked.container) != set(aliases.values()):
        raise ValueError("friend-tree container readback differs")
    checked_index, = [obj for obj in checked.objects if obj.type.name == "AssetBundle"]
    names = set()
    for name, binding in checked_index.read_typetree()["m_Container"]:
        obj = checked_index.assets_file.objects[binding["asset"]["m_PathID"]]
        if obj.type.name == "GameObject":
            if obj.read().m_Name != name:
                raise ValueError("friend-tree prefab name differs")
            names.add(name)
    if names != set(aliases.values()) - {"building00002.bin"}:
        raise ValueError("missing friend-tree GameObject roots")
    if checked.container["building00002.bin"].read().m_Name != "building00002.bin":
        raise ValueError("missing friend-tree collision bitmask")
    return result, {"source_sha256": checksum, "sha256": hashlib.sha256(result).hexdigest(),
                    "aliases": aliases, "restored_original": False, "unchanged_visuals": "PC forestry"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True, type=Path)
    parser.add_argument("--template-sha256", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    blob, proof = build(args.template.read_bytes(), args.template_sha256)
    with args.out.open("xb") as stream:
        stream.write(blob)
    args.out.with_suffix(".manifest.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf8")
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
