"""Replace the grade numeral without resampling the card or its ornament."""
from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps


def digit_box(small: bool) -> tuple[int, int, int, int]:
    ratio = 2 / 3 if small else 1
    return tuple(round(value * ratio) for value in (159, 226, 168, 236))


def _numeral_mask(grade: int, font: Path | None) -> Image.Image:
    face = ImageFont.truetype(str(font), 48) if font else ImageFont.load_default(size=48)
    mask = Image.new("L", (128, 80))
    ImageDraw.Draw(mask).text((5, 0), str(grade), font=face, fill=255)
    return mask.crop(mask.getbbox())


def replace_grade(
    image: Image.Image, grade: int, small: bool, font: Path | None = None,
) -> Image.Image:
    """Use the facelift numeral box on the native 120x160/180x240 card."""
    if grade not in range(1, 11):
        raise ValueError("grade must be G1-G10")
    if grade == 1:
        return image.copy()

    result = image.convert("RGBA")
    box = digit_box(small)
    patch = np.array(result.crop(box))
    rgb = patch[:, :, :3]
    neutral = (rgb.mean(axis=2) > 43) & (np.ptp(rgb, axis=2) < 65)
    rgb[neutral] = 0
    numeral_box = Image.fromarray(patch)
    ratio = 2 / 3 if small else 1
    width = numeral_box.width if grade == 10 else max(3, round((6 if grade == 4 else 5) * ratio))
    height = max(5, round(8 * ratio))
    mask = _numeral_mask(grade, font).resize((width, height), Image.Resampling.LANCZOS)
    if small and font is None:
        mask = ImageOps.autocontrast(mask)
    left = (numeral_box.width - width) // 2 if grade == 10 else round(163 * ratio - width / 2) - box[0]
    top = round(227 * ratio) - box[1]
    numeral_box.paste((255, 255, 255, 255), (left, top, left + width, top + height), mask)
    numeral_box.putalpha(Image.fromarray(patch[:, :, 3]))
    result.paste(numeral_box, box[:2])
    return result
