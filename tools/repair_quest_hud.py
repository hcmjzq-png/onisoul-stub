"""Repair the installed converted quest HUD's array metadata, preserving payloads.

This builds a separate artifact. Deployment is a separate local runtime action.
It neither patches the client assembly nor disables the native HUD callbacks.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from tools.port_building_bundle import read_tree
from tools.port_ps3_quest_prefabs import toggle_button_schema
from tools.port_ps3_quest_scene import pack, serialize, subgroup

SOURCE_SHA = "b53c8e0f57ca4cff3e0aa16af38acfe172c9d2e12db1849a0255525f63343c2a"


def repair(blob: bytes) -> tuple[bytes, dict]:
    import UnityPy

    if hashlib.sha256(blob).hexdigest() != SOURCE_SHA:
        raise ValueError("unrecognized converted quest HUD bundle")
    archive, = UnityPy.load(blob).files.values()
    source, = archive.files.values()
    if source.target_platform != 7 or source.header.endian != "<" or source.header.version != 9:
        raise ValueError("verified PC quest HUD required")
    scripts = {o.path_id: read_tree(o)[0]["m_ClassName"]
               for o in source.objects.values() if o.type.name == "MonoScript"}
    changes, objects = [], []
    for obj in source.objects.values():
        nodes = list(obj.get_typetree_nodes())
        if obj.type.name == "MonoBehaviour":
            data = read_tree(obj)[0]
            script = data["m_Script"]
            if script["m_FileID"] == 0 and scripts.get(script["m_PathID"]) == "ToggleButton":
                old = subgroup(nodes, "buttons_")
                if old[0].m_Type != "EZCameraSettings" or len(data["buttons_"]) != 2:
                    raise ValueError("unexpected ToggleButton layout")
                pointer = data["buttons_"][0]
                if pointer["m_FileID"] or pointer["m_PathID"] not in source.objects:
                    raise ValueError("local native button reference required")
                new = toggle_button_schema(source.objects[pointer["m_PathID"]].get_typetree_nodes())
                start = next(i for i, n in enumerate(nodes) if n.m_Level == 1 and n.m_Name == "buttons_")
                nodes[start:start + len(old)] = new
                changes.append(obj.path_id)
        objects.append((obj.path_id, obj.type_id, obj.class_id, nodes, obj.get_raw_data()))
    if sorted(changes) != [731, 733]:
        raise ValueError("expected exactly the two native exploration toggles")
    rebuilt = serialize(objects, source.externals)
    result = pack({source.name: rebuilt}, blob)
    target_archive, = UnityPy.load(result).files.values()
    target, = target_archive.files.values()
    if target.name != source.name or set(target.objects) != set(source.objects):
        raise ValueError("HUD object inventory changed")
    for obj in target.objects.values():
        before = source.objects[obj.path_id]
        if (obj.class_id, obj.type_id, obj.get_raw_data()) != (before.class_id, before.type_id, before.get_raw_data()):
            raise ValueError("HUD payload changed")
        read_tree(obj)
        if obj.path_id in changes:
            if subgroup(obj.get_typetree_nodes(), "buttons_")[0].m_Type != "vector":
                raise ValueError("native toggle array metadata not repaired")
    return result, {"source_sha256": SOURCE_SHA, "sha256": hashlib.sha256(result).hexdigest(),
                    "changed_metadata_objects": sorted(changes), "preserved_payloads": len(objects),
                    "scope": "ToggleButton.buttons_ PC pointer-vector metadata only"}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data, proof = repair(args.source.read_bytes())
    with args.output.open("xb") as stream:
        stream.write(data)
    args.output.with_suffix(".manifest.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
