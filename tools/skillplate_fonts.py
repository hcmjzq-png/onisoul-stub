"""Explicit approved brush font discovery and per-character SFNT coverage.

Fonts stay outside Git. Cmap membership and actual rasterization are both
checked; a missing glyph never changes the font for a whole skill name.
"""
from __future__ import annotations

from functools import lru_cache
import hashlib
import os
from pathlib import Path
import struct

PRIMARY_FILE = "ZhiMangXing-Regular.ttf"
PRIMARY_SHA256 = "644e0cae9b40f0b10ab729a01bd32032e3973bac22be3dccae01bf6ae7fde969"
FONT_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/zhimangxing/" + PRIMARY_FILE
LICENSE_URL = "https://raw.githubusercontent.com/google/fonts/main/ofl/zhimangxing/OFL.txt"
FALLBACK_FILES = ("方正魏碑_GBK.ttf", "simkai.ttf", "NotoSerifSC-VF.ttf")
PUNCTUATION_ONLY_FONT = "notoserifsc-vf.ttf"


def font_chain(font_dir: Path, fallback_fonts: list[Path] | None = None,
               directories: list[Path] | None = None) -> list[Path]:
    if directories is None:
        windows = os.environ.get("WINDIR")
        directories = [Path(windows)/"Fonts"] if windows else []
    primary = {p.name.casefold(): p for p in font_dir.iterdir() if p.is_file()} if font_dir.is_dir() else {}
    if PRIMARY_FILE.casefold() not in primary:
        raise ValueError("--font-dir must contain approved " + PRIMARY_FILE)
    inventory = {p.name.casefold(): p for d in directories if d.is_dir() for p in d.iterdir() if p.is_file()}
    paths = [primary[PRIMARY_FILE.casefold()], *(fallback_fonts or []),
             *(inventory[n.casefold()] for n in FALLBACK_FILES if n.casefold() in inventory)]
    paths = list(dict.fromkeys(p.resolve() for p in paths))
    if any(not p.is_file() for p in paths):
        raise ValueError("fallback font does not exist")
    return paths


@lru_cache(maxsize=128)
def face(path: str, point: int):
    from PIL import ImageFont
    return ImageFont.truetype(path, point)


@lru_cache(maxsize=16)
def unicode_subtables(path: str) -> tuple:
    blob = Path(path).read_bytes()
    if blob[:4] not in (b"\x00\x01\x00\x00", b"OTTO"):
        raise ValueError("single SFNT font required")
    count = struct.unpack_from(">H", blob, 4)[0]
    entries = {blob[12+i*16:16+i*16]: struct.unpack_from(">II", blob, 20+i*16) for i in range(count)}
    offset, length = entries[b"cmap"]
    base = blob[offset:offset+length]
    tables = []
    for index in range(struct.unpack_from(">H", base, 2)[0]):
        platform, encoding, offset = struct.unpack_from(">HHI", base, 4+index*8)
        if platform == 0 or platform == 3 and encoding in (1, 10):
            kind = struct.unpack_from(">H", base, offset)[0]
            if kind in (4, 12):
                tables.append((kind, base[offset:]))
    return tuple(tables)


@lru_cache(maxsize=32768)
def covers(path: str, char: str) -> bool:
    code, present = ord(char), False
    for kind, data in unicode_subtables(path):
        glyph = 0
        if kind == 4 and code <= 65535:
            segments = struct.unpack_from(">H", data, 6)[0]//2
            starts, deltas, ranges = 16+segments*2, 16+segments*4, 16+segments*6
            for i in range(segments):
                end = struct.unpack_from(">H", data, 14+i*2)[0]
                if end < code:
                    continue
                start = struct.unpack_from(">H", data, starts+i*2)[0]
                if start <= code:
                    delta = struct.unpack_from(">h", data, deltas+i*2)[0]
                    offset = struct.unpack_from(">H", data, ranges+i*2)[0]
                    if offset:
                        glyph = struct.unpack_from(">H", data, ranges+i*2+offset+2*(code-start))[0]
                        if glyph:
                            glyph = (glyph+delta)&65535
                    else:
                        glyph = (code+delta)&65535
                break
        elif kind == 12:
            for i in range(struct.unpack_from(">I", data, 12)[0]):
                start, end, first = struct.unpack_from(">III", data, 16+i*12)
                if start <= code <= end:
                    glyph = first+code-start
                    break
                if start > code:
                    break
        if glyph:
            present = True
            break
    if not present:
        return False
    if char.isspace():
        return True
    font = face(path, 64)
    glyph, missing = font.getmask(char), font.getmask("\U0010ffff")
    return bool(glyph.getbbox()) and (glyph.size != missing.size or bytes(glyph) != bytes(missing))


def select_glyph(fonts: list[Path], char: str) -> Path:
    import unicodedata
    for path in fonts:
        if path.name.casefold() == PUNCTUATION_ONLY_FONT and not unicodedata.category(char).startswith("P"):
            continue
        if covers(str(path), char):
            return path
    raise ValueError("font chain lacks original glyph: " + char)


def coverage(names: list[str], fonts: list[Path]) -> dict:
    chars = sorted(set("".join(names)))
    missing = [c for c in chars if not covers(str(fonts[0]), c)]
    assignments = {c: select_glyph(fonts, c).name for c in missing}
    return dict(skill_names=len(names), unique_characters=len(chars),
                primary_covered=len(chars)-len(missing), missing=missing,
                fallback_assignments=assignments, resolved=len(chars), unresolved=0,
                whole_name_fallbacks=0, method="Unicode cmap4/12 + nonempty non-.notdef raster")


def provenance(fonts: list[Path], font_dir: Path) -> dict:
    primary = fonts[0]
    if primary.name != PRIMARY_FILE or hashlib.sha256(primary.read_bytes()).hexdigest() != PRIMARY_SHA256:
        raise ValueError("font differs from approved Zhi Mang Xing")
    license_file = font_dir/"licenses/zhimangxing-OFL.txt"
    license_text = license_file.read_text("utf-8-sig")
    if "SIL OPEN FONT LICENSE" not in license_text or "Version 1.1" not in license_text:
        raise ValueError("approved font requires its OFL 1.1 license")
    return dict(file=PRIMARY_FILE, sha256=PRIMARY_SHA256, source_url=FONT_URL,
                license="SIL Open Font License 1.1", license_url=LICENSE_URL,
                license_sha256=hashlib.sha256(license_file.read_bytes()).hexdigest())
