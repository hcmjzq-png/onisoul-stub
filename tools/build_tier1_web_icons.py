"""Stage genuine existing bundle textures at native InboxReader CRC32 PNG URLs.

Offline asset delivery only: output is a NEW directory, never a running asset
root. Missing sources remain missing; no placeholder image or alias is created.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import zlib

TARGETS = frozenset({"7b602930/3ba69d0e", "91f164c0/4cbd7cae", "7892c1f5/69d62372"})


def crc(value: str) -> str:
    # CRC32.cs InputData(IEnumerable<char>) casts each UTF-16 char to byte.
    raw = value.encode("utf-16le")[::2]
    return f"{zlib.crc32(raw):08x}"


def web_path(icon: str) -> str:
    return f"{crc(icon)}/{crc(icon + '_01')}"


def build(table_dir: Path, bundle_dir: Path, output: Path) -> list[dict]:
    import UnityPy

    if output.exists():
        raise ValueError("output must be a new offline delivery directory")
    inputs = {}
    for table in sorted(table_dir.glob("item*.json")):
        rows = json.loads(table.read_text(encoding="utf-8-sig")).get(table.stem, {})
        for item, row in rows.items():
            icon = row.get("iconName") if isinstance(row, dict) else None
            if not isinstance(icon, str) or web_path(icon) not in TARGETS: continue
            if not icon.replace("_", "").isalnum():
                raise ValueError("unsafe item icon name")
            key = web_path(icon)
            inputs.setdefault(key, {"icon": icon, "items": []})["items"].append(item)
    files = []
    for key in sorted(TARGETS):
        record = {"target": "web/client/assets/item/" + key + ".png", **inputs.get(key, {})}
        icon = record.get("icon")
        if icon is None:
            files.append({**record, "status": "missing_table_binding"}); continue
        relative = "item/" + hashlib.md5(icon.encode("utf-16le")).hexdigest() + ".unity3d"
        bundle = bundle_dir / relative
        if not bundle.is_file():
            files.append({**record, "status": "missing_bundle", "source": relative}); continue
        env = UnityPy.load(str(bundle))
        texture = next((obj.read() for obj in env.objects if obj.type.name == "Texture2D"
                        and obj.read().m_Name == icon + "_01"), None)
        if texture is None:
            files.append({**record, "status": "missing_exact_texture", "source": relative}); continue
        image = texture.image.convert("RGBA")
        if image.getbbox() is None or all(low == high for low, high in image.getextrema()):
            raise ValueError("empty/solid source texture is not a recovered icon")
        target = output / record["target"]
        target.parent.mkdir(parents=True, exist_ok=True)
        image.save(target)
        files.append({**record, "status": "staged", "source": relative,
            "texture": texture.m_Name, "source_sha256": hashlib.sha256(bundle.read_bytes()).hexdigest(),
            "png_sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
            "pixel_sha256": hashlib.sha256(image.tobytes()).hexdigest(), "size": list(image.size),
            "provenance": "existing_bundle_texture; original-disc provenance not independently asserted"})
    output.mkdir(parents=True, exist_ok=True)
    (output / "manifest.json").write_text(json.dumps({"schema": "tier1-inbox-icons-v1", "mounted": False,
        "source": "InboxReader.convertHtmlParameter -> ItemsTableAccessor.getWebIconPath -> CRC32",
        "files": files}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--table-dir", type=Path, required=True)
    parser.add_argument("--bundle-dir", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.table_dir, args.bundle_dir, args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__": main()
