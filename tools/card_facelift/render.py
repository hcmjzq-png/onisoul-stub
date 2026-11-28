"""Approved v3 composition, independent of the packaging/installation layers."""
from __future__ import annotations

import math
from pathlib import Path
import numpy as np
from PIL import Image, ImageFilter
from tools.card_facelift.grades import digit_box, replace_grade
from tools.card_facelift.specs import COLORS
from tools.card_facelift.templates import load_image
from tools.card_facelift.typography import K, brush_name, ink_wash, layer

BACKGROUNDS = Path(__file__).parent/"backgrounds"


def background(spec: dict) -> Image.Image:
    im = load_image(BACKGROUNDS/COLORS[spec["faction"]]["bg"])
    ratio = max(180*K/im.width, 240*K/im.height)*spec["zoom"]
    size = (round(im.width*ratio), round(im.height*ratio))
    im = im.resize(size, Image.Resampling.LANCZOS)
    x, y = round((size[0]-180*K)*.5), round((size[1]-240*K)*.45)
    return im.crop((x, y, x+180*K, y+240*K))


def grade_frame(spec: dict, template: Image.Image, small: bool, digit_font: Path,
                approved_v2: Image.Image | None = None) -> Image.Image:
    if approved_v2 is None:
        return replace_grade(template, spec["grade"], small, digit_font)
    # v3 approval reused v2's final RGB under the native alpha contour. Retain
    # those *semi-transparent* fringe colours too; raw-frame RGB would differ.
    old = np.asarray(approved_v2.crop((0, 0, *template.size)))
    arr = old.copy()
    arr[:, :, 3] = np.asarray(template.getchannel("A"))
    if spec["grade"] != 1:
        x0, y0, x1, y1 = digit_box(small)
        arr[y0:y1, x0:x1] = old[y0:y1, x0:x1]
    return Image.fromarray(arr)


def compose(spec: dict, art: Image.Image, templates: dict, brush: Image.Image,
            fonts: list[Path], digit_font: Path, approved_dir: Path | None = None) -> tuple[dict, dict]:
    if art.size != (1024, 1024):
        raise ValueError("v3 anchors require a 1024x1024 portrait")
    card = background(spec)
    arr = np.asarray(art.convert("RGBA")).copy()
    arr[:160, :, 3] = 0
    rgb = arr[:, :, :3].astype(float)
    lum = (rgb[:, :, 0]*.299+rgb[:, :, 1]*.587+rgb[:, :, 2]*.114)[:, :, None]
    arr[:, :, :3] = np.clip(.92*rgb+.08*lum*np.array(COLORS[spec["faction"]]["tint"]), 0, 255).astype("uint8")
    scale = spec["scale"]*K
    face = spec["face"]
    anchor = [(face[0]+face[2])/2, (face[1]+face[3])/2]
    position = tuple(round(spec["target"][i]*K-anchor[i]*scale) for i in (0, 1))
    art = Image.fromarray(arr).resize((round(1024*scale), round(1024*scale)), Image.Resampling.LANCZOS)
    figure = Image.new("RGBA", card.size)
    figure.alpha_composite(art, position)
    fa = figure.getchannel("A")
    broad, near = fa.filter(ImageFilter.GaussianBlur(5.5*K)), fa.filter(ImageFilter.GaussianBlur(1.8*K))
    air = np.clip((np.asarray(broad).astype(float)*.16+np.asarray(near).astype(float)*.07)*(1-np.asarray(fa)/255), 0, 42).astype("uint8")
    card.alpha_composite(layer(COLORS[spec["faction"]]["air"], Image.fromarray(air)))
    arr = np.asarray(figure).copy()
    y = np.arange(240*K)/K
    t = np.clip((y-155)/85, 0, 1)
    shade = 1-.13*(t*t*(3-2*t))
    arr[:, :, :3] = (arr[:, :, :3].astype(float)*shade[:, None, None]).astype("uint8")
    card.alpha_composite(Image.fromarray(arr))
    card.alpha_composite(ink_wash(spec, brush))
    name, outline, glyphs = brush_name(spec["name"], fonts)
    card.alpha_composite(name)
    dst = [face[i]*spec["scale"]+position[i % 2]/K for i in range(4)]
    protect = [math.floor((dst[0]-5)*K), math.floor((dst[1]-5)*K), math.ceil((dst[2]+5)*K), math.ceil((dst[3]+5)*K)]
    overlap = int(np.count_nonzero(np.asarray(outline.crop(protect))))
    if overlap:
        raise ValueError("name outline intersects face + 5px protection")
    images = {}
    for small, suffix, canvas, core_size in [(True, "_1_02", (128, 256), (120, 160)),
                                            (False, "_1_03", (256, 256), (180, 240))]:
        core = card.resize(core_size, Image.Resampling.LANCZOS).filter(ImageFilter.UnsharpMask(.4, 28, 3))
        reference = load_image(approved_dir/(spec["id"]+"_v2"+suffix+".png")) if approved_dir else None
        frame = grade_frame(spec, templates[(spec["faction"], small)], small, digit_font, reference)
        core.alpha_composite(frame)
        fa, out = np.asarray(frame), np.asarray(core).copy()
        fixed = fa[:, :, 3] == 255
        out[fixed] = fa[fixed]
        image = Image.new("RGBA", canvas)
        image.alpha_composite(Image.fromarray(out))
        images[suffix] = image
    return images, dict(face_box=dst, name_face_overlap=overlap, glyphs=glyphs)
