"""The v12 cloud backgrounds and the measured vertical brush silhouette."""
from __future__ import annotations

from functools import lru_cache

import cv2
import numpy as np
from PIL import Image, ImageDraw

from tools.card_facelift.v12_trim import BIG, LANCZOS

S = 4
CREST_CENTER = {"human": 23.75, "oni": 22.50, "evil": 22.75}

# Knots fitted to exposed pigment, excluding the inscription, frame and portrait.
BRUSH_Y = [18, 74, 85, 96, 108, 120, 135, 150, 165, 190, 225]
BRUSH_COLORS = {
    'oni': [(12, 9, 11), (12, 9, 11), (16, 11, 15), (58, 26, 32),
            (99, 60, 79), (151, 84, 120), (183, 109, 150), (206, 141, 183),
            (212, 167, 195), (224, 176, 201), (236, 175, 201)],
    'evil': [(5, 6, 7), (5, 6, 7), (9, 10, 12), (24, 28, 40),
             (73, 76, 95), (96, 105, 121), (106, 112, 142), (132, 142, 165),
             (137, 147, 181), (146, 153, 206), (152, 158, 224)],
    'human': [(8, 10, 4), (8, 10, 4), (18, 22, 7), (40, 46, 16),
              (88, 104, 30), (137, 160, 41), (165, 195, 59), (181, 211, 66),
              (186, 219, 65), (188, 222, 67), (189, 225, 70)],
}


BRUSH_SCALE = 8
def spline(points):
    # Catmull-Rom interpolation through measured envelope/slot samples.
    points = np.asarray(points, dtype=float)
    padded = np.vstack((2*points[0]-points[1], points, 2*points[-1]-points[-2]))
    t = np.linspace(0, 1, 33, endpoint=False)[:, None]
    curves = []
    for a, b, c, d in zip(padded, padded[1:], padded[2:], padded[3:]):
        curves.append(.5*(2*b + (c-a)*t + (2*a-5*b+4*c-d)*t**2 + (-a+3*b-3*c+d)*t**3))
    return np.vstack((*curves, points[-1]))


BRUSH_Y_EDGE = (18, 40, 60, 90, 120, 145, 155, 167, 175)
BRUSH_LEFT = (10.5, 11.3, 11.1, 10.7, 9.5, 8.0, 7.7, 7.8, 8.5)
BRUSH_RIGHT = (35.2, 36.0, 35.4, 35.0, 34.9, 30.8, 26.0, 24.9, 24.5)


def brush_coverage():
    # Trace the right silhouette as one spline from the crest to the longest tip.
    left_tip = (12.5, 198)
    middle_tip = (19.5, 216)
    right_tip = (27.0, 235)
    left_slot = (12.3, 174)
    right_slot = (19.1, 178)
    outer_right = [*zip(BRUSH_RIGHT, BRUSH_Y_EDGE),
                   (24.0, 190), (24.1, 203), (24.8, 216), (26.0, 228), right_tip]
    outer_left = [*zip(BRUSH_LEFT, BRUSH_Y_EDGE),
                  (9.1, 181), (10.3, 189), left_tip]
    paths = (
        outer_right,
        [right_slot, (19.8, 188), (21.0, 202), (22.9, 217), (25.2, 229), right_tip][::-1],
        [right_slot, (19.15, 189), (19.25, 202), middle_tip],
        [left_slot, (13.4, 184), (15.2, 199), (17.5, 211), middle_tip][::-1],
        [left_slot, (12.35, 181), (12.4, 191), left_tip],
        outer_left[::-1],
    )
    points = np.vstack([spline(edge) for edge in paths])
    mask = Image.new('L', (180*BRUSH_SCALE, 240*BRUSH_SCALE))
    ImageDraw.Draw(mask).polygon(
        [(round(x*BRUSH_SCALE), round(y*BRUSH_SCALE)) for x, y in points], fill=255)
    return mask


def opaque_brush(faction):
    mask = brush_coverage()
    alpha = np.asarray(mask.resize((180*S, 240*S), Image.Resampling.BOX))
    assert not alpha[:18*S].any()
    assert np.all(alpha[18*S:170*S, round(CREST_CENTER[faction]*S)] == 255)
    y = np.arange(240*S)/S
    colors = np.array(BRUSH_COLORS[faction])
    gradient = np.column_stack([np.interp(y, BRUSH_Y, channel) for channel in colors.T])
    gradient = cv2.GaussianBlur(gradient[:, None], (1, 0), 1, sigmaY=2*S)[:, 0]
    return as_layer(np.broadcast_to(gradient[:, None], (*alpha.shape, 3)), alpha/255)


