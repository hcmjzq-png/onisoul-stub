"""Offline, resumable Item 61 batch. This command has no installation mode."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor, as_completed
import json
from pathlib import Path
import numpy as np
from PIL import Image
from tools.card_facelift.bundles import (NATIVE_PROFILE, exports, inspect_bundle, read_bundle,
    replace_cards, request_file, sha, texture_image)
from tools.card_facelift.pilot import blue_placeholder, image_check, read_json
from tools.card_facelift.specs import TARGETS
from tools.card_facelift.templates import native_templates
from tools.skillplate_fonts import covers, select_glyph

SCHEMA = "card-facelift-batch-v1"
_CONTEXT = None


def write_json(path: Path, value) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+"\n", "utf-8")
    tmp.replace(path)


def guard(output: Path, inputs: list[Path], *, schema: str = SCHEMA) -> Path:
    output = output.resolve()
    repo = Path(__file__).resolve().parents[2]
    for path in [repo, *inputs]:
        path = path.resolve()
        if output == path or output.is_relative_to(path) or path.is_relative_to(output):
            raise ValueError("staging overlaps repository or readonly inputs")
    for path in (output, *output.parents):
        if (path/"assets/pc").is_dir():
            raise ValueError("staging inside runtime is forbidden")
    if output.exists() and any(output.iterdir()):
        marker = output/"batch-marker.json"
        if not marker.is_file() or read_json(marker).get("schema") != schema:
            raise ValueError("refuse unrelated existing staging")
    output.mkdir(parents=True, exist_ok=True)
    write_json(output/"batch-marker.json", dict(schema=schema))
    return output


def glyph_audit(names: list[str], fonts: list[Path]) -> dict:
    if [p.name for p in fonts[:2]] != ["YujiSyuku-Regular.ttf", "MaShanZheng-Regular.ttf"]:
        raise ValueError("YujiSyuku then MaShanZheng required")
    assignments = {}
    for char in sorted(set("".join(names))):
        if char in "□�\uffff":
            raise ValueError("tofu/replacement character in original name")
        path = select_glyph(fonts, char)
        if not covers(str(path), char):
            raise ValueError("unresolved glyph: "+char)
        assignments[char] = path.name
    return dict(unique_characters=len(assignments), assignments=assignments, unresolved=0,
                method="per-glyph Unicode cmap and raster comparison with notdef")


def classify_small(image: Image.Image) -> dict:
    if image.size != (128, 256):
        return dict(classification="bad_dimensions", size=list(image.size))
    arr = np.asarray(image.convert("RGBA"))
    visible = arr[:, :, 3] > 24
    count = int(visible.sum())
    if count < 500:
        return dict(classification="transparent_or_sparse", visible_pixels=count)
    rgb = arr[:, :, :3][visible]
    colors, counts = np.unique(rgb, axis=0, return_counts=True)
    dominant = float(counts.max()/count)
    if len(colors) < 32 or dominant > .92 or float(rgb.std(0).max()) < 8:
        kind = "solid_placeholder"
    elif blue_placeholder(image):
        kind = "blue_placeholder"
    else:
        kind = "native_card_candidate"
    return dict(classification=kind, visible_pixels=count, unique_colors=len(colors),
                dominant_fraction=dominant, rgba_sha256=sha(image.tobytes()))


def scan_one(pair: tuple[str, str]) -> dict:
    relative, path = pair
    blob = Path(path).read_bytes()
    _, _, _, _, objects, index = read_bundle(blob)
    mapped = exports(objects, index.read_typetree())
    logicals = {name[:-5] for name in mapped if name.endswith("_3_01")}
    if len(logicals) != 1:
        raise ValueError("ambiguous portrait export: "+path)
    logical, = logicals
    art = texture_image(mapped[logical+"_3_01"])
    if art.size != (1024, 1024):
        raise ValueError("wrong original portrait dimensions: "+logical)
    box = art.getchannel("A").getbbox()
    small = mapped.get(logical+"_1_02")
    preview = mapped.get(logical+"_1_03")
    info = classify_small(texture_image(small)) if small else dict(classification="missing")
    return dict(logical=logical, source_path=path, file=relative, source_bytes=len(blob),
                source_sha256=sha(blob), art_bbox=list(box) if box else None,
                art_raw_sha256=sha(mapped[logical+"_3_01"].get_raw_data()),
                art_rgba_sha256=sha(art.tobytes()), has_small=small is not None,
                has_preview=preview is not None, small=info)


def table(root: Path, name: str) -> dict:
    obj = read_json(root/(name+".json"))
    return obj[name]


def inventory(config: dict, output: Path, workers: int) -> dict:
    assets = Path(config["assets"])
    active = read_json(assets/config["release"]/"active.json")
    paths = {"chara/"+p.name: str(p.resolve()) for p in (assets/"bundles/chara").glob("*.unity3d")}
    for relative in active["bundles"]:
        if relative.startswith("chara/"):
            paths[relative] = str((assets/config["release"]/relative).resolve())
    cache = output/"inventory.json"
    snapshot = {rel: sha(Path(path).read_bytes()) for rel, path in paths.items()}
    classification_inputs = [Path(config["names"]), Path(config["effective_characters"]),
        *[Path(p) for p in config["fonts"]], *[Path(config["tables"])/(name+".json") for name in
        ("character", "item01", "lottery_oni", "lottery_turf_war", "lottery_green", "lottery_yellow", "lottery_black")]]
    classification_hashes = {str(p.resolve()): sha(p.read_bytes()) for p in classification_inputs}
    if cache.is_file():
        result = read_json(cache)
        if result["effective_source_sha256"] != snapshot:
            raise ValueError("effective input changed since inventory; use a fresh batch")
        if "classification_input_hashes" in result:
            if result["classification_input_hashes"] != classification_hashes:
                raise ValueError("inventory names/tables/fonts changed; use a fresh batch")
            return result
    raw_cache = output/"source-inspections.json"
    if raw_cache.is_file() and read_json(raw_cache)["snapshot"] == snapshot:
        rows = read_json(raw_cache)["rows"]
    else:
        with ProcessPoolExecutor(max_workers=workers) as pool:
            rows = list(pool.map(scan_one, sorted(paths.items()), chunksize=8))
        write_json(raw_cache, dict(snapshot=snapshot, rows=rows))
    root = Path(config["tables"])
    characters = read_json(Path(config["effective_characters"]))["character"] | table(root, "character")
    names = read_json(Path(config["names"]))
    items = table(root, "item01")
    pools = {}
    for pool in ("oni", "turf_war", "green", "yellow", "black"):
        for item in table(root, "lottery_"+pool).values():
            if float(item.get("weight", 0)) <= 0:
                continue
            definition = items.get(item["id"], {})
            char_id = definition.get("parameterId", "")
            if char_id in characters:
                logical = characters[char_id]["images"]+"_01"
                pools.setdefault(logical, []).append(pool)
    famous = ("織田信長", "织田信长", "德川家康", "徳川家康", "豐臣秀吉", "丰臣秀吉", "明智光秀",
              "真田幸村", "伊達政宗", "伊达政宗", "武田信玄", "上杉謙信", "上杉谦信", "柳生", "阿市", "お市", "雑賀孫市", "杂贺孙市")
    targets, excluded = [], Counter()
    for row in rows:
        logical = row["logical"]
        if logical in TARGETS:
            excluded["pilot_19"] += 1
            continue
        if logical.startswith("chara1_99999"):
            excluded["dummy"] += 1
            continue
        if not row["art_bbox"]:
            excluded["transparent_art"] += 1
            continue
        if row["has_preview"]:
            excluded["complete"] += 1
            continue
        char = characters.get(logical, {})
        if not char or logical not in names:
            raise ValueError("missing character identity: "+logical)
        row.update(name=names[logical], faction=char["attribute"], grade=1,
                   original_group="preview_missing" if row["has_small"] else "dual_missing")
        row["action"] = "preview_only" if row["small"]["classification"] == "native_card_candidate" else "dual_v3"
        reasons = ["open_pool:"+p for p in sorted(pools.get(logical, []))]
        if any(s in row["name"] for s in famous):
            reasons.append("common_named_general (curated priority policy)")
        row.update(priority="P1" if reasons else "P2", priority_reasons=reasons)
        targets.append(row)
    counts = Counter(r["original_group"] for r in targets)
    if counts != dict(dual_missing=313, preview_missing=541) or len(targets) != 854 or excluded["transparent_art"] != 220:
        raise ValueError("audit population differs: "+repr((counts, excluded)))
    if len({r["file"] for r in targets}) != 854:
        raise ValueError("duplicate target file")
    glyphs = glyph_audit([r["name"] for r in targets], [Path(p) for p in config["fonts"]])
    result = dict(schema=SCHEMA, targets=targets, excluded=dict(excluded),
                  effective_source_sha256=snapshot, classification_input_hashes=classification_hashes, glyph_audit=glyphs,
                  classifications=dict(Counter(r["small"]["classification"] for r in targets)),
                  buckets=dict(Counter(r["priority"] for r in targets)))
    write_json(cache, result)
    return result


def initialize(config: dict, template_paths: dict) -> None:
    global _CONTEXT
    import cv2
    cv2.setNumThreads(1)
    templates = {(f, small): Image.open(path).convert("RGBA") for (f, small), path in template_paths.items()}
    import UnityPy
    objects = UnityPy.load(Path(config["brush_bundle"]).read_bytes()).objects
    brushes = [o for o in objects if o.type.name == "Texture2D" and o.read().m_Name == "eff3_100001"]
    if len(brushes) != 1:
        raise ValueError("original dry brush missing")
    _CONTEXT = (config, templates, texture_image(brushes[0]).crop((192, 294, 505, 402)))


def preservation(before: bytes, after: bytes, logical: str, changed: list[str]) -> dict:
    """Independent byte and decoded-pixel proof, including retained native small."""
    _, archive, _, _, old, oi = read_bundle(before)
    _, new_archive, _, _, new, ni = read_bundle(after)
    om, nm = exports(old, oi.read_typetree()), exports(new, ni.read_typetree())
    allowed = {nm[logical+s].path_id for s in changed} | {ni.path_id}
    if archive != new_archive or not set(old) <= set(new):
        raise ValueError("archive/object removal")
    for pid in old:
        if pid not in allowed and old[pid].get_raw_data() != new[pid].get_raw_data():
            raise ValueError("untouched object drift: "+str(pid))
    art = logical+"_3_01"
    if (om[art].get_raw_data() != nm[art].get_raw_data()
            or texture_image(om[art]).tobytes() != texture_image(nm[art]).tobytes()):
        raise ValueError("original _3_01 damaged")
    if "_1_02" not in changed and om[logical+"_1_02"].get_raw_data() != nm[logical+"_1_02"].get_raw_data():
        raise ValueError("retained factory _1_02 changed")
    return dict(original_art_bytes_identical=True, original_art_pixels_identical=True,
                native_small_bytes_identical="_1_02" not in changed, untouched_objects_checked=len(old)-len(allowed & set(old)))


def validate_row(directory: Path, row: dict) -> dict:
    logical = row["logical"]
    if row["file"] != "chara/"+request_file(logical) or row["priority"] not in ("P1", "P2"):
        raise ValueError("manifest logical/MD5/bucket mismatch")
    expected = ["_1_03"] if row["action"] == "preview_only" else ["_1_02", "_1_03"]
    if row["changed_suffixes"] != expected:
        raise ValueError("manifest action inconsistent")
    blob = (directory/"payload"/row["file"]).read_bytes()
    source = Path(row["source_path"]).read_bytes()
    if sha(blob) != row["sha256"] or len(blob) != row["bytes"] or sha(source) != row["source_sha256"]:
        raise ValueError("candidate/source manifest hash mismatch")
    inspection = inspect_bundle(blob, logical)
    if inspection != row["inspection"]:
        raise ValueError("independent UnityPy readback differs")
    if (inspection["textures"]["_3_01"]["raw_sha256"] != row["art_raw_sha256"]
            or inspection["textures"]["_3_01"]["rgba_sha256"] != row["art_rgba_sha256"]):
        raise ValueError("manifest original portrait digest differs")
    for suffix in expected:
        tex = inspection["textures"][suffix]
        if tex["profile"] != NATIVE_PROFILE | {"m_TextureFormat": 4}:
            raise ValueError("generated texture is not native-profile RGBA32")
        with Image.open(directory/"renders"/(logical+suffix+".png")) as im:
            image = im.convert("RGBA")
        image_check(image, suffix)
        if sha(image.tobytes()) != tex["rgba_sha256"]:
            raise ValueError("decoded render differs from saved bundle")
    if any(not g["cmap_and_non_notdef"] for g in row["render_proof"]["glyphs"]) or "".join(g["char"] for g in row["render_proof"]["glyphs"]) != row["name"]:
        raise ValueError("glyph proof inconsistent")
    return preservation(source, blob, logical, expected)


def build_one(job: tuple[dict, str, str]) -> dict:
    row, folder, fingerprint = job
    output = Path(folder)
    checkpoint = output/"records"/(row["logical"]+".json")
    if checkpoint.is_file():
        old = read_json(checkpoint)
        if old["recipe_fingerprint"] != fingerprint or any(old[k] != row[k] for k in row):
            raise ValueError("resume recipe or inventory changed")
        validate_row(output, old)
        return old
    config, templates, brush = _CONTEXT
    from tools.card_facelift.batch_render import render
    blob = Path(row["source_path"]).read_bytes()
    if sha(blob) != row["source_sha256"]:
        raise ValueError("source changed")
    _, _, _, _, objects, index = read_bundle(blob)
    mapped = exports(objects, index.read_typetree())
    art = texture_image(mapped[row["logical"]+"_3_01"])
    native = texture_image(mapped[row["logical"]+"_1_02"]) if row["action"] == "preview_only" else None
    images, proof = render(row, art, templates, brush, [Path(p) for p in config["fonts"]], Path(config["digit_font"]), native)
    changed = ["_1_03"] if row["action"] == "preview_only" else ["_1_02", "_1_03"]
    generated = {s: images[s] for s in changed}
    for suffix, image in generated.items():
        image_check(image, suffix)
    candidate, packaging = replace_cards(blob, row["logical"], generated)
    destination = output/"payload"/row["file"]
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_suffix(".tmp")
    tmp.write_bytes(candidate)
    tmp.replace(destination)
    for suffix in ("_1_02", "_1_03"):
        image = generated.get(suffix)
        if image is None:
            image = texture_image(mapped[row["logical"]+suffix])
        target = output/"renders"/(row["logical"]+suffix+".png")
        target.parent.mkdir(parents=True, exist_ok=True)
        image.save(target)
    row = row | dict(bytes=len(candidate), sha256=sha(candidate), changed_suffixes=changed,
                     recipe_fingerprint=fingerprint, render_proof=proof, packaging=packaging,
                     inspection=inspect_bundle(candidate, row["logical"]))
    row["preservation"] = validate_row(output, row)
    write_json(checkpoint, row)
    return row


def run(config: dict, output: Path, workers: int, scan_only: bool = False, limit: int | None = None) -> dict:
    inputs = [Path(v) for k, v in config.items() if k != "release" and isinstance(v, str) and Path(v).exists()]
    output = guard(output, inputs)
    inv = inventory(config, output, workers)
    print(json.dumps({k: inv[k] for k in ("excluded", "classifications", "buckets")}), flush=True)
    if scan_only:
        return dict(targets=len(inv["targets"]), inventory=str(output/"inventory.json"))
    templates, proof = native_templates(Path(config["inventory"]), Path(config["native_large_dir"]), Path(config["crests"]), output/"cache")
    # Code, backgrounds, fonts, native materials and original table data are immutable inputs.
    code = ["batch.py", "batch_render.py", "render.py", "typography.py", "bundles.py", "templates.py", "grades.py", "specs.py", "pilot.py"]
    paths = [*[Path(__file__).parent/name for name in code], *Path(__file__).parent.glob("backgrounds/*.jpg"),
             *Path(__file__).parent.glob("batch_anchors.json"),
             *[Path(__file__).parents[1]/name for name in ("skillplate_fonts.py", "legacy_pc_container.py", "port_legacy_media.py", "optimize_pc_media.py")],
             *[Path(p) for p in config["fonts"]], Path(config["brush_bundle"]), Path(config["digit_font"]),
             Path(config["names"]), Path(config["effective_characters"]), *[Path(config["tables"])/(name+".json") for name in
              ("character", "item01", "lottery_oni", "lottery_turf_war", "lottery_green", "lottery_yellow", "lottery_black")]]
    hashes = {str(p.resolve()): sha(p.read_bytes()) for p in paths} | proof["sources"]
    fingerprint = sha(json.dumps(hashes, sort_keys=True).encode())
    destination = output/"cache"/proof["key"]
    template_paths = {(f, s): str(destination/(f+("-small.png" if s else "-large.png"))) for f, s in templates}
    targets = sorted(inv["targets"], key=lambda r: (r["priority"], r["logical"]))
    if limit:
        targets = targets[:limit]
    rows, failures = [], []
    with ProcessPoolExecutor(max_workers=workers, initializer=initialize, initargs=(config, template_paths)) as pool:
        jobs = {pool.submit(build_one, (r, str(output), fingerprint)): r["logical"] for r in targets}
        for future in as_completed(jobs):
            try:
                rows.append(future.result())
            except Exception as exc:
                failures.append(dict(logical=jobs[future], error=str(exc)))
                print(json.dumps(failures[-1], ensure_ascii=False), flush=True)
            if (len(rows)+len(failures)) % 25 == 0:
                print(json.dumps(dict(completed=len(rows), failed=len(failures), total=len(targets))), flush=True)
    write_json(output/"failures.json", failures)
    if failures:
        raise ValueError(str(len(failures))+" failed; see failures.json; successful records remain resumable")
    rows.sort(key=lambda r: (r["priority"], r["logical"]))
    manifest = dict(schema=SCHEMA, files=rows, expected_population=854, complete=len(rows) == 854,
                    release=config["release"], recipe_fingerprint=fingerprint, template_proof=proof,
                    input_hashes=hashes, glyph_audit=inv["glyph_audit"], classifications=inv["classifications"],
                    excluded=inv["excluded"], runtime_modified=False, client_verified=False,
                    total_bytes=sum(r["bytes"] for r in rows), source_bytes=sum(r["source_bytes"] for r in rows),
                    increment_bytes=sum(r["bytes"]-r["source_bytes"] for r in rows),
                    actions=dict(Counter(r["action"] for r in rows)), buckets=dict(Counter(r["priority"] for r in rows)), issues=[])
    write_json(output/"manifest.json", manifest)
    write_json(output/"verification.json", dict(bundles=len(rows), errors=0, full_readback=True,
               art_byte_damage=0, art_pixel_damage=0, missing_glyphs=0, transparent_generated=0,
               runtime_modified=False, client_verified=False))
    return {k: v for k, v in manifest.items() if k not in ("files", "input_hashes", "template_proof", "glyph_audit")}


def verify(output: Path, workers: int) -> dict:
    manifest = read_json(output/"manifest.json")
    rows = manifest["files"]
    if manifest["schema"] != SCHEMA or not manifest["complete"] or len(rows) != 854 or manifest["issues"]:
        raise ValueError("incomplete manifest")
    if len({r["logical"] for r in rows}) != 854 or len({r["file"] for r in rows}) != 854:
        raise ValueError("duplicate manifest row")
    inv = read_json(output/"inventory.json")
    if {r["logical"] for r in inv["targets"]} != {r["logical"] for r in rows}:
        raise ValueError("manifest population differs from locked inventory")
    for row in rows:
        baseline = next(r for r in inv["targets"] if r["logical"] == row["logical"])
        if any(row[k] != v for k, v in baseline.items()):
            raise ValueError("manifest classification/source differs from inventory")
    for key, value in (("total_bytes", sum(r["bytes"] for r in rows)),
                       ("source_bytes", sum(r["source_bytes"] for r in rows)),
                       ("increment_bytes", sum(r["bytes"]-r["source_bytes"] for r in rows)),
                       ("actions", dict(Counter(r["action"] for r in rows))),
                       ("buckets", dict(Counter(r["priority"] for r in rows)))):
        if manifest[key] != value:
            raise ValueError("manifest aggregate mismatch: "+key)
    if sha(json.dumps(manifest["input_hashes"], sort_keys=True).encode()) != manifest["recipe_fingerprint"]:
        raise ValueError("recipe fingerprint mismatch")
    expected = {r["file"] for r in rows}
    actual = {p.relative_to(output/"payload").as_posix() for p in (output/"payload").rglob("*") if p.is_file()}
    if actual != expected:
        raise ValueError("unexpected or missing payload")
    for path, digest in manifest["input_hashes"].items():
        if sha(Path(path).read_bytes()) != digest:
            raise ValueError("readonly recipe input drift: "+path)
    with ProcessPoolExecutor(max_workers=workers) as pool:
        list(pool.map(verify_job, [(str(output), row) for row in rows], chunksize=4))
    return dict(bundles=854, errors=0, original_art_damage=0, runtime_modified=False)


def verify_job(job):
    return validate_row(Path(job[0]), job[1])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--staging-dir", required=True, type=Path)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--scan-only", action="store_true")
    parser.add_argument("--verify", action="store_true")
    parser.add_argument("--limit", type=int, help="partial review build; never marks complete")
    args = parser.parse_args()
    if args.workers < 1 or args.workers > 8:
        parser.error("workers must be 1..8")
    result = verify(args.staging_dir, args.workers) if args.verify else run(read_json(args.config), args.staging_dir, args.workers, args.scan_only, args.limit)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
