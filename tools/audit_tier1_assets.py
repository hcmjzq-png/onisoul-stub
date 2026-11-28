"""Read-only inventory of the thirteen paths from the Tier 1 lag audit.

Root labels in the output are ordinal, so reports need not disclose machine paths.
No bundle is substituted merely because a similar name exists.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
import zlib

BUNDLES = (
    "mission/b0ed2f3cab3b0de0260a79b247b1cffa", "chara/9b4ae6d7beaf9908965db49b46b5af85",
    "card/5af3c2fdafa14364e16bfbdeda00b1ea", "card/3dacf674f19cde32e286c1aa03403f77",
    "scr/cfa0b1df860d1ed4e0b69ecfdc4201cf", "card/ad573b38ca25cff20a98b03e2c012a56",
    "chara/bf22e0fd9cc489eebe36911e9164669f", "card/673fe70f2a26d2ec799c61b39a0a4f5e",
    "skillplate/260b4e6365c443afcf0702353223a3d6", "mskillplate/f48d39f8f7868f6553609e5ca00f2fc4",
)
PNGS = ("7b602930/3ba69d0e", "91f164c0/4cbd7cae", "7892c1f5/69d62372")


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, row in value.items():
            yield key
            yield from strings(row)
    elif isinstance(value, list):
        for row in value: yield from strings(row)


def audit(roots: list[Path], table_dir: Path, original_manifest: Path | None,
          client_source: Path | None = None) -> dict:
    targets = [p + ".unity3d" for p in BUNDLES] + ["client/assets/item/" + p + ".png" for p in PNGS]
    rows = {target: {"files": [], "table_names": []} for target in targets}
    hashes = {Path(target).stem: target for target in targets}
    for i, root in enumerate(roots):
        for path in root.rglob("*"):
            if not path.is_file(): continue
            stem = path.stem.split("__")[-1]
            hashed = hashlib.md5(path.stem.encode("utf-16le")).hexdigest()
            for key in {stem, hashed}:
                if key in hashes:
                    rows[hashes[key]]["files"].append(f"root{i+1}/" + path.relative_to(root).as_posix())
    for table in sorted(table_dir.glob("*.json")):
        try:
            values = set(strings(json.loads(table.read_text(encoding="utf-8-sig"))))
        except (ValueError, OSError): continue
        for value in values:
            digest = hashlib.md5(value.encode("utf-16le")).hexdigest()
            if digest in hashes:
                rows[hashes[digest]]["table_names"].append(f"{table.name}:{value}")
            crc = lambda text: f"{zlib.crc32(text.encode('utf-16le')[::2]):08x}"
            png = "client/assets/item/" + crc(value) + "/" + crc(value + "_01") + ".png"
            if png in rows:
                rows[png]["table_names"].append(f"{table.name}:{value}")
    if client_source is not None:
        for path in sorted(client_source.glob("*.cs")):
            for value in set(re.findall(r'"([^"\r\n]+)"', path.read_text(encoding="utf-8-sig"))):
                digest = hashlib.md5(value.encode("utf-16le")).hexdigest()
                if digest in hashes:
                    rows[hashes[digest]].setdefault("client_strings", []).append(f"{path.name}:{value}")
    if original_manifest is not None:
        original = json.loads(original_manifest.read_text(encoding="utf-8-sig"))
        names = {Path(row["path"]).name for row in original}
        for target, row in rows.items(): row["original_pc_manifest"] = Path(target).name in names
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, action="append", required=True)
    parser.add_argument("--table-dir", type=Path, required=True)
    parser.add_argument("--original-manifest", type=Path)
    parser.add_argument("--client-source", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    args.output.write_text(json.dumps(audit(args.root, args.table_dir, args.original_manifest, args.client_source),
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__": main()
