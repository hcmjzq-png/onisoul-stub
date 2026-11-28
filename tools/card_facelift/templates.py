"""Recover native frame pixels from 67 local G1 pairs; cache only outside Git.

Item 57 analyze_v2/extract_templates_v2 algorithm, including native small pixels
and the original crest alpha contour. No extracted Capcom images ship here.
"""
from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path
import cv2
import numpy as np
from PIL import Image, ImageDraw


def load_image(path: Path) -> Image.Image:
    with Image.open(path) as im:
        return im.convert("RGBA")


def mode_pixels(arrays: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    packed = sum(arrays[:, :, :, c].astype(np.uint32) << (24-c*8) for c in range(4))
    ordered = np.sort(packed, axis=0)
    best = ordered[0].copy()
    count = np.ones(ordered.shape[1:], np.int16)
    most = count.copy()
    for i in range(1, len(ordered)):
        count = np.where(ordered[i] == ordered[i-1], count+1, 1)
        update = count > most
        most = np.maximum(most, count)
        best = np.where(update, ordered[i], best)
    return np.stack([(best >> (24-c*8)) & 255 for c in range(4)], axis=-1).astype("uint8"), most/len(arrays)


def extract_frame(mode: Image.Image, frequency: np.ndarray, crest: Image.Image, faction: str) -> Image.Image:
    m = np.asarray(mode)
    crest = crest.crop(crest.getbbox())
    best = (1e9, None)
    for width in range(43, 59):
        height = round(width*crest.height/crest.width)
        resized = np.asarray(crest.resize((width, height), Image.Resampling.LANCZOS))
        alpha = resized[:, :, 3]/255
        yy, xx = np.mgrid[:height, :width]
        for x in range(-8, 5):
            for y in range(-5, 5):
                valid = ((xx+x >= 0) & (xx+x < 62) & (yy+y >= 0) & (yy+y < 57) & (alpha > .85))
                if valid.sum() < 150:
                    continue
                delta = np.abs(resized[:, :, :3][valid].astype(float)-m[(yy+y)[valid], (xx+x)[valid], :3])
                score = float(np.minimum(delta, 90).mean())
                if score < best[0]:
                    best = (score, (x, y, width, height))
    if best[1] is None:
        raise ValueError("native crest did not match faction mode")
    x, y, width, height = best[1]
    contour = Image.new("L", (180, 240))
    contour.paste(crest.resize((width, height), Image.Resampling.LANCZOS).getchannel("A"), (x, y))
    yy, xx = np.mgrid[:240, :180]
    edge = (yy < 14) | (xx < 5) | (xx >= 175) | (yy >= 235)
    alpha = np.where(edge, m[:, :, 3], 0).astype("uint8")
    alpha = np.maximum(alpha, np.asarray(contour))
    region = (xx >= 109) & (yy >= 209)
    rgb = m[:, :, :3].astype(float)
    lum = rgb.mean(2)
    if faction == "human":
        material = (rgb[:, :, 0] > rgb[:, :, 2]*1.10) & (rgb[:, :, 1] > rgb[:, :, 2]*1.12)
    elif faction == "oni":
        material = (rgb[:, :, 0] > rgb[:, :, 1]*1.14) & (rgb[:, :, 0] > rgb[:, :, 2]*1.10)
    else:
        material = (rgb[:, :, 2] > rgb[:, :, 1]*1.05) & (lum > 65)
    rough = (region & (frequency >= .40) & (material | (lum < 65))).astype("uint8")*255
    oval = Image.new("L", (180, 240))
    ImageDraw.Draw(oval).ellipse((138, 224, 179, 239), fill=255)
    rough = np.maximum(rough, np.asarray(oval))
    rough[:216] = 0
    cleaned = cv2.morphologyEx(rough, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    _, labels, _, _ = cv2.connectedComponentsWithStats((cleaned > 0).astype("uint8"), 8)
    components = {int(labels[y, x]) for y, x in [(231, 153), (234, 165), (229, 143)] if labels[y, x]}
    badge = np.isin(labels, list(components)).astype("uint8")*255
    badge[~region] = 0
    frame = m.copy()
    frame[:, :, 3] = np.minimum(np.maximum(alpha, badge), m[:, :, 3])
    frame[frame[:, :, 3] == 0, :3] = 0
    if frame[55:211, 7:174, 3].any():
        raise ValueError("native frame body window contaminated")
    return Image.fromarray(frame)


def native_templates(inventory: Path, large_dir: Path, crests: Path, cache: Path) -> tuple[dict, dict]:
    import UnityPy
    with inventory.open(encoding="utf-8-sig", newline="") as stream:
        rows = [r for r in csv.DictReader(stream) if r["status"] == "original_pair" and r["grade"] == "1"]
    counts = {fac: sum(r["attribute"] == fac for r in rows) for fac in ("human", "oni", "evil")}
    if counts != dict(human=29, oni=21, evil=17) or len({r["logical"] for r in rows}) != 67:
        raise ValueError("expected approved 67 native G1 pairs (29/21/17)")
    inputs = sorted({inventory, *[Path(r["path"]) for r in rows],
                     *[large_dir/(r["logical"]+"_1_03.png") for r in rows],
                     *[crests/("btl_name_attrib_"+f+".png") for f in counts]}, key=str)
    hashes = {str(p): hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    key = hashlib.sha256(json.dumps(["native-v3-1", hashes], sort_keys=True).encode()).hexdigest()
    destination = cache/key
    proof_path = destination/"sources.json"
    if proof_path.is_file():
        proof = json.loads(proof_path.read_text("utf-8"))
        for name, expected in proof["templates"].items():
            if hashlib.sha256((destination/name).read_bytes()).hexdigest() != expected:
                raise ValueError("cached native template was modified")
    else:
        destination.mkdir(parents=True, exist_ok=True)
        for faction in counts:
            group = [r for r in rows if r["attribute"] == faction]
            large = np.stack([np.asarray(load_image(large_dir/(r["logical"]+"_1_03.png")).crop((0, 0, 180, 240))) for r in group])
            mode, freq = mode_pixels(large)
            # Item 57 quantized frequency to an evidence PNG before segmentation.
            freq = (freq*255).astype("uint8")/255
            frame = extract_frame(Image.fromarray(mode), freq,
                                  load_image(crests/("btl_name_attrib_"+faction+".png")), faction)
            frame.save(destination/(faction+"-large.png"))
            small = []
            for row in group:
                env = UnityPy.load(Path(row["path"]).read_bytes())
                matches = [o.read() for o in env.objects if o.type.name == "Texture2D"
                           and o.read().m_Name == row["logical"]+"_1_02"]
                if len(matches) != 1:
                    raise ValueError("native small texture missing/duplicated")
                small.append(np.asarray(matches[0].image.convert("RGBA").crop((0, 0, 120, 160))))
            pixels, _ = mode_pixels(np.stack(small))
            mask = frame.getchannel("A").resize((120, 160), Image.Resampling.LANCZOS)
            pixels[:, :, 3] = np.minimum(np.asarray(mask), pixels[:, :, 3])
            pixels[pixels[:, :, 3] == 0, :3] = 0
            Image.fromarray(pixels).save(destination/(faction+"-small.png"))
        proof = dict(key=key, counts=counts, sources=hashes,
                     templates={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in destination.glob("*.png")})
        proof_path.write_text(json.dumps(proof, indent=2)+"\n", encoding="utf-8")
    return {(f, small): load_image(destination/(f+("-small.png" if small else "-large.png")))
            for f in counts for small in (True, False)}, proof
