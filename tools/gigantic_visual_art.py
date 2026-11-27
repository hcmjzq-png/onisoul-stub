"""Original Capcom renders -> clean 2014 menu/battle compositions and atlas."""
from __future__ import annotations

import json
import math
from pathlib import Path
import random
import struct

from PIL import Image, ImageDraw, ImageFilter

from tools.skillplate_fonts import face, select_glyph

ATLAS_SIZE = (2048, 1024)
BACKGROUND_BOX = (0, 0, 1280, 720)
PLATE_BOX = (0, 728, 1280, 856)
SAFE_BOX = (340, 140, 955, 515)
TITLE_NAMES = {1: "大玄武教經", 2: "大菩仁"}
# Source-pixel scale and screen translation, measured against the official
# 1280x720 menu and right-weighted battle references supplied by the owner.
LAYOUTS = {
    ("menu", 1): (.84, -245, 0),
    ("menu", 2): (850 / 640, 180, 65),
    ("battle", 1): (.72, 145, 0),
    ("battle", 2): (1.28, 477, 65),
}


def rgba_pixels(image: Image.Image):
    return struct.iter_unpack("4B", image.tobytes())


def names_from_table(path: Path) -> dict[int, str]:
    document = json.loads(path.read_bytes())
    table = document.get("monsterMessage", document.get("message", document))
    return {boss: table[f"MONSTER_MSG_NAME_2_{boss:05}_01"]["tw"] for boss in (1, 2)}


def display_names_from_table(path: Path) -> dict[int, str]:
    """Read identity from the actual table; apply the owner's traditional title."""
    names = names_from_table(path)
    if names[1] not in {"大玄武教经", "大玄武教經", "大玄武教経"} or names[2] != TITLE_NAMES[2]:
        raise ValueError("unexpected original monster identity")
    return dict(TITLE_NAMES)


def extract_subject(source: Image.Image, boss: int) -> Image.Image:
    """Unmatte original black/white backgrounds without inventing creature pixels.

    White-background edge C = a*F + (1-a)*255 is inverted per pixel. Exterior
    red glow retains fractional alpha and loses its white contamination. Dark
    opaque body interiors remain solid; white gaps between limbs stay empty.
    """
    source = source.convert("RGB")
    rgb = list(struct.iter_unpack("3B", source.tobytes()))
    solid = None
    if boss == 2:
        core = Image.frombytes("L", source.size, bytes(255 if max(c) < 215 else 0 for c in rgb))
        # Erode the solid interior: edge pixels must use inverse white matting,
        # even when JPEG antialiasing makes a contaminated edge darker than 215.
        solid = core.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.GaussianBlur(.6)).tobytes()
    elif boss != 1:
        raise ValueError("expected original boss 001 or 002")
    pixels = bytearray()
    for index, color in enumerate(rgb):
        if boss == 2:
            low, high = min(color), max(color)
            base = (255-low)/255
            alpha = base + (1-base)*solid[index]/255
            if low >= 243 and high-low < 10:
                alpha = 0.
            values = [round(max(0., min(255., (c-255*(1-alpha))/alpha))) for c in color] if alpha else [0,0,0]
        else:
            alpha = min(1., max(color)/64)
            values = [min(255, round(c/alpha)) for c in color] if alpha else [0,0,0]
        pixels.extend((*values, round(alpha*255)))
    return Image.frombytes("RGBA", source.size, bytes(pixels))


