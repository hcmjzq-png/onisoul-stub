"""Adaptive portrait anchors; all painting, frames and ink reuse the v3 recipe."""
from __future__ import annotations

from pathlib import Path
import json
import cv2
import numpy as np
from PIL import Image
from tools.card_facelift.bundles import sha
from tools.card_facelift.render import compose


def visible_figure(art: Image.Image) -> tuple[Image.Image, dict]:
    """Separate disconnected nameplate specks from the largest visible figure.

    Do not erase an arbitrary top strip: a helmet can extend into that strip.
    Keep meaningful adjacent components (weapons, ribbons) below the head.
    """
    arr = np.asarray(art.convert("RGBA")).copy()
    mask = (arr[:, :, 3] > 24).astype("uint8")
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask, 8)
    if count < 2:
        raise ValueError("fully transparent portrait")
    main = 1+int(stats[1:, cv2.CC_STAT_AREA].argmax())
    x, y, w, h, area = map(int, stats[main])
    if area < 1024 or w < 24 or h < 24:
        raise ValueError("portrait has no substantial visible figure")
    keep = {main}
    for i in range(1, count):
        ix, iy, iw, ih, ia = map(int, stats[i])
        if ia >= max(300, area*.003) and iy >= y and iy < y+h:
            keep.add(i)
    # Include original soft alpha fringes next to the accepted solid components.
    accepted = np.isin(labels, list(keep)).astype("uint8")
    fringe = cv2.dilate(accepted, np.ones((7, 7), np.uint8))
    arr[:, :, 3] *= fringe
    cleaned = Image.fromarray(arr)
    box = cleaned.getchannel("A").getbbox()
    return cleaned, dict(alpha_bbox=list(box), main_bbox=[x, y, x+w, y+h],
                         kept_components=len(keep), removed_components=count-1-len(keep))


def anchors(art: Image.Image, row: dict) -> tuple[dict, Image.Image, dict]:
    cleaned, proof = visible_figure(art)
    arr = np.asarray(cleaned)
    x0, y0, x1, y1 = proof["alpha_bbox"]
    # Opening removes thin weapons above a head. Use its largest body component
    # for the upper-body centroid rather than confusing a raised hand with a face.
    solid = cv2.morphologyEx((arr[:, :, 3] > 24).astype("uint8"), cv2.MORPH_OPEN, np.ones((25, 25), np.uint8))
    _, body_labels, body_stats, _ = cv2.connectedComponentsWithStats(solid, 8)
    main = 1+int(body_stats[1:, 4].argmax())
    bx0, by0, bw0, bh0, _ = map(int, body_stats[main])
    head_top = by0
    height = y1-head_top
    # Upper-body center is stable for off-center silhouettes and head ornaments.
    # Skin evidence refines it when present; it is a heuristic, never face truth.
    upper_end = min(y1, head_top+round(height*.35))
    body_upper = (body_labels[head_top:upper_end] == main).sum(0)
    body_center = float(np.average(np.arange(1024), weights=body_upper))
    yy, xx = np.mgrid[:1024, :1024]
    rgb = arr[:, :, :3].astype(float)
    # Native 1024 portraits place the head near the middle of the square, with
    # a title in the upper margin. A bounded prior avoids selecting raised hands
    # and gilded weapons that may be above the actual face.
    skin = ((arr[:, :, 3] > 180) & (yy >= 350) & (yy < 680)
            & (xx >= 340) & (xx < 700)
            & (rgb[:, :, 0] > 100) & (rgb[:, :, 0] > rgb[:, :, 1]*1.06)
            & (rgb[:, :, 1] > rgb[:, :, 2]*1.08) & ((rgb.max(2)-rgb.min(2)) > 20))
    n, labs, stats, _ = cv2.connectedComponentsWithStats(skin.astype("uint8"), 8)
    candidates = [s for s in stats[1:] if 200 < s[4] < 40000
                  and 20 <= s[2] <= 280 and 20 <= s[3] <= 280
                  and abs(s[0]+s[2]/2-512) < 160
                  and .25 < s[2]/max(s[3], 1) < 3]
    if candidates:
        def score(s):
            vertical = 1+abs(s[1]+s[3]/2-525)/80
            lateral = 1+abs(s[0]+s[2]/2-512)/75
            return float(s[4])/(vertical*lateral)**2
        bx, by, bw, bh, _ = max(candidates, key=score)
        center_x = float(np.clip(bx+bw/2, 440, 584))
        center_y = float(np.clip(by+bh/2, 435, 635))
        bw, bh = min(int(bw), 120), min(int(bh), 120)
        face = [round(center_x-bw/2), round(center_y-bh/2), round(center_x+bw/2), round(center_y+bh/2)]
        center = (face[0]+face[2])/2
        method = "bounded native-square head prior + skin-component (heuristic)"
    else:
        center = float(np.clip(body_center, 470, 554))
        face = [round(center-55), 470, round(center+55), 580]
        method = "bounded native-square head prior (heuristic)"
    override_path = Path(__file__).with_name("batch_anchors.json")
    overrides = json.loads(override_path.read_text("utf-8")) if override_path.is_file() else {}
    override = overrides.get(row["logical"])
    if override:
        if sha(art.tobytes()) != override["source_rgba_sha256"]:
            raise ValueError("reviewed anchor source portrait differs")
        face = override["face"]
        center = (face[0]+face[2])/2
        head_top = override["head_top"]
        method = "visually reviewed source anchor"
    # Crop extended arms/weapons as the approved head/shoulders recipe does.
    # Fitting the entire upper silhouette would make swordsmen thumbnail-sized.
    upper_pixels = np.where(arr[y0:upper_end, :, 3] > 24)
    left, right = int(upper_pixels[1].min()), int(upper_pixels[1].max())+1
    scale = min(.57, 125/max((face[1]+face[3])/2-head_top, 1))
    px = 111-center*scale
    px = min(max(px, 49-face[0]*scale), 175-face[2]*scale)
    py = max(80-(face[1]+face[3])/2*scale, 18-head_top*scale, 240-y1*scale)
    spec = dict(id=row["logical"], name=row["name"], faction=row["faction"], grade=1,
                scale=scale, face=face, target=[center*scale+px, (face[1]+face[3])/2*scale+py], zoom=1.025)
    # compose's pilot-only top-strip mask must not affect general silhouettes.
    # Move the source down if necessary and compensate the anchors exactly.
    shift = max(0, 160-y0)
    if shift:
        shifted = Image.new("RGBA", (1024, 1024))
        shifted.alpha_composite(cleaned, (0, shift))
        spec["face"] = [v+(shift if i % 2 else 0) for i, v in enumerate(face)]
        cleaned = shifted
    proof.update(anchor_method=method, source_face_box=face, scale=scale,
                 head_top_on_card=head_top*scale+py, upper_body_x_range=[left*scale+px, right*scale+px],
                 source_shift=shift, generated_portrait_sha256=sha(cleaned.tobytes()))
    return spec, cleaned, proof


