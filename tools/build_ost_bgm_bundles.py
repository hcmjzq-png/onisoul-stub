#!/usr/bin/env python3
"""Offline OST -> Unity 3.5/v9 PC AudioClip review bundles; never installs.

Optional build dependencies: requirements-media.txt and FFmpeg with libvorbis.
APE input is lossless; Vorbis q10 output is lossy. No gain, trimming, looping or
resampling is applied. Mapping defaults to candidate, never official recovery.
"""
from __future__ import annotations

import argparse
from array import array
import hashlib
import io
import json
import math
from pathlib import Path
import re
import struct
import subprocess
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.port_legacy_media import ffmpeg, ogg_frames, pack_pc, pcm, repack_serialized, unpack_pc
from tools.build_gacha_raid_media_assets import decode_original_ape

MANIFEST = "ost-bgm-manifest.json"
SCOPE = ("OST full-track re-encode; original PC encoded bytes and loop points not recovered; "
         "mapping is user-selected/candidate unless independently evidenced; native PC playback pending")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def file_proof(path: Path) -> dict:
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return dict(path=str(path.resolve()), bytes=path.stat().st_size, sha256=digest)


def request_hash(logical: str) -> str:
    if not re.fullmatch(r"[a-z][a-z0-9_]*", logical):
        raise ValueError("invalid logical AudioClip name")
    return hashlib.md5(logical.encode("utf-16le")).hexdigest()


def load_music(path: Path) -> dict:
    # The original table has trailing commas. Preserve every quoted string.
    text = path.read_text(encoding="utf-8-sig")
    text = re.sub(r'("(?:\\.|[^"\\])*")|,\s*(?=[}\]])',
                  lambda match: match[1] or "", text)
    table = json.loads(text)["music"]
    if not isinstance(table, dict) or not all(isinstance(v, dict) and
            isinstance(v.get("fileName"), str) for v in table.values()):
        raise ValueError("invalid music table")
    return table


def overlapping(a: Path, b: Path) -> bool:
    a, b = a.resolve(), b.resolve()
    return a == b or a in b.parents or b in a.parents


def review_output(output: Path, inputs: list[Path]) -> Path:
    output = output.resolve()
    repo = Path(__file__).resolve().parents[1]
    if overlapping(output, repo):
        raise ValueError("output must be outside the repository")
    # Detect the existing runtime by structure, including renamed installations.
    for source in inputs:
        for parent in (source.resolve(), *source.resolve().parents):
            if (parent / "Client").is_dir() and (parent / "assets/pc").is_dir():
                if overlapping(output, parent):
                    raise ValueError("output overlaps an existing client/runtime")
        if overlapping(output, source if source.is_dir() else source.parent):
            raise ValueError("output overlaps a source directory")
    if output.exists() and (not output.is_dir() or any(output.iterdir())):
        raise ValueError("output must be a new or empty review directory")
    return output


def wav_bytes(data: bytes, rate: int, channels: int) -> bytes:
    result = io.BytesIO()
    with wave.open(result, "wb") as stream:
        stream.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        stream.writeframes(data)
    return result.getvalue()


def signal_proof(data: bytes, rate: int, channels: int) -> dict:
    if rate <= 0 or channels not in {1, 2} or not data or len(data) % (2 * channels):
        raise ValueError("empty or malformed PCM16")
    values = array("h", data)
    if sys.byteorder != "little":
        values.byteswap()
    energy = sum(x*x for x in values)
    if not energy:
        raise ValueError("source/output is silent")
    return dict(sample_rate=rate, channels=channels, frames=len(values)//channels,
                seconds=len(values)/channels/rate, pcm_sha256=sha(data),
                rms_dbfs=round(10*math.log10(energy/len(values)/32768**2), 6),
                peak=max(abs(x) for x in values)/32768)


