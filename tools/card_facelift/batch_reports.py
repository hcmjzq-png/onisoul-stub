"""Deterministic high-resolution review sheets and public, binary-free evidence."""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import random
import numpy as np
from PIL import Image, ImageDraw, ImageFont
from tools.card_facelift.batch import read_json, write_json
from tools.card_facelift.bundles import exports, read_bundle, texture_image, sha


def sample(rows: list[dict], count: int) -> list[dict]:
    """Stratified representatives plus reproducible random coverage."""
    if len(rows) <= count:
        return rows
    selected = []
    for faction in ("human", "oni", "evil"):
        group = [r for r in rows if r["faction"] == faction]
        if group:
            selected.append(max(group, key=lambda r: len(r["name"])))
    for pool in ("oni", "turf_war", "green", "yellow", "black"):
        group = [r for r in rows if "open_pool:"+pool in r["priority_reasons"] and r not in selected]
        if group:
            selected.append(random.Random(854).choice(group))
    for row in sorted(rows, key=lambda r: len(r["name"]), reverse=True)[:2]:
        if row not in selected:
            selected.append(row)
    remaining = [r for r in rows if r not in selected]
    return selected+random.Random(854).sample(remaining, count-len(selected))


def source_images(row: dict) -> dict:
    _, _, _, _, objects, index = read_bundle(Path(row["source_path"]).read_bytes())
    mapped = exports(objects, index.read_typetree())
    return {s: texture_image(mapped[row["logical"]+s]) for s in ("_1_02", "_3_01") if row["logical"]+s in mapped}


