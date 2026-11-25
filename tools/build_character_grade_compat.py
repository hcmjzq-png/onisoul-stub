"""Alias existing PC card textures for a missing grade; never original art.

Only the bundle lookup keys and outer archive identity change. All texture
objects remain byte-for-byte unchanged; output is created exclusively.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

from tools.port_legacy_media import pack_pc, repack_serialized, unpack_pc


def build(source: Path, expected_sha256: str, logical: str) -> tuple[bytes, dict]:
    import UnityPy

    raw = source.read_bytes()
    if hashlib.sha256(raw).hexdigest() != expected_sha256:
        raise ValueError("source checksum differs")
    if not re.fullmatch(r"chara\d+_\d+_\d{2}", logical):
        raise ValueError("explicit character grade required")
    env = UnityPy.load(raw)
    bundle, = [obj for obj in env.objects if obj.type.name == "AssetBundle"]
    tree = bundle.read_typetree()
    entries = tree["m_Container"]
    prefixes = {key.rsplit("_", 2)[0] for key, _ in entries}
    if len(prefixes) != 1:
        raise ValueError("one source character grade required")
    old, = prefixes
    if old.rsplit("_", 1)[0] != logical.rsplit("_", 1)[0]:
        raise ValueError("cannot substitute a different character")
    tree["m_Container"] = [(logical + key[len(old):], value) for key, value in entries]
    names = {key for key, _ in tree["m_Container"]}
    if not {logical + "_1_03", logical + "_3_01"} <= names:
        raise ValueError("card portrait and bust textures required")
    header, _, serialized = unpack_pc(raw)
    patched = repack_serialized(serialized, bundle.assets_file,
                                {bundle.path_id: bundle.save_typetree(tree)})
    result = pack_pc(header, "CustomAssetBundle-" + hashlib.md5(logical.encode() + patched).hexdigest(), patched)
    checked = UnityPy.load(result)
    before = {obj.path_id: obj.get_raw_data() for obj in env.objects if obj.type.name == "Texture2D"}
    after = {obj.path_id: obj.get_raw_data() for obj in checked.objects if obj.type.name == "Texture2D"}
    if not before or before != after:
        raise ValueError("texture payload changed")
    index, = [obj for obj in checked.objects if obj.type.name == "AssetBundle"]
    if index.read_typetree()["m_Container"] != tree["m_Container"]:
        raise ValueError("grade lookup keys differ after rebuild")
    return result, dict(logical=logical, sourceLogical=old, sourceSha256=expected_sha256,
                        sha256=hashlib.sha256(result).hexdigest(), texturesUnchanged=True,
                        restoredOriginal=False, lookupKeys=sorted(names))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--logical", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    raw, proof = build(args.source, args.source_sha256, args.logical)
    with args.output.open("xb") as stream:
        stream.write(raw)
    args.output.with_suffix(".manifest.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf8")
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
