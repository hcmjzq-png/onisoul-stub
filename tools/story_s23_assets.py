"""Bounded decoder and review-only repacker for Unity 3.5 PC story images.

Uses the repository's UnityWeb unpacker and Pillow's raw/BCn decoders. It does
not need UnityPy. Review exports use UnityPy and never modify installed bundles,
tables, the client, or the server.
"""
from __future__ import annotations

from collections import Counter
import hashlib
from pathlib import Path
import struct

from tools.port_legacy_media import unpack_pc


class Reader:
    def __init__(self, raw: bytes, endian: str = "<") -> None:
        self.raw, self.pos, self.endian = raw, 0, endian

    def take(self, size: int) -> bytes:
        if size < 0 or self.pos + size > len(self.raw):
            raise ValueError("serialized data bounds")
        value = self.raw[self.pos:self.pos + size]
        self.pos += size
        return value

    def number(self, fmt: str = "i") -> int:
        return struct.unpack(self.endian + fmt, self.take(struct.calcsize(fmt)))[0]

    def cstring(self) -> str:
        end = self.raw.find(b"\0", self.pos, self.pos + 4096)
        if end < 0:
            raise ValueError("unterminated metadata string")
        return self.take(end - self.pos + 1)[:-1].decode("utf-8")

    def align(self) -> None:
        self.take((-self.pos) % 4)


def texture_objects(blob: bytes) -> list[tuple[str, int, int, int, bytes]]:
    """Decode only the observed little-endian v9/Unity 3.5 PC Texture2D layout."""
    _, _, raw = unpack_pc(blob)
    header = struct.unpack_from(">4I", raw)
    if header[2] != 9 or header[1] != len(raw) or raw[16:20] != b"\0" * 4:
        raise ValueError("requires little-endian serialized v9 PC bundle")
    r = Reader(raw)
    r.pos = 20
    version = r.cstring()
    if not version.startswith("3.5.") or r.number() != 7:
        raise ValueError("requires Unity 3.5 PC platform 7")
    type_count = r.number()
    if not 0 < type_count <= 1024:
        raise ValueError("invalid type count")
    for _ in range(type_count):
        r.number()  # class id
        pending, visited = 1, 0
        while pending:
            pending -= 1
            visited += 1
            if visited > 50000:
                raise ValueError("type tree limit")
            r.cstring(); r.cstring()
            r.take(20)  # size, index, is-array, version, flags
            children = r.number()
            if not 0 <= children <= 10000:
                raise ValueError("invalid type tree children")
            pending += children
    big_id = r.number()
    if big_id not in (0, 1):
        raise ValueError("invalid object identifier mode")
    count = r.number()
    if not 0 <= count <= 100000:
        raise ValueError("object count limit")
    objects = []
    for _ in range(count):
        r.take(8 if big_id else 4)
        offset, size = r.number("I") + header[3], r.number("I")
        r.number()  # type id
        kind = r.number("H")
        r.take(2)  # destroyed
        if offset + size > len(raw):
            raise ValueError("object data bounds")
        if kind == 28:
            objects.append(raw[offset:offset + size])
    result = []
    for data in objects:
        t = Reader(data)
        name = t.take(t.number()).decode("utf-8")
        t.align()
        width, height, complete, fmt = (t.number() for _ in range(4))
        if not 0 < width <= 8192 or not 0 < height <= 8192 or complete < 0:
            raise ValueError("texture dimensions limit")
        t.take(3); t.align()  # mipmap, readable, read-allowed
        t.take(32)  # image-count, dimension, GL settings, lightmap, color-space
        pixels = t.take(t.number())
        if t.pos != len(data):
            raise ValueError("unexpected Texture2D trailing data")
        result.append((name, width, height, fmt, pixels))
    return result


