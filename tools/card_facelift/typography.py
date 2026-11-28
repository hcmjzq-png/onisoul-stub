"""Yuji Syuku per-glyph fallbacks and the approved native dry-brush wash."""
from __future__ import annotations

from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter
from tools.skillplate_fonts import select_glyph
from tools.card_facelift.specs import COLORS

K = 6


def name_layout(length: int) -> tuple[float, float, float]:
    """Retain pilot metrics through six glyphs; fit long names above the badge."""
    if length < 1:
        raise ValueError("empty card name")
    step = min(30., 150./max(length-1, 1))
    return step, min(30., step), min(33., step+3)


def dilate(mask: Image.Image, radius: float) -> Image.Image:
    r = max(0, round(radius*K))
    if not r:
        return mask.copy()
    return Image.fromarray(cv2.dilate(np.asarray(mask), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (r*2+1, r*2+1))))


def layer(color: tuple, alpha: Image.Image) -> Image.Image:
    result = Image.new("RGBA", alpha.size, (*color, 0))
    result.putalpha(alpha)
    return result


def brush_name(name: str, fonts: list[Path]) -> tuple[Image.Image, Image.Image, list[dict]]:
    mask = Image.new("L", (180*K, 240*K))
    size = 34 if len(name) == 5 else 34.5
    step, max_width, max_height = name_layout(len(name))
    proof = []
    for i, char in enumerate(name):
        path = select_glyph(fonts, char)
        if char.isspace():
            proof.append(dict(char=char, font=path.name, cmap_and_non_notdef=True))
            continue
        tmp = Image.new("L", (85*K, 85*K))
        ImageDraw.Draw(tmp).text((8*K, 4*K), char, font=ImageFont.truetype(str(path), round(size*K)), fill=255)
        if tmp.getbbox() is None:
            raise ValueError("empty rendered glyph: "+char)
        glyph = tmp.crop(tmp.getbbox())
        ratio = min(1, max_width*K/glyph.width, max_height*K/glyph.height)
        glyph = glyph.resize((round(glyph.width*ratio), round(glyph.height*ratio)), Image.Resampling.LANCZOS)
        glyph = dilate(glyph, .30 if path == fonts[0] else .10)
        cx, cy = 21.3*K, (60+i*step)*K
        mask.paste(glyph, (round(cx-glyph.width/2), round(cy-glyph.height/2)), glyph)
        proof.append(dict(char=char, font=path.name, cmap_and_non_notdef=True))
    outline = dilate(mask, 1.75)
    shadow = dilate(mask, 2.15).filter(ImageFilter.GaussianBlur(.7*K)).point(lambda p: round(p*.64))
    result = Image.new("RGBA", mask.size)
    for color, alpha in (((0, 0, 0), shadow), ((0, 1, 2), outline), ((255, 253, 246), mask)):
        result.alpha_composite(layer(color, alpha))
    return result, outline, proof


def ink_wash(spec: dict, native_brush: Image.Image) -> Image.Image:
    """Input is eff3_100001 crop [192,294,505,402], never a synthetic ellipse."""
    end = 60+(len(spec["name"])-1)*name_layout(len(spec["name"]))[0]
    width, height = 43, 198
    raw = native_brush.getchannel("A").transpose(Image.Transpose.ROTATE_270).resize(
        (width*K, height*K), Image.Resampling.LANCZOS)
    src = np.asarray(raw).astype(float)/255
    yy, xx = np.mgrid[:src.shape[0], :src.shape[1]]
    mapx = (xx+1.1*K*np.sin(yy/(39*K))+.45*K*np.sin(yy/(8.7*K))).astype(np.float32)
    mapy = (yy-(xx/(width*K)-.5)*4.5*K).astype(np.float32)
    alpha = cv2.remap(src.astype(np.float32), mapx, mapy, cv2.INTER_CUBIC, borderMode=cv2.BORDER_CONSTANT)
    grain = np.random.default_rng(5757+len(spec["name"])).normal(1, .035, alpha.shape).astype(np.float32)
    alpha = np.clip(alpha*grain, 0, 1)
    distance = cv2.distanceTransform((alpha > .45).astype(np.uint8), cv2.DIST_L2, 5)/(K*6)
    edge = np.maximum(np.clip(1-distance, 0, 1)*.72, np.clip(((yy/K+37)-(end+15))/42, 0, 1)*.82)
    cfg = COLORS[spec["faction"]]
    core, color = np.array(cfg["core"]), np.array(cfg["edge"])
    rgba = np.zeros((*alpha.shape, 4), np.uint8)
    rgba[:, :, :3] = np.clip(core+(color-core)*edge[:, :, None], 0, 255)
    rgba[:, :, 3] = np.clip(alpha*.93*255, 0, 255)
    result = Image.new("RGBA", (180*K, 240*K))
    result.alpha_composite(Image.fromarray(rgba), (-K, 37*K))
    return result
