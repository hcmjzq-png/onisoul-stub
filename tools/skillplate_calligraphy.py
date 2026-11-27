"""Transparent, four-times supersampled compatibility lettering and asset policy.

The palette is our art direction, not a recovered Capcom rule. Classification
records actual skill.json fields; that table has no isUnique field in this build.
No font is distributed, downloaded or installed by this module.
"""
from __future__ import annotations

from functools import lru_cache
import os
from pathlib import Path
import re

ORIGINAL_HASH = "c7d5b6008517382d7895c17cfeb2152f"
ORIGINAL_IMAGES = "skill1_04011_01"
ORIGINAL_SHA256 = "3c58c319c228ef200cccf68918841772ade2f8be2311c0196961ccb1d1d04f5c"
ORIGINAL_PATH = f"bundles/skillplate/{ORIGINAL_HASH}.unity3d"
# Audited offline static inventory, not a heuristic based on file existence.
LEGACY_SHA256 = {
    "10e2aa6ab0bd46d18699e6ef3c7a7679": "79a28b370cac83843cac0c74dccbb62c9e7efedb65b258ad8b59dd417fa9020a",
    "138a005a40a7b21915e2efce129c1672": "6feb34ddf524f904be4b2a06f3f5d166196089437d5d33694c282c6dab7e9100",
    "17c0340654ca434469295052f8172920": "5fcfd47d728afb83da25bc6f4c6bc04a2c7db58bea4a72e227469b300e94993b",
    "33a7d5e86bc6e3e5d4f4121297ad323a": "b1e33b9c16b302e6e4f6d538fcf81425b6c469eab358319ef35c7701485faf19",
    "44acfdc471083dfa54428846c0d7538d": "bc612140333b056a20933a11d926ad4155a05b74fe1cd645a783a8e7f235e2a5",
    "7d876670ad7cdd0bb12f8121b6c1ecbb": "f28d67da5c717d0d31cf1f829b62b9684df4b07c410158d1b0812c488a37f14c",
    "ac6eb725acd86b3731e7d30e71f5b32e": "bc602048a2ccb9a2364f92eb71518ce43468e347c9309b14ebce6dd6bd46197b",
    "e1161eeaafb195af36af098b5bc04547": "32677b701469765b345fd699837f6ec37763abc06fadc78d83ef096b4ec15d8b",
    "e49ab2b48b3fd2fd998194f4b14b3b86": "48b168f9c7cac8ddc773c128175224df1ccca8fba18a59b5de0601a738e06bbb",
}
FONT_PREFERENCE = ("STXINGKA.TTF", "FZSTK.TTF", "STKAITI.TTF", "simkai.ttf",
                   "方正魏碑_GBK.ttf", "SIMLI.TTF", "方正隶二_GBK.ttf",
                   "NotoSerifSC-VF.ttf", "simsun.ttc")


def protect_original(path: str, images: str = "") -> None:
    """Call on every mutation path, even when a manifest/receipt is tampered."""
    if ORIGINAL_HASH in path.lower() or images.lower() == ORIGINAL_IMAGES:
        raise ValueError("protected original skillplate: " + ORIGINAL_HASH)


def font_chain(explicit: list[Path] | None = None, directories: list[Path] | None = None) -> list[Path]:
    if directories is None:
        windows = os.environ.get("WINDIR")
        directories = [Path(windows) / "Fonts"] if windows else []
    inventory = {p.name.casefold(): p for d in directories if d.is_dir() for p in d.iterdir() if p.is_file()}
    result = list(explicit or []) + [inventory[n.casefold()] for n in FONT_PREFERENCE if n.casefold() in inventory]
    result = list(dict.fromkeys(p.resolve() for p in result))
    if not result or any(not p.is_file() for p in result):
        raise ValueError("supply installed CJK calligraphy fonts with --font or --fonts-dir")
    return result


@lru_cache(maxsize=256)
def face(path: str, point: int):
    from PIL import ImageFont
    return ImageFont.truetype(path, point)


@lru_cache(maxsize=32768)
def covers(path: str, char: str) -> bool:
    f = face(path, 64)
    glyph, tofu = f.getmask(char), f.getmask("\u0378")
    return char.isspace() or bool(glyph.getbbox()) and (glyph.size != tofu.size or bytes(glyph) != bytes(tofu))


def classify(row: dict, name: str) -> dict:
    fields = {k: row[k] for k in ("rarity", "multiple", "category", "type", "levelUpType", "isUnique") if k in row}
    # Numbered generic skills use metal gold. Non-tiered, non-stacking or
    # explicitly rare skills use rose. These are compatibility art choices.
    tiered = bool(re.search(r"【[^】]+】", name))
    rose = row.get("isUnique") is True or row.get("rarity", 1) > 1 or (not tiered and row.get("multiple") is False)
    return dict(palette="rose" if rose and not tiered else "gold", fields=fields,
                tier_suffix=tiered, field_source="bundle:skill.json",
                rule_source="compat_art_direction; not original rarity/color semantics")


def dilate(mask, radius: int):
    """Exact separable square dilation using logarithmic image-shift passes.

    Glyphs are padded farther than radius, so offset's wraparound stays zero.
    Avoid Pillow's quadratic large MaxFilter at the 4x L texture resolution.
    """
    from PIL import ImageChops
    for axis in (0, 1):
        expanded = 0
        while expanded < radius:
            shift = min(radius-expanded, 2*expanded+1)
            dx,dy = (shift,0) if axis == 0 else (0,shift)
            mask = ImageChops.lighter(mask, ImageChops.lighter(
                ImageChops.offset(mask,dx,dy), ImageChops.offset(mask,-dx,-dy)))
            expanded += shift
    return mask


