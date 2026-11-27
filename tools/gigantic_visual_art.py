"""Owner-supplied paintings -> 2014 menu atlas; no creature is drawn in code."""
from __future__ import annotations

import json
import math
from pathlib import Path
import struct

from PIL import Image, ImageDraw, ImageFilter

from tools.skillplate_fonts import face, select_glyph

ATLAS_SIZE = (2048, 1024)
BACKGROUND_BOX = (0, 0, 1280, 720)
PLATE_BOX = (0, 728, 1280, 856)
SAFE_BOX = (340, 140, 955, 515)


def rgba_pixels(image: Image.Image):
    return struct.iter_unpack("4B", image.tobytes())


def names_from_table(path: Path) -> dict[int, str]:
    document = json.loads(path.read_bytes())
    table = document.get("monsterMessage", document.get("message", document))
    return {boss: table[f"MONSTER_MSG_NAME_2_{boss:05}_01"]["tw"] for boss in (1, 2)}


def compose_background(source: Image.Image, boss: int) -> Image.Image:
    """Fit the entire approved painting, with feathered storm-sky extension.

    The smaller 002 fit keeps the right claw clear of the opaque x>=964 log.
    These are editorial transforms of supplied pixels, never synthetic beasts.
    """
    source = source.convert("RGB")
    if abs(source.width / source.height - 16 / 9) > .03:
        raise ValueError("approved artwork must have a 16:9 composition")
    extension = source.resize((1280, 720), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(25))
    extension = Image.blend(extension, Image.new("RGB", extension.size, (5, 9, 17)), .58)
    width, x, y = (900, 198, 60) if boss == 1 else (840, 194, 88)
    height = round(source.height * width / source.width)
    painting = source.resize((width, height), Image.Resampling.LANCZOS)
    # Feather only the outer sky/ground; all creature detail stays intact.
    mask = Image.new("L", painting.size, 0)
    ImageDraw.Draw(mask).rectangle((25, 25, width - 26, height - 26), fill=255)
    mask = mask.filter(ImageFilter.GaussianBlur(13))
    extension.paste(painting, (x, y), mask)
    dark = Image.new("RGBA", extension.size, (1, 4, 10, 0))
    alpha = []
    for row in range(720):
        top = .28 * math.exp(-((row - 85) / 57) ** 2)
        t = max(0., min(1., (row - 485) / 235))
        bottom = .76 * (t * t * (3 - 2 * t))
        alpha.extend([round(255 * max(top, bottom))] * 1280)
    dark.putalpha(Image.frombytes("L", dark.size, bytes(alpha)))
    return Image.alpha_composite(extension.convert("RGBA"), dark).convert("RGB").convert("RGBA")