def encode_source(source: Path, command: Path) -> tuple[bytes, dict]:
    source_before = file_proof(source)
    if source.suffix.lower() == ".ape":
        wav, ape = decode_original_ape(source.read_bytes(), command, source)
        with wave.open(io.BytesIO(wav)) as stream:
            rate, channels = stream.getframerate(), stream.getnchannels()
            before = stream.readframes(stream.getnframes())
    else:
        before, rate, channels = pcm(command, source.read_bytes())
        wav, ape = wav_bytes(before, rate, channels), None
    original = signal_proof(before, rate, channels)
    ogg = ffmpeg(command, wav, ["-map", "0:a:0", "-map_metadata", "-1",
        "-fflags", "+bitexact", "-flags:a", "+bitexact", "-c:a", "libvorbis",
        "-q:a", "10", "-f", "ogg"])
    decoded, actual_rate, actual_channels = pcm(command, ogg)
    frames = validate_ogg(ogg, rate, channels)
    padding = len(decoded)//(2*channels) - frames
    if (actual_rate, actual_channels) != (rate, channels) or not 0 <= padding <= 2048:
        raise ValueError("Vorbis rate/channels or decoder padding changed")
    decoded = decoded[:frames*channels*2]
    if frames != original["frames"]:
        raise ValueError("Vorbis EOS sample count changed")
    after = signal_proof(decoded, rate, channels)
    left, right = array("h", before), array("h", decoded)
    if sys.byteorder != "little":
        left.byteswap()
        right.byteswap()
    energy = sum(x*x for x in left)
    error = sum((x-y)**2 for x, y in zip(left, right))
    snr = 10*math.log10(energy/max(error, 1))
    loudness_delta = after["rms_dbfs"] - original["rms_dbfs"]
    if snr < 24 or abs(loudness_delta) > .5:
        raise ValueError(f"Vorbis signal changed: SNR={snr:.3f}, RMS delta={loudness_delta:.3f}")
    if file_proof(source) != source_before:
        raise ValueError("source changed during encoding")
    return ogg, dict(source=source_before, source_kind="lossless_ape" if ape else
        ("lossy_mp3_fallback" if source.suffix.lower() == ".mp3" else "user_audio"),
        ape_pcm=ape, original_pcm=original, decoded_pcm=after,
        decoded_snr_db=round(snr, 6), rms_delta_db=round(loudness_delta, 6),
        decoder_padding_frames=padding, audio_sha256=sha(ogg),
        encoding="libvorbis q10; bitexact; no gain/resample/trim; lossy")


def validate_ogg(data: bytes, rate: int | None = None, channels: int | None = None) -> int:
    frames = ogg_frames(data)
    if len(data) < 27:
        raise ValueError("missing Vorbis identification header")
    start = 27 + data[26]
    if data[5] != 2 or data[start:start+7] != b"\x01vorbis" or len(data) < start+30:
        raise ValueError("missing Vorbis identification header")
    version, actual_channels, actual_rate = struct.unpack_from("<IBI", data, start+7)
    if version != 0 or actual_channels not in {1, 2} or actual_rate <= 0:
        raise ValueError("invalid Vorbis identification header")
    if rate is not None and (actual_rate, actual_channels) != (rate, channels):
        raise ValueError("Vorbis identification header disagrees with PCM")
    return frames


def bundle_objects(blob: bytes):
    import UnityPy
    header, archive, raw = unpack_pc(blob)
    env = UnityPy.load(blob)
    objects = list(env.objects)
    clips = [o for o in objects if o.type.name == "AudioClip"]
    containers = [o for o in objects if o.type.name == "AssetBundle"]
    if len(objects) != 2 or len(clips) != 1 or len(containers) != 1:
        raise ValueError("one AudioClip and one AssetBundle required")
    clip, container = clips[0], containers[0]
    sf = clip.assets_file
    if sf.header.version != 9 or sf.header.endian != "<" or int(sf.target_platform) != 7:
        raise ValueError("Unity serialized v9 little-endian PC platform 7 required")
    if not str(sf.unity_version).startswith("3.5."):
        raise ValueError("Unity 3.5 template required")
    if not clip.serialized_type.nodes or not container.serialized_type.nodes:
        raise ValueError("embedded TypeTree required")
    entries = container.read_typetree()["m_Container"]
    if len(entries) != 1 or entries[0][1]["asset"] != {"m_FileID": 0, "m_PathID": clip.path_id}:
        raise ValueError("container pointer does not resolve to AudioClip")
    return header, archive, raw, clip, container