def decode_texture(texture: tuple):
    from PIL import Image
    _, width, height, fmt, pixels = texture
    if fmt in (10, 12):
        image = Image.frombytes("RGBA", (width, height), pixels, "bcn", 1 if fmt == 10 else 3)
    elif fmt in (3, 4, 5):
        mode = {3: "RGB", 4: "RGBA", 5: "ARGB"}[fmt]
        image = Image.frombytes("RGB" if fmt == 3 else "RGBA", (width, height), pixels, "raw", mode)
    else:
        raise ValueError(f"unsupported PC texture format {fmt}")
    return image.convert("RGBA").transpose(Image.Transpose.FLIP_TOP_BOTTOM)


def inspect_image(image) -> dict:
    """Reject transparent, flat, tiny or nearly invisible compatibility planes."""
    image = image.convert("RGBA")
    alpha = image.getchannel("A")
    hist = alpha.histogram()
    visible = sum(hist[16:])
    colors = image.convert("RGB").getextrema()
    return {
        "width": image.width, "height": image.height,
        "visible_pixels": visible, "alpha_max": alpha.getextrema()[1],
        "rgb_span": max(high - low for low, high in colors),
        "pixel_sha256": hashlib.sha256(image.tobytes()).hexdigest(),
        "real_image": (min(image.size) >= 64 and visible >= image.width * image.height // 100
                       and max(high - low for low, high in colors) >= 16),
    }


def inspect_bundle(path: Path) -> list[dict]:
    blob = path.read_bytes()
    digest = hashlib.sha256(blob).hexdigest()
    return [{"asset_name": t[0], "bundle_sha256": digest, "texture_format": t[3],
             **inspect_image(decode_texture(t))} for t in texture_objects(blob)]


def inventory(root: Path) -> dict:
    """Inventory every installed cch/qbg folder, including captured/repacked media."""
    candidates = sorted(p for p in root.rglob("*.unity3d")
                        if p.parent.name in ("cch", "qbg"))
    cache, images, failures = {}, [], []
    for path in candidates:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        try:
            if digest not in cache:
                cache[digest] = inspect_bundle(path)
            for entry in cache[digest]:
                images.append({"path": path.relative_to(root).as_posix(), **entry})
        except (ValueError, OSError, EOFError, struct.error) as exc:
            failures.append({"path": path.relative_to(root).as_posix(), "error": str(exc)})
    table = root / "tables/questCharacter.json"
    import json
    characters = json.loads(table.read_text(encoding="utf-8"))["questCharacter"]
    return {"schema": "story-s23-asset-inventory-v1", "bundle_count": len(candidates),
            "distinct_bundle_count": len(cache), "quest_character_rows": len(characters),
            "counts": dict(Counter("real_image" if x["real_image"] else "placeholder" for x in images)),
            "images": images, "failures": failures}


def tinted_image(image, tint):
    """Lossless RGBA32 output; apply the declared scene tint exactly once."""
    from PIL import Image
    if len(tint) != 4 or any(not 0 < channel <= 1 for channel in tint):
        raise ValueError("invisible tint")
    return Image.merge("RGBA", tuple(channel.point([round(v * multiplier) for v in range(256)])
                       for channel, multiplier in zip(image.convert("RGBA").split(), tint)))


def repack_visual(template: bytes, name: str, image) -> bytes:
    """Change only the requested Texture2D, retaining every prefab/layout byte."""
    import UnityPy
    from PIL import Image
    from tools.port_building_bundle import read_tree
    from tools.port_legacy_media import pack_pc, repack_serialized
    header, _, raw = unpack_pc(template)
    env = UnityPy.load(template)
    targets = [o for o in env.objects if o.type.name == "Texture2D"]
    if len(targets) != 1 or read_tree(targets[0])[0]["m_Name"] != name or name not in env.container:
        raise ValueError("requested-name template required")
    target = targets[0]
    tree = read_tree(target)[0]
    pixels = image.convert("RGBA").transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
    tree.update(m_Width=image.width, m_Height=image.height, m_CompleteImageSize=len(pixels),
                m_TextureFormat=4, m_MipMap=False)
    tree["image data"] = pixels
    node = repack_serialized(raw, target.assets_file, {target.path_id: target.save_typetree(tree)})
    blob = pack_pc(header, "CustomAssetBundle-" + hashlib.md5(node).hexdigest(), node)
    after = UnityPy.load(blob)
    if set(after.container) != set(env.container):
        raise ValueError("layout container changed")
    before_objects = {o.path_id: o for o in env.objects}
    for obj in after.objects:
        if obj.path_id != target.path_id and obj.get_raw_data() != before_objects[obj.path_id].get_raw_data():
            raise ValueError("non-texture object changed")
    actual = texture_objects(blob)
    if len(actual) != 1 or actual[0][0] != name or decode_texture(actual[0]).tobytes() != image.convert("RGBA").tobytes():
        raise ValueError("visual pixels/name readback mismatch")
    return blob


