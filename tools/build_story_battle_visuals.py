"""Create review-only PC battle images; never installs or edits runtime files.

Every input is pinned by SHA-256. Original artwork is packed losslessly into a
verified single-texture Unity 3.5 PC template. A visual fallback receives a
visible COMPAT label. Missing audio, shaders, timelines and prefabs are reported,
never replaced with fake empty bundles. UnityPy/Pillow are optional and lazy.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.verify_story_battle_assets import (DEFAULT_CONFIG, image_proof,
    inspect_bundle, sha, under, validate_manifest, write_new_json)


def review_destination(out: Path, protected: list[Path]) -> Path:
    out = out.resolve()
    if out.exists() or "review" not in out.name.lower():
        raise ValueError("output must be an absent explicitly named review directory")
    for root in protected:
        root = root.resolve()
        if out.is_relative_to(root) or root.is_relative_to(out):
            raise ValueError("review output overlaps a protected source/runtime root")
        # An assets/pc root also protects its existing client/server/DB siblings.
        if root.name.lower() == "pc" and root.parent.name.lower() == "assets":
            if out.is_relative_to(root.parent.parent):
                raise ValueError("review output is inside the runtime installation")
    return out


def pinned(root: Path, relative: str, expected: str) -> bytes:
    blob = under(root, relative).read_bytes()
    if sha(blob) != expected:
        raise ValueError("source hash changed: " + relative)
    return blob


def load_source(plan: dict, roots: dict[str, Path]):
    from PIL import Image
    import io
    if plan["root"] not in roots:
        raise ValueError("source root not supplied: " + plan["root"])
    blob = pinned(roots[plan["root"]], plan["path"], plan["sha256"])
    if plan["format"] == "image":
        with Image.open(io.BytesIO(blob)) as original:
            image = original.convert("RGBA")
    elif plan["format"] == "bundle":
        import UnityPy
        env = UnityPy.load(blob)
        obj = env.container.get(plan["object_name"].lower())
        if obj is None or obj.type.name != "Texture2D":
            raise ValueError("source texture is not exported")
        image = obj.read().image.convert("RGBA")
    else:
        raise ValueError("unsupported source format")
    proof = image_proof(image)
    if not proof["real_image"] or proof["pixel_sha256"] != plan["pixel_sha256"]:
        raise ValueError("source pixels differ or are invisible")
    if plan["classification"] == "visual_fallback":
        from PIL import ImageDraw
        draw = ImageDraw.Draw(image)
        height = max(20, image.height // 32)
        draw.rectangle((0, image.height - height, image.width, image.height), fill=(25, 0, 0, 240))
        draw.text((5, image.height - height + 3), plan["label"], fill=(255, 240, 190, 255))
    return image


def build(doc: dict, assets: Path, art: Path | None, out: Path,
          template: str, template_sha256: str, library: Path | None = None) -> dict:
    validate_manifest(doc)
    roots = {"assets": assets}
    if art is not None:
        roots["art"] = art
    if library is not None:
        roots["library"] = library
    out = review_destination(out, list(roots.values()))
    template_blob = pinned(assets, template, template_sha256)
    import UnityPy
    from tools.build_navigator_compat import rebuild
    env = UnityPy.load(template_blob)
    if sorted(o.type.name for o in env.objects) != ["AssetBundle", "Texture2D"]:
        raise ValueError("single-texture original PC template required")
    # Validate and construct in memory before creating the review directory.
    outputs, records, unresolved = {}, [], []
    for key, row in doc["assets"].items():
        plan = row.get("remediation")
        if plan is None:
            if doc.get("observed", {}).get("assets", {}).get(key, {}).get("status") != "present":
                unresolved.append(key)
            continue
        if plan["format"] == "bundle_copy":
            if plan["root"] not in roots:
                raise ValueError("source root not supplied: " + plan["root"])
            if plan["classification"] == "visual_fallback":
                raise ValueError("unlabelled bundle-copy fallback is forbidden")
            blob = pinned(roots[plan["root"]], plan["path"], plan["sha256"])
            if any(int(o.platform) != 7 for o in UnityPy.load(blob).objects):
                raise ValueError("PC original bundle required")
            proof = inspect_bundle(blob, row["requests"])
            if proof["issues"]:
                raise ValueError("original copy has missing/invisible objects")
            pixels = {name: item.get("pixel_sha256") for name, item in proof["objects"].items()}
        else:
            if len(row["requests"]) != 1 or row["requests"][0]["type"] != "Texture2D":
                raise ValueError("only single requested-image remediation is supported")
            request = row["requests"][0]
            image = load_source(plan, roots)
            blob, _ = rebuild(template_blob, {request["name"]: image})
            proof = inspect_bundle(blob, row["requests"])
            if proof["issues"] or proof["objects"][request["name"]]["pixel_sha256"] != sha(image.tobytes()):
                raise ValueError("rebuilt container/name/pixels verification failed")
            pixels = {request["name"]: sha(image.tobytes())}
        path = row["path"].removeprefix("bundles/")
        outputs[path] = blob
        records.append({"asset": key, "path": path, "classification": plan["classification"],
            "source_sha256": plan["sha256"], "sha256": sha(blob),
            "pixel_sha256": pixels, "label": plan.get("label"),
            "reversible": True, "pixel_exact_to_source": plan["classification"] != "visual_fallback"})
    report = {"schema_version": 1, "runtime_modified": False, "client_verified": False,
        "files": records, "unresolved": unresolved,
        "statistics": {c: sum(r["classification"] == c for r in records)
                       for c in ("original_asset", "repacked_original", "visual_fallback")},
        "rollback": "Discard this unmounted review directory; no runtime changes were made."}
    out.mkdir(parents=True, exist_ok=False)
    for relative, blob in outputs.items():
        target = under(out, relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(blob)
    write_new_json(out / "manifest.json", report)
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--assets", type=Path, required=True)
    parser.add_argument("--art", type=Path)
    parser.add_argument("--library", type=Path)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--template", required=True, help="asset-root-relative single-texture PC bundle")
    parser.add_argument("--template-sha256", required=True)
    args = parser.parse_args(argv)
    try:
        doc = json.loads(args.config.read_text(encoding="utf-8"))
        result = build(doc, args.assets, args.art, args.out, args.template, args.template_sha256, args.library)
        print(json.dumps({"built": len(result["files"]), "unresolved": len(result["unresolved"]),
                          "runtime_modified": False}))
        return 0
    except (ValueError, OSError, ImportError) as exc:
        print("review build failed: " + type(exc).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
