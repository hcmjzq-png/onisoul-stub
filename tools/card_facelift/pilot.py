"""Build and independently read back the fixed 19-bundle Item 58 pilot."""
from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
import re
from unittest.mock import patch
import numpy as np
from PIL import Image, ImageDraw
from tools.card_facelift.bundles import (
    NATIVE_PROFILE, exports, inspect_bundle, read_bundle, replace_cards, request_file,
    sha, texture_image, texture_profile,
)
from tools.card_facelift.grades import digit_box, replace_grade
from tools.card_facelift.render import BACKGROUNDS, compose
from tools.card_facelift.specs import GRADES, RESCUED, SCHEMA, SPECS, TARGETS
from tools.card_facelift.templates import load_image, native_templates
from tools.optimize_pc_media import inside, json_write


def read_json(path: Path) -> dict | list:
    return json.loads(path.read_text("utf-8-sig"))


def stage_guard(output: Path, inputs: list[Path]) -> Path:
    output = output.resolve()
    repo = Path(__file__).resolve().parents[2]
    for source in [repo, *inputs]:
        source = source.resolve()
        if output == source or output.is_relative_to(source) or source.is_relative_to(output):
            raise ValueError("staging overlaps repository or an input")
    for parent in (output, *output.parents):
        if (parent/"assets/pc").is_dir() or (parent.name.casefold() == "pc" and parent.parent.name.casefold() == "assets"):
            raise ValueError("staging inside an existing runtime is forbidden")
    if output.exists():
        raise ValueError("use a new staging directory; no existing output is overwritten")
    return output


def source_path(assets: Path, release: str, active: dict, logical: str) -> Path:
    relative = "chara/"+request_file(logical)
    if relative in active["bundles"]:
        path = inside(assets, release+"/"+relative)
        if not path.is_file():
            raise ValueError("published overlay bundle missing")
        return path
    # Same lookup order as StaticFiles._bundle, including captured cache names.
    for folder, name in (("bundles/chara", request_file(logical)), ("cache/chara", request_file(logical)),
                         ("cache", request_file(logical)), ("bundles/chara", "chara__"+request_file(logical)),
                         ("cache/chara", "chara__"+request_file(logical)), ("cache", "chara__"+request_file(logical))):
        path = inside(assets, folder+"/"+name)
        if path.is_file():
            return path
    raise ValueError("effective card bundle missing: "+logical)


def blue_placeholder(image: Image.Image) -> bool:
    arr = np.asarray(image)
    visible = arr[:, :, 3] > 240
    count = int(visible.sum())
    if not count:
        return True
    colors, counts = np.unique(arr[:, :, :3][visible], axis=0, return_counts=True)
    index = int(counts.argmax())
    return tuple(colors[index]) in ((24, 48, 66), (29, 50, 64)) and counts[index]/count > .25


def image_check(image: Image.Image, suffix: str) -> None:
    width, height = (120, 160) if suffix == "_1_02" else (180, 240)
    alpha = np.asarray(image)[:, :, 3]
    if alpha[:height, :width].min() != 255 or alpha[height:, :].any() or alpha[:, width:].any():
        raise ValueError("card visible region/padding alpha mismatch")
    if blue_placeholder(image):
        raise ValueError("blue placeholder card detected")


def numeral_proof(before: Image.Image, after: Image.Image, small: bool) -> dict:
    a, b = np.asarray(before), np.asarray(after)
    x0, y0, x1, y1 = digit_box(small)
    changed = np.any(a != b, axis=2)
    digit_count = int(changed[y0:y1, x0:x1].sum())
    changed[y0:y1, x0:x1] = False
    if changed.any() or not digit_count:
        raise ValueError("grade must change only its printed numeral box")
    return dict(box=[x0, y0, x1, y1], changed_pixels=digit_count, outside_pixels_identical=True)


def grade_sheet(directory: Path, rows: list[tuple]) -> Path:
    sheet = Image.new("RGB", (3*760, 620), "#222a2d")
    draw = ImageDraw.Draw(sheet)
    for i, (logical, before, after) in enumerate(rows):
        x = i*760
        draw.text((x+10, 12), logical+"   G1 -> G"+str(int(logical[-2:])), fill="white")
        for col, images in enumerate((before, after)):
            draw.text((x+col*380+10, 40), "BEFORE" if col == 0 else "AFTER", fill="white")
            for suffix, y, factor, active in [("_1_03", 65, 2, (180, 240)), ("_1_02", 550, 1, (120, 60))]:
                # Large full card and an enlarged, unfiltered small-card numeral crop.
                image = images[suffix]
                if suffix == "_1_02":
                    image = image.crop((92, 144, 120, 160)).resize((168, 96), Image.Resampling.NEAREST)
                    sheet.paste(image, (x+col*380+10, 525), image)
                else:
                    image = image.crop((0, 0, *active)).resize((active[0]*factor, active[1]*factor), Image.Resampling.NEAREST)
                    sheet.paste(image, (x+col*380+10, y), image)
    path = directory/"saika-grade-comparison.png"
    sheet.save(path)
    return path