def runtime_visual_names(visual: dict) -> dict[str, str]:
    """Reuse an identical tinted replacement when an original must stay untouched."""
    names = {m["requested_asset"]: m["requested_asset"] for m in visual["mappings"]}
    for mapping in visual["mappings"]:
        if mapping["apply"] != "use_original_bundle" or mapping["tint_rgba"] == [1, 1, 1, 1]:
            continue
        aliases = sorted(m["requested_asset"] for m in visual["mappings"]
                         if m["apply"] == "repack_texture_under_requested_name" and
                         m["source_asset"] == mapping["source_asset"] and m["tint_rgba"] == mapping["tint_rgba"])
        if not aliases:
            raise ValueError("original tint needs an identical reviewed replacement")
        names[mapping["requested_asset"]] = aliases[0]
    return names


def stage_visuals(assets: Path, visual: dict, output: Path) -> dict:
    """Write a review-only replacement set, never mutate the installed assets."""
    import json
    from tools.build_patrol_story import key
    if output.resolve().is_relative_to(assets.resolve()):
        raise ValueError("review output must be outside installed assets")
    output.mkdir(parents=True, exist_ok=False)
    catalog = {row["id"]: row for row in visual["catalog"]}
    runtime_names = runtime_visual_names(visual)
    records = []
    for mapping in visual["mappings"]:
        name, category = mapping["requested_asset"], mapping["category"]
        source = catalog[mapping["source_asset"]]
        source_path = assets/source["path"]
        evidence = inspect_bundle(source_path)
        observed = next(e for e in evidence if e["asset_name"] == source["texture_name"])
        if not observed["real_image"] or any(observed.get(k) != v for k, v in source["evidence"].items()):
            raise ValueError("source evidence changed: " + name)
        record = dict(mapping, runtime_asset=runtime_names[name], source_path=source["path"],
                      source_bundle_sha256=observed["bundle_sha256"])
        if mapping["apply"] == "use_original_bundle":
            record.update(runtime_path=source["path"], preserved=True)
        elif mapping["apply"] == "repack_texture_under_requested_name":
            if category == "cch" and mapping["tint_rgba"] != [1, 1, 1, 1]:
                raise ValueError("character tint must stay neutral")
            relative = f"patrol-first-two/{category}/{key(name)}"
            template = assets/relative
            textures = texture_objects(source_path.read_bytes())
            image = decode_texture(next(t for t in textures if t[0] == source["texture_name"]))
            image = tinted_image(image, mapping["tint_rgba"])
            blob = repack_visual(template.read_bytes(), name, image)
            target = output/category/key(name)
            target.parent.mkdir(exist_ok=True)
            target.write_bytes(blob)
            result = inspect_bundle(target)[0]
            if not result["real_image"] or result["alpha_max"] <= 0:
                raise ValueError("invisible output: " + name)
            record.update(file=target.relative_to(output).as_posix(), runtime_path=relative,
                          preserved=False, template_sha256=hashlib.sha256(template.read_bytes()).hexdigest(),
                          bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest(), evidence=result)
        else:
            raise ValueError("unknown visual application")
        records.append(record)
    manifest = dict(schema="story-s23-integrated-visuals-v1", runtime_integrated=True,
                    runtime_modified=False, mappings=records,
                    repacked=sum(not r["preserved"] for r in records),
                    preserved=sum(r["preserved"] for r in records))
    (output/"manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return manifest