def blood_mist(mode: str, boss: int) -> Image.Image:
    """Deterministic low-frequency dark crimson fog on black, never a creature."""
    rng = random.Random(2014)
    noise = Image.new("L", (1,1), 128).resize((320,180))
    for size, amount in ((12,.48),(28,.30),(64,.16),(128,.06)):
        grid = Image.frombytes("L", (size,size), bytes(rng.randrange(256) for _ in range(size*size)))
        noise = Image.blend(noise, grid.resize(noise.size, Image.Resampling.BICUBIC), amount)
    field = noise.tobytes()
    cx = 171 if mode == "menu" else 239
    pixels = bytearray()
    for y in range(180):
        for x in range(320):
            halo = math.exp(-(((x-cx)/83)**2+((y-94)/65)**2))
            wisp = .6 + .4*math.sin(x*.043+y*.071+field[y*320+x]/32)
            shade = halo*(.25+.75*field[y*320+x]/255)*(.55+.45*wisp)
            bottom = min(1., max(0., (180-y)/33))
            edge = min(1., x/24, (319-x)/24, y/14, (179-y)/14)
            red = round(112*shade*bottom*max(0.,edge))
            pixels.extend((red,round(red*.025),round(red*.075)))
    return Image.frombytes("RGB", (320,180), bytes(pixels)).resize((1280,720),Image.Resampling.BICUBIC).convert("RGBA")


def compose_subject(subject: Image.Image, boss: int, mode: str = "menu") -> tuple[Image.Image, dict]:
    scale,x,y = LAYOUTS[mode,boss]
    image = subject.resize((round(subject.width*scale),round(subject.height*scale)),Image.Resampling.LANCZOS)
    if boss == 2:
        alpha = image.getchannel("A")
        image = image.convert("RGB").filter(ImageFilter.UnsharpMask(radius=.65,percent=65,threshold=3)).convert("RGBA")
        image.putalpha(alpha)
    result = blood_mist(mode,boss)
    result.alpha_composite(image,(x,y))
    box = image.getbbox()
    screen_box = [box[0]+x,box[1]+y,box[2]+x,box[3]+y] if box else None
    landmark = (1080,395) if boss==1 else (300,220)
    face = [round(landmark[0]*scale+x),round(landmark[1]*scale+y)]
    return result, dict(source_scale=scale,position=[x,y],subject_bounds=screen_box,face_landmark=face,
                        composition="official_menu_full_frame" if mode=="menu" else "official_battle_right_weighted",
                        background="black_with_dark_crimson_mist",blurred_picture_extension=False)


def compose_background(source: Image.Image, boss: int, mode: str = "menu") -> Image.Image:
    return compose_subject(extract_subject(source,boss),boss,mode)[0]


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
        assignments.append(dict(character=char, font=font.name, family=list(face(str(font),64).getname())))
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
    # A circular dilation produces a rounded outline rather than square corners.
    from PIL import ImageChops
    core = core.resize((1280,128),Image.Resampling.LANCZOS)
    outline = core.copy()
    radius = 6
    for dy in range(-radius,radius+1):
        dx = round(math.sqrt(radius*radius-dy*dy))
        for column in range(-dx,dx+1):
            # Shift with black padding, never wrap around the title canvas.
            shifted = Image.new("L",core.size)
            shifted.paste(core,(column,dy))
            outline = ImageChops.lighter(outline,shifted)
    shadow = outline.filter(ImageFilter.GaussianBlur(3))
    image = Image.new("RGBA", core.size, (0, 0, 0, 0))
    image.paste((0, 0, 0, 210), (0, 0), shadow)
    image.paste((0, 0, 0, 255), (0, 0), outline)
    image.paste((255, 255, 255, 255), (0, 0), core)
    image = image.resize((1280, 128), Image.Resampling.LANCZOS)
    # Normalize fully transparent RGB to zero after antialiasing.
    image.putdata([(r, g, b, a) if a else (0, 0, 0, 0) for r, g, b, a in rgba_pixels(image)])
    return image, dict(text=name, glyphs=assignments, bounds=list(image.getbbox()),
                      fill="pure_white", outline="rounded_black_6px", shadow="black_soft_3px",
                      core_height=round(raw.height/unit))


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


def menu_preview(atlas: Image.Image) -> Image.Image:
    """Clean background plus the actual atlas title at world (0,+269)."""
    result = atlas.crop(BACKGROUND_BOX)
    # world (0,+269) -> screen center (640,91); 128px plate starts y=27.
    result.alpha_composite(atlas.crop(PLATE_BOX), (0, 27))
    return result
