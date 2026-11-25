"""Reuse an existing same-country PC background for a missing variant.

Compatibility only: does not restore expanded-city artwork or enlarge geometry.
Keeps every object/texture byte except equal-length prefab/container names and
gives the output an independent archive identity. Never publishes live assets.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.port_legacy_media import pack_pc, unpack_pc


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--from-name", required=True)
    parser.add_argument("--to-name", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    before, after = args.from_name, args.to_name
    if (not all(re.fullmatch(r"pbm\d{2}_0[1-6]", name) for name in (before, after))
            or before[:5] != after[:5] or before == after):
        parser.error("distinct same-country PC background variants required")
    original = args.source.read_bytes()
    if hashlib.sha256(original).hexdigest() != args.source_sha256:
        parser.error("source fingerprint differs")
    header, _, node = unpack_pc(original)
    if node.count(before.encode()) < 4:
        parser.error("source prefab/container names are absent")
    changed = node.replace(before.encode(), after.encode())
    result = pack_pc(header, "CustomAssetBundle-" + hashlib.md5(changed).hexdigest(), changed)
    import UnityPy
    first, second = list(UnityPy.load(original).objects), list(UnityPy.load(result).objects)
    assert Counter(o.type.name for o in first) == Counter(o.type.name for o in second)
    old = {o.path_id: o for o in first}
    for obj in second:
        assert bytes(obj.get_raw_data()) == bytes(old[obj.path_id].get_raw_data()).replace(before.encode(), after.encode())
    names = {o.read().m_Name for o in second if o.type.name == "GameObject"}
    assert {after + "_1", after + "_2"} <= names
    with args.output.open("xb") as stream:
        stream.write(result)
    args.output.with_suffix(".manifest.json").write_text(json.dumps({"compatibility_only": True,
        "source_sha256": args.source_sha256, "from": before, "to": after,
        "sha256": hashlib.sha256(result).hexdigest(), "geometry_and_textures_preserved": True}, indent=2), encoding="utf8")
    print("Verified COMPAT background variant; geometry/textures retained, original expanded-city art remains missing")


if __name__ == "__main__":
    main()