def lettering(name: str, fonts: list[Path]) -> tuple[Image.Image, dict]:
    """Supersampled white brush lettering, thick black outline, soft shadow."""
    unit = 3
    masks, assignments = [], []
    for char in name:
        font = select_glyph(fonts, char)
        glyph = Image.new("L", (360, 400), 0)
        ImageDraw.Draw(glyph).text((30, 320), char, font=face(str(font), 300), anchor="ls", fill=255)
        box = glyph.getbbox()
        if box is None:
            raise ValueError("empty name glyph: " + char)
        masks.append(glyph.crop(box))
        assignments.append(dict(character=char, font=font.name))
    gap = 9 * unit
    raw = Image.new("L", (sum(m.width for m in masks) + gap * (len(masks) - 1), max(m.height for m in masks)), 0)
    x = 0
    for mask in masks:
        raw.paste(mask, (x, (raw.height - mask.height) // 2))
        x += mask.width + gap
    scale = min(492 * unit / raw.width, 92 * unit / raw.height)
    raw = raw.resize((round(raw.width * scale), round(raw.height * scale)), Image.Resampling.LANCZOS)
    core = Image.new("L", (1280 * unit, 128 * unit), 0)
    core.paste(raw, ((core.width - raw.width) // 2, (core.height - raw.height) // 2 - 2 * unit))
    outline = core.filter(ImageFilter.MaxFilter(13 * unit))
    shadow = outline.filter(ImageFilter.GaussianBlur(3 * unit))
    image = Image.new("RGBA", core.size, (0, 0, 0, 0))
    image.paste((0, 0, 0, 210), (0, 0), shadow)
    image.paste((0, 0, 0, 255), (0, 0), outline)
    image.paste((255, 255, 255, 255), (0, 0), core)
    image = image.resize((1280, 128), Image.Resampling.LANCZOS)
    # Normalize fully transparent RGB to zero after antialiasing.
    image.putdata([(r, g, b, a) if a else (0, 0, 0, 0) for r, g, b, a in rgba_pixels(image)])
    return image, dict(text=name, glyphs=assignments, bounds=list(image.getbbox()),
                      fill="pure_white", outline="black_6px", shadow="black_soft_3px")


def menu_atlas(background: Image.Image, plate: Image.Image) -> Image.Image:
    result = Image.new("RGBA", ATLAS_SIZE, (0, 0, 0, 0))
    result.paste(background.convert("RGB").convert("RGBA"), (0, 0))
    result.paste(plate, (0, 728))
    verify_atlas(result)
    return result


def verify_atlas(image: Image.Image) -> dict:
    if image.mode != "RGBA" or image.size != ATLAS_SIZE:
        raise ValueError("menu must be a 2048x1024 RGBA atlas")
    if image.crop(BACKGROUND_BOX).getchannel("A").getextrema() != (255, 255):
        raise ValueError("menu background must be opaque")
    for box in ((0, 720, 1280, 728), (1280, 0, 2048, 1024), (0, 856, 1280, 1024)):
        if any(image.crop(box).tobytes()):
            raise ValueError("atlas gutter/unused region must be transparent zero")
    plate = image.crop(PLATE_BOX)
    box = plate.getbbox()
    if box is None or box[0] < 380 or box[2] > 900 or box[1] < 0 or box[3] > 128:
        raise ValueError("nameplate exceeds the centered title safe area")
    if (255, 255, 255, 255) not in set(rgba_pixels(plate)):
        raise ValueError("nameplate has no pure white core")
    if any(pixel[:3] != (0, 0, 0) for pixel in rgba_pixels(plate) if pixel[3] == 0):
        raise ValueError("transparent nameplate background is not zero")
    return dict(size=list(image.size), background_alpha=255, zero_gutter=True,
                zero_unused=True, nameplate_bounds=list(box), ezgui_crop=list(PLATE_BOX))


def menu_preview(atlas: Image.Image, name: str, fonts: list[Path]) -> Image.Image:
    """Explicit simulation only: overlays are never included in bundle pixels."""
    result = atlas.crop(BACKGROUND_BOX)
    ui = Image.new("RGBA", result.size)
    draw = ImageDraw.Draw(ui)
    font = face(str(fonts[-1]), 17)
    # Approximate ink-band tint only in the preview, at the measured native box.
    draw.rectangle((322, 13, 1082, 173), fill=(103, 60, 52, 75))
    def panel(box, text, alpha=210):
        draw.rectangle(box, fill=(12, 10, 15, alpha), outline=(167, 133, 65, 240), width=2)
        draw.text((box[0]+12, box[1]+10), text, font=font, fill=(238, 211, 156, 255), spacing=12)
    panel((0, 0, 1279, 44), "離線 UI 構圖模擬 · 原版 1280 × 720 視口 / 未安裝")
    panel((8, 46, 80, 126), "編制")
    panel((85, 46, 157, 126), "賞賜")
    panel((8, 130, 68, 187), "目標")
    panel((15, 178, 335, 428), "羽前（山形）\n階段討伐數\n現在連鎖數\n剩餘連鎖時間\n下一個惡鬼羅剎連鎖\n領主名稱", 165)
    panel((964, 150, 1279, 694), "戰況\n\n原版日誌遮擋區", 242)
    panel((390, 518, 890, 718), "剩餘時間\n首領血量\n\n消耗惡鬼羅剎點數\n合戰開始", 225)
    for column in range(2):
        for row in range(4):
            if column == 1 and row == 0:
                continue
            panel((12+column*200, 567+row*32, 210+column*200, 597+row*32), "排名 / 說明", 235)
    panel((1097, 56, 1279, 116), "城下町")
    draw.rectangle(SAFE_BOX, outline=(102, 219, 205, 170), width=1)
    result = Image.alpha_composite(result, ui)
    # world (0,+269) -> screen center (640,91); 128px plate starts y=27.
    result.alpha_composite(atlas.crop(PLATE_BOX), (0, 27))
    return result
