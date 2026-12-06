"""Native crest and capsule with the v12 supersampled metal trim."""
from __future__ import annotations

import numpy as np
from PIL import Image, ImageChops, ImageDraw

BIG = (180, 240)
SMALL = (120, 160)
GRADES = (1, 3, 5, 7)
AA = 8
AA_SIZE = (BIG[0] * AA, BIG[1] * AA)
LANCZOS = Image.Resampling.LANCZOS
BADGE_CROP = (111, 211, 180, 240)

# Contours trace the uninterrupted metal in the native v43 frame slices.
BADGE_OUTLINES = {
    'human': ((120, 231.1), (124.7, 230), (130.3, 226.1), (137.8, 224), (146, 223.6),
              (171.8, 224), (176.3, 222.7), (180, 223), (180, 240), (133.8, 240),
              (128, 237.3), (124.7, 234.8), (120, 233.1)),
    'oni': ((115.2, 229.1), (120.6, 231.3), (126.4, 231.9), (127.6, 227.1), (132, 224.8),
            (141.1, 223.1), (166.7, 223.1), (176.9, 224.1), (180, 225.3), (180, 240),
            (130, 240), (125.9, 237.1), (120.4, 235.1), (116.9, 232.4)),
    'evil': ((120.3, 231.7), (126.2, 230.5), (132.5, 226.4), (139.4, 224.3), (148, 224),
             (171.3, 224), (176.2, 222.6), (180, 223.3), (180, 240), (137.6, 240),
             (131.6, 237.7), (126.4, 234.8), (120.3, 233.1)),
}
METAL_TONES = {
    'human': ((3, 4, 4), (12, 9, 6), (63, 44, 16), (143, 107, 38),
              (204, 163, 69), (247, 220, 131), (255, 246, 192)),
    'oni': ((4, 3, 5), (14, 7, 8), (66, 26, 21), (147, 65, 43),
            (215, 107, 66), (250, 169, 117), (255, 224, 191)),
    'evil': ((4, 4, 8), (12, 10, 22), (49, 39, 76), (111, 99, 152),
             (176, 166, 209), (225, 219, 244), (253, 248, 255)),
}
GLYPH_TONES = {
    3: ((216, 216, 255), (126, 121, 232)),
    5: ((255, 249, 204), (230, 198, 105)),
    7: ((255, 211, 191), (241, 119, 96)),
}
G5_INLAYS = {
    'human': (39, 40, 45),
    'oni': (106, 10, 32),
    'evil': (24, 35, 110),
}
G7_INLAYS = {
    'human': ((21, 20, 25), (61, 58, 65)),
    'oni': ((139, 9, 35), (228, 43, 65)),
    'evil': ((38, 28, 117), (83, 63, 216)),
}


def polygon(mask, points, fill=255):
    # Place the vertices on the supersampled pixel-centre grid.
    ImageDraw.Draw(mask).polygon([(round(x * AA - .5), round(y * AA - .5)) for x, y in points],
                                 fill=fill)


def coverage(mask):
    return mask.resize(BIG, Image.Resampling.BOX)


def badge_mask(faction):
    mask = Image.new('L', AA_SIZE)
    polygon(mask, BADGE_OUTLINES[faction])
    return coverage(mask)


def original_badge(native, faction):
    mask = ImageChops.multiply(native.getchannel('A'), badge_mask(faction))
    badge = native.copy()
    badge.putalpha(mask)
    return badge


def badge_shell(native, faction):
    """Recolour the native metal while preserving the cavity and its bevel."""
    light = np.asarray(native.convert('L'), dtype=np.float32).copy()
    # The donor numeral sits between two uninterrupted stretches of black cavity.
    rows = slice(227, 237)
    left = np.median(light[rows, 142:145], axis=1)[:, None]
    right = np.median(light[rows, 166:170], axis=1)[:, None]
    t = np.arange(1, 22) / 22
    light[rows, 145:166] = left * (1 - t) + right * t
    rgb = np.stack([np.interp(light, (0, 26, 68, 130, 188, 235, 255), channel)
                    for channel in np.asarray(METAL_TONES[faction]).T], axis=-1)
    alpha = np.asarray(badge_mask(faction))
    rgb[alpha == 0] = 0
    return Image.fromarray(np.dstack((np.rint(rgb), alpha)).astype(np.uint8))


