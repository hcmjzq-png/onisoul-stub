"""Build a clearly synthetic weapon card for local flow acceptance, not original art.

Uses the existing PC texture converter and never overwrites a live bundle.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import tempfile

from tools.port_legacy_media import convert


def build(template: Path, checksum: str, logical: str) -> tuple[bytes, dict]:
    from PIL import Image, ImageDraw

    if hashlib.sha256(template.read_bytes()).hexdigest() != checksum:
        raise ValueError("PC template checksum differs")
    if not re.fullmatch(r"equip_\d{5}_\d{2}", logical):
        raise ValueError("explicit equipment grade name required")
    # Repository-native geometry: no unrelated character artwork is substituted.
    canvas = Image.new("RGBA", (400, 560), (33, 38, 43, 255))
    pen = ImageDraw.Draw(canvas)
    pen.rectangle((7, 7, 392, 552), outline=(202, 175, 102), width=5)
    pen.rectangle((17, 17, 382, 542), outline=(94, 85, 63), width=2)
    pen.polygon([(101, 405), (120, 423), (302, 167), (319, 107), (269, 144)], fill=(222, 231, 235))
    pen.line([(120, 407), (286, 163), (311, 121)], fill=(151, 173, 182), width=4)
    pen.line([(75, 389), (150, 443)], fill=(201, 169, 80), width=17)
    pen.line([(77, 464), (111, 418)], fill=(105, 48, 51), width=24)
    pen.text((35, 35), "EQUIPMENT / COMPAT", fill=(220, 201, 142), stroke_width=1)
    pen.text((35, 505), logical, fill=(220, 201, 142))
    with tempfile.TemporaryDirectory(prefix="oni-equip-media-") as directory:
        png = Path(directory) / (logical + ".png")
        canvas.save(png)
        data, proof = convert(png, template, logical)
    proof.pop("source", None)
    proof.pop("template", None)
    proof.update(synthetic=True, restored_original=False)
    return data, proof


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--template", required=True, type=Path)
    parser.add_argument("--template-sha256", required=True)
    parser.add_argument("--logical", required=True)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    data, proof = build(args.template, args.template_sha256, args.logical)
    with args.output.open("xb") as stream:
        stream.write(data)
    args.output.with_suffix(".manifest.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf8")
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