def route_check(directory: Path, release: str, rows: list[dict]) -> int:
    from app.transport.local_library_assets import LibraryOverlay
    from app.transport.static import StaticFiles
    overlay = LibraryOverlay((directory/"payload"/release).resolve(), frozenset(r["file"] for r in rows), 0, 0)
    # Pure resolver check; never opens a socket, starts a service or touches DB.
    with patch("app.environment.identity", return_value={"environment": "local-test"}):
        files = StaticFiles(web_dir=directory/"absent-web", bundle_dir=directory/"absent-bundles",
                            cache_dir=directory/"absent-cache", library_overlay=overlay)
        for row in rows:
            for alias in ("assets", "assets2"):
                resolved = files.resolve(f"/client/pc/jp/{alias}/{row['file']}?rootRevision=58")
                if resolved is None or resolved.path != inside(directory/"payload"/release, row["file"]):
                    raise ValueError("offline effective overlay route failed")
    return len(rows)*2


def build(config: dict, output: Path) -> dict:
    paths = {key: Path(config[key]).resolve() for key in (
        "assets", "inventory", "native_large_dir", "crests", "brush_bundle", "approved_dir", "rescue_proof", "digit_font")}
    fonts = [Path(p).resolve() for p in config["fonts"]]
    if len(fonts) < 2 or fonts[0].name != "YujiSyuku-Regular.ttf" or fonts[1].name != "MaShanZheng-Regular.ttf":
        raise ValueError("explicit YujiSyuku then MaShanZheng font chain required")
    release = config["release"]
    if not re.fullmatch(r"local-library-captured-r\d+-\d{8}", release):
        raise ValueError("existing local catalogue release required")
    assets, approved = paths["assets"], paths["approved_dir"]
    active_path = inside(assets, release+"/active.json")
    active = read_json(active_path)
    if not isinstance(active["bundles"], (dict, list)):
        raise ValueError("invalid active whitelist")
    rescue_proof = read_json(paths["rescue_proof"])
    rescues = {}
    for logical in RESCUED:
        group = [r for r in rescue_proof if r["name"] == logical+"_1_02"]
        if len(group) != 1:
            raise ValueError("rescue source proof missing")
        rescues[logical] = Path(group[0]["source"]).resolve()
    output = stage_guard(output, [*paths.values(), *fonts, *rescues.values()])
    sources = {logical: source_path(assets, release, active, logical) for logical in [s["id"] for s in SPECS]+GRADES}
    inputs = {p for p in [*paths.values(), *fonts, *rescues.values(), *sources.values(), active_path] if p.is_file()}
    inputs |= set(approved.glob("*_v[23]_1_0[23].png")) | set(BACKGROUNDS.glob("*.jpg"))
    input_hashes = {str(p): sha(p.read_bytes()) for p in sorted(inputs, key=str)}
    output.mkdir(parents=True)
    templates, native_proof = native_templates(paths["inventory"], paths["native_large_dir"], paths["crests"], output/"cache")
    input_hashes.update(native_proof["sources"])
    # Audit every native pair's actual encoding/sampling and both type schemas.
    native_audit = []
    with paths["inventory"].open(encoding="utf-8-sig", newline="") as stream:
        inventory = [r for r in csv.DictReader(stream) if r["status"] == "original_pair" and r["grade"] == "1"]
    for row in inventory:
        _, _, _, _, objects, index = read_bundle(Path(row["path"]).read_bytes())
        mapped = exports(objects, index.read_typetree())
        profiles = {suffix: texture_profile(mapped[row["logical"]+suffix].read_typetree()) for suffix in ("_1_02", "_1_03")}
        if any(p["m_TextureFormat"] not in (4, 12) or p != NATIVE_PROFILE | {"m_TextureFormat": p["m_TextureFormat"]}
               for p in profiles.values()):
            raise ValueError("native texture profile differs from approved audit")
        native_audit.append(dict(logical=row["logical"], profiles=profiles))
    import UnityPy
    brushes = [o for o in UnityPy.load(paths["brush_bundle"].read_bytes()).objects
               if o.type.name == "Texture2D" and o.read().m_Name == "eff3_100001"]
    if len(brushes) != 1:
        raise ValueError("native eff3_100001 brush missing")
    brush = texture_image(brushes[0]).crop((192, 294, 505, 402))
    rows, sheet_rows = [], []
    for logical in TARGETS:
        kind = "v3" if logical in {s["id"] for s in SPECS} else "rescued" if logical in RESCUED else "grade"
        source = rescues[logical] if kind == "rescued" else sources[logical]
        blob = source.read_bytes()
        source_sha = sha(blob)
        _, _, _, _, objects, index = read_bundle(blob)
        mapped = exports(objects, index.read_typetree())
        proof = {}
        if kind == "rescued":
            expected = [r for r in rescue_proof if r["name"].startswith(logical+"_")]
            if not expected or any(r["source_sha256"] != source_sha for r in expected):
                raise ValueError("rescued archive SHA differs")
            for item in expected:
                if sha(texture_image(mapped[item["name"]]).tobytes()) != item["rgba_sha256"]:
                    raise ValueError("rescued native RGBA proof differs")
            candidate = blob
        else:
            if kind == "v3":
                spec = next(s for s in SPECS if s["id"] == logical)
                images, proof = compose(spec, texture_image(mapped[logical+"_3_01"]), templates, brush,
                                        fonts, paths["digit_font"], approved)
                for suffix, image in images.items():
                    expected = load_image(approved/(logical+"_v3"+suffix+".png"))
                    if image.tobytes() != expected.tobytes():
                        raise ValueError("composition differs from approved v3: "+logical+suffix)
                    image_check(image, suffix)
                proof["approved_v3_rgba_sha256"] = {suffix: sha(image.tobytes()) for suffix, image in images.items()}
            else:
                before = {suffix: texture_image(mapped[logical+suffix]) for suffix in ("_1_02", "_1_03")}
                images = {suffix: replace_grade(image, int(logical[-2:]), suffix == "_1_02", paths["digit_font"])
                          for suffix, image in before.items()}
                proof = {suffix: numeral_proof(before[suffix], images[suffix], suffix == "_1_02") for suffix in images}
                sheet_rows.append((logical, before, images))
            candidate, packaging = replace_cards(blob, logical, images)
            proof["packaging"] = packaging
            for suffix, image in images.items():
                target = output/"renders"/(logical+suffix+".png")
                target.parent.mkdir(exist_ok=True)
                image.save(target)
        required = ("_1_01", "_1_02", "_1_03", "_3_01") if kind == "rescued" else ("_1_02", "_1_03", "_3_01")
        verified = inspect_bundle(candidate, logical, required)
        if kind != "rescued":
            art_obj = mapped[logical+"_3_01"]
            if verified["textures"]["_3_01"]["raw_sha256"] != sha(art_obj.get_raw_data()):
                raise ValueError("1024 portrait object changed")
        relative = "chara/"+request_file(logical)
        target = output/"payload"/release/relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(candidate)
        # Carry the source object bytes for independent verify, never in Git.
        original = output/"originals"/(logical+".unity3d")
        original.parent.mkdir(exist_ok=True)
        original.write_bytes(blob)
        destination = inside(assets, release+"/"+relative)
        rows.append(dict(logical=logical, kind=kind, file=relative, install=release+"/"+relative,
                         bytes=len(candidate), sha256=sha(candidate), source_sha256=source_sha,
                         previous_sha256=sha(destination.read_bytes()) if destination.is_file() else None,
                         previous_published=relative in active["bundles"], proof=proof, inspection=verified))
    sheet = grade_sheet(output, sheet_rows)
    manifest = dict(schema=SCHEMA, release=release, files=rows, native_audit=native_audit,
                    template_key=native_proof["key"], input_hashes=input_hashes,
                    active_before_sha256=sha(active_path.read_bytes()), runtime_modified=False, client_verified=False,
                    grade_comparison=sheet.name, grade_comparison_sha256=sha(sheet.read_bytes()), issues=[])
    json_write(output/"manifest.json", manifest)
    json_write(output/"active-merge.json", {row["file"]: row["sha256"] for row in rows})
    result = verify(output)
    json_write(output/"verification.json", result)
    return result


