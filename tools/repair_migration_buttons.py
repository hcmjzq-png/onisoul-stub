"""Compatibility references for the ordinary-credit migration prefab.

The converted prefab has no G/S-key buttons. The PC setup callback nevertheless
disables both unconditionally. Reuse its real ordinary button as a safe disabled
reference; local server migration deliberately rejects both key payment modes.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct

from tools.port_building_bundle import read_tree
from tools.port_ps3_quest_scene import pack, serialize

SOURCE_SHA = "7997bc2e64bb18807d7792103f3daed1c9666397be64a4c1fb779618c1358734"


def repair(blob):
    if hashlib.sha256(blob).hexdigest() != SOURCE_SHA:
        raise ValueError("unknown local mypage prefab bundle")
    import UnityPy

    archive, = UnityPy.load(blob).files.values()
    source, = archive.files.values()
    if source.target_platform != 7 or source.header.version != 9 or source.header.endian != "<":
        raise ValueError("expected verified PC prefab layout")
    obj = source.objects[4532]
    tree, _ = read_tree(obj)
    if tree["m_Script"] != {"m_FileID": 0, "m_PathID": 325}:
        raise ValueError("unexpected migration component")
    button = tree["emigrateButton_"]
    if button != {"m_FileID": 0, "m_PathID": 4493}:
        raise ValueError("unexpected ordinary migration button")
    if any(tree[key] != {"m_FileID": 0, "m_PathID": 0} for key in ("keyGButton_", "keySButton_")):
        raise ValueError("key buttons are already mapped")
    raw = bytes(obj.get_raw_data())
    if raw[-16:] != bytes(16):
        raise ValueError("unexpected final key-button pointer layout")
    changed = raw[:-16] + struct.pack("<iiii", 0, 4493, 0, 4493)
    objects = [(o.path_id, o.type_id, o.class_id, list(o.get_typetree_nodes()),
                changed if o.path_id == obj.path_id else o.get_raw_data()) for o in source.objects.values()]
    result = pack({source.name: serialize(objects, source.externals)}, blob)
    rebuilt, = UnityPy.load(result).files.values()
    target, = rebuilt.files.values()
    if set(target.objects) != set(source.objects):
        raise ValueError("prefab object inventory changed")
    for current in target.objects.values():
        original = source.objects[current.path_id]
        if current.path_id != obj.path_id and current.get_raw_data() != original.get_raw_data():
            raise ValueError("unrelated prefab payload changed")
    expected = {**tree, "keyGButton_": button, "keySButton_": button}
    if read_tree(target.objects[obj.path_id])[0] != expected:
        raise ValueError("migration compatibility references did not round-trip")
    return result, {"source_sha256": SOURCE_SHA, "sha256": hashlib.sha256(result).hexdigest(),
                    "changed_object": 4532, "preserved_other_payloads": len(source.objects) - 1,
                    "scope": "two missing key-button references; ordinary credit mode only"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    data, proof = repair(args.source.read_bytes())
    with args.output.open("xb") as stream:
        stream.write(data)
    args.output.with_suffix(".manifest.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(proof))