def inset_shadow(card):
    # The gap between the metal rim and brush shows the backdrop without this inset.
    x = np.arange(card.width)/S
    y = np.arange(card.height)/S
    horizontal = np.minimum(np.clip((x-4.5)/1.5, 0, 1), np.clip((14-x)/2, 0, 1))
    vertical = np.minimum(np.clip((y-27)/6, 0, 1), np.clip((107-y)/14, 0, 1))
    shadow = Image.new('RGBA', card.size, (7, 8, 10))
    shadow.putalpha(Image.fromarray(np.rint(vertical[:, None]*horizontal*255).astype(np.uint8)))
    card.alpha_composite(shadow)


def as_layer(rgb, alpha):
    return Image.fromarray(np.dstack((rgb, np.clip(alpha * 255, 0, 255))).astype("uint8"))
@lru_cache(maxsize=1)
def base_background():
    yy, xx = np.mgrid[:BIG[1] * S, :BIG[0] * S].astype(np.float32) / S
    rng = np.random.default_rng(20261207)

    def noise(height, width):
        return cv2.resize(rng.standard_normal((height, width)).astype(np.float32),
                          (BIG[0] * S, BIG[1] * S), interpolation=cv2.INTER_CUBIC)

    cloud = noise(7, 6) * .23 + noise(15, 12) * .12
    glow = np.exp(-(((xx - 105) / 61) ** 2 + ((yy - 85) / 76) ** 2))
    glow = np.clip(glow + (1 - .5 * glow) * cloud * .45, 0, 1)
    fine = noise(44, 34) * 2.5 + rng.normal(0, 1.2, glow.shape)
    edge = np.array((48, 58, 56))
    upper = np.clip((152 - yy) / 46, 0, 1)
    upper = .66 * upper * upper * (3 - 2 * upper)
    focus = np.exp(-(((xx - 106) / 35) ** 2 + ((yy - 77) / 49) ** 2))
    glow = glow * (1 - upper) + np.clip(focus * (1 + cloud * .28), 0, 1) * upper
    values = edge + glow[..., None] * (np.array((195, 204, 198)) - edge) + fine[..., None]
    values += upper[..., None] * (1 - glow[..., None]) * np.array((-13, -6, -7))
    return Image.fromarray(values.clip(0, 255).astype(np.uint8)).convert("RGBA").resize(BIG, LANCZOS)


# RGB means and cloud exposures measured on exposed paint shared by the original
# screenshot donors. Keep the reference precision at RGB quantization boundaries.
CLOUD_SAMPLES = {
    (3, "human"): ((181.62765957446808, 197.548463356974, 212.6146572104019), .4639236032962799),
    (5, "human"): ((58.38819523269012, 30.258796821793418, 6.721906923950057), .4659818708896637),
    (7, "human"): ((111.30478309232481, 64.76195773081201, 27.656284760845384), .4637240171432495),
    (3, "oni"): ((220.64562118126273, 206.0142566191446, 214.9307535641548), .5123462677001953),
    (5, "oni"): ((5.1078838174273855, 48.70954356846473, 19.33609958506224), .45651593804359436),
    (7, "oni"): ((20.261146496815286, 90.828025477707, 51.06369426751592), .4398263394832611),
    (3, "evil"): ((204.83475298126064, 195.05621805792163, 216.04599659284497), .46927300095558167),
    (5, "evil"): ((36.27911646586345, 75.38152610441767, 8.504016064257028), .4655624330043793),
    (7, "evil"): ((63.79529411764706, 93.65176470588236, 20.44), .4660361707210541),
}
G5_TINT = {"human": ((1.24, .75, 1.5), 1), "oni": ((.33, 1.42, .64), 1.55)}


@lru_cache(maxsize=1)
def backdrop_field():
    gray = np.asarray(base_background().convert("L"))
    y, x = np.ogrid[:BIG[1], :BIG[0]]
    radial = np.exp(-(((x - 106) / 87) ** 2 + ((y - 61) / 108) ** 2))
    t = (y + 0.5) / BIG[1]
    vertical = 1 - t * t * (3 - 2 * t)
    return (0.70 * gray / 255 + 0.13 * radial + 0.17 * vertical).astype(np.float32)


def background(grade: int, faction: str) -> Image.Image:
    if grade == 1:
        return base_background().copy()
    sample, anchor = CLOUD_SAMPLES[grade, faction]
    mean = np.array(sample)
    if grade == 5 and faction in G5_TINT:
        tint, gain = G5_TINT[faction]
        hue = np.asarray(tint)
        luma = np.array((.299, .587, .114))
        mean = hue * ((mean @ luma) / (hue @ luma)) * gain
    exposure = (backdrop_field()[..., None] / anchor) ** (1.75 if grade == 3 else 1.45)
    black = 2 + .055 * mean
    delta = (mean - black) * (exposure - 1)
    # A continuous highlight shoulder keeps bright cloud centres from clipping.
    headroom = np.maximum(255 - mean, 1)
    highlight = -headroom * np.expm1(-np.maximum(delta, 0) / headroom)
    rgb = mean + np.minimum(delta, 0) + highlight
    return Image.fromarray(np.rint(rgb).clip(0, 255).astype(np.uint8)).convert("RGBA")