def native_registration(art: Image.Image, small: Image.Image) -> dict | None:
    """Recover factory portrait placement from SIFT correspondences, not names.

    Matches use only the portrait window, excluding crest/name/frame/badge.
    A RANSAC similarity fit needs six inliers and subpixel median residual.
    """
    sift = cv2.SIFT_create(contrastThreshold=.015)
    source = np.asarray(art.convert("RGB"))
    target = np.asarray(small.convert("RGB"))[:160, :120]
    mask = np.zeros((160, 120), np.uint8)
    mask[18:142, 30:114] = 255
    alpha = (np.asarray(art.getchannel("A")) > 120).astype("uint8")*255
    ka, da = sift.detectAndCompute(cv2.cvtColor(source, cv2.COLOR_RGB2GRAY), alpha)
    kb, db = sift.detectAndCompute(cv2.cvtColor(target, cv2.COLOR_RGB2GRAY), mask)
    if da is None or db is None or len(db) < 6:
        return None
    pairs = cv2.BFMatcher().knnMatch(da, db, k=2)
    good = [a for a, b in pairs if a.distance < .72*b.distance]
    if len(good) < 6:
        return None
    a = np.float32([ka[m.queryIdx].pt for m in good])
    b = np.float32([kb[m.trainIdx].pt for m in good])
    matrix, mask = cv2.estimateAffinePartial2D(a, b, method=cv2.RANSAC, ransacReprojThreshold=1.8)
    if matrix is None or int(mask.sum()) < 6:
        return None
    sx, rot, tx = matrix[0]
    sy, ty = matrix[1, 0], matrix[1, 2]
    residual = float(np.median(np.linalg.norm((a@matrix[:, :2].T+matrix[:, 2]-b)[mask[:, 0] > 0], axis=1)))
    if not .12 < sx < .8 or abs(rot) > .008 or abs(sy) > .008 or residual > 1.0:
        return None
    return dict(scale=float(sx*1.5), position=[float(tx*1.5), float(ty*1.5)],
                inliers=int(mask.sum()), median_residual=residual)


def render(row: dict, art: Image.Image, templates: dict, brush: Image.Image,
           fonts: list[Path], digit_font: Path, native_small: Image.Image | None = None) -> tuple[dict, dict]:
    spec, cleaned, proof = anchors(art, row)
    registration = native_registration(art, native_small) if native_small is not None else None
    if registration:
        scale = registration["scale"]
        px, py = registration["position"]
        py -= proof["source_shift"]*scale
        spec["scale"] = scale
        # Factory portrait window is the placement authority. The face protection
        # rectangle is a conservative window right of the original name column.
        spec["face"] = [(58-px)/scale, (42-py)/scale, (160-px)/scale, (110-py)/scale]
        spec["target"] = [109, 76]
        proof.update(anchor_method="native-small SIFT/RANSAC placement", registration=registration,
                     face_box_semantics="conservative factory upper portrait window, not measured face")
    images, composed = compose(spec, cleaned, templates, brush, fonts, digit_font)
    return images, proof | composed
