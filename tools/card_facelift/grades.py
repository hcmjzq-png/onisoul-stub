"""Replace only the tiny printed numeral; retain native G, ornament and portrait."""
from __future__ import annotations

from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFont


def digit_box(small: bool) -> tuple[int, int, int, int]:
    ratio = 2/3 if small else 1
    return tuple(round(v*ratio) for v in (159, 226, 168, 236))


def replace_grade(image: Image.Image, grade: int, small: bool, font: Path) -> Image.Image:
    """v2/v3 upright Arial Bold numeral recipe; no resampling of other pixels."""
    if grade not in range(1, 8):
        raise ValueError("grade must be G1-G7")
    if grade == 1:
        return image.copy()
    ratio = 2/3 if small else 1
    arr = np.asarray(image.convert("RGBA")).copy()
    x0, y0, x1, y1 = digit_box(small)
    patch = arr[y0:y1, x0:x1, :3]
    value = patch.astype(float)
    neutral = (value.mean(2) > 43) & ((value.max(2)-value.min(2)) < 65)
    patch[neutral] = 0
    result = Image.fromarray(arr)
    mask = Image.new("L", (80, 80))
    ImageDraw.Draw(mask).text((5, 0), str(grade), font=ImageFont.truetype(str(font), 48), fill=255)
    mask = mask.crop(mask.getbbox()).resize(
        (max(3, round((6 if grade == 4 else 5)*ratio)), max(5, round(8*ratio))),
        Image.Resampling.LANCZOS)
    white = Image.new("RGBA", mask.size, (255, 255, 255, 0))
    white.putalpha(mask)
    result.alpha_composite(white, (round(163*ratio-mask.width/2), round(227*ratio)))
    before, after = np.asarray(image), np.asarray(result)
    changed = np.any(before != after, axis=2)
    changed[y0:y1, x0:x1] = False
    if changed.any():
        raise ValueError("grade replacement escaped numeral box")
    return result
