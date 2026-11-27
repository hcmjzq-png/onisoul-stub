"""Summarize offline Tier 2 manifests and emit portable audio/visual QA evidence.

Run after optimize_pc_media verify. Timings measure one warm-memory container
extraction, never native WebPlayer startup or FPS. No running files are written.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import html
import json
import lzma
import math
import os
from pathlib import Path
import struct
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools import optimize_pc_media as media
from tools.legacy_pc_container import header_info


def extraction_ms(blob: bytes) -> float:
    info = header_info(blob)
    start = time.perf_counter()
    payload = blob[info["header_bytes"]:]
    if info["signature"] == "UnityWeb":
        props, dictionary, declared = struct.unpack_from("<BIQ", payload)
        decoder = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=[dict(
            id=lzma.FILTER_LZMA1, dict_size=dictionary, lc=props%9, lp=props//9%5, pb=props//45)])
        payload = decoder.decompress(payload[13:], max_length=declared)
    if len(payload) != info["payload_bytes"]:
        raise ValueError("timed extraction size mismatch")
    return round((time.perf_counter()-start)*1000, 4)


def audio_metrics(before: bytes, after: bytes, command: Path) -> dict:
    import numpy as np
    a, rate, channels = media.pcm(command, before)
    b, other_rate, other_channels = media.pcm(command, after)
    if (rate, channels) != (other_rate, other_channels):
        raise ValueError("audio comparison rate/channel mismatch")
    a, b = np.frombuffer(a, dtype="<i2").astype(np.float64), np.frombuffer(b, dtype="<i2").astype(np.float64)
    count = min(len(a), len(b))
    energy, error = float(np.mean(a[:count]**2)), float(np.mean((a[:count]-b[:count])**2))
    return dict(decoded_snr_db=round(10*math.log10(energy/max(error, 1e-20)), 5),
                rms_delta_db=round(10*math.log10(float(np.mean(b**2))/max(energy, 1e-20)), 5),
                decoded_frame_delta=(len(b)-len(a))//channels)


def selected_files(manifests: list, output: Path) -> dict:
    """Read-only deployment planning index; each owning manifest retains rollback.

    Default Ogg/Raw audio is selected; optional audio variants remain separate.
    For repeated texture paths, the last supplied review directory wins.
    """
    selected = {}
    for directory, manifest in manifests:
        for entry in manifest["files"]:
            proof = entry["verification"]
            if entry["kind"] == "bgm" and not (proof["mode"] == "ogg" and proof["container"]["signature"] == "UnityRaw"):
                continue
            selected[(entry["kind"], entry["relative"])] = dict(
                kind=entry["kind"], relative=entry["relative"], source_sha256=entry["source_sha256"],
                sha256=entry["sha256"], source_bytes=entry["source_bytes"], bytes=entry["bytes"],
                candidate=Path(os.path.relpath(media.inside(directory, entry["path"]), output)).as_posix(),
                rollback=Path(os.path.relpath(media.inside(directory, entry["rollback"]), output)).as_posix(),
                owner_manifest=Path(os.path.relpath(directory/media.MANIFEST, output)).as_posix())
    return dict(schema=1, installed=False, native_client="pending", files=list(selected.values()))


def summarize(directories: list[Path], output: Path, command: Path | None = None) -> dict:
    manifests = [(p.resolve(), json.loads((p/media.MANIFEST).read_text(encoding="utf-8"))) for p in directories]
    for directory, manifest in manifests:
        media.offline_output(output, Path(manifest["source_root"]))
    output.mkdir(parents=True, exist_ok=True)
    summary = dict(audio=[], textures={}, qa=[], native_client="pending", runtime_modified=False)
    sections = ["<h1>Tier 2 offline candidates</h1><p>Native WebPlayer playback/visual acceptance pending. "
                "Audio tracks are complete. Image before/after links retain native resolution; difference is RGBA ×4.</p>"]
    original_times = {}
    texture_owners = {entry["relative"]: directory for directory, manifest in manifests
                      if manifest["settings"]["kind"] == "textures" for entry in manifest["files"]}
    texture_groups, texture_skips = {}, Counter()
    for directory, manifest in manifests:
        if manifest["settings"]["kind"] == "bgm":
            for entry in manifest["files"]:
                proof = entry["verification"]
                original = media.inside(directory, entry["rollback"]).read_bytes()
                candidate = media.inside(directory, entry["path"]).read_bytes()
                logical = proof["logical"]
                if logical not in original_times:
                    original_times[logical] = extraction_ms(original)
                row = dict(logical=logical, mode=proof["mode"], signature=header_info(candidate)["signature"],
                           before_bytes=len(original), after_bytes=len(candidate), original_lzma_ms=original_times[logical],
                           candidate_extract_ms=extraction_ms(candidate), duration=proof["after"]["seconds"],
                           duration_delta_seconds=proof["after"]["seconds"]-proof["before"]["seconds"],
                           unity_version=proof["unity_version"], sha256=entry["sha256"])
                summary["audio"].append(row)
                if proof["mode"] == "ogg" and row["signature"] == "UnityRaw":
                    command = command or media.ffmpeg_path(None)
                    audio_dir = output/"audio"
                    audio_dir.mkdir(exist_ok=True)
                    sections.append(f"<h2>{logical} full-track audio A/B</h2>")
                    signals = []
                    for label, blob in (("before", original), ("after", candidate)):
                        clip = next(o for o in media.objects(blob)[3] if o.type.name == "AudioClip")
                        audio = bytes(clip.read().m_AudioData)
                        signals.append(audio)
                        target = audio_dir/(logical+"-"+label+(".ogg" if audio.startswith(b"OggS") else ".wav"))
                        with target.open("xb") as stream:
                            stream.write(audio)
                        link = target.relative_to(output).as_posix()
                        sections.append(f'<p>{label}: <audio controls preload="none" src="{link}"></audio></p>')
                    row.update(audio_metrics(*signals, command))
        else:
            groups = defaultdict(lambda: Counter(candidates=0, source_bundle_bytes=0, candidate_bundle_bytes=0,
                total_directory_bytes_before=0, total_directory_bytes_after=0,
                converted_textures=0, rgba_bytes_before=0, bc3_bytes_after=0, skipped_bundles=0,
                eligible_textures=0, eligible_rgba_bytes=0, potential_bc3_bytes=0, quality_rejected_textures=0))
            skips = Counter()
            def eligible(stats, record):
                if record["skip"] in (None, "visual_quality_gate"):
                    stats.update(eligible_textures=1, eligible_rgba_bytes=record["before_bytes"],
                                 potential_bc3_bytes=record["after_bytes"])
                    if record["skip"]:
                        stats["quality_rejected_textures"] += 1
            for entry in manifest["files"]:
                if texture_owners[entry["relative"]] != directory:
                    continue  # Later explicitly reviewed candidate supersedes earlier encoding.
                group = entry["relative"].split("/")[0]
                group_stats = groups[group]
                group_stats.update(candidates=1, source_bundle_bytes=entry["source_bytes"], candidate_bundle_bytes=entry["bytes"])
                group_stats.update(total_directory_bytes_before=entry["source_bytes"], total_directory_bytes_after=entry["bytes"])
                for record in entry["verification"]["textures"]:
                    eligible(group_stats, record)
                    if record["skip"]:
                        skips[record["skip"]] += 1
                        continue
                    group_stats.update(converted_textures=1, rgba_bytes_before=record["before_bytes"], bc3_bytes_after=record["after_bytes"])
                    summary["qa"].append(dict(group=group, bundle=entry["relative"], name=record["name"],
                        width=record["width"], height=record["height"], **record["metrics"]))
                if entry["samples"]:
                    sections.append("<h2>"+html.escape(entry["relative"])+"</h2><div class='images'>")
                    for sample in entry["samples"]:
                        link = Path(os.path.relpath(media.inside(directory, sample), output)).as_posix()
                        sections.append(f'<a href="{html.escape(link)}"><img src="{html.escape(link)}"><br>{Path(sample).stem}</a>')
                    sections.append("</div>")
            for entry in manifest["skipped"]:
                group = entry["relative"].split("/")[0]
                groups[group]["skipped_bundles"] += 1
                source_bytes = entry.get("source_bytes")
                if source_bytes is None:
                    source_bytes = media.inside(Path(manifest["source_root"]), entry["relative"]).stat().st_size
                groups[group].update(total_directory_bytes_before=source_bytes, total_directory_bytes_after=source_bytes)
                for record in entry["textures"]:
                    eligible(groups[group], record)
                    skips[record["skip"]] += 1
            for group, stats in groups.items():
                texture_groups.setdefault(group, Counter()).update(stats)
            texture_skips.update(skips)
    summary["textures"] = dict(groups={k: dict(v) for k, v in texture_groups.items()}, skip_reasons=dict(texture_skips),
                               inventory_is_sum_of_assets_not_simultaneous_vram=True)
    sections.insert(1, "<pre>"+html.escape(json.dumps({k:v for k,v in summary.items() if k != "qa"}, indent=2))+"</pre>")
    (output/"index.html").write_text('<!doctype html><meta charset="utf-8"><title>Tier 2 offline QA</title>'
        '<style>body{font:16px system-ui;margin:32px;background:#171b23;color:#eef}a{color:#8df}'
        '.images{display:flex;gap:12px}.images a{width:32%}img{width:100%;background:repeating-conic-gradient(#777 0% 25%,#aaa 0% 50%) 0/20px 20px}'
        'pre{overflow:auto}audio{vertical-align:middle}</style>'+"\n".join(sections), encoding="utf-8")
    media.json_write(output/"summary.json", summary)
    media.json_write(output/"selection.json", selected_files(manifests, output))
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directories", nargs="+", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="new offline evidence directory")
    parser.add_argument("--ffmpeg", type=Path)
    args = parser.parse_args()
    result = summarize(args.directories, args.output, media.ffmpeg_path(args.ffmpeg) if args.ffmpeg else None)
    print(json.dumps(dict(audio=len(result["audio"]), textures=len(result["qa"]), output=str(args.output))))


if __name__ == "__main__":
    main()
