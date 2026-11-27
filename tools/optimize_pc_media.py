"""Create-only offline PC media candidates, SHA rollback copies and visual QA.

Never installs or starts a client/server. Requires requirements-media.txt; FFmpeg
can be supplied explicitly or discovered from the existing imageio_ffmpeg install.
Preserves each source's actual Unity 3.5 version, type trees and archive name.
"""
from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import struct
import sys
import tempfile
import time
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_ost_bgm_bundles import request_hash, validate_ogg
from tools.legacy_pc_container import header_info, pack, unpack
from tools.port_legacy_media import ffmpeg, pcm, repack_serialized

GROUPS = ("chara", "cch", "building", "giganticRaidBoss", "giganticBack")
BGM = ("mm_14", "mm_15", "mm_16", "mm_17")
MANIFEST = "tier2-manifest.json"
POLICY = "tier2-v1-bc3-zero-alpha-psnr30-edge32"
BLOCKED = ("font", "skillplate", "mskillplate", "item", "scene")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def clone(value):
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, dict):
        return {k: clone(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return type(value)(clone(v) for v in value)
    return copy.deepcopy(value)


def schema_signature(obj) -> list:
    fields = ("m_ByteSize", "m_Index", "m_Level", "m_MetaFlag", "m_Name", "m_Type",
              "m_TypeFlags", "m_VariableCount", "m_Version", "m_RefTypeHash")
    return [tuple(getattr(node, field, None) for field in fields) for node in obj.get_typetree_nodes()]


def tree_equal(a, b) -> bool:
    if isinstance(a, (bytes, memoryview)) or isinstance(b, (bytes, memoryview)):
        return bytes(a) == bytes(b)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(tree_equal(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(tree_equal(x, y) for x, y in zip(a, b))
    return a == b


def json_write(path: Path, value: dict) -> None:
    data = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name+".", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        temporary.replace(path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def write_candidate(path: Path, data: bytes) -> None:
    """Atomically finish an offline file; never replace conflicting content."""
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError("offline file conflicts with reproducible build")
        return
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=path.name+".", suffix=".tmp", delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(data)
    try:
        # rename, unlike replace, also refuses a concurrent destination on Windows.
        # Each output directory is owned by one builder, including on POSIX.
        temporary.rename(path)
    finally:
        temporary.unlink(missing_ok=True)


def relative(value: str) -> str:
    path = PurePosixPath(value)
    if not value or "\\" in value or ":" in value or path.is_absolute() or ".." in path.parts:
        raise ValueError("unsafe relative path")
    return path.as_posix()


def inside(root: Path, value: str) -> Path:
    result = (root / relative(value)).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError("path escapes offline directory")
    return result


def offline_output(output: Path, source: Path) -> Path:
    output, source = output.resolve(), source.resolve()
    repo = Path(__file__).resolve().parents[1]
    for forbidden in (repo, source):
        if output == forbidden or output.is_relative_to(forbidden) or forbidden.is_relative_to(output):
            raise ValueError("output overlaps repository/source")
    # Recognize renamed runtimes from their assets tree, without hardcoding a
    # personal installation path. Also reject any output nested in assets/pc.
    for parent in (source, *source.parents, output, *output.parents):
        if (parent / "assets/pc").is_dir() and output.is_relative_to(parent):
            raise ValueError("output overlaps a runtime")
        if parent.name.casefold() == "pc" and parent.parent.name.casefold() == "assets":
            if output.is_relative_to(parent):
                raise ValueError("output inside assets/pc is forbidden")
    if output.exists() and any(output.iterdir()) and not (output / MANIFEST).is_file():
        raise ValueError("nonempty output lacks an offline manifest")
    return output


def objects(blob: bytes):
    import UnityPy
    header, archive, raw = unpack(blob)
    rows = list(UnityPy.load(blob).objects)
    if not rows or len({id(o.assets_file) for o in rows}) != 1:
        raise ValueError("exactly one serialized file required")
    sf = rows[0].assets_file
    if (sf.header.version != 9 or sf.header.endian != "<" or int(sf.target_platform) != 7
            or sf.version[:2] != (3, 5) or any(not o.serialized_type.nodes for o in rows)):
        raise ValueError("embedded Unity 3.5/v9/platform7 PC type trees required")
    if header_info(blob)["engine_version"] != str(sf.unity_version):
        raise ValueError("container/serialized engine versions disagree")
    return header, archive, raw, rows


def repackage(blob: bytes, changes: dict[int, dict], compression: str) -> tuple[bytes, dict]:
    header, archive, raw, rows = objects(blob)
    baseline = {o.path_id: (o.type.name, o.get_raw_data(), schema_signature(o)) for o in rows}
    expected = clone(changes)
    replacements = {o.path_id: o.save_typetree(changes[o.path_id]) for o in rows if o.path_id in changes}
    if replacements.keys() != changes.keys():
        raise ValueError("unknown replacement PathID")
    node = repack_serialized(raw, rows[0].assets_file, replacements)
    result = pack(header, archive, node, compression)
    _, actual_archive, _, checked = objects(result)
    if archive != actual_archive or {o.path_id for o in checked} != baseline.keys():
        raise ValueError("archive/PathIDs changed")
    for obj in checked:
        kind, data, nodes = baseline[obj.path_id]
        if obj.type.name != kind or schema_signature(obj) != nodes:
            raise ValueError("object class/type tree changed")
        if obj.path_id in changes:
            if not tree_equal(obj.read_typetree(), expected[obj.path_id]):
                raise ValueError("changed object failed full type-tree roundtrip")
        elif obj.get_raw_data() != data:
            raise ValueError("unmodified object bytes changed")
    return result, dict(archive=archive, unity_version=str(checked[0].assets_file.unity_version),
                       platform=7, serialized_version=9, objects=len(checked),
                       untouched_objects_byte_identical=True, typetrees_identical=True)


def audio_info(data: bytes) -> dict:
    if data.startswith(b"OggS"):
        frames = validate_ogg(data)
        start = 27 + data[26]
        channels, rate = struct.unpack_from("<BI", data, start + 11)
        return dict(codec="vorbis", channels=channels, rate=rate, frames=frames, seconds=frames/rate)
    with wave.open(io.BytesIO(data)) as stream:
        if stream.getcomptype() != "NONE":
            raise ValueError("unverified WAV codec")
        return dict(codec="pcm", channels=stream.getnchannels(), rate=stream.getframerate(),
                    frames=stream.getnframes(), seconds=stream.getnframes()/stream.getframerate())


def transcode_options(bitrate: str) -> list[str]:
    if not re.fullmatch(r"[1-9][0-9]{1,3}k", bitrate):
        raise ValueError("bitrate must be a positive kbps value, e.g. 192k")
    return ["-map", "0:a:0", "-map_metadata", "0", "-fflags", "+bitexact", "-flags:a", "+bitexact",
            "-c:a", "libvorbis", "-b:a", bitrate, "-ac", "2", "-ar", "44100", "-f", "ogg"]


def build_bgm(blob: bytes, logical: str, command: Path, mode: str = "ogg",
              bitrate: str = "192k", compression: str = "raw") -> tuple[bytes, dict]:
    if logical not in BGM:
        raise ValueError("only mm_14 through mm_17 may be optimized")
    _, _, _, rows = objects(blob)
    clips = [o for o in rows if o.type.name == "AudioClip"]
    if len(clips) != 1:
        raise ValueError("exactly one AudioClip required")
    clip = clips[0]
    metadata = clip.read()
    if metadata.m_Name != logical or metadata.m_Stream != 0:
        raise ValueError("AudioClip name/stream mismatch")
    original = bytes(metadata.m_AudioData)
    before = audio_info(original)
    if mode == "ogg":
        tree = clip.read_typetree()
        audio = ffmpeg(command, original, transcode_options(bitrate))
        tree.update(m_AudioData=audio, m_Format=2, m_Type=14)
        after = audio_info(audio)
        decoded, rate, channels = pcm(command, audio)
        if ((after["rate"], after["channels"]) != (44100, 2) or (rate, channels) != (44100, 2)
                or not -128 <= len(decoded)//4-after["frames"] <= 2048):
            raise ValueError("Ogg header/full decode frame count mismatch")
    elif mode == "lossless-raw":
        audio, after = original, before
    else:
        raise ValueError("mode must be ogg or lossless-raw")
    if abs(before["seconds"] - after["seconds"]) >= .05:
        raise ValueError("full audio duration changed by 0.05s or more")
    result, proof = repackage(blob, {clip.path_id: tree} if mode == "ogg" else {}, compression)
    actual = next(o for o in objects(result)[3] if o.type.name == "AudioClip").read()
    if bytes(actual.m_AudioData) != audio or actual.m_Stream != 0:
        raise ValueError("serialized audio bytes/stream differ")
    proof.update(logical=logical, mode=mode, bitrate=bitrate if mode == "ogg" else None,
                 before=before, after=after, audio_before_sha256=sha(original),
                 audio_after_sha256=sha(audio), audio_bytes_before=len(original), audio_bytes_after=len(audio),
                 container=header_info(result), native_playback="pending")
    return result, proof


def texture_skip(group: str, tree: dict, explicitly_allowed: bool = False) -> str | None:
    name = str(tree.get("m_Name", "")).casefold()
    if (any(group.casefold().startswith(p) or name.startswith(p) for p in BLOCKED)
            or any(p in name for p in ("font", "skillplate", "mskillplate"))):
        return "protected_text_or_icon"
    if name.startswith("monster_msg_name_2_"):
        return "protected_gigantic_nameplate"
    if group not in GROUPS and not explicitly_allowed:
        return "outside_whitelist"
    if tree.get("m_TextureFormat") != 4:
        return "already_compressed_or_not_rgba32"
    width, height = tree["m_Width"], tree["m_Height"]
    if width <= 0 or height <= 0 or width % 4 or height % 4:
        return "not_block_aligned"
    if tree.get("m_MipMap") is not False:
        return "mipmapped_texture"
    if tree.get("m_ImageCount", 1) != 1 or tree.get("m_TextureDimension", 2) != 2:
        return "not_single_2d_image"
    return None


def encode_bc3(image, dither_strength: int = 0) -> bytes:
    """etcpak BC3, with exact zero alpha guaranteed at source-transparent pixels.

    If an encoder's interpolated alpha palette lacks zero, re-fit that block's
    alpha endpoints to max/zero and choose nearest entries. RGB is untouched.
    """
    import etcpak
    import numpy as np
    from PIL import Image
    image = image.convert("RGBA")
    if dither_strength:
        # Fixed ordered noise decorrelates RGB565 rounding in dark smooth art.
        # Alpha, dimensions and text geometry remain untouched.
        values = np.asarray(image).copy()
        matrix = np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]])/15*2-1
        noise = np.tile(matrix, (image.height//4, image.width//4))*dither_strength
        values[:, :, :3] = np.clip(values[:, :, :3].astype(float)+noise[:, :, None], 0, 255).round().astype("uint8")
        image = Image.fromarray(values)
    flipped = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    result = bytearray(etcpak.compress_bc3(flipped.tobytes(), *image.size))
    alpha = np.asarray(flipped)[:, :, 3]
    blocks = alpha.reshape(image.height//4, 4, image.width//4, 4).transpose(0, 2, 1, 3).reshape(-1, 16)
    zero = blocks == 0
    packed = np.frombuffer(result, dtype=np.uint8).reshape(-1, 16)
    # Empty blocks overwhelmingly dominate portrait padding. If both endpoints
    # are zero, the existing loop would set every index to zero as well.
    empty = zero.all(axis=1) & (packed[:, 0] == 0) & (packed[:, 1] == 0)
    packed[empty, 2:8] = 0
    for index in np.flatnonzero(zero.any(axis=1) & ~empty):
        offset = int(index) * 16
        values = [int(x) for x in blocks[index]]
        a0, a1 = result[offset:offset+2]
        if a0 > a1:
            palette = [a0, a1] + [((7-i)*a0+i*a1)//7 for i in range(1, 7)]
        else:
            palette = [a0, a1] + [((5-i)*a0+i*a1)//5 for i in range(1, 5)] + [0, 255]
        if 0 not in palette:
            a0, a1 = max(values), 0
            palette = [a0, a1] + [((7-i)*a0+i*a1)//7 for i in range(1, 7)] if a0 else [0]*8
            result[offset:offset+2] = bytes((a0, a1))
            indices = sum(min(range(8), key=lambda k: abs(palette[k]-value)) << (3*i)
                          for i, value in enumerate(values))
        else:
            indices = int.from_bytes(result[offset+2:offset+8], "little")
            zero = palette.index(0)
            for i, value in enumerate(values):
                if value == 0:
                    indices = (indices & ~(7 << (3*i))) | (zero << (3*i))
        result[offset+2:offset+8] = indices.to_bytes(6, "little")
    if len(result) != image.width * image.height:
        raise ValueError("BC3 payload size mismatch")
    return bytes(result)


def visual_metrics(before, after) -> dict:
    import numpy as np
    if before.size != after.size:
        raise ValueError("texture dimensions changed")
    a, b = np.asarray(before.convert("RGBA")), np.asarray(after.convert("RGBA"))
    error = a.astype(np.float64) - b.astype(np.float64)
    def psnr(mse):
        return round(10*math.log10(255**2 / mse), 5) if mse else None
    # Compare premultiplied RGB on both black and white: hidden RGB in alpha=0
    # must not depress the visual score or hide newly visible pixel leakage.
    def composite(x, background):
        return x[:, :, :3].astype(np.float64) * (x[:, :, 3:4]/255) + background*(1-x[:, :, 3:4]/255)
    composite_mse = max(float(np.mean((composite(a, bg)-composite(b, bg))**2)) for bg in (0, 255))
    edge = (a[:, :, 3] > 0) & (a[:, :, 3] < 255)
    return dict(rgba_psnr_db=psnr(float(np.mean(error**2))), composite_psnr_db=psnr(composite_mse),
                alpha_edge_max_error=int(np.max(np.abs(error[:, :, 3][edge]))) if edge.any() else 0,
                alpha_max_error=int(np.max(np.abs(error[:, :, 3]))),
                transparent_pixels=int(np.count_nonzero(a[:, :, 3] == 0)),
                transparent_alpha_leaks=int(np.count_nonzero((a[:, :, 3] == 0) & (b[:, :, 3] != 0))))


def qa_passes(metrics: dict, min_psnr: float = 30, max_alpha: int = 32) -> bool:
    return (metrics["transparent_alpha_leaks"] == 0 and metrics["alpha_max_error"] <= max_alpha
            and (metrics["composite_psnr_db"] is None or metrics["composite_psnr_db"] >= min_psnr))


def build_textures(blob: bytes, group: str, *, explicitly_allowed: bool = False,
                   min_psnr: float = 30, max_alpha: int = 32,
                   dither_strength: int | None = None) -> tuple[bytes | None, dict, list]:
    _, _, _, rows = objects(blob)
    if group == "giganticBack" and any(o.type.name in ("MeshRenderer", "SkinnedMeshRenderer", "Mesh", "Material", "Shader") for o in rows):
        raise ValueError("giganticBack must retain empty-root with zero renderers/materials/meshes/shaders")
    changes, records, previews = {}, [], []
    contains_font = any(o.type.name == "Font" for o in rows)
    for obj in rows:
        if obj.type.name != "Texture2D":
            continue
        tree = obj.read_typetree()
        record = dict(path_id=obj.path_id, name=tree["m_Name"], width=tree["m_Width"],
                      height=tree["m_Height"], skip="font_bundle" if contains_font else texture_skip(group, tree, explicitly_allowed))
        records.append(record)
        if record["skip"]:
            continue
        before = obj.read().image.convert("RGBA")
        original_bytes = len(tree["image data"])
        if original_bytes != before.width * before.height * 4 or tree["m_CompleteImageSize"] != original_bytes:
            raise ValueError("RGBA32 size metadata mismatch")
        strength = (2 if group == "giganticRaidBoss" else 0) if dither_strength is None else dither_strength
        pixels = encode_bc3(before, strength)
        record["dither_strength"] = strength
        candidate = clone(tree)
        candidate.update(m_TextureFormat=12, m_CompleteImageSize=len(pixels))
        candidate["image data"] = pixels
        # Decode using UnityPy's actual platform/orientation path before gating.
        from UnityPy.export.Texture2DConverter import get_image_from_texture2d
        from UnityPy.enums import TextureFormat
        texture = obj.read()
        texture.m_TextureFormat, texture.image_data = TextureFormat.DXT5, pixels
        after = get_image_from_texture2d(texture).convert("RGBA")
        metrics = visual_metrics(before, after)
        record.update(before_bytes=original_bytes, after_bytes=len(pixels), metrics=metrics,
                      original_pixel_sha256=sha(before.tobytes()), decoded_pixel_sha256=sha(after.tobytes()))
        if not qa_passes(metrics, min_psnr, max_alpha):
            record["skip"] = "visual_quality_gate"
            continue
        changes[obj.path_id] = candidate
        previews.append((record, before, after))
    if not changes:
        return None, dict(textures=records), []
    # Keep texture bundles LZMA: BC3 saves GPU memory but UnityRaw would often
    # increase network/disk cost. Only BGM defaults to a direct-read container.
    result, proof = repackage(blob, changes, "lzma")
    checked = {o.path_id: o for o in objects(result)[3]}
    for record, before, after in previews:
        decoded = checked[record["path_id"]].read().image.convert("RGBA")
        if decoded.tobytes() != after.tobytes():
            raise ValueError("reopened BC3 pixels/orientation changed")
    proof.update(textures=records, empty_root_preserved=group == "giganticBack", native_visual="pending")
    return result, proof, previews


def save_preview(output: Path, rel: str, previews: list) -> list[str]:
    from PIL import Image, ImageChops
    if not previews:
        return []
    record, before, after = max(previews, key=lambda p: p[1].width*p[1].height)
    directory = output / "qa" / Path(rel).with_suffix("")
    directory.mkdir(parents=True, exist_ok=True)
    paths = []
    for label, image in (("before", before), ("after", after),
                         ("difference-x4", ImageChops.difference(before, after).point(lambda x: min(255, x*4)))):
        path = directory / (label + ".png")
        image.save(path)
        paths.append(path.relative_to(output).as_posix())
    return paths


def ffmpeg_path(value: Path | None) -> Path:
    if value:
        return value.resolve(strict=True)
    command = shutil.which("ffmpeg")
    if not command:
        import imageio_ffmpeg
        command = imageio_ffmpeg.get_ffmpeg_exe()
    return Path(command).resolve(strict=True)


def verify_entry(output: Path, entry: dict, source: Path | None = None) -> None:
    original = inside(output, entry["rollback"]).read_bytes()
    candidate = inside(output, entry["path"]).read_bytes()
    if sha(original) != entry["source_sha256"] or sha(candidate) != entry["sha256"]:
        raise ValueError("candidate/rollback SHA256 mismatch")
    if len(original) != entry["source_bytes"] or len(candidate) != entry["bytes"]:
        raise ValueError("manifest byte counts differ")
    if source is not None and sha(inside(source, entry["relative"]).read_bytes()) != entry["source_sha256"]:
        raise ValueError("source SHA256 changed")
    _, original_archive, _, before = objects(original)
    _, candidate_archive, _, after = objects(candidate)
    if original_archive != candidate_archive:
        raise ValueError("archive name changed")
    proof = entry["verification"]
    if (candidate_archive != proof["archive"] or str(after[0].assets_file.unity_version) != proof["unity_version"]
            or proof["platform"] != 7 or proof["serialized_version"] != 9 or len(after) != proof["objects"]):
        raise ValueError("manifest archive/version/inventory differs")
    old = {o.path_id: o for o in before}
    if old.keys() != {o.path_id for o in after}:
        raise ValueError("object identities changed")
    textures = {r["path_id"]: r for r in entry["verification"].get("textures", []) if not r["skip"]}
    group = entry["relative"].split("/")[0]
    if textures and any(o.type.name == "Font" for o in before):
        raise ValueError("font-containing bundle was modified")
    if group == "giganticBack" and any(o.type.name in ("MeshRenderer", "SkinnedMeshRenderer", "Mesh", "Material", "Shader") for o in after):
        raise ValueError("giganticBack empty-root invariant violated")
    for obj in after:
        prior = old[obj.path_id]
        if obj.type.name != prior.type.name or schema_signature(obj) != schema_signature(prior):
            raise ValueError("object class/type tree differs")
        if obj.path_id in textures:
            tree, baseline = obj.read_typetree(), prior.read_typetree()
            if texture_skip(group, baseline, explicitly_allowed=True):
                raise ValueError("protected texture was modified")
            baseline.update(m_TextureFormat=12, m_CompleteImageSize=tree["m_CompleteImageSize"])
            baseline["image data"] = tree["image data"]
            if tree != baseline or len(tree["image data"]) != tree["m_Width"]*tree["m_Height"]:
                raise ValueError("texture settings/resolution changed")
            image = obj.read().image.convert("RGBA")
            metrics = visual_metrics(prior.read().image.convert("RGBA"), image)
            if metrics != textures[obj.path_id]["metrics"] or sha(image.tobytes()) != textures[obj.path_id]["decoded_pixel_sha256"]:
                raise ValueError("visual metrics differ")
        elif obj.type.name == "AudioClip" and entry["kind"] == "bgm":
            proof = entry["verification"]
            if proof["logical"] not in BGM or entry["relative"] != "bgm/"+request_hash(proof["logical"])+".unity3d":
                raise ValueError("invalid BGM logical/request path")
            audio = bytes(obj.read().m_AudioData)
            if sha(audio) != proof["audio_after_sha256"] or audio_info(audio) != proof["after"]:
                raise ValueError("AudioClip payload differs")
            if proof["mode"] == "ogg":
                tree, baseline = obj.read_typetree(), prior.read_typetree()
                baseline.update(m_Format=2, m_Type=14, m_AudioData=tree["m_AudioData"])
                same = tree == baseline
            else:
                same = obj.get_raw_data() == prior.get_raw_data()
            if not same:
                raise ValueError("AudioClip metadata or lossless bytes changed")
        elif obj.get_raw_data() != prior.get_raw_data():
            raise ValueError("protected/unmodified object changed")
    if header_info(candidate) != entry["verification"].get("container", header_info(candidate)):
        raise ValueError("container differs")


def verify(output: Path, source: Path | None = None) -> dict:
    manifest = json.loads((output / MANIFEST).read_text(encoding="utf-8"))
    if manifest["schema"] != 1 or manifest["policy"] != POLICY:
        raise ValueError("unsupported offline manifest")
    paths = set()
    for entry in manifest["files"]:
        if entry["path"] in paths or entry["path"] != "candidates/"+relative(entry["relative"]):
            raise ValueError("duplicate/invalid manifest candidate path")
        paths.add(entry["path"])
        if entry["kind"] != manifest["settings"]["kind"]:
            raise ValueError("manifest kind differs")
        if (entry["kind"] == "textures" and entry["relative"].split("/")[0] not in GROUPS
                and entry["relative"] not in manifest["settings"]["includes"]):
            raise ValueError("texture bundle absent from whitelist/explicit includes")
        verify_entry(output, entry, source)
        for record in entry["verification"].get("textures", []):
            if not record["skip"] and not qa_passes(record["metrics"], manifest["settings"]["min_psnr"],
                                                   manifest["settings"]["max_alpha"]):
                raise ValueError("candidate fails manifest visual quality thresholds")
    if paths != {p.relative_to(output).as_posix() for p in (output/"candidates").rglob("*.unity3d")}:
        raise ValueError("missing/unlisted candidate bundle")
    return dict(verified=len(paths), parsing_errors=0, native_client="pending")


def restore(output: Path, destination: Path, source: Path) -> dict:
    """Export rollback files to another OFFLINE directory; never installs."""
    destination = offline_output(destination, source)
    if destination == output.resolve() or destination.is_relative_to(output.resolve()) or output.resolve().is_relative_to(destination):
        raise ValueError("rollback output overlaps candidate directory")
    if destination.exists() and any(destination.iterdir()):
        raise ValueError("rollback export requires a new/empty directory")
    verify(output)
    data = json.loads((output / MANIFEST).read_text(encoding="utf-8"))
    for entry in data["files"]:
        target = inside(destination, entry["relative"])
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") as stream:
            stream.write(inside(output, entry["rollback"]).read_bytes())
    return dict(rollback_exported=len(data["files"]), installed=False)


def build(args: argparse.Namespace) -> dict:
    source = args.bundles.resolve(strict=True)
    output = offline_output(args.output, source)
    output.mkdir(parents=True, exist_ok=True)
    command = ffmpeg_path(args.ffmpeg) if args.kind == "bgm" else None
    import importlib.metadata
    settings = dict(kind=args.kind, groups=args.group or list(GROUPS), includes=sorted(relative(v) for v in args.include),
                    limit=args.limit, mode=args.mode, bitrate=args.bitrate, compression=args.compression,
                    min_psnr=args.min_psnr, max_alpha=args.max_alpha, policy=POLICY,
                    dither_strength=args.dither_strength,
                    UnityPy=importlib.metadata.version("UnityPy"),
                    etcpak=importlib.metadata.version("etcpak"),
                    ffmpeg_sha256=sha(command.read_bytes()) if command else None)
    manifest_path = output / MANIFEST
    if manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("settings") != settings or manifest.get("source_root") != str(source):
            raise ValueError("incremental settings/source changed; choose another offline output")
    else:
        manifest = dict(schema=1, policy=POLICY, source_root=str(source), settings=settings, files=[], skipped=[])
        json_write(manifest_path, manifest)
    completed = {e["relative"]: e for e in manifest["files"]}
    for entry in manifest["files"]:
        verify_entry(output, entry, source)
    manifest["skipped"] = []
    selection = []
    if args.kind == "bgm":
        selection = [("bgm/"+request_hash(logical)+".unity3d", logical, False) for logical in BGM]
    else:
        for group in settings["groups"]:
            selected = sorted((source/group).glob("*.unity3d"))
            if args.limit:
                selected = selected[:args.limit]
            selection.extend((p.relative_to(source).as_posix(), group, False) for p in selected)
        for value in settings["includes"]:
            rel = relative(value)
            selection.append((rel, PurePosixPath(rel).parts[0], True))
    if not selection:
        raise ValueError("no bundles selected; flat offline outputs require explicit --include filenames")
    sample_counts = {}
    for rel, name, explicit in dict.fromkeys(selection):
        if rel in completed:
            continue
        path = inside(source, rel)
        blob = path.read_bytes()
        start = time.perf_counter()
        if args.kind == "bgm":
            candidate, proof = build_bgm(blob, name, command, args.mode, args.bitrate, args.compression)
            previews = []
        else:
            candidate, proof, previews = build_textures(blob, name, explicitly_allowed=explicit,
                                                       min_psnr=args.min_psnr, max_alpha=args.max_alpha,
                                                       dither_strength=args.dither_strength)
        if candidate is None:
            manifest["skipped"].append(dict(relative=rel, source_sha256=sha(blob), source_bytes=len(blob), **proof))
            continue
        candidate_rel, backup_rel = "candidates/"+rel, "rollback/"+sha(blob)+".unity3d"
        for target_rel, data in ((backup_rel, blob), (candidate_rel, candidate)):
            target = inside(output, target_rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            write_candidate(target, data)
        samples = []
        if previews and sample_counts.get(name, 0) < args.samples_per_group:
            samples = save_preview(output, rel, previews)
            sample_counts[name] = sample_counts.get(name, 0) + 1
        entry = dict(kind=args.kind, relative=rel, path=candidate_rel, rollback=backup_rel,
                     source_sha256=sha(blob), sha256=sha(candidate), source_bytes=len(blob), bytes=len(candidate),
                     build_seconds=round(time.perf_counter()-start, 6), verification=proof, samples=samples)
        if sha(path.read_bytes()) != entry["source_sha256"]:
            raise ValueError("source changed during build")
        manifest["files"].append(entry)
        completed[rel] = entry
        json_write(manifest_path, manifest)
        print(json.dumps(dict(relative=rel, before=len(blob), after=len(candidate))), flush=True)
    json_write(manifest_path, manifest)
    return dict(candidates=len(manifest["files"]), skipped=len(manifest["skipped"]), output=str(output))


def parser() -> argparse.ArgumentParser:
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    make = sub.add_parser("build")
    make.add_argument("--bundles", type=Path, required=True, help="read-only existing bundle root")
    make.add_argument("--output", type=Path, required=True, help="outside source/runtime/repository")
    make.add_argument("--kind", choices=("bgm", "textures"), required=True)
    make.add_argument("--mode", choices=("ogg", "lossless-raw"), default="ogg")
    make.add_argument("--bitrate", default="192k")
    make.add_argument("--compression", choices=("raw", "lzma"), default="raw", help="BGM only; textures retain LZMA")
    make.add_argument("--ffmpeg", type=Path)
    make.add_argument("--group", choices=GROUPS, action="append")
    make.add_argument("--include", action="append", default=[], help="explicit nontext bundle relative path; blacklist still wins")
    make.add_argument("--limit", type=int, default=0, help="first N packages per group, 0=all")
    make.add_argument("--min-psnr", type=float, default=30)
    make.add_argument("--max-alpha", type=int, default=32)
    make.add_argument("--dither-strength", type=int, choices=(0, 1, 2, 3),
                      help="default: ordered strength 2 for giant menus, 0 elsewhere")
    make.add_argument("--samples-per-group", type=int, default=2)
    check = sub.add_parser("verify")
    check.add_argument("output", type=Path)
    check.add_argument("--bundles", type=Path, help="also verify read-only source SHA256")
    rollback = sub.add_parser("restore")
    rollback.add_argument("output", type=Path)
    rollback.add_argument("--destination", type=Path, required=True, help="new OFFLINE export directory")
    rollback.add_argument("--bundles", type=Path, required=True, help="runtime source for write protection")
    return cli


def main() -> int:
    args = parser().parse_args()
    if args.action == "build":
        if args.limit < 0 or args.samples_per_group < 0 or args.min_psnr < 0 or not 0 <= args.max_alpha <= 255:
            raise ValueError("invalid limit/visual threshold")
        result = build(args)
    elif args.action == "verify":
        result = verify(args.output, args.bundles)
    else:
        result = restore(args.output, args.destination, args.bundles)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
