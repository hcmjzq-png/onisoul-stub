#!/usr/bin/env python3
"""Read-only deterministic OST/official-MP3/installed-AudioClip alignment.

Requires optional numpy, UnityPy and a local FFmpeg. Features are 24 log-power
bands of spectral shape plus RMS-envelope derivatives at 10 Hz, computed from
mono 8 kHz analysis copies. Common gain/fades are removed before correlation.
The score is normalized cross-correlation over >=60% of the shorter recording,
not a probability or proof of an official scene mapping. Sources stay untouched.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import struct
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_ost_bgm_bundles import file_proof, request_hash, review_output, sha


def syncsafe(data: bytes) -> int:
    if len(data) != 4 or any(x & 128 for x in data):
        raise ValueError("invalid ID3 syncsafe integer")
    return sum(x << (7*(3-i)) for i,x in enumerate(data))


def id3_title(data: bytes) -> str:
    if data[:3] != b"ID3" or data[3] not in {3, 4}:
        raise ValueError("ID3v2.3/2.4 required")
    version, flags, end = data[3], data[5], 10+syncsafe(data[6:10])
    if flags & 0xC0 or end > len(data):
        raise ValueError("unsupported ID3 unsynchronization/extended header or truncated tag")
    pos = 10
    while pos+10 <= end and data[pos:pos+4] != bytes(4):
        name = data[pos:pos+4]
        size = syncsafe(data[pos+4:pos+8]) if version == 4 else int.from_bytes(data[pos+4:pos+8], "big")
        if pos+10+size > end:
            raise ValueError("truncated ID3 frame")
        payload = data[pos+10:pos+10+size]
        if name == b"TIT2":
            if data[pos+8:pos+10] != bytes(2) or not payload:
                raise ValueError("unsupported TIT2 flags")
            # These official files use encoding=0 but carry UTF-8 Japanese.
            # Prefer a strict, reversible UTF-8 decode; never guess with replace.
            if payload[0] == 0:
                try:
                    return payload[1:].decode("utf-8").rstrip("\0")
                except UnicodeDecodeError:
                    pass
            codec = {0:"latin-1", 1:"utf-16", 2:"utf-16be", 3:"utf-8"}[payload[0]]
            return payload[1:].decode(codec).rstrip("\0")
        pos += 10+size
    raise ValueError("missing official TIT2 title")


def features(command: Path, source: Path | bytes) -> tuple[object, object, dict]:
    import numpy as np
    proc = subprocess.run([str(command), "-nostdin", "-hide_banner", "-loglevel", "error",
        "-i", str(source) if isinstance(source, Path) else "pipe:0", "-map", "0:a:0",
        "-ac", "1", "-ar", "8000", "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"],
        input=source if isinstance(source, bytes) else None, capture_output=True, timeout=180, check=True)
    signal = np.frombuffer(proc.stdout, dtype="<i2").astype(np.float64)/32768
    if len(signal) < 16000 or not np.any(signal):
        raise ValueError("audio too short or silent for fingerprint")
    frames = np.lib.stride_tricks.sliding_window_view(signal, 1024)[::800]
    power = np.abs(np.fft.rfft(frames*np.hanning(1024), axis=1))**2
    frequencies = np.fft.rfftfreq(1024, 1/8000)
    edges = np.geomspace(80, 3900, 25)
    bands = np.stack([power[:, (frequencies>=lo)&(frequencies<hi)].mean(axis=1)
                      for lo,hi in zip(edges[:-1],edges[1:])], axis=1)
    bands = np.log(np.maximum(bands, 1e-12))
    # Remove per-frame gain/common fades and long-term mastering EQ. Otherwise
    # unrelated OSTs with the same long fade can produce deceptively high scores.
    bands -= bands.mean(axis=1, keepdims=True)
    bands = (bands-bands.mean(axis=0))/np.maximum(bands.std(axis=0), .1)
    envelope = np.log(np.maximum(np.mean(frames**2, axis=1), 1e-12))
    envelope = np.gradient(envelope)
    envelope = (envelope-envelope.mean())/max(envelope.std(), .1)
    proof = dict(seconds=len(signal)/8000, rms_dbfs=float(10*np.log10(np.mean(signal**2))),
        peak=float(np.max(np.abs(signal))), analysis_pcm_sha256=sha(proc.stdout),
        feature_sha256=sha(bands.astype("<f4").tobytes()+envelope.astype("<f4").tobytes()),
        feature_frames=len(frames))
    return bands, envelope, proof


def match(left: tuple, right: tuple) -> dict:
    import numpy as np
    a, ea = left[:2]
    b, eb = right[:2]
    na, nb = len(a), len(b)
    fft_size = 1 << (na+nb-2).bit_length()
    def convolution(x, y):
        return np.fft.irfft(np.fft.rfft(x, fft_size, axis=0)*
            np.fft.rfft(y[::-1], fft_size, axis=0), fft_size, axis=0)[:na+nb-1]
    spectral = convolution(a, b).sum(axis=1)
    energy = convolution(ea, eb)
    lag = np.arange(-(nb-1), na)
    start_a, end_a = np.maximum(0, lag), np.minimum(na, nb+lag)
    start_b, end_b = np.maximum(0, -lag), np.minimum(nb, na-lag)
    overlap = end_a-start_a
    def segment_energy(values, start, end):
        squared = values**2
        if squared.ndim > 1:
            squared = squared.sum(axis=1)
        prefix = np.r_[0, np.cumsum(squared)]
        return prefix[end]-prefix[start]
    spectral /= np.maximum(np.sqrt(np.maximum(0, segment_energy(a,start_a,end_a)*
        segment_energy(b,start_b,end_b))), 1e-12)
    energy /= np.maximum(np.sqrt(np.maximum(0, segment_energy(ea,start_a,end_a)*
        segment_energy(eb,start_b,end_b))), 1e-12)
    scores = .85*spectral+.15*energy
    scores[overlap < max(100, int(min(na,nb)*.6))] = -2
    best = int(np.argmax(scores))
    return dict(score=round(float(scores[best]), 6), spectral=round(float(spectral[best]),6),
        envelope=round(float(energy[best]),6), offset_seconds=round(int(lag[best])*.1,3),
        overlap_seconds=round(int(overlap[best])*.1,3))


def audit(args: argparse.Namespace) -> dict:
    import UnityPy
    sources = sorted(args.ost.glob("*.ape"))
    numbers = [int(re.match(r"(\d+)\.", p.name)[1]) for p in sources]
    if numbers != list(range(1,21)):
        raise ValueError("exactly numbered OST 01..20 APE files required")
    mp3s = [args.mp3 / f"BGM _{n}.mp3" for n in range(1,21)]
    output = review_output(args.output, [args.ost, args.mp3, args.bundles, args.ffmpeg])
    output.mkdir(parents=True, exist_ok=True)
    tracks, cached = [], []
    for n, path in zip(numbers, sources):
        value = features(args.ffmpeg, path)
        cached.append(value)
        tracks.append(dict(track=n, title=path.stem.split(". ",1)[1], source=file_proof(path), **value[2]))
    official = []
    def ranking(value):
        rows = [dict(track=t["track"], title=t["title"], **match(value,ref)) for t,ref in zip(tracks,cached)]
        return sorted(rows, key=lambda r: (-r["score"], r["track"]))
    for n, path in enumerate(mp3s, 1):
        value = features(args.ffmpeg, path)
        official.append(dict(mp3_number=n, title=id3_title(path.read_bytes()), source=file_proof(path),
            **value[2], ranked_matches=ranking(value)))
    bundles = []
    for logical in args.logical:
        path = args.bundles/(request_hash(logical)+".unity3d")
        clip, = [o for o in UnityPy.load(str(path)).objects if o.type.name=="AudioClip"]
        tree = clip.read_typetree()
        if tree["m_Name"] != logical:
            raise ValueError("installed AudioClip name mismatch")
        audio = bytes(tree["m_AudioData"])
        value = features(args.ffmpeg, audio)
        bundles.append(dict(logical=logical, source=file_proof(path), audio_sha256=sha(audio),
            codec=tree["m_Type"], **value[2], ranked_matches=ranking(value)))
    result = dict(schema_version=1, algorithm=__doc__, ffmpeg=file_proof(args.ffmpeg), tracks=tracks,
                  official_mp3=official, installed_bundles=bundles)
    (output/"ost-fingerprint-audit.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("ost", "mp3", "bundles", "ffmpeg", "output"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--logical", nargs="+", default=["mm_01","mm_02","mm_03","mm_14","mm_15","mm_16","mm_17"])
    try:
        result = audit(parser.parse_args())
        print(json.dumps(dict(tracks=len(result["tracks"]), official_mp3=len(result["official_mp3"]),
                              bundles=len(result["installed_bundles"]))))
        return 0
    except (OSError, ValueError, KeyError, TypeError, IndexError, ImportError, subprocess.SubprocessError) as exc:
        print(f"OST audit error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
