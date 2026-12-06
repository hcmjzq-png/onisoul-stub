"""Stage verified PC equipment art and icons from an offline reference index."""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import re

from app.assets.legacy_pc import request_file
from app.minijson import parse_json_document
from tools.build_equip_bundles import bundle_objects, overlap, protected_path, verify
from tools.build_item25_client import offline_output

BATCHES = {"equipment-art-v1", "equipment-art-v2"}
REQUEST = re.compile(r"/client/pc/jp/assets/(equip|item)/([0-9a-f]{32}\.unity3d)")


def table(tables: Path, name: str) -> dict:
    return parse_json_document((tables / (name + ".json")).read_bytes())[name]


def texture_contract(data: bytes, logical: str, kind: str) -> None:
    _, _, objects, container = bundle_objects(data)
    textures = {obj.path_id: obj.read_typetree() for obj in objects if obj.type.name == "Texture2D"}
    expected = {logical} if kind == "equip" else {logical + suffix for suffix in ("_01", "_02", "_91")}
    tree = container.read_typetree()
    preload, bindings = tree["m_PreloadTable"], tree["m_Container"]
    if len(objects) != 1 + len(expected) or len(textures) != len(expected) or len(preload) != len(expected) or (
            len(bindings) != len(expected) or {name for name, _ in bindings} != expected):
        raise ValueError("unexpected preview objects: " + logical)
    size = (128, 256) if kind == "equip" else (64, 64)
    for name, binding in bindings:
        ptr, index = binding["asset"], binding["preloadIndex"]
        if ptr["m_FileID"] != 0 or not 0 <= index < len(preload) or preload[index] != ptr or binding["preloadSize"] != 1:
            raise ValueError("unexpected preview preload pointer: " + name)
        tex = textures[ptr["m_PathID"]]
        if (tex["m_Name"] != name or (tex["m_Width"], tex["m_Height"]) != size or tex["m_TextureFormat"] != 4
                or tex["m_MipMap"] or len(tex["image data"]) != size[0] * size[1] * 4
                or not any(tex["image data"][3::4])):
            raise ValueError("unexpected preview texture or empty alpha: " + name)


def reference_media(root: Path, tables: Path) -> dict[str, tuple[bytes, str]]:
    equips = {row["images"] + f"_{grade:02d}" for row in table(tables, "equip").values() for grade in range(1, 11)}
    icons = {row["iconName"] for row in table(tables, "item16").values() if row["category"] == "equip"}
    logicals = {kind: {request_file(name): name for name in names}
                for kind, names in (("equip", equips), ("item", icons))}
    records = json.loads((root / "index.json").read_bytes())["assets"]
    assets = {}
    for row in records:
        batch = row["file"].partition("/")[0]
        if batch not in BATCHES:
            continue
        match = REQUEST.fullmatch(row["path"])
        if not match or row["host"] != "client-onisoul.86joy.com":
            raise ValueError("unexpected equipment request route")
        kind, filename = match.groups()
        logical = logicals[kind].get(filename)
        relative = f"bundles/{kind}/{filename}"
        digest = row["sha256"]
        if logical is None or relative in assets or not re.fullmatch(r"[0-9a-f]{64}", digest) or (
                row["file"] != f"{batch}/{digest}.unity3d"):
            raise ValueError("unexpected or duplicate media index entry: " + relative)
        path = root / row["file"]
        if path.resolve(strict=True) != path or path.is_symlink():
            raise ValueError("redirected offline media: " + relative)
        data = path.read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError("offline media digest changed: " + relative)
        texture_contract(data, logical, kind)
        assets[relative] = (data, "third-party offline reference")
    if {path.split("/")[1] for path in assets} != {"equip", "item"}:
        raise ValueError("equipment previews and item icons are both required")
    return assets


def stage(reference: Path, tables: Path, delivery: Path, expected: Path, output: Path) -> dict:
    output = offline_output(output)
    if any(overlap(output, source.resolve()) for source in (reference, tables, delivery)):
        raise ValueError("offline output must be separate from every input")
    assets = reference_media(reference.resolve(strict=True), tables)
    for row in verify(delivery, expected)["packages"]:
        relative = row["path"]
        if relative not in assets:
            data = protected_path(delivery, relative).read_bytes()
            if sha256(data).hexdigest() != row["sha256"]:
                raise ValueError("reviewed COMPAT media changed: " + relative)
            assets[relative] = (data, "repository COMPAT delivery")
    output.mkdir(parents=True)
    files = {}
    for relative, (data, source) in sorted(assets.items()):
        target = output / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        files[relative] = {"source": source, "sha256": sha256(data).hexdigest()}
    (output / "manifest.json").write_text(json.dumps(files, indent=2) + "\n", encoding="utf-8")
    return files


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "tables", "delivery", "expected", "output"):
        cli.add_argument("--" + name, type=Path, required=True)
    result = stage(**vars(cli.parse_args()))
    print(f"Verified and staged {len(result)} native preview bundles")


if __name__ == "__main__":
    main()