def build_bundle(template: bytes, logical: str, audio: bytes) -> bytes:
    request_hash(logical)
    validate_ogg(audio)
    header, _archive, raw, clip, container = bundle_objects(template)
    tree = clip.read_typetree()
    tree.update(m_Name=logical, m_Format=2, m_Type=14, m_3D=False,
                m_UseHardware=False, m_Stream=0, m_AudioData=audio)
    index = container.read_typetree()
    index["m_Container"] = [(logical, index["m_Container"][0][1])]
    node = repack_serialized(raw, clip.assets_file,
        {clip.path_id: clip.save_typetree(tree), container.path_id: container.save_typetree(index)})
    archive = "CustomAssetBundle-" + hashlib.md5(logical.encode("utf-16le") + node).hexdigest()
    return pack_pc(header, archive, node)


def verify_bundle(blob: bytes, logical: str, command: Path, baseline_audio_sha: str) -> dict:
    _header, archive, _raw, clip, container = bundle_objects(blob)
    tree = clip.read_typetree()
    expected = dict(m_Name=logical, m_Format=2, m_Type=14, m_3D=False, m_UseHardware=False, m_Stream=0)
    if any(tree.get(k) != v for k, v in expected.items()):
        raise ValueError("AudioClip name/codec/flags mismatch")
    if container.read_typetree()["m_Container"][0][0] != logical:
        raise ValueError("container key mismatch")
    audio = bytes(tree["m_AudioData"])
    if sha(audio) == baseline_audio_sha:
        raise ValueError("output still clones the mm_02 placeholder payload")
    if archive != "CustomAssetBundle-" + hashlib.md5(logical.encode("utf-16le") + _raw).hexdigest():
        raise ValueError("content-derived archive name mismatch")
    decoded, rate, channels = pcm(command, audio)
    frames = validate_ogg(audio, rate, channels)
    if not frames <= len(decoded)//(2*channels) <= frames+2048:
        raise ValueError("decoded Vorbis frame count disagrees with EOS")
    proof = signal_proof(decoded[:frames*channels*2], rate, channels)
    return dict(logical=logical, bytes=len(blob), sha256=sha(blob),
        audio_sha256=sha(audio), archive=archive, decoded_pcm=proof,
        unity_version=str(clip.assets_file.unity_version), serialized_version=9, platform=7,
        typetree=True, mm02_payload_different=True)


def mappings(args: argparse.Namespace) -> dict:
    result = {}
    if args.mapping:
        data = json.loads(args.mapping.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict):
            raise ValueError("mapping must be a JSON object")
        for logical, entry in data.items():
            if not isinstance(entry, dict) or not isinstance(entry.get("source"), str):
                raise ValueError("mapping entries require a source path")
            path = Path(entry["source"])
            result[logical] = dict(entry, source=path if path.is_absolute() else args.mapping.parent/path)
    for item in args.source:
        logical, separator, path = item.partition("=")
        if not separator or logical in result:
            raise ValueError("use unique --source logical=path entries")
        result[logical] = dict(source=Path(path), mapping_status="candidate",
                               mapping_basis="explicit command-line selection; original mapping unconfirmed")
    if not result:
        raise ValueError("at least one mapping/--source is required")
    for logical, entry in result.items():
        request_hash(logical)
        if entry.get("mapping_status", "candidate") not in {"candidate", "user_selected", "evidenced"}:
            raise ValueError("invalid mapping_status")
        if not isinstance(entry.get("mapping_basis"), str) or not entry["mapping_basis"].strip():
            raise ValueError("mapping_basis is required (including uncertainty)")
        if not entry["source"].is_file():
            raise ValueError(f"source file missing: {entry['source']}")
    return result