def badge_lettering(grade, font):
    glyph = f'G{grade}'
    mask = Image.new('L', AA_SIZE)
    x0, y0, x1, y1 = font.getbbox(glyph)
    position = (round(156 * AA - (x0 + x1) / 2), round(232.1 * AA - (y0 + y1) / 2))
    ImageDraw.Draw(mask).text(position, glyph, font=font, fill=255)
    alpha = coverage(mask)
    top, bottom = np.asarray(GLYPH_TONES[grade])
    _, first, _, end = alpha.getbbox()
    t = ((np.arange(BIG[1]) - first) / max(end - first - 1, 1)).clip(0, 1)[:, None]
    ramp = np.rint(top + t * (bottom - top)).astype(np.uint8)
    layer = Image.fromarray(np.broadcast_to(ramp[:, None, :], (*BIG[::-1], 3))).convert('RGBA')
    layer.putalpha(alpha)
    return layer


def native_frame(native):
    """Keep the native crest and rails, with clean rail continuations behind the badge."""
    pixels = np.asarray(native).copy()
    y, x = np.ogrid[:BIG[1], :BIG[0]]
    rails = (y < 14) | (y >= 235) | (x < 8) | (x >= 176)
    pixels[~rails] = 0
    pixels[211:235, 176:] = np.median(pixels[196:210, 176:], axis=0).astype(np.uint8)
    pixels[235:, 111:] = np.median(pixels[235:, 98:111], axis=1, keepdims=True).astype(np.uint8)
    return Image.fromarray(pixels)


def restore_crest(frame, native):
    crest = native.crop((0, 0, 57, 48))
    mask = Image.new('L', AA_SIZE)
    polygon(mask, ((0, 0), (44, 0), (57, 10), (57, 19), (52, 27),
                   (44, 32), (43, 43), (33, 48), (0, 48)))
    alpha = coverage(mask).crop((0, 0, 57, 48))
    crest.putalpha(ImageChops.multiply(crest.getchannel('A'), alpha))
    frame.alpha_composite(crest)


def g3_ornament():
    top = Image.new('L', AA_SIZE)
    left = Image.new('L', AA_SIZE)
    polygon(top, ((146, 1.5), (177.5, 1.5), (177.5, 12), (135, 12)))
    polygon(left, ((1, 202), (8, 198), (8, 239), (1, 239)))
    left.paste(0, (0, 239 * AA, *AA_SIZE))
    stripes = Image.new('L', AA_SIZE)
    for x in np.arange(140, 192, 7.2):
        polygon(stripes, ((x, 0), (x + 3.9, 0), (x + 3.9 - 14, 14), (x - 14, 14)))
    for y in np.arange(201, 253, 7.2):
        polygon(stripes, ((0, y), (10, y - 9), (10, y - 9 + 3.9), (0, y + 3.9)))
    y, x = np.ogrid[:BIG[1], :BIG[0]]
    window = ImageChops.lighter(top, left)
    slot = np.asarray(coverage(window), dtype=float)
    slashes = np.asarray(coverage(ImageChops.multiply(stripes, window)))
    fraction = np.divide(slashes, slot, out=np.zeros_like(slot), where=slot > 0)
    light = .60 + .18 * np.cos((x - .4 * y) / 13) + .16 * np.cos((np.where(y < 14, y, x) - 5) / 2)
    dark, bright = np.array((142, 93, 42)), np.array((250, 221, 151))
    metal = dark + light[..., None] * (bright - dark)
    metal[14:] = (metal[14:] * 1.15).clip(0, 255)
    ground = np.array((97, 68, 34))
    rgb = ground + fraction[..., None] * (metal - ground)
    layer = Image.fromarray(np.rint(rgb).astype(np.uint8)).convert('RGBA')
    layer.putalpha(Image.fromarray(np.rint(slot * (.55 + fraction * (1 - .55))).astype(np.uint8)))
    return layer


def smoothstep(position, first, last):
    t = np.clip((position - first) / (last - first), 0, 1)
    return t * t * (3 - 2 * t)


def sample_grid(box):
    x0, y0, x1, y1 = box
    y, x = np.ogrid[y0 * AA:y1 * AA, x0 * AA:x1 * AA]
    return (x + .5) / AA, (y + .5) / AA


