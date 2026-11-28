"""Build and verify the wave-one PC icon overlay without writing the installation."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_gacha_raid_media_assets import scan_sources, validate_output
from tools.build_playtest_batch2_assets import exact_image, pc_objects, relative, sha, texture_pack, verify


TRAVEL = ("mission_000039", "mission_000040")
DRAFTS = {"item04_0200004": ("农", "#557b4b"), "item04_0200005": ("农", "#ad563d"),
          "item04_0200006": ("农", "#684581")}


def draft_marker(size, label: str, color: str, font: Path):
    from PIL import Image, ImageDraw, ImageFont

    width, height = size
    image = Image.new("RGBA", size)
    draw = ImageDraw.Draw(image)
    inset = max(1, min(size) // 12)
    draw.rounded_rectangle((inset, inset, width - inset - 1, height - inset - 1),
                           radius=inset, fill=color, outline="#f6e0a8", width=inset)
    draw.text((width / 2, height / 2), label, font=ImageFont.truetype(str(font), max(10, min(size) // 2)),
              fill="#fff6dd", anchor="mm")
    return image


def build(bundles: Path, originals: list[Path], font: Path, output: Path) -> dict:
    validate_output(output, [bundles, font, *originals])
    wanted = set(TRAVEL) | {name + suffix for name in DRAFTS for suffix in ("_01", "_91")}
    found, _ = scan_sources(originals, [], wanted)
    records = []
    with TemporaryDirectory(prefix="oni-wave1-icons-") as directory:
        scratch = Path(directory)
        for group, name, template in (
            *(("mission", name, "mission_000024") for name in TRAVEL),
            *(("item", name, "item04_0200081") for name in DRAFTS),
        ):
            rel = relative(group, name)
            if (bundles / rel).exists():
                raise ValueError(f"target now exists. Check its provenance before replacing it: {name}")
            template_blob = (bundles / relative(group, template)).read_bytes()
            objects = pc_objects(template_blob, "Texture2D")[3]
            images, sources = {}, {}
            for key, tex in objects.items():
                target = name + key[len(template):]
                template_image = tex.read().image
                exact = exact_image(found, target)
                if exact is not None and exact[0].size == template_image.size:
                    images[target], source = exact
                    sources[target] = {"kind": "repacked_original", "payload_sha256": source["payload_sha256"]}
                elif group == "mission":
                    images[target] = template_image
                    sources[target] = {"kind": "shared_travel_icon", "from": template, "sha256": sha(template_blob)}
                else:
                    label, color = DRAFTS[name]
                    images[target] = draft_marker(template_image.size, label, color, font)
                    sources[target] = {"kind": "local_blueprint_marker", "font_sha256": sha(font.read_bytes())}
            blob, proof = texture_pack(bundles, group, name, template, images, scratch)
            target = output / "bundles" / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("xb") as stream:
                stream.write(blob)
            records.append({"name": name, "relative": rel, "bytes": len(blob), "sha256": sha(blob),
                            "sources": sources, **proof})
    (output / "manifest.json").write_text(json.dumps({"schema": 1, "files": records},
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return verify(output)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--bundles", type=Path)
    parser.add_argument("--original", type=Path, action="append", default=[])
    parser.add_argument("--font", type=Path)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if not args.verify and (args.bundles is None or args.font is None):
        parser.error("build requires --bundles and --font")
    manifest = verify(args.output) if args.verify else build(args.bundles, args.original, args.font, args.output)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