def build(args: argparse.Namespace) -> dict:
    selected = mappings(args)
    music = load_music(args.music)
    for logical in selected:
        if logical not in {v["fileName"] for v in music.values()}:
            raise ValueError(f"logical name absent from music.json: {logical}")
    baseline = args.bundles / (request_hash("mm_02") + ".unity3d")
    template_blob = baseline.read_bytes()
    *_rest, clip, _container = bundle_objects(template_blob)
    if clip.read_typetree()["m_Name"] != "mm_02":
        raise ValueError("baseline must be the mm_02 AudioClip")
    baseline_sha = sha(bytes(clip.read_typetree()["m_AudioData"]))
    inputs = [args.bundles, args.music, args.ffmpeg, *[v["source"] for v in selected.values()]]
    if args.mapping:
        inputs.append(args.mapping)
    output = review_output(args.output, inputs)
    before = [file_proof(p) for p in [baseline, args.music, args.ffmpeg]]
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    for logical, entry in sorted(selected.items()):
        audio, proof = encode_source(entry["source"], args.ffmpeg)
        blob = build_bundle(template_blob, logical, audio)
        checked = verify_bundle(blob, logical, args.ffmpeg, baseline_sha)
        if checked["decoded_pcm"] != proof["decoded_pcm"]:
            raise ValueError("serialized AudioClip changed the decoded signal")
        relative = "bundles/bgm/" + request_hash(logical) + ".unity3d"
        path = output / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
        rows.append(dict(path=relative, mapping_status=entry.get("mapping_status", "candidate"),
            mapping_basis=entry["mapping_basis"], music_ids=[k for k,v in music.items() if v["fileName"]==logical],
            encoding=proof, verification=checked))
    if [file_proof(p) for p in [baseline, args.music, args.ffmpeg]] != before:
        raise ValueError("template/music/encoder changed during build")
    manifest = dict(schema_version=1, scope=SCOPE, inputs=before,
        baseline_mm02_audio_sha256=baseline_sha, files=rows)
    (output / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return manifest


def verify(manifest_path: Path, command: Path) -> dict:
    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if data["schema_version"] != 1 or not data["files"]:
        raise ValueError("invalid/empty OST manifest")
    seen = set()
    for entry in data["files"]:
        expected = entry["verification"]
        logical = expected["logical"]
        relative = "bundles/bgm/"+request_hash(logical)+".unity3d"
        if entry["path"] != relative or relative in seen:
            raise ValueError("invalid or duplicate bundle path")
        seen.add(relative)
        path = manifest_path.parent / relative
        if not path.resolve().is_relative_to(manifest_path.parent.resolve()):
            raise ValueError("bundle path escapes review directory")
        actual = verify_bundle(path.read_bytes(), logical, command, data["baseline_mm02_audio_sha256"])
        if actual != expected or actual["decoded_pcm"] != entry["encoding"]["decoded_pcm"]:
            raise ValueError("bundle does not match recorded verification")
    listed = {str(p.relative_to(manifest_path.parent)).replace("\\", "/")
              for p in manifest_path.parent.glob("bundles/bgm/*.unity3d")}
    if seen != listed:
        raise ValueError("unlisted or missing review bundle")
    return dict(verified=len(seen), native_playback="pending", scope=data["scope"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    make = sub.add_parser("build")
    make.add_argument("--source", action="append", default=[], metavar="LOGICAL=PATH")
    make.add_argument("--mapping", type=Path, help="JSON map: logical -> {source, mapping_status, mapping_basis}")
    make.add_argument("--music", type=Path, required=True)
    make.add_argument("--bundles", type=Path, required=True, help="existing read-only BGM directory containing mm_02")
    make.add_argument("--output", type=Path, required=True, help="new/empty directory outside repository and sources")
    check = sub.add_parser("verify")
    check.add_argument("manifest", type=Path)
    for action in (make, check):
        action.add_argument("--ffmpeg", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = build(args) if args.mode == "build" else verify(args.manifest, args.ffmpeg)
        print(json.dumps(dict(files=len(result["files"]), scope=result["scope"]) if args.mode=="build" else result,
                         ensure_ascii=False))
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, struct.error,
            subprocess.SubprocessError, ImportError) as exc:
        print(f"OST BGM error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