def verify(directory: Path) -> dict:
    manifest = read_json(directory/"manifest.json")
    if manifest["schema"] != SCHEMA or manifest["issues"] or manifest["runtime_modified"] is not False:
        raise ValueError("invalid pilot manifest")
    release, rows = manifest["release"], manifest["files"]
    if not re.fullmatch(r"local-library-captured-r\d+-\d{8}", release):
        raise ValueError("invalid pilot catalogue release")
    if len(rows) != 19 or {r["logical"] for r in rows} != set(TARGETS):
        raise ValueError("pilot must contain exactly the 19 approved bundles")
    expected_files = {r["file"] for r in rows}
    actual_files = {p.relative_to(directory/"payload"/release).as_posix() for p in (directory/"payload"/release).rglob("*") if p.is_file()}
    if actual_files != expected_files or read_json(directory/"active-merge.json") != {r["file"]: r["sha256"] for r in rows}:
        raise ValueError("payload/whitelist allowlist differs")
    for row in rows:
        logical = row["logical"]
        kind = "v3" if logical in {s["id"] for s in SPECS} else "rescued" if logical in RESCUED else "grade"
        if row["kind"] != kind:
            raise ValueError("pilot category changed")
        if row["file"] != "chara/"+request_file(logical) or row["install"] != release+"/"+row["file"]:
            raise ValueError("pilot request/install path mismatch")
        blob = inside(directory/"payload"/release, row["file"]).read_bytes()
        original = (directory/"originals"/(logical+".unity3d")).read_bytes()
        if len(blob) != row["bytes"] or sha(blob) != row["sha256"] or sha(original) != row["source_sha256"]:
            raise ValueError("candidate/source digest mismatch")
        required = ("_1_01", "_1_02", "_1_03", "_3_01") if row["kind"] == "rescued" else ("_1_02", "_1_03", "_3_01")
        if inspect_bundle(blob, logical, required) != row["inspection"]:
            raise ValueError("bundle inspection drift")
        _, _, _, _, before, bi = read_bundle(original)
        _, _, _, _, after, ai = read_bundle(blob)
        old, new = exports(before, bi.read_typetree()), exports(after, ai.read_typetree())
        if row["kind"] == "rescued":
            if blob != original:
                raise ValueError("native rescued package changed")
            continue
        allowed = {new[logical+suffix].path_id for suffix in ("_1_02", "_1_03")}
        if len(after) != len(before):
            allowed.add(ai.path_id)
        for pid, obj in before.items():
            if pid not in allowed and after[pid].get_raw_data() != obj.get_raw_data():
                raise ValueError("unmodified object drift")
        for suffix in ("_1_02", "_1_03"):
            image = texture_image(new[logical+suffix])
            expected = load_image(directory/"renders"/(logical+suffix+".png"))
            if image.tobytes() != expected.tobytes() or new[logical+suffix].read_typetree()["m_Name"] != logical+suffix:
                raise ValueError("exported pixels/name differ from render")
            if texture_profile(new[logical+suffix].read_typetree()) != NATIVE_PROFILE | {"m_TextureFormat": 4}:
                raise ValueError("RGBA32/native sampler contract differs")
            if row["kind"] == "v3":
                image_check(image, suffix)
                if sha(image.tobytes()) != row["proof"]["approved_v3_rgba_sha256"][suffix]:
                    raise ValueError("render differs from approved v3 fingerprint")
            else:
                numeral_proof(texture_image(old[logical+suffix]), image, suffix == "_1_02")
        if texture_image(old[logical+"_3_01"]).tobytes() != texture_image(new[logical+"_3_01"]).tobytes():
            raise ValueError("1024 portrait RGBA differs")
    for path, expected in manifest["input_hashes"].items():
        if sha(Path(path).read_bytes()) != expected:
            raise ValueError("readonly input changed: "+path)
    if sha((directory/manifest["grade_comparison"]).read_bytes()) != manifest["grade_comparison_sha256"]:
        raise ValueError("grade comparison modified")
    urls = route_check(directory, release, rows)
    return dict(schema=SCHEMA, bundles=19, v3_textures=10, grade_textures=6, original_bundles=11,
                readonly_inputs=len(manifest["input_hashes"]), offline_url_resolutions=urls,
                runtime_modified=False, client_verified=False, issues=[])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, help="private local input paths JSON")
    parser.add_argument("--staging-dir", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true")
    mode.add_argument("--apply-local", action="store_true")
    parser.add_argument("--runtime-root", type=Path)
    parser.add_argument("--backup-dir", type=Path)
    args = parser.parse_args()
    if args.apply_local:
        if args.config or not args.runtime_root or not args.backup_dir:
            parser.error("--apply-local requires --runtime-root and --backup-dir, no --config")
        from tools.card_facelift.deploy import apply_local
        result = apply_local(args.staging_dir, args.runtime_root, args.backup_dir)
    elif args.verify:
        if args.config or args.runtime_root or args.backup_dir:
            parser.error("--verify takes only --staging-dir")
        result = verify(args.staging_dir)
    else:
        if not args.config or args.runtime_root or args.backup_dir:
            parser.error("build requires --config and --staging-dir only")
        result = build(read_json(args.config), args.staging_dir)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
