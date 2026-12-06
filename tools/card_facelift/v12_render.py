"""Render the approved v12 PC card windows at their native visible sizes."""
from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
from PIL import Image, ImageDraw

from tools.card_facelift.batch_render import visible_figure
from tools.card_facelift.specs import SIZES
from tools.card_facelift.v12_paint import CREST_CENTER, S, background, inset_shadow, opaque_brush
from tools.card_facelift.v12_trim import (
    AA, BIG, GRADES, LANCZOS, SMALL, badge_lettering, badge_shell, g3_ornament,
    high_grade_ornament, native_frame, original_badge, restore_crest,
)
from tools.skillplate_fonts import face, select_glyph

NAME_SCALE = 8
NAME_LAYOUT = {1: (58.5, 0, 20), 2: (58.5, 24, 20), 3: (59, 23, 20),
               4: (58.5, 21, 19), 5: (55.5, 18, 19)}
# These two original proof portraits have a hard lower cut, so keep it below the frame.
SHORT_PORTRAITS = {"chara1_01297_01", "chara1_00701_01"}


def name_layout(length: int) -> tuple[float, float, int]:
    if length < 1:
        raise ValueError("empty character name")
    if length in NAME_LAYOUT:
        return NAME_LAYOUT[length]
    step = min(18, 143 / (length - 1))
    return 55.5, step, max(1, min(19, round(step + 1)))


def glyph_path(fonts: tuple[Path, ...], char: str) -> Path:
    if char.isspace() or char in "□�\uffff":
        raise ValueError(f"invalid character name glyph {char!r}")
    return select_glyph(list(fonts), char)


def name_masks(name: str, center: float, fonts: tuple[Path, ...]) -> tuple[Image.Image, Image.Image]:
    white = Image.new("L", (BIG[0] * NAME_SCALE, BIG[1] * NAME_SCALE))
    draw = ImageDraw.Draw(white)
    first_y, step_y, em = name_layout(len(name))
    for index, char in enumerate(name):
        if char.isspace():
            # An original name separator occupies its own cell, with no ink.
            continue
        font = face(str(glyph_path(fonts, char)), em * NAME_SCALE)
        # The em cell always has the crest as its vertical axis; narrow advances
        # are centred within it and never move the following cells.
        x = center * NAME_SCALE - font.getlength(char) / 2
        y = (first_y + index * step_y) * NAME_SCALE
        draw.text((x, y), char, anchor="lm", font=font, fill=255, stroke_width=2)
    radius = round(1.25 * NAME_SCALE)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * radius + 1,) * 2)
    return Image.fromarray(cv2.dilate(np.asarray(white), kernel)), white


def place_portrait(portrait: Image.Image, logical: str) -> Image.Image:
    art, _ = visible_figure(portrait)
    alpha = np.asarray(art.getchannel("A")) > 48
    opaque_rows = np.flatnonzero(alpha.any(axis=1))
    if not opaque_rows.size:
        raise ValueError("portrait has no opaque figure")
    top, bottom = int(opaque_rows[0]), int(opaque_rows[-1]) + 1
    density = alpha[top:top + 390].sum(0)
    columns = np.flatnonzero(density >= min(density.max(), max(20, .38 * density.max())))
    mid = float(np.average(columns, weights=density[columns].astype(float) ** 2))
    cropped = logical in SHORT_PORTRAITS
    scale = .405 if cropped else .450
    x = 104 - mid * scale
    y = 19 - top * scale
    if cropped:
        y = max(y, 237 - bottom * scale)
    figure = Image.new("RGBA", (BIG[0] * S, BIG[1] * S))
    pane = art.resize((round(1024 * scale * S),) * 2, LANCZOS)
    figure.alpha_composite(pane, (round(x * S), round(y * S)))
    return figure


def pad(image: Image.Image, suffix: str) -> Image.Image:
    canvas = Image.new("RGBA", SIZES[suffix])
    canvas.paste(image)
    return canvas


class CardRenderer:
    def __init__(self, native_frames: dict[str, Image.Image], fonts: tuple[Path, ...], digit_font: Path):
        self.fonts = fonts
        self.layers = {}
        g3 = g3_ornament()
        digits = face(str(digit_font), 14 * AA)
        lettering = {grade: badge_lettering(grade, digits) for grade in GRADES[1:]}
        for faction in CREST_CENTER:
            native = native_frames[faction]
            if native.size != BIG or native.mode != "RGBA":
                raise ValueError(f"{faction}: expected a {BIG} RGBA native frame")
            base = native_frame(native)
            shell = badge_shell(native, faction)
            brush = opaque_brush(faction)
            for grade in GRADES:
                if grade == 1:
                    frame, badge = base.copy(), original_badge(native, faction)
                else:
                    trim = g3 if grade == 3 else high_grade_ornament(grade, faction)
                    frame = Image.alpha_composite(base, trim)
                    badge = Image.alpha_composite(shell, lettering[grade])
                restore_crest(frame, native)
                self.layers[faction, grade] = (background(grade, faction), brush, frame, badge)

    @classmethod
    def from_directory(cls, folder: Path, fonts: tuple[Path, ...], digit_font: Path) -> CardRenderer:
        frames = {}
        for faction in CREST_CENTER:
            with Image.open(folder / f"{faction}_v43_frame.png") as frame:
                frames[faction] = frame.convert("RGBA")
        return cls(frames, fonts, digit_font)

    def render(self, logical: str, name: str, faction: str, grade: int, portrait: Image.Image) -> dict[str, Image.Image]:
        if portrait.size != SIZES["_3_01"] or portrait.mode != "RGBA":
            raise ValueError("expected an RGBA 1024x1024 original portrait")
        backdrop, brush, frame, badge = self.layers[faction, grade]
        figure = place_portrait(portrait, logical)
        inset_shadow(figure)
        figure.alpha_composite(brush)
        masks = name_masks(name, CREST_CENTER[faction], self.fonts)
        for mask, tone in zip(masks, (0, 255), strict=True):
            ink = Image.new("RGBA", figure.size, (tone, tone, tone))
            ink.putalpha(mask.resize(figure.size, Image.Resampling.BOX))
            figure.alpha_composite(ink)
        large = Image.alpha_composite(backdrop, figure.resize(BIG, LANCZOS))
        large.alpha_composite(frame)
        large.alpha_composite(badge)
        avatar = large.crop((68, 24, 140, 120)).resize((75, 100), LANCZOS)
        return {"_1_01": pad(avatar, "_1_01"), "_1_02": pad(large.resize(SMALL, LANCZOS), "_1_02"),
                "_1_03": pad(large, "_1_03"), "_3_01": portrait}
