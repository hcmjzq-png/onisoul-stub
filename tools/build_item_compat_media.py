"""A labelled local item placeholder using the proven PC texture converter."""
from __future__ import annotations

import hashlib
from pathlib import Path
import re
import tempfile

from tools.port_legacy_media import convert


def build(template: Path, checksum: str, logical: str):
    from PIL import Image, ImageDraw

    if hashlib.sha256(template.read_bytes()).hexdigest() != checksum:
        raise ValueError("PC template checksum differs")
    if not re.fullmatch(r"item\d{2}_\d{7}", logical):
        raise ValueError("explicit item icon name required")
    canvas = Image.new("RGBA", (256, 256), (36, 42, 46, 255))
    pen = ImageDraw.Draw(canvas)
    pen.rectangle((7, 7, 248, 248), outline=(202, 175, 102), width=4)
    pen.rectangle((75, 62, 181, 171), outline=(202, 175, 102), width=6)
    pen.line((75, 95, 181, 95), fill=(202, 175, 102), width=4)
    pen.text((30, 194), "ITEM / COMPAT", fill=(235, 220, 180))
    pen.text((30, 216), logical, fill=(235, 220, 180))
    with tempfile.TemporaryDirectory(prefix="oni-item-media-") as directory:
        png = Path(directory) / (logical + ".png")
        canvas.save(png)
        data, proof = convert(png, template, logical)
    proof.pop("source", None)
    proof.pop("template", None)
    proof.update(synthetic=True, restored_original=False)
    return data, proof