def render(name: str, size: tuple[int, int], fonts: list[Path], palette: str = "gold"):
    from PIL import Image, ImageDraw, ImageFilter
    from tools.build_gacha_skillplates import sha

    if size not in ((256, 64), (512, 128)) or palette not in ("gold", "rose") or not name.strip():
        raise ValueError("invalid skillplate rendering request")
    glyph_paths = [next((str(p) for p in fonts if covers(str(p), c)), None) for c in name]
    if any(p is None for p in glyph_paths):
        raise ValueError("installed font chain lacks full original name: " + name)
    # Fall back only the missing glyph, never an entire Chinese skill name
    # because of one unusual original punctuation mark (e.g. ｢｣ or ‧).
    selected = next(str(p) for p in fonts if str(p) in glyph_paths)
    # Work at 4x the *destination*, independently for S and L.
    scale, ss = size[0] // 256, 4
    unit = scale * ss
    font = face(selected, 64 * unit)
    glyph_faces = [face(p, 64 * unit) for p in glyph_paths]
    spacing = -2 * unit
    widths = [f.getlength(c) for f,c in zip(glyph_faces,name)]
    raw = Image.new("L", (int(sum(widths) + abs(spacing)*len(name) + 20*unit), 100*unit))
    draw, x = ImageDraw.Draw(raw), 5*unit
    for char, advance, glyph_face in zip(name, widths, glyph_faces):
        draw.text((x, 70*unit), char, font=glyph_face, anchor="ls", fill=255, stroke_width=round(.25*unit))
        x += advance + spacing
    bbox = raw.getbbox()
    if bbox is None:
        raise ValueError("empty original skill name")
    raw = raw.crop(bbox)
    target_h = 40 * unit
    target_w = round(raw.width * target_h / raw.height)
    cap = 212 * unit
    # Compact horizontal metrics first, then reduce both axes for very long names.
    if target_w > cap:
        factor = min(1.0, cap / (target_w * .72))
        target_h = round(target_h * factor)
        target_w = cap
    raw = raw.resize((target_w, target_h), Image.Resampling.LANCZOS)
    canvas_size = (size[0]*ss, size[1]*ss)
    mask = Image.new("L", canvas_size)
    mask.paste(raw, ((canvas_size[0]-target_w)//2, (canvas_size[1]-target_h)//2))
    # All layers derive only from the glyph mask: no panel, frame or rectangle.
    inner = dilate(mask, round(.6*unit))
    outline = dilate(mask, round(2.0*unit))
    glow = outline.filter(ImageFilter.GaussianBlur(.9*unit)).point(lambda a: round(a*.50) if a >= 8 else 0)
    colors = ((255, 242, 174), (255, 197, 48), (218, 104, 12)) if palette == "gold" else (
              (255, 255, 255), (255, 216, 230), (220, 77, 128))
    ink, edging, aura = ((30, 12, 3), (140, 78, 18), (255, 184, 63)) if palette == "gold" else (
                         (38, 1, 17), (129, 28, 60), (255, 218, 234))
    image = Image.new("RGBA", canvas_size)
    for layer_mask, color in ((glow, aura), (outline, ink), (inner, edging)):
        layer = Image.new("RGBA", canvas_size, color)
        layer.putalpha(layer_mask)
        image = Image.alpha_composite(image, layer)
    gradient = Image.new("RGBA", canvas_size)
    pixels = ImageDraw.Draw(gradient)
    top = (canvas_size[1]-target_h)//2
    for y in range(canvas_size[1]):
        t = max(0., min(1., (y-top)/max(1,target_h-1))) * 2
        a, b = colors[min(1,int(t))], colors[min(2,int(t)+1)]
        f = t-min(1,int(t))
        pixels.line((0,y,canvas_size[0],y), fill=tuple(round(v+(w-v)*f) for v,w in zip(a,b))+(255,))
    gradient.putalpha(mask)
    image = Image.alpha_composite(image, gradient).resize(size, Image.Resampling.LANCZOS)
    # Quantize sub-visible resampling dust; this is not an edge crop.
    alpha = image.getchannel("A").point(lambda a: 0 if a < 3 else a)
    image.putalpha(alpha)
    visible = alpha.getbbox()
    if visible is None or visible[0] < 16*scale or visible[2] > size[0]-16*scale or visible[1] < 4*scale or visible[3] > size[1]-4*scale:
        raise ValueError("lettering/glow escaped safe margins: " + name)
    # Normalize RGB under fully transparent pixels as well.
    empty = Image.new("RGBA", size)
    image = Image.composite(image, empty, alpha.point(lambda a: 255 if a else 0))
    return image, dict(text=name, font_file=Path(selected).name, font_family=list(font.getname()),
                      font_fallbacks=[dict(characters="".join(dict.fromkeys(c for c,p in zip(name,glyph_paths) if p==path)),
                                          file=Path(path).name,family=list(face(path,64).getname()))
                                      for path in dict.fromkeys(glyph_paths) if path!=selected],
                      supersampling=4, palette=palette, glyphs_verified=True, alpha_bbox=list(visible),
                      core_height=target_h/unit, pixel_sha256=sha(image.tobytes()))