def sheet(path: Path, rows: list[dict], staging: Path, font_path: Path, source=False) -> dict:
    columns = 4 if len(rows) <= 16 else 5
    width, height = 620, 560
    image = Image.new("RGB", (columns*width, ((len(rows)+columns-1)//columns)*height), "#1b2028")
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(font_path), 22)
    small_font = ImageFont.truetype(str(font_path), 17)
    for i, row in enumerate(rows):
        x, y = i % columns*width, i//columns*height
        draw.text((x+12, y+8), row["name"], font=font, fill="white")
        draw.text((x+12, y+41), row["logical"]+"  "+row["priority"]+" "+row["faction"], font=small_font, fill="#a5c8eb")
        draw.text((x+12, y+68), row.get("action", "source"), font=small_font, fill="#bcb8ac")
        if source:
            pictures = source_images(row)
            small = pictures.get("_1_02", Image.new("RGBA", (128, 256)))
            preview = pictures["_3_01"]
            preview.thumbnail((370, 370), Image.Resampling.LANCZOS)
        else:
            small = Image.open(staging/"renders"/(row["logical"]+"_1_02.png")).convert("RGBA")
            preview = Image.open(staging/"renders"/(row["logical"]+"_1_03.png")).convert("RGBA")
            preview = preview.crop((0, 0, 180, 240)).resize((288, 384), Image.Resampling.LANCZOS)
        small = small.crop((0, 0, 120, 160)).resize((240, 320), Image.Resampling.NEAREST)
        draw.rectangle((x+10, y+105, x+608, y+505), fill="#343b46")
        image.paste(small, (x+16, y+112), small)
        image.paste(preview, (x+278, y+112), preview)
        draw.text((x+16, y+515), "原厂小卡保留" if row["action"] == "preview_only" else "v3 小卡", font=small_font, fill="white")
        draw.text((x+278, y+515), "源 1024 原画" if source else "v3 预览", font=small_font, fill="white")
    path.parent.mkdir(parents=True, exist_ok=True)
    image.save(path)
    return dict(file=path.name, sha256=sha(path.read_bytes()), dimensions=list(image.size), logicals=[r["logical"] for r in rows])


def edge_samples(rows: list[dict]) -> list[dict]:
    def box(row):
        return row["render_proof"]["alpha_bbox"]
    groups = [sorted(rows, key=lambda r: len(r["name"]), reverse=True),
              sorted(rows, key=lambda r: sum(g["font"] != "YujiSyuku-Regular.ttf" for g in r["render_proof"]["glyphs"]), reverse=True),
              sorted(rows, key=lambda r: abs((box(r)[0]+box(r)[2])/2-512), reverse=True),
              sorted(rows, key=lambda r: (box(r)[2]-box(r)[0])/max(box(r)[3]-box(r)[1], 1), reverse=True)]
    selected = [r for r in rows if any(g["font"] not in ("YujiSyuku-Regular.ttf", "MaShanZheng-Regular.ttf") for g in r["render_proof"]["glyphs"])][:1]
    for group in groups:
        for row in [r for r in group if r not in selected][:4 if len(selected) < 12 else 16-len(selected)]:
            selected.append(row)
    return selected


def deployment_plan(staging: Path, data: dict) -> dict:
    """Record bucket-specific install/rollback intent; never write a runtime."""
    config = read_json(staging/"config.local.json")
    root = Path(config["assets"])/data["release"]
    active_path = root/"active.json"
    active = read_json(active_path)
    (staging/"active-before.json").write_bytes(active_path.read_bytes())
    plans = {}
    for bucket in ("P1", "P2"):
        rows = [r for r in data["files"] if r["priority"] == bucket]
        additions = {r["file"]: r["sha256"] for r in rows}
        write_json(staging/("active-merge-"+bucket+".json"), additions)
        previous = []
        for row in rows:
            target = root/row["file"]
            previous.append(dict(file=row["file"], previously_published=row["file"] in active["bundles"],
                                 previous_active_value=active["bundles"].get(row["file"]),
                                 previous_target_sha256=sha(target.read_bytes()) if target.is_file() else None,
                                 backup_bytes=target.stat().st_size if target.is_file() else 0))
        write_json(staging/("rollback-"+bucket+".json"), previous)
        plans[bucket] = dict(bundles=len(rows), payload_bytes=sum(r["bytes"] for r in rows),
                             existing_target_backup_bytes=sum(r["backup_bytes"] for r in previous))
    plan = dict(active_before_sha256=sha(active_path.read_bytes()), buckets=plans,
                target_disk_increment_bytes=data["total_bytes"]-sum(p["existing_target_backup_bytes"] for p in plans.values()),
                rollback_backup_bytes=active_path.stat().st_size+sum(p["existing_target_backup_bytes"] for p in plans.values()),
                installation_executed=False,
                procedure=["After visual and cross-model approval, deployment owner validates source/payload hashes and the current active.json.",
                           "Back up active.json and only existing destination files listed in rollback-P1/P2.json; never duplicate a client or base library.",
                           "Copy only the approved bucket payload to the existing overlay release; merge that bucket's active entries atomically.",
                           "Rollback only the installed bucket's whitelist entries and restore its overwritten destination files; remove only files absent before.",
                           "Do not restore the whole old active.json over unrelated later deployments; compare each installed hash before bucket rollback."])
    write_json(staging/"deployment-plan.json", plan)
    return plan


def native_frame_audit(staging: Path, data: dict, review: Path) -> dict:
    cache = staging/"cache"/data["template_proof"]["key"]
    entries = []
    for row in data["files"]:
        if row["action"] != "preview_only":
            continue
        actual = np.asarray(Image.open(staging/"renders"/(row["logical"]+"_1_02.png")).convert("RGBA"))[:160, :120]
        native = np.asarray(Image.open(cache/(row["faction"]+"-small.png")).convert("RGBA"))
        mask = native[:, :, 3] == 255
        delta = np.abs(actual[:, :, :3].astype(int)-native[:, :, :3].astype(int)).max(2)
        entries.append(dict(logical=row["logical"], fraction_within_40_rgb=float(np.mean(delta[mask] < 40))))
    scores = [r["fraction_within_40_rgb"] for r in entries]
    result = dict(screened=len(entries), minimum=min(scores), median=float(np.median(scores)),
                  method="All opaque native small-frame pixels, max RGB channel distance < 40; corroborates layout, not copyright provenance.", entries=entries)
    write_json(review/"native-small-frame-audit.json", result)
    return {k: v for k, v in result.items() if k != "entries"}


def reports(staging: Path, review: Path, font_path: Path, public: Path | None, source: bool = False) -> dict:
    data = read_json(staging/("inventory.json" if source else "manifest.json"))
    rows = data["targets" if source else "files"]
    if source:
        selections = {"source-native-small-sample.png": sample([r for r in rows if r["action"] == "preview_only"], 20)}
    else:
        if len(rows) != 854 or not data["complete"]:
            raise ValueError("delivery review requires complete batch")
        selections = {"review-sheet-p1-gacha-sample.png": sample([r for r in rows if r["priority"] == "P1"], 20),
            "review-sheet-dual-missing-sample.png": sample([r for r in rows if r["original_group"] == "dual_missing"], 20),
            "review-sheet-preview-only-sample.png": sample([r for r in rows if r["original_group"] == "preview_missing"], 20),
            "review-sheet-edge-cases.png": edge_samples(rows)}
        unmatched = [r for r in rows if r["action"] == "preview_only" and not r["render_proof"].get("registration")]
        if unmatched:
            selections["review-sheet-native-unregistered.png"] = unmatched
    results = [sheet(review/name, group, staging, font_path, source) for name, group in selections.items()]
    write_json(review/("source-sheet-selection.json" if source else "review-sheet-selection.json"), results)
    if public and not source:
        public.mkdir(parents=True, exist_ok=True)
        assets = Path(read_json(staging/"config.local.json")["assets"]).resolve()
        with (public/"batch854-manifest.tsv").open("w", encoding="utf-8", newline="") as stream:
            fields = ["logical", "name", "faction", "file", "source_path", "priority", "priority_reasons", "original_group", "action", "bytes", "sha256", "source_bytes", "source_sha256", "art_raw_sha256", "art_rgba_sha256"]
            writer = csv.DictWriter(stream, fields, delimiter="\t", extrasaction="ignore")
            writer.writeheader()
            writer.writerows(r | dict(source_path="<assets>/"+Path(r["source_path"]).relative_to(assets).as_posix(), priority_reasons=";".join(r["priority_reasons"])) for r in rows)
        summary = {k: data[k] for k in ("schema", "expected_population", "complete", "release", "recipe_fingerprint", "classifications", "excluded", "total_bytes", "source_bytes", "increment_bytes", "actions", "buckets", "runtime_modified", "client_verified", "issues")}
        plan = deployment_plan(staging, data)
        summary.update(glyphs=data["glyph_audit"], sheets=results, deployment=plan,
                       native_frame_screening=native_frame_audit(staging, data, review),
                       composition_methods=dict(Counter(r["render_proof"]["anchor_method"] for r in rows)),
                       unregistered_native_previews=[r["logical"] for r in rows if r["action"] == "preview_only" and not r["render_proof"].get("registration")],
                       native_small_provenance="Existing source bytes preserved. Nontransparent/nonflat/nonblue automated screening; native visual sample reviewed. Factory provenance remains source-dependent.")
        write_json(public/"batch854-summary.json", summary)
    return dict(sheets=results)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--staging-dir", type=Path, required=True)
    parser.add_argument("--review-dir", type=Path, required=True)
    parser.add_argument("--label-font", type=Path, required=True)
    parser.add_argument("--public-dir", type=Path)
    parser.add_argument("--source", action="store_true")
    args = parser.parse_args()
    print(json.dumps(reports(args.staging_dir, args.review_dir, args.label_font, args.public_dir, args.source), ensure_ascii=False))


if __name__ == "__main__":
    main()