def paste_slot(layer, box, rgb, opacity):
    x0, y0, x1, y1 = box
    size = (x1 - x0, y1 - y0)
    shape = (size[1] * AA, size[0] * AA)
    high = Image.fromarray(np.rint(np.broadcast_to(rgb, (*shape, 3))).astype(np.uint8)).convert('RGBA')
    high.putalpha(Image.fromarray(np.rint(255 * np.broadcast_to(opacity, shape)).astype(np.uint8)))
    layer.paste(high.resize(size, Image.Resampling.BOX), box[:2])


def gold_stripes(x, y, faction):
    # The projection measures each 6 px band perpendicular to its 45° edges.
    phase = ((x + y) / np.sqrt(2) + 2) % 12
    champagne = np.array((244, 215, 122))
    gold = np.array((198, 150, 58))
    shine = np.interp(phase, (0, .75, 2.0, 6), (.78, 1, .96, 0))
    metal = gold + shine[..., None] * (champagne - gold)
    ground = np.asarray(G5_INLAYS[faction])
    return np.where((phase < 6)[..., None], metal, ground)


def gold_plates(along, depth, height, pitch, faction):
    face = (depth / height).clip(0, 1)
    # Two slopes form the folded, oblique cuts across the full slot height.
    offset = np.interp(face, (0, .37, 1), (0, .055, .29))
    width = np.interp(face, (0, .37, .62, 1), (.70, .74, .68, .66)) * pitch
    phase = (along + offset * pitch) % pitch
    bevel = width - phase
    dark = np.array((185, 135, 45))
    gold = np.array((248, 224, 136))
    platinum = np.array((255, 245, 195))
    sheen = np.interp(face, (0, .22, .57, .82, 1), (.95, 1, .90, .77, .44))
    metal = dark + sheen[..., None] * (gold - dark)
    metal = np.where(((bevel < 2.4) | (depth > height - .7))[..., None], dark, metal)
    metal = np.where(((depth < .95) & (bevel >= 2.4))[..., None], platinum, metal)
    gem_dark, gem_light = np.asarray(G7_INLAYS[faction])
    gem_shine = np.interp(face, (0, .24, .68, 1), (.30, 1, .87, .26))
    gem = gem_dark + gem_shine[..., None] * (gem_light - gem_dark)
    return np.where((phase < width)[..., None], metal, gem)


def g7_fine_rim(layer, faction):
    # Stop at the antialiased badge silhouette so its edge pixels keep the v2 backing.
    y, x = np.ogrid[:BIG[1], :BIG[0]]
    right = (x == 178) & (y >= 13) & (y < 239)
    bottom = (y == 238) & (x >= 57) & (x <= 178)
    rim = (right | bottom) & (np.asarray(badge_mask(faction)) == 0)
    highlight = .68 + .32 * np.cos(np.where(right, y, x) / 34) ** 2
    bronze = np.array((168, 119, 43))
    gold = np.array((249, 221, 132))
    pixels = np.asarray(layer).copy()
    pixels[rim, :3] = np.rint(bronze + highlight[rim, None] * (gold - bronze)).astype(np.uint8)
    pixels[rim, 3] = 255
    return Image.fromarray(pixels)


def high_grade_ornament(grade, faction):
    layer = Image.new('RGBA', BIG)
    top = (42, 1, 178, 13)
    x, y = sample_grid(top)
    if grade == 5:
        gold = gold_stripes(x, y, faction)
        opacity = ((y >= 1.5) & (y < 12)) * smoothstep(x, 42, 68)
    else:
        gold = gold_plates(x + 11, y - 1, 12, 38, faction)
        opacity = smoothstep(x, 42, 61)
    paste_slot(layer, top, gold, opacity)

    # Half-open bounds keep the x=0 and y=239 outer rim outside the 8× raster.
    # The upright and foot use one clipping mask at the joint.
    right, start, end, foot = (7, 170, 43, 234) if grade == 5 else (8, 152, 57, 233)
    corner = (1, start, end, 239)
    x, y = sample_grid(corner)
    opacity = (x < right) | (y >= foot)
    if grade == 5:
        gold = gold_stripes(x, y, faction)
    else:
        from_left, from_bottom = x - 1, 239 - y
        height = np.where(from_left <= from_bottom, right - 1, 239 - foot)
        gold = gold_plates(x + y - 235, np.minimum(from_left, from_bottom), height, 26, faction)
    paste_slot(layer, corner, gold, opacity)
    return g7_fine_rim(layer, faction) if grade == 7 else layer
