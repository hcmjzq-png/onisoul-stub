"""Read-only, bounded decoder for the installed Unity 3.5 PC story images.

Uses the repository's UnityWeb unpacker and Pillow's raw/BCn decoders. It does
not need UnityPy or modify bundles, tables, the client, or the server.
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
