"""Give an existing PC media asset a requested name for local compatibility.

The audio/image content remains the template's content, not restored original
art. Inputs and live assets are never overwritten. The manifest states this.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re

from tools.port_legacy_media import unpack_pc, repack_serialized, pack_pc


def build(source: Path, name: str, expected: str) -> tuple[bytes, dict]:
    import UnityPy
    blob = source.read_bytes()
    if hashlib.sha256(blob).hexdigest() != expected or not re.fullmatch(r"[A-Za-z0-9_]+", name):
        raise ValueError("invalid source checksum or requested media name")
    env = UnityPy.load(blob)
    media = [obj for obj in env.objects if obj.type.name in ("Texture2D", "AudioClip")]
    if not media or len({obj.type.name for obj in media}) != 1:
        raise ValueError("one media kind required")
    index, = [obj for obj in env.objects if obj.type.name == "AssetBundle"]
    trees = {obj.path_id: obj.read_typetree() for obj in media}
    original = trees[media[0].path_id]["m_Name"]
    prefix = original.rsplit("_", 1)[0] if len(media) > 1 else original
    renamed = {}
    for tree in trees.values():
        old = tree["m_Name"]
        if len(media) > 1 and not re.fullmatch(re.escape(prefix) + r"_\d{2}", old):
            raise ValueError("expected grade images with one shared prefix")
        renamed[old.lower()] = name + old[len(prefix):]
        tree["m_Name"] = renamed[old.lower()]
    bundle = index.read_typetree()
    bundle["m_Container"] = [(renamed[key].lower(), entry) for key, entry in bundle["m_Container"]]
    header, _, raw = unpack_pc(blob)
    replacements = {obj.path_id: obj.save_typetree(trees[obj.path_id]) for obj in media}
    replacements[index.path_id] = index.save_typetree(bundle)
    node = repack_serialized(raw, media[0].assets_file, replacements)
    result = pack_pc(header, "CustomAssetBundle-" + hashlib.md5(name.encode() + node).hexdigest(), node)
    checked = [obj for obj in UnityPy.load(result).objects if obj.type.name == media[0].type.name]
    if len(checked) != len(media) or any(obj.read_typetree() != trees[obj.path_id] or int(obj.platform) != 7 for obj in checked):
        raise ValueError("compatibility media readback differs")
    return result, dict(source_sha256=expected, sha256=hashlib.sha256(result).hexdigest(),
                        name=name, template_name=original, kind=media[0].type.name, objects=len(media), restored_original=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, type=Path)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    data, proof = build(args.source, args.name, args.source_sha256)
    with args.output.open("xb") as stream:
        stream.write(data)
    args.output.with_suffix(".manifest.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf8")
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
