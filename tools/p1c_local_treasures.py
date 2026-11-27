"""Offline audit/delivery of captured PC portraits/icons and client MP3s.

No default local paths, runtime writes, networking, database or server imports.
Optional readers are imported inside the audit paths; see the companion README.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.minijson import parse_json_document
from tools.port_legacy_media import pack_pc, repack_serialized, unpack_pc
from tools.port_building_bundle import read_tree

MANIFEST = "p1c-manifest.json"
RESERVED_BGM = {"mm_14", "mm_15"}  # PR #152 owns these exact names.


class TextureAuditError(ValueError):
    def __init__(self, message: str, proof: dict):
        super().__init__(message)
        self.proof = proof


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def key(name: str) -> str:
    return hashlib.md5(name.encode("utf-16le")).hexdigest() + ".unity3d"


def write_json(path: Path, data: object) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")


def table(root: Path, name: str) -> dict:
    return parse_json_document((root / (name + ".json")).read_bytes())[name]


def mappings(tables: Path) -> dict[str, dict[str, dict]]:
    result: dict[str, dict[str, dict]] = {"chara": {}, "item": {}}
    for ident, row in table(tables, "character").items():
        logical = row["images"] + "_01"
        rec = result["chara"].setdefault(key(logical), dict(logical=logical, refs=[]))
        rec["refs"].append(dict(table="character", row=ident, field="images", value=row["images"]))
    for number in range(1, 17):
        name = f"item{number:02}"
        for ident, row in table(tables, name).items():
            if not row.get("iconName"):
                continue
            logical = row["iconName"]
            rec = result["item"].setdefault(key(logical), dict(logical=logical, refs=[]))
            rec["refs"].append(dict(table=name, row=ident, field="iconName", value=row["iconName"]))
    return result


def inspect_texture(image) -> dict:
    image = image.convert("RGBA")
    if not all(16 <= value <= 4096 for value in image.size):
        raise ValueError("illegal image dimensions")
    alpha = image.getchannel("A")
    visible = sum(alpha.histogram()[16:])
    # Inspect visible RGB only: transparent padding cannot make a blank pass.
    visible_rgb = image.convert("RGB").copy()
    visible_rgb.paste((0, 0, 0), mask=alpha.point(lambda a: 255 if a < 16 else 0))
    colors = visible_rgb.getcolors(image.width * image.height)
    color_count = sum(count > 0 and color != (0, 0, 0) for count, color in colors)
    extrema = visible_rgb.getextrema()
    span = max(hi - lo for lo, hi in extrema)
    proof = dict(width=image.width, height=image.height, visible_pixels=visible,
                 visible_colors=color_count, rgb_span=span, pixel_sha256=sha(image.tobytes()))
    if visible < max(16, image.width * image.height // 100) or color_count < 16 or span < 16:
        raise TextureAuditError("blank, flat or nearly invisible texture", proof)
    return proof


def validate_texture_names(category: str, logical: str, names: list[str], textures: set[str]) -> None:
    if category == "chara":
        if not names or not all(n.startswith(logical + "_") for n in names):
            raise ValueError("character container namespace mismatch")
        if logical + "_3_01" not in names or not set(names) <= textures:
            raise ValueError("portrait/container texture missing")
        if not all(n.startswith(logical + "_") for n in textures):
            raise ValueError("character texture namespace mismatch")
    elif category == "item":
        # Original item07/item11 packs also export the tall _91 card image.
        allowed = {logical + "_01", logical + "_91"}
        if logical + "_01" not in names or set(names) != textures or not textures <= allowed:
            raise ValueError("item icon/container name mismatch")


def inspect_bundle(blob: bytes, category: str, logical: str, ffmpeg: Path | None = None) -> dict:
    import UnityPy
    header, node_name, raw = unpack_pc(blob)
    env = UnityPy.load(blob)
    if category not in {"chara", "item", "bgm"} or not env.objects:
        raise ValueError("unsupported or empty bundle")
    all_objects, textures, placeholders, clips, bundles = [], [], [], [], []
    for obj in env.objects:
        sf = obj.assets_file
        if sf.header.version != 9 or sf.header.endian != "<" or int(sf.target_platform) != 7:
            raise ValueError("little-endian PC v9/platform-7 required")
        tree, tail = read_tree(obj)
        if tail:
            raise ValueError("unexpected object tail")
        if obj.type.name == "AssetBundle":
            bundles.append(obj)
        elif obj.type.name == "Texture2D":
            if category == "bgm":
                raise ValueError("unexpected texture in music bundle")
            image = obj.read().image.convert("RGBA")
            if (category == "chara" and re.fullmatch(r"unused_\d+", tree["m_Name"])
                    and tree["m_Name"] not in env.container and image.size == (1, 1)
                    and tree["m_TextureFormat"] == 4 and len(tree["image data"]) == 4):
                placeholders.append(dict(name=tree["m_Name"], path_id=obj.path_id,
                    width=1, height=1, pixel_sha256=sha(image.tobytes()),
                    status="unexported original container placeholder; not counted as recovered art"))
            else:
                try:
                    proof = inspect_texture(image)
                except TextureAuditError as exc:
                    exc.proof.update(name=tree["m_Name"], path_id=obj.path_id)
                    raise
                textures.append(dict(name=tree["m_Name"], path_id=obj.path_id,
                                     format=tree["m_TextureFormat"], **proof))
        elif obj.type.name == "AudioClip":
            if category != "bgm" or ffmpeg is None:
                raise ValueError("named BGM and an explicit decoder required")
            data = bytes(tree["m_AudioData"])
            if tree["m_Name"] != logical or tree["m_Type"] != 14 or tree["m_Format"] != 0:
                raise ValueError("PC Ogg Vorbis AudioClip type/name mismatch")
            clips.append(dict(name=logical, audio_sha256=sha(data), **ogg_proof(data, ffmpeg)))
        else:
            raise ValueError("unexpected object type: " + obj.type.name)
        all_objects.append(dict(path_id=obj.path_id, type=obj.type.name,
                                raw_sha256=sha(obj.get_raw_data())))
    if len(bundles) != 1 or len({obj.assets_file.name for obj in env.objects}) != 1:
        raise ValueError("single-file/single-container bundle required")
    if any(obj.assets_file.externals for obj in env.objects):
        raise ValueError("unexpected external bundle dependencies")
    names = sorted(env.container)
    texture_names = {item["name"] for item in textures}
    if category in {"chara", "item"}:
        validate_texture_names(category, logical, names, texture_names)
    elif names != [logical] or len(clips) != 1:
        raise ValueError("BGM container/clip mismatch")
    return dict(platform=7, endian="<", serialized_version=9, header_sha256=sha(header),
                node=node_name, serialized_sha256=sha(raw), container=names,
                objects=all_objects, textures=textures, placeholders=placeholders, clips=clips)


def decode(command: Path, data: bytes, *, rate: int = 8000) -> bytes:
    proc = subprocess.run([str(command), "-hide_banner", "-loglevel", "error", "-xerror",
        "-nostdin", "-i", "pipe:0", "-map", "0:a:0", "-vn", "-ac", "1", "-ar", str(rate),
        "-c:a", "pcm_f32le", "-f", "f32le", "pipe:1"], input=data,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    if proc.returncode or not proc.stdout:
        raise ValueError("audio decode failed: " + proc.stderr.decode("utf-8", "replace")[-1000:])
    return proc.stdout


def pcm_proof(data: bytes) -> dict:
    import numpy as np
    signal = np.frombuffer(data, dtype="<f4")
    if len(signal) < 8000 or not np.isfinite(signal).all():
        raise ValueError("short or invalid audio signal")
    rms = float(np.sqrt(np.mean(signal.astype("float64") ** 2)))
    peak = float(np.max(np.abs(signal)))
    if rms < 0.00001 or peak < 0.0001:
        raise ValueError("silent/empty audio")
    return dict(pcm_8k_mono_sha256=sha(data), pcm_8k_mono_samples=len(signal),
                decoded_seconds=round(len(signal) / 8000, 6), rms=round(rms, 9), peak=round(peak, 9))


def waveform_match(reference: bytes, candidate: bytes) -> dict:
    """Three independent ten-second waveform matches; no filename/track guessing."""
    import numpy as np
    a = np.frombuffer(reference, dtype="<f4").astype("float64")
    b = np.frombuffer(candidate, dtype="<f4").astype("float64")
    window = 80000
    if min(len(a), len(b)) < 4 * window:
        return dict(confirmed=False, reason="reference shorter than forty seconds")
    scores, lags = [], []
    for start in (window, len(a) // 2, len(a) - 2 * window):
        needle = a[start:start + window].copy()
        needle -= needle.mean()
        power = float(needle @ needle)
        if power <= 1e-9:
            return dict(confirmed=False, reason="silent reference window")
        size = 1 << (len(b) + window - 2).bit_length()
        corr = np.fft.irfft(np.fft.rfft(b, size) * np.fft.rfft(needle[::-1], size), size)
        corr = corr[window - 1:len(b)]
        sums = np.concatenate(([0.0], np.cumsum(b)))
        squares = np.concatenate(([0.0], np.cumsum(b * b)))
        variance = squares[window:] - squares[:-window] - (sums[window:] - sums[:-window]) ** 2 / window
        values = corr / np.sqrt(np.maximum(variance * power, 1e-20))
        if lags:
            # OSTs often repeat the loop twice. Keep the first window's offset,
            # rather than accepting arbitrary repeated sections as alignment.
            center = start + lags[0]
            lo, hi = max(0, center - 16), min(len(values), center + 17)
            if hi <= lo:
                return dict(confirmed=False, reason="aligned window outside candidate")
            index = lo + int(np.argmax(values[lo:hi]))
        else:
            index = int(np.argmax(values))
        scores.append(round(float(values[index]), 8))
        lags.append(index - start)
    # The shipped MP3s are 64 kb/s and the PC clips are also lossy. Three
    # aligned ten-second windows >= .90 are required, with <=2 ms offset drift.
    confirmed = min(scores) >= 0.90 and max(lags) - min(lags) <= 16
    return dict(confirmed=confirmed, window_samples=window, correlation=scores,
                lag_samples=lags, threshold=0.90, rate=8000)


def ogg_proof(data: bytes, ffmpeg: Path) -> dict:
    """Check every Ogg page CRC/sequence, Vorbis headers, EOS and decoded signal."""
    from tools.port_legacy_media import ogg_frames
    position, sequence, serial, pages = 0, 0, None, 0
    packets = []
    packet = bytearray()
    while position < len(data):
        if data[position:position + 5] != b"OggS\0" or len(data) - position < 27:
            raise ValueError("invalid Ogg page header")
        flags = data[position + 5]
        stream, seq, expected_crc = struct.unpack_from("<III", data, position + 14)
        if serial is None:
            serial = stream
        if stream != serial or seq != sequence or bool(flags & 2) != (sequence == 0):
            raise ValueError("Ogg serial/sequence/BOS mismatch")
        if bool(flags & 1) != bool(packet):
            raise ValueError("Ogg continuation flag mismatch")
        count = data[position + 26]
        end_table = position + 27 + count
        if end_table > len(data):
            raise ValueError("Ogg lacing table truncated")
        end_page = end_table + sum(data[position + 27:end_table])
        if end_page > len(data) or (flags & 4 and end_page != len(data)):
            raise ValueError("Ogg page bounds/EOS mismatch")
        page = bytearray(data[position:end_page])
        page[22:26] = b"\0" * 4
        crc = 0
        for value in page:
            crc ^= value << 24
            for _ in range(8):
                crc = ((crc << 1) ^ (0x04C11DB7 if crc & 0x80000000 else 0)) & 0xffffffff
        if crc != expected_crc:
            raise ValueError("Ogg page CRC mismatch")
        cursor = end_table
        for length in data[position + 27:end_table]:
            packet.extend(data[cursor:cursor + length])
            cursor += length
            if length < 255:
                if len(packets) < 3:
                    packets.append(bytes(packet))
                packet.clear()
        position, sequence, pages = end_page, sequence + 1, pages + 1
    if packet or len(packets) < 3 or [p[:7] for p in packets] != [b"\x01vorbis", b"\x03vorbis", b"\x05vorbis"]:
        raise ValueError("Vorbis header packets missing")
    granule = ogg_frames(data)
    return dict(ogg_pages=pages, ogg_crc_valid=True, ogg_granule_samples=granule,
                **pcm_proof(decode(ffmpeg, data)))


def repack_mp3(source: bytes, template: bytes, logical: str, ffmpeg: Path) -> tuple[bytes, dict]:
    """Only call after authoritative waveform mapping; never overwrite a bundle."""
    import UnityPy
    if logical in RESERVED_BGM:
        raise ValueError("PR #152 reserved BGM")
    from tools.port_legacy_media import transcode
    ogg, proof = transcode(ffmpeg, source)
    ogg_proof(ogg, ffmpeg)
    header, _, raw = unpack_pc(template)
    env = UnityPy.load(template)
    clip, = [o for o in env.objects if o.type.name == "AudioClip"]
    bundle, = [o for o in env.objects if o.type.name == "AssetBundle"]
    if len(list(env.objects)) != 2:
        raise ValueError("single audio template required")
    tree, container = read_tree(clip)[0], read_tree(bundle)[0]
    tree.update(m_Name=logical, m_Type=14, m_Format=0, m_3D=False, m_UseHardware=False,
                m_Stream=0, m_AudioData=ogg)
    container["m_Container"] = [(logical, value) for _, value in container["m_Container"]]
    node = repack_serialized(raw, clip.assets_file, {
        clip.path_id: clip.save_typetree(tree), bundle.path_id: bundle.save_typetree(container)})
    result = pack_pc(header, "CustomAssetBundle-" + hashlib.md5(node).hexdigest(), node)
    inspect_bundle(result, "bgm", logical, ffmpeg)
    proof["source"] = "repacked_original_client_mp3"
    proof["loop_boundaries"] = "待确认: full MP3 presentation; original PC loop points unavailable"
    return result, proof


def restored_tag(value: str) -> str:
    # This archive stored UTF-8 octets in ID3 Latin-1 frames. Keep raw and fixed.
    try:
        return value.encode("latin-1").decode("utf-8")
    except (UnicodeError, ValueError):
        return value


def music_audit(sound: Path, baseline: Path, original: list[dict], ffmpeg: Path) -> dict:
    import UnityPy
    from mutagen.mp3 import MP3
    refs = {}
    music = table(baseline / "tables", "music")
    names = {row["fileName"] for row in music.values()}
    original_hashes = {r["path"]: r["sha256"] for r in original}
    baseline_clips = []
    for path in sorted((baseline / "bundles/bgm").glob("*.unity3d")):
        blob = path.read_bytes()
        env = UnityPy.load(blob)
        for obj in env.objects:
            if obj.type.name != "AudioClip":
                continue
            tree = read_tree(obj)[0]
            name = tree["m_Name"]
            original_exact = original_hashes.get(path.relative_to(baseline).as_posix()) == sha(blob)
            signal = decode(ffmpeg, bytes(tree["m_AudioData"]))
            baseline_clips.append(dict(name=name, file=path.relative_to(baseline).as_posix(),
                sha256=sha(blob), original_pc_manifest_match=original_exact, **pcm_proof(signal)))
            # Repacked/fallback aliases MUST NOT certify a logical music name.
            if original_exact and name in names and key(name) == path.name:
                refs[name] = signal
    rows = []
    for path in sorted(sound.glob("*.mp3"), key=lambda p: int(re.search(r"(\d+)\.mp3$", p.name)[1])):
        blob = path.read_bytes()
        mp3 = MP3(path)
        tags = {tag: str(mp3.tags.get(tag, "")) for tag in ("TIT2", "TRCK", "TALB", "TPE1")}
        signal = decode(ffmpeg, blob)
        matches = {name: waveform_match(ref, signal) for name, ref in refs.items()}
        confirmed = [name for name, match in matches.items() if match["confirmed"]]
        if len(confirmed) > 1:
            raise ValueError("ambiguous authoritative waveform matches")
        logical = confirmed[0] if confirmed else None
        title = restored_tag(tags["TIT2"])
        reserved = {"紫電一閃": "mm_14", "悪鬼羅刹": "mm_15"}.get(title)
        status = "confirmed_already_present" if logical else "待确认"
        evidence = "three waveform windows against SHA-verified original PC bundle" if logical else "ID3 establishes OST title/track only; no authoritative PC-name match"
        if reserved:
            logical, status = reserved, "reserved_pr152"
            evidence = "ID3 title + config/gacha-raid-media-assets.json original_ost; reserved, never emitted"
        rows.append(dict(file=path.name, sha256=sha(blob), bytes=len(blob), id3_raw=tags,
            title=title, track=tags["TRCK"], tag_repair="reversible Latin-1 octets -> UTF-8",
            codec="mp3", channels=mp3.info.channels, sample_rate=mp3.info.sample_rate,
            bitrate=mp3.info.bitrate, **pcm_proof(signal), logical=logical, status=status,
            evidence=evidence, waveform_matches=matches, selected=False))
    return dict(table_rows=len(music), table=music, baseline=baseline_clips, tracks=rows,
        reserved_bgm=sorted(RESERVED_BGM), selected=0,
        limitation="No new missing PC music name is proved by the available named original references. MP3 number, OST track order and semantic role are insufficient.")


def disjoint_output(output: Path, inputs: list[Path]) -> None:
    target = output.resolve()
    if output.exists():
        raise ValueError("output must be a new directory")
    for source in inputs:
        path = source.resolve()
        if target.is_relative_to(path) or path.is_relative_to(target):
            raise ValueError("output overlaps an input")
    if any(part.casefold() == "onisoul-local" for part in target.parts):
        raise ValueError("output must be outside the runtime")


def build(baseline: Path, captured: Path, sound: Path, original_manifest: Path,
          output: Path, ffmpeg: Path) -> dict:
    disjoint_output(output, [baseline, captured, sound, original_manifest.parent])
    expected = mappings(baseline / "tables")
    active_blob = (captured / "active.json").read_bytes()
    active = json.loads(active_blob)["bundles"]
    original_blob = original_manifest.read_bytes()
    original = json.loads(original_blob)
    originals = {row["path"]: row["sha256"] for row in original}
    output.mkdir(parents=True)
    evidence_dir = output / "evidence"
    evidence_dir.mkdir()
    (evidence_dir / "tables").mkdir()
    source_files = {}
    for name in ["character", "music", *(f"item{x:02}" for x in range(1, 17))]:
        data = (baseline / "tables" / (name + ".json")).read_bytes()
        dest = evidence_dir / "tables" / (name + ".json")
        dest.write_bytes(data)
        source_files[dest.relative_to(output).as_posix()] = sha(data)
    for name, blob in [("captured-active.json", active_blob), ("original-pc-manifest.json", original_blob)]:
        (evidence_dir / name).write_bytes(blob)
        source_files["evidence/" + name] = sha(blob)
    records, audit, protected = [], [], []
    for category in ("chara", "item"):
        paths = sorted((captured / category).glob("*.unity3d"))
        for index, path in enumerate(paths, 1):
            blob = path.read_bytes()
            digest = sha(blob)
            source_rel = category + "/" + path.name
            rec = dict(category=category, captured_file=source_rel, sha256=digest, bytes=len(blob))
            target = baseline / "bundles" / source_rel
            mapping = expected[category].get(path.name)
            if active.get(source_rel) != digest:
                rec.update(status="rejected", reason="captured-active SHA mismatch")
            elif not mapping:
                rec.update(status="rejected", reason="no exact table/UTF-16LE MD5 mapping")
            else:
                rec.update(**mapping)
                try:
                    rec["proof"] = inspect_bundle(blob, category, mapping["logical"])
                    rec["status"] = "protected_existing" if target.exists() else "selected"
                except Exception as exc:
                    rec.update(status="rejected", reason=type(exc).__name__ + ": " + str(exc))
                    if isinstance(exc, TextureAuditError):
                        rec["rejected_texture_proof"] = exc.proof
            if target.exists():
                before = target.read_bytes()
                relative = target.relative_to(baseline).as_posix()
                preimage = dict(file=relative, sha256=sha(before), bytes=len(before),
                    original_pc_manifest_match=originals.get(relative) == sha(before))
                protected.append(preimage)
                rec["baseline"] = preimage
            if rec["status"] == "selected":
                relative = "bundles/" + source_rel
                dest = output / relative
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as stream:
                    stream.write(blob)
                records.append(dict(file=relative, logical=mapping["logical"], category=category,
                    source="captured_original_pc", source_file=source_rel,
                    source_sha256=digest, sha256=digest, bytes=len(blob), preimage=None,
                    refs=mapping["refs"], proof=rec["proof"]))
            audit.append(rec)
            if index % 100 == 0:
                print(f"{category}: audited {index}/{len(paths)}", flush=True)
    music = music_audit(sound, baseline, original, ffmpeg)
    write_json(output / "music-audit.json", music)
    write_json(output / "captured-audit.json", audit)
    source_files["music-audit.json"] = sha((output / "music-audit.json").read_bytes())
    source_files["captured-audit.json"] = sha((output / "captured-audit.json").read_bytes())
    counts = {category: dict(Counter(r["status"] for r in audit if r["category"] == category))
              for category in ("chara", "item")}
    manifest = dict(schema="p1c-local-treasures-v1", source_policy="byte-identical captured PC originals only; no replacement",
        records=records, protected_preimages=protected, evidence_sha256=source_files,
        counts=counts, music_counts=dict(Counter(r["status"] for r in music["tracks"])),
        bgm_selected=0, runtime_verified=False, installed=False,
        installer="new standalone release directory; atomic directory publication/withdrawal; no automatic runtime mount")
    write_json(output / MANIFEST, manifest)
    print(json.dumps(dict(counts=counts, music=manifest["music_counts"], selected=len(records)), ensure_ascii=False), flush=True)
    return manifest


def verify(output: Path, ffmpeg: Path | None = None) -> dict:
    from tools.p1c_treasure_delivery import load_manifest, safe_file
    manifest = load_manifest(output)
    for name, digest in manifest["evidence_sha256"].items():
        if sha(safe_file(output, name).read_bytes()) != digest:
            raise ValueError("evidence SHA mismatch: " + name)
    expected = mappings(output / "evidence/tables")
    active = json.loads((output / "evidence/captured-active.json").read_bytes())["bundles"]
    for rec in manifest["records"]:
        data = safe_file(output, rec["file"]).read_bytes()
        if len(data) != rec["bytes"] or sha(data) != rec["sha256"]:
            raise ValueError("payload SHA/size mismatch")
        if rec["category"] in {"chara", "item"}:
            mapping = expected[rec["category"]].get(Path(rec["file"]).name)
            if not mapping or mapping != dict(logical=rec["logical"], refs=rec["refs"]):
                raise ValueError("independent table mapping mismatch")
            if rec["source_sha256"] != sha(data) or active.get(rec["source_file"]) != sha(data):
                raise ValueError("captured source byte identity mismatch")
        if inspect_bundle(data, rec["category"], rec["logical"], ffmpeg) != rec["proof"]:
            raise ValueError("container/pixel/audio proof mismatch")
    actual = {p.relative_to(output).as_posix() for p in (output / "bundles").rglob("*") if p.is_file()}
    if actual != {rec["file"] for rec in manifest["records"]}:
        raise ValueError("unmanifested payload")
    return dict(verified=len(manifest["records"]), counts=manifest["counts"], issues=0)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", type=Path)
    parser.add_argument("--captured", type=Path)
    parser.add_argument("--sound", type=Path)
    parser.add_argument("--original-manifest", type=Path)
    parser.add_argument("--ffmpeg", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--verify", action="store_true")
    args = parser.parse_args()
    if args.verify:
        print(json.dumps(verify(args.output, args.ffmpeg), ensure_ascii=False))
    else:
        if any(getattr(args, k) is None for k in ("baseline", "captured", "sound", "original_manifest", "ffmpeg")):
            parser.error("build requires explicit --baseline --captured --sound --original-manifest --ffmpeg")
        build(args.baseline, args.captured, args.sound, args.original_manifest, args.output, args.ffmpeg)


if __name__ == "__main__":
    main()
