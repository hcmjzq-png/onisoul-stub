"""Labelled route icons and a script that opens the original reward menu.

These are compatibility resources, not recovered art or the original story.
The script displays rewards already settled by receive3; it grants nothing.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import tempfile

from tools.build_navigator_expiry_compat import build as build_script
from tools.port_legacy_media import convert

ENTRY = "scr2_000007_01"
LABELS = ("STREET", "MOUNTAIN", "NEIGHBOR", "SEA", "SOUTH", "TENJIKU")


def reward_script(template: bytes) -> bytes:
    commands = (("loadLayout", "string", "talk_layout"),
                ("setVisibleMessage", "boolean", "false"),
                ("politic_waitErrantryReward", "string", "POLITIC_MSG_ERRANTRY_REWARD"))
    body = "".join(f'<call id="{name}" line="{i}" prefix="{ENTRY}"><value_list>'
                   f'<{kind}>{value}</{kind}></value_list></call>'
                   for i, (name, kind, value) in enumerate(commands, 1))
    return build_script(template, entry=ENTRY,
        xml=f'<?xml version="1.0" encoding="utf-8"?><root><{ENTRY}>{body}</{ENTRY}></root>', messages={})


def route_icon(template: Path, checksum: str, index: int):
    from PIL import Image, ImageDraw

    if hashlib.sha256(template.read_bytes()).hexdigest() != checksum:
        raise ValueError("PC media template checksum differs")
    if type(index) is not int or not 1 <= index <= 6:
        raise ValueError("ordinary route index required")
    # PoliticErrantryInfo:210 loads the group URL but the _01 object within it.
    logical = f"errantry001_{index:05d}_01"
    canvas = Image.new("RGBA", (256, 256), (40, 47, 42, 255))
    draw = ImageDraw.Draw(canvas)
    draw.rectangle((4, 4, 251, 251), outline=(202, 175, 102), width=4)
    draw.line([(35, 170), (80, 155), (100, 105), (170, 90), (208, 40)], fill=(202, 175, 102), width=8)
    for x, y in ((35, 170), (100, 105), (208, 40)):
        draw.ellipse((x-8, y-8, x+8, y+8), fill=(238, 221, 171))
    draw.text((22, 200), f"{index} / {LABELS[index-1]}", fill=(238, 221, 171))
    draw.text((22, 222), "COMPAT", fill=(238, 221, 171))
    # The native slot is 128 square; AsyncLoadSprite otherwise uses pixel size.
    canvas = canvas.resize((128, 128), Image.Resampling.LANCZOS)
    with tempfile.TemporaryDirectory(prefix="oni-travel-icon-") as directory:
        path = Path(directory)/(logical+".png")
        canvas.save(path)
        blob, proof = convert(path, template, logical)
    proof.pop("source", None)
    proof.pop("template", None)
    proof.update(synthetic=True, restored_original=False)
    return blob, proof
