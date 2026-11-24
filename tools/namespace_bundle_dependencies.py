"""Give embedded PC bundle dependencies private identities, preserving objects.

Converted scenes may embed the same archived font/shader bundles. Unity 3.5
rejects a later scene while a previous bundle with those file names is loaded.
Only embedded CustomAssetBundle names and their external-file links change.
"""
from __future__ import annotations

import argparse
from copy import copy
import hashlib
import json
from pathlib import Path
import re

from tools.port_ps3_quest_scene import pack, serialize, sha


def build(source: Path, expected: str, namespace: str, external_aliases: dict | None = None) -> tuple[bytes, dict]:
    blob = source.read_bytes()
    if sha(blob) != expected:
        raise ValueError("invalid source checksum")
    return namespace_dependencies(blob, namespace, external_aliases)


def namespace_dependencies(blob: bytes, namespace: str, external_aliases: dict | None = None) -> tuple[bytes, dict]:
    import UnityPy
    if not re.fullmatch(r"[a-z0-9-]{1,64}", namespace):
        raise ValueError("invalid dependency namespace")
    bundle, = UnityPy.load(blob).files.values()
    files = bundle.files
    if any(sf.target_platform != 7 or sf.header.version != 9 or sf.header.endian != "<"
           for sf in files.values()):
        raise ValueError("converted little-endian PC files required")
    aliases = {name.casefold(): "CustomAssetBundle-" + hashlib.md5(
        (namespace + ":" + name.casefold()).encode()).hexdigest()
        for name in files if name.casefold().startswith("customassetbundle-")}
    if not aliases:
        raise ValueError("no embedded dependencies to namespace")
    remap = dict(external_aliases or {}) | aliases
    if any(not re.fullmatch(r"customassetbundle-[0-9a-f]{32}", key) or
           not re.fullmatch(r"CustomAssetBundle-[0-9a-f]{32}", value) for key, value in remap.items()):
        raise ValueError("invalid dependency aliases")
    built, preserved, links = {}, {}, {}
    for name, sf in files.items():
        exported = aliases.get(name.casefold(), name)
        externals = [copy(e) for e in sf.externals]
        for external in externals:
            if external.path.casefold() in remap:
                external.path = remap[external.path.casefold()].casefold()
        objects = [(o.path_id, o.type_id, o.class_id, o.get_typetree_nodes(), o.get_raw_data())
                   for o in sf.objects.values()]
        built[exported] = serialize(objects, externals)
        preserved[exported] = {o.path_id: (o.type_id, o.class_id, sha(o.get_raw_data()))
                               for o in sf.objects.values()}
        links[exported] = [e.path for e in externals]
    result = pack(built, blob)
    bundle, = UnityPy.load(result).files.values()
    if set(bundle.files) != set(built):
        raise ValueError("renamed bundle directory differs")
    for name, sf in bundle.files.items():
        if ({o.path_id: (o.type_id, o.class_id, sha(o.get_raw_data())) for o in sf.objects.values()}
                != preserved[name] or [e.path for e in sf.externals] != links[name]):
            raise ValueError("object payload or external link changed unexpectedly")
    return result, dict(source_sha256=sha(blob), sha256=sha(result), namespace=namespace,
                        aliases=aliases, external_aliases=external_aliases or {},
                        preserved_objects=sum(map(len, preserved.values())))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--namespace", required=True)
    parser.add_argument("--dependency-manifest", type=Path)
    args = parser.parse_args()
    aliases = json.loads(args.dependency_manifest.read_bytes())["aliases"] if args.dependency_manifest else None
    data, proof = build(args.source, args.source_sha256, args.namespace, aliases)
    with args.output.open("xb") as stream:
        stream.write(data)
    args.output.with_suffix(".manifest.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf8")
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
