"""Approved Zhi Mang Xing / bright core / thin edge / dual glow compatibility art.

All 501 plates are compatibility art, including the former c7d5b600 AI plate.
No font or game asset is distributed or installed by this module.
"""
from __future__ import annotations

from pathlib import Path
from tools.skillplate_fonts import face, covers, font_chain, select_glyph

AI_HASH = "c7d5b6008517382d7895c17cfeb2152f"
AI_IMAGES = "skill1_04011_01"
AI_SHA256 = "3c58c319c228ef200cccf68918841772ade2f8be2311c0196961ccb1d1d04f5c"
AI_PATH = f"bundles/skillplate/{AI_HASH}.unity3d"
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
PALETTES = {
    "ice": dict(core=("FFFFFF", "E6F6FF"), edge="0A1D3D", inner="38B6FF", outer="1464FF"),
    "gold": dict(core=("FFFDE6", "FFD966"), edge="201004", inner="FF9A1F", outer="CC5800"),
    "rose": dict(core=("FFFFFF", "FFE2EE"), edge="2A0515", inner="FF3B92", outer="C4105A"),
}
EXPECTED_COLORS = {"rose": 220, "gold": 254, "ice": 27}


def classify(row: dict, name: str) -> dict:
    fields = {k: row[k] for k in ("rarity", "category", "timing") if k in row}
    if row.get("rarity") == 3 or row.get("category") in ("etc", "situation"):
        palette, reason = "rose", "rarity=3 or category in etc/situation"
    elif row.get("timing") == "round" or row.get("rarity") in (2, 100):
        palette, reason = "gold", "otherwise timing=round or rarity in 2/100"
    else:
        palette, reason = "ice", "otherwise"
    return dict(palette=palette, fields=fields, reason=reason, field_source="bundle:skill.json",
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

    if size not in ((256, 64), (512, 128)) or palette not in PALETTES or not name.strip():
        raise ValueError("invalid skillplate rendering request")
    scale, ss = size[0]//256, 4
    unit = scale*ss
    glyphs, glyph_paths = [], []
    suffix_start = name.find("【")
    for index, char in enumerate(name):
        path = select_glyph(fonts, char)
        glyph_paths.append(path)
        if char.isspace():
            glyphs.append(Image.new("L", (9*unit, 36*unit)))
            continue
        raw = Image.new("L", (100*unit, 110*unit))
        ImageDraw.Draw(raw).text((12*unit, 80*unit), char, font=face(str(path),64*unit), anchor="ls", fill=255)
        raw = raw.crop(raw.getbbox())
        height = (27 if suffix_start >= 0 and index >= suffix_start else 36)*unit
        if char in "【】":
            height = 26*unit
        glyphs.append(raw.resize((max(1,round(raw.width*height/raw.height)),height), Image.Resampling.LANCZOS))
    gap = .65*unit
    width = round(sum(g.width for g in glyphs)+gap*(len(glyphs)-1))
    raw, x = Image.new("L", (width,36*unit)), 0.
    for glyph in glyphs:
        raw.paste(glyph,(round(x),(raw.height-glyph.height)//2))
        x += glyph.width+gap
    if raw.width > 204*unit:
        raw = raw.resize((204*unit,raw.height),Image.Resampling.LANCZOS)
    mask = Image.new("L", (size[0]*ss,size[1]*ss))
    mask.paste(raw,((mask.width-raw.width)//2,(mask.height-raw.height)//2))
    edge = dilate(mask,unit)
    narrow = mask.filter(ImageFilter.GaussianBlur(1.15*unit)).point(lambda a:round(a*.82) if a>=3 else 0)
    wide = mask.filter(ImageFilter.GaussianBlur(2.65*unit)).point(lambda a:round(a*.42) if a>=5 else 0)
    colors = PALETTES[palette]
    rgb = lambda text: tuple(bytes.fromhex(text))
    image = Image.new("RGBA",mask.size)
    for layer_mask, color in ((wide,colors["outer"]),(narrow,colors["inner"]),(edge,colors["edge"])):
        layer = Image.new("RGBA",mask.size,rgb(color))
        layer.putalpha(layer_mask)
        image = Image.alpha_composite(image, layer)
    gradient = Image.new("RGBA",mask.size)
    pixels = ImageDraw.Draw(gradient)
    top = (mask.height-raw.height)//2
    a,b = map(rgb,colors["core"])
    for y in range(mask.height):
        t = max(0,min(1,(y-top)/max(1,raw.height-1)))
        pixels.line((0,y,mask.width,y), fill=tuple(round(v+(w-v)*t) for v,w in zip(a,b))+(255,))
    gradient.putalpha(mask)
    image = Image.alpha_composite(image, gradient).resize(size, Image.Resampling.LANCZOS)
    alpha = image.getchannel("A").point(lambda a: 0 if a < 3 else a)
    image.putalpha(alpha)
    visible = alpha.getbbox()
    if visible is None or visible[0] < 12*scale or visible[2] > size[0]-12*scale or visible[1] < 3*scale or visible[3] > size[1]-3*scale:
        raise ValueError("lettering/glow escaped safe margins: " + name)
    return image, dict(text=name, font_file=fonts[0].name, font_family=list(face(str(fonts[0]),64).getname()),
                      font_fallbacks=[dict(characters="".join(dict.fromkeys(c for c,p in zip(name,glyph_paths) if p==path)),
                                          file=path.name,family=list(face(str(path),64).getname()))
                                      for path in dict.fromkeys(glyph_paths) if path!=fonts[0]],
                      supersampling=4, palette=palette, glyphs_verified=True, alpha_bbox=list(visible),
                      core_height=36, stroke_pixels=1.0, glow_sigmas=[1.15,2.65],
                      recipe="owner-approved-brush-glow-2",pixel_sha256=sha(image.tobytes()))
