"""Original COMPAT card artwork and the repository's brush lettering recipe."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import re

from PIL import Image, ImageDraw, ImageFont

from tools.skillplate_calligraphy import render
from tools.skillplate_fonts import face, select_glyph

CARD_SIZE = (400, 560)
PLATE_SIZES = {"_S": (256, 64), "_L": (512, 128)}
TIERS = {
    1: ((38, 48, 54), (152, 180, 183)),
    2: ((27, 58, 53), (141, 199, 172)),
    3: ((30, 49, 76), (139, 183, 229)),
    4: ((58, 40, 71), (192, 159, 214)),
    5: ((70, 48, 27), (240, 200, 118)),
}

# The class is a COMPAT art choice based on the catalogue wording.
MOTIFS = {
    "scroll": "卷物|秘传书",
    "polearm": "枪|杖|戟|斧",
    "matchlock": "铳",
    "powder": "发破",
    "flag": "纪念旗",
    "armor": "具足|盔甲|二枚胴|装束|战服|阵羽织|直垂|钵卷|宝冠|盾",
    "beads": "数珠|宝玉|守护",
    "food": "团子|西瓜|蛋糕|哈密瓜|山葵|奈良渍|梅干",
    "blade": "刀|剑|长船|村正|村雨",
}


def motif(name: str, row: dict) -> str:
    for kind, pattern in MOTIFS.items():
        if re.search(pattern, name):
            return kind
    stat = max(("atkMax", "defMax", "intMax"), key=lambda k: int(row[k] or 0))
    return {"atkMax": "blade", "defMax": "armor", "intMax": "relic"}[stat]


@lru_cache(maxsize=None)
def backing(tier: int) -> Image.Image:
    """Build a lacquered textile field using the existing double-frame treatment."""
    ground, metal = TIERS[tier]
    width, height = CARD_SIZE
    canvas = Image.new("RGBA", CARD_SIZE, (17, 21, 26, 255))
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle((7, 7, 392, 552), 17, outline=metal, width=5)
    draw.rounded_rectangle((17, 17, 382, 542), 11, outline=ground, width=2)
    field = Image.new("RGBA", (width - 48, height - 52))
    fw, fh = field.size
    field.putdata([
        tuple(max(0, min(255, c + light)) for c in ground) + (255,)
        for y in range(fh) for x in range(fw)
        for light in [33 - (abs(x - fw // 2) + abs(y - fh // 2)) // 9
                      + (6 if (x + y) % 14 == 0 or (x - y) % 14 == 0 else 0)]
    ])
    canvas.paste(field, (24, 26))
    for x, y in ((24, 26), (375, 26), (24, 533), (375, 533)):
        draw.polygon((x, y - 5, x + 5, y, x, y + 5, x - 5, y), fill=metal)
    return canvas


def emblem(kind: str, metal: tuple[int, int, int], variant: int) -> Image.Image:
    image = Image.new("RGBA", (360, 360))
    draw = ImageDraw.Draw(image)
    dark = (25, 26, 32)
    highlight = (235, 230, 209)
    if kind in ("blade", "polearm", "matchlock", "flag"):
        # Draw the implement upright, then tilt the complete silhouette.
        draw.rounded_rectangle((171, 148, 190, 320), 7, fill=(117, 78, 61), outline=dark, width=3)
        if kind == "blade":
            draw.polygon([(180, 35), (198 + variant % 9, 75), (196, 237), (168, 237), (169, 81)],
                         fill=highlight, outline=dark, width=3)
            draw.line((181, 67, 182, 223), fill=metal, width=5)
            draw.rounded_rectangle((149, 228, 211, 246), 7, fill=metal, outline=dark, width=3)
        elif kind == "polearm":
            draw.polygon([(180, 31), (215, 83), (190, 149), (180, 168), (168, 149), (145, 83)],
                         fill=highlight, outline=dark, width=3)
            draw.line((180, 72, 180, 137), fill=metal, width=5)
            draw.rounded_rectangle((136, 132, 223, 150), 6, fill=metal, outline=dark, width=3)
        elif kind == "matchlock":
            draw.rounded_rectangle((169, 27, 192, 239), 5, fill=highlight, outline=dark, width=3)
            draw.polygon([(170, 199), (193, 193), (194, 303), (157, 321), (151, 297)],
                         fill=metal, outline=dark, width=3)
            draw.arc((180, 199, 223, 246), -75, 108, fill=highlight, width=5)
        else:
            draw.line((178, 49, 178, 304), fill=metal, width=9)
            draw.polygon([(184, 57), (266, 57), (263, 221), (225, 199), (184, 221)],
                         fill=(145, 69, 66), outline=highlight, width=3)
            draw.ellipse((207, 97, 245, 135), outline=metal, width=5)
        return image.rotate(-37, resample=Image.Resampling.BICUBIC)
    if kind == "armor":
        draw.polygon([(121, 84), (151, 74), (180, 107), (209, 74), (239, 84),
                      (273, 131), (246, 179), (229, 166), (244, 272), (115, 272),
                      (131, 166), (114, 179), (87, 131)],
                     fill=metal, outline=dark, width=6)
        for y in range(147, 267, 22):
            draw.arc((130, y - 25, 230, y + 26), 15, 165, fill=dark, width=5)
            draw.line((151, y + 17, 209, y + 17), fill=highlight, width=2)
    elif kind == "scroll":
        draw.rounded_rectangle((104, 88, 256, 272), 10, fill=highlight, outline=dark, width=5)
        for y in (88, 253):
            draw.rounded_rectangle((88, y, 272, y + 19), 7, fill=metal, outline=dark, width=3)
        for x in range(135, 232, 22):
            draw.line((x, 130, x, 216 - (x % 3) * 9), fill=(115, 91, 71), width=4)
    elif kind == "beads":
        draw.ellipse((92, 81, 266, 255), outline=dark, width=11)
        centers = [(180, 82), (239, 101), (265, 147), (259, 206), (214, 245),
                   (154, 250), (105, 214), (93, 157), (118, 109)]
        for x, y in centers:
            draw.ellipse((x - 15, y - 15, x + 15, y + 15), fill=metal, outline=dark, width=3)
            draw.ellipse((x - 6, y - 7, x + 1, y), fill=highlight)
        draw.polygon([(180, 238), (202, 269), (180, 302), (158, 269)],
                     fill=highlight, outline=dark, width=4)
    elif kind == "food":
        draw.ellipse((94, 161, 267, 264), fill=metal, outline=dark, width=5)
        draw.ellipse((104, 142, 257, 220), fill=(133, 96, 71), outline=highlight, width=3)
        for x, y in ((139, 174), (175, 152), (208, 176)):
            draw.ellipse((x - 24, y - 23, x + 24, y + 21), fill=highlight, outline=dark, width=3)
    elif kind == "powder":
        draw.line([(182, 106), (211, 71), (243, 78)], fill=highlight, width=7)
        draw.rounded_rectangle((122, 105, 240, 261), 34, fill=(114, 76, 59), outline=dark, width=5)
        for y in (134, 216):
            draw.rounded_rectangle((114, y, 247, y + 16), 6, fill=metal, outline=dark, width=3)
        draw.polygon([(182, 159), (200, 182), (182, 205), (164, 182)], fill=highlight, outline=dark)
    else:
        draw.polygon([(179, 61), (242, 121), (258, 190), (180, 285), (103, 190), (117, 121)],
                     fill=metal, outline=dark, width=6)
        draw.polygon([(180, 89), (216, 154), (180, 248), (144, 154)],
                     fill=highlight, outline=dark, width=3)
    return image.rotate(variant % 15 - 7, resample=Image.Resampling.BICUBIC)


def card(name: str, logical: str, tier: int, kind: str, fonts: list[Path]) -> Image.Image:
    image = backing(tier).copy()
    _, metal = TIERS[tier]
    variant = int(logical.split("_")[1])
    metal = tuple(min(255, c + (variant * (i + 5) % 43) - 15) for i, c in enumerate(metal))
    image.alpha_composite(emblem(kind, metal, variant), (20, 55))
    draw = ImageDraw.Draw(image)
    draw.line((52, 424, 348, 424), fill=metal, width=2)
    size = min(32, 296 // len(name))
    glyphs = [(char, face(str(select_glyph(fonts, char)), size)) for char in name]
    x = (400 - sum(font.getlength(c) for c, font in glyphs)) / 2
    for char, font in glyphs:
        draw.text((x, 465), char, font=font, anchor="ls", fill=(247, 236, 207))
        x += font.getlength(char)
    mark = ImageFont.load_default(size=16)
    draw.text((200, 508), f"COMPAT / {logical}", font=mark, anchor="mm", fill=metal)
    return image


def plate(name: str, suffix: str, fonts: list[Path], palette: str) -> Image.Image:
    size = PLATE_SIZES[suffix]
    image, _ = render(name, size, fonts, palette)
    scale = size[0] // 256
    # Keep the transparent canvas and reserve the lower-right trim for a small
    # attribution stamp that stays outside the centered name.
    draw = ImageDraw.Draw(image)
    draw.text((242 * scale, 59 * scale), "COMPAT", anchor="rb",
              font=ImageFont.load_default(size=7 * scale), fill=(221, 214, 190, 220))
    return image
