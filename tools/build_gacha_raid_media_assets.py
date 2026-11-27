"""Offline, reversible G1/raid/BGM rescue. Never writes to input or live assets.

Python's standard library suffices for config/planning/byte checks. Building and
container verification require the optional requirements-media.txt environment.
--source-root asserts an authentic original source; --survey-root inventories
other archives without trusting derived media as original. No network or GUI.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path, PurePosixPath
import re
import struct
import subprocess
import sys
import wave
import zipfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

CONFIG = Path(__file__).resolve().parents[1] / "config/gacha-raid-media-assets.json"
MANIFEST = "gacha-raid-media-manifest.json"
AUDIO_SCOPE = ("Audio sources and provenance are recorded per object; OST PCM uses track order and music.json mapping; "
               "original PC encoded payload and loop boundaries are not recovered from OST; native player pending")
CATEGORIES = {"gacha_chara", "raid_boss", "battle_bgm"}
MEDIA_SUFFIXES = {".unity3d", ".assets", ".sharedassets", ".d", ".apk", ".zip", ".rar", ".pkg",
                  ".tga", ".png", ".bmp", ".ogg", ".wav", ".mp3", ".fsb", ".dat", ".ape", ".7z"}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(path: Path) -> dict:
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    return {"path": str(path.resolve()), "bytes": path.stat().st_size, "sha256": digest}


def request_hash(name: str) -> str:
    return hashlib.md5(name.encode("utf-16le")).hexdigest()


def relative_asset(category: str, logical: str) -> str:
    group = {"gacha_chara": "chara", "raid_boss": "cch", "battle_bgm": "bgm"}[category]
    return f"bundles/{group}/{request_hash(request_name(category, logical))}.unity3d"


def request_name(category: str, logical: str) -> str:
    # RaidBossTableAccessor.getAssetName hashes the full _3_01 image name;
    # CharacterTableAccessor.getAssetName hashes the grade package prefix.
    return logical + "_3_01" if category == "raid_boss" else logical


def source_alias(name: str) -> str | None:
    # CharacterTableAccessor.getImageAssetName replaces chara with cch for
    # the same G1 portrait; this changes only the namespace, never the pixels.
    if name.startswith("chara") and name.endswith("_01_3_01"):
        return name.replace("chara", "cch", 1)
    return None


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_config(path: Path = CONFIG) -> dict:
    cfg = read_json(path)
    if (cfg.get("schema_version") != 1 or set(cfg.get("categories", [])) != CATEGORIES
            or cfg.get("gacha_suffixes") != ["_3_01", "_1_03", "_1_02"]
            or cfg.get("raid_suffixes") != ["_3_01"]
            or cfg.get("gacha_portrait_alias") != "cch"
            or set(cfg.get("original_ost", {})) != {"mm_14", "mm_15"}
            or set(cfg.get("bgm", {})) != {"mm_14", "mm_15"}
            or cfg.get("fallback_label") != "COMPAT"
            or len(cfg.get("pools", [])) != 5 or len(set(cfg["pools"])) != 5
            or not all(re.fullmatch(r"lottery_[a-z_]+", p) for p in cfg["pools"])):
        raise ValueError("invalid media configuration")
    for size in cfg["fallback_sizes"].values():
        if len(size) != 2 or any(type(x) is not int or not 32 <= x <= 2048 for x in size):
            raise ValueError("invalid fallback dimensions")
    if set(cfg["fallback_sizes"]) != {"_3_01", "_1_03", "_1_02", "_1_01"}:
        raise ValueError("all template suffix dimensions required")
    if set(cfg.get("provenance", [])) != {"repacked_original", "visual_fallback", "audio_fallback"}:
        raise ValueError("explicit provenance categories required")
    return cfg


def table(tables: Path, name: str) -> dict:
    return read_json(tables / (name + ".json"))[name]


def targets(tables: Path, cfg: dict, categories: set[str]) -> tuple[list[dict], dict]:
    """Resolve real item parameter IDs, G1 names and localized display names."""
    if not categories <= CATEGORIES or not categories:
        raise ValueError("at least one valid category required")
    result, pools = {}, {}
    if "gacha_chara" in categories:
        chars, items = table(tables, "character"), table(tables, "item01")
        messages = read_json(tables / "item01Message.json")["message"]
        switches = table(tables, "onoff_table")
        switches_by_pool = dict(zip(cfg["pools"], ["Onikuji_V", "Onikuji_R", "Onikuji_G", "Onikuji_Y", "Onikuji_D"]))
        for pool in cfg["pools"]:
            if switches.get(switches_by_pool[pool], {}).get("enable1") is not True:
                raise ValueError("configured pool is not open: " + pool)
            pools[pool] = []
            for key, row in table(tables, pool).items():
                item = items.get(row["id"], {})
                if item.get("category") != "character" or not item.get("enable", False) or row.get("weight", 0) <= 0:
                    continue
                cid = item["parameterId"]
                logical = chars[cid]["images"] + "_01"
                name = messages.get(item["nameId"], {}).get("tw", item["nameId"])
                target = result.setdefault(("gacha_chara", logical), dict(category="gacha_chara", logical=logical,
                    name=name, name_source="bundle:item01Message.json/message/tw", ids=[], pools=[],
                    required=[logical + s for s in cfg["gacha_suffixes"]]))
                target["ids"].append(cid)
                if pool not in target["pools"]:
                    target["pools"].append(pool)
                pools[pool].append(dict(row=key, character=cid, logical=logical))
    if "raid_boss" in categories:
        messages = read_json(tables / "monsterMessage.json")["message"]
        for cid, row in table(tables, "raidBoss").items():
            logical = row["images"] + "_01"
            name = messages.get(row["name"], {}).get("tw", row["name"])
            target = result.setdefault(("raid_boss", logical), dict(category="raid_boss", logical=logical,
                name=name, name_source="bundle:monsterMessage.json/message/tw", ids=[], pools=[],
                required=[logical + s for s in cfg["raid_suffixes"]]))
            target["ids"].append(cid)
    if "battle_bgm" in categories:
        for logical, fallback in cfg["bgm"].items():
            result[("battle_bgm", logical)] = dict(category="battle_bgm", logical=logical, name=logical,
                ids=[], pools=[], required=[logical], audio_fallback=fallback)
    return sorted(result.values(), key=lambda r: (r["category"], r["logical"])), pools


def inside(path: Path, root: Path) -> bool:
    return path.resolve().is_relative_to(root.resolve())


def validate_output(output: Path, protected: list[Path]) -> None:
    repo = Path(__file__).resolve().parents[1]
    # Reject ancestors as well: output must not enclose an input/runtime tree.
    for root in [repo, *protected]:
        if inside(output, root) or inside(root, output):
            raise ValueError("output overlaps repository or read-only input: " + str(root))
    if output.exists() and any(output.iterdir()):
        raise ValueError("output must be new or empty; existing reviews are never overwritten")


def load_source(record: dict) -> bytes:
    path = Path(record["path"])
    if fingerprint(path) != {k: record[k] for k in ("path", "bytes", "sha256")}:
        raise ValueError("source changed since inventory: " + str(path))
    data = path.read_bytes()
    if record.get("member"):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            data = archive.read(record["member"])
    if record.get("qt_cache"):
        from tools.extract_cached_bundles import extract_body
        data, _method = extract_body(data)
        if data is None:
            raise ValueError("Qt cache body unavailable")
    if sha(data) != record["payload_sha256"]:
        raise ValueError("source payload changed")
    return data


def scan_sources(roots: list[Path], surveys: list[Path], wanted: set[str], ost: dict | None = None) -> tuple[dict, dict]:
    """Hash every candidate, inspect original Unity containers and exact raster names.

    Survey-only archives are recorded, not promoted to original. The caller must
    supply all authentic roots explicitly. APK/ZIP serialized members are read
    in memory; encrypted PKG/RAR require their already extracted original root.
    """
    import UnityPy
    inventory = {"roots": [], "files": [], "errors": [], "limitations": []}
    found = defaultdict(list)
    seen_paths, parsed = set(), {}

    def inspect(data: bytes, rec: dict, suffix: str, basename: str) -> None:
        payload_sha = sha(data)
        rec = dict(rec, payload_sha256=payload_sha)
        if suffix in {".png", ".tga", ".bmp"}:
            if basename in wanted:
                found[basename].append(dict(rec, kind="raster", object=basename))
            return
        # Do not parse random native libraries or executable archive members.
        if not (data.startswith((b"UnityWeb\0", b"UnityRaw\0", b"UnityFS\0"))
                or (len(data) >= 20 and 5 <= struct.unpack_from(">I", data, 8)[0] <= 22)):
            return
        if payload_sha not in parsed:
            matches, failures = [], []
            try:
                env = UnityPy.load(data)
                for obj in env.objects:
                    if obj.type.name not in {"Texture2D", "AudioClip"}:
                        continue
                    try:
                        item = obj.read()
                        if item.m_Name in wanted:
                            matches.append(dict(object=item.m_Name, path_id=obj.path_id,
                                kind=obj.type.name, platform=int(obj.platform), raw_sha256=sha(obj.get_raw_data())))
                    except Exception as exc:
                        failures.append(str(exc)[:250])
            except Exception as exc:
                failures.append(str(exc)[:250])
            parsed[payload_sha] = matches, failures
        matches, failures = parsed[payload_sha]
        for match in matches:
            found[match["object"]].append(dict(rec, **match))
        if failures:
            inventory["errors"].append(dict(path=rec["path"], member=rec.get("member"), errors=failures))

    for root, original in [(p, True) for p in roots] + [(p, False) for p in surveys]:
        inventory["roots"].append(dict(path=str(root.resolve()), exists=root.exists(), original=original))
        if not root.exists():
            continue
        files = [root] if root.is_file() else sorted(root.rglob("*"))
        for path in files:
            if not path.is_file() or path.is_symlink() or ".git" in path.parts:
                continue
            identity = str(path.resolve())
            if identity in seen_paths:
                continue
            suffix = path.suffix.lower()
            # Unity's level/sharedassets files can have no extension or .split0.
            if suffix not in MEDIA_SUFFIXES and not (original and (not suffix or suffix == ".split0")):
                continue
            seen_paths.add(identity)
            rec = dict(fingerprint(path), original=original)
            inventory["files"].append(rec)
            if not original:
                continue
            try:
                if suffix == ".ape":
                    for logical, mapping in (ost or {}).items():
                        if path.name == mapping["filename"] and logical in wanted:
                            found[logical].append(dict(rec, payload_sha256=rec["sha256"],
                                kind="OriginalOST", object=path.stem, music_key=mapping["music_key"],
                                mapping_basis="original OST track order and music.json key; original PC loop boundaries unknown"))
                elif suffix in {".rar", ".pkg", ".7z"}:
                    inventory["limitations"].append(dict(path=identity,
                        reason="opaque archive: use the extracted original root; archive fingerprint retained"))
                elif suffix in {".apk", ".zip"}:
                    with zipfile.ZipFile(path) as archive:
                        for member in archive.infolist():
                            part = PurePosixPath(member.filename)
                            if member.is_dir() or member.file_size > 256 * 1024 * 1024:
                                continue
                            if (part.suffix.lower() in {".unity3d", ".assets", ".tga", ".png"}
                                    or ("assets/bin/Data/" in member.filename and not part.suffix)):
                                inspect(archive.read(member), dict(rec, member=member.filename),
                                        part.suffix.lower(), part.stem)
                else:
                    if suffix in {".png", ".tga", ".bmp"} and path.stem not in wanted:
                        continue
                    data = path.read_bytes()
                    if suffix == ".d":
                        from tools.extract_cached_bundles import extract_body
                        data, _method = extract_body(data)
                        rec = dict(rec, qt_cache=True)
                        if data is None:
                            continue
                    inspect(data, rec, suffix, path.stem)
            except Exception as exc:
                inventory["errors"].append(dict(path=identity, error=str(exc)[:300]))
        print(json.dumps(dict(scanned_root=str(root), candidates=len(inventory["files"]),
                              matched_names=len(found))), flush=True)
    return dict(found), inventory


def inspect_bundle(data: bytes, required: list[str]) -> dict:
    """Check real container pointers, PC platform, decoded pixels and audio bytes."""
    import UnityPy
    from tools.port_legacy_media import unpack_pc
    _header, archive, _raw = unpack_pc(data)
    env = UnityPy.load(data)
    objects = {o.path_id: o for o in env.objects}
    bundles = [o for o in objects.values() if o.type.name == "AssetBundle"]
    if len(bundles) != 1:
        raise ValueError("exactly one AssetBundle container required")
    container = dict(bundles[0].read_typetree()["m_Container"])
    proof = []
    for name in required:
        entry = container.get(name.lower())
        if not entry or entry["asset"]["m_FileID"] != 0:
            raise ValueError("container target missing: " + name)
        obj = objects[entry["asset"]["m_PathID"]]
        item = obj.read()
        if item.m_Name != name or int(obj.platform) != 7:
            raise ValueError("target name/platform mismatch: " + name)
        row = dict(name=name, kind=obj.type.name, platform=7)
        if obj.type.name == "Texture2D":
            image = item.image.convert("RGBA")
            alpha = image.getchannel("A")
            visible = sum(alpha.histogram()[1:])
            extrema = image.convert("RGB").getextrema()
            if visible == 0 or all(a == b for a, b in extrema):
                raise ValueError("transparent or flat placeholder: " + name)
            row.update(width=image.width, height=image.height, visible_pixels=visible,
                       pixel_sha256=sha(image.tobytes()))
        elif obj.type.name == "AudioClip":
            audio = bytes(item.m_AudioData)
            if len(audio) < 128 or not any(audio):
                raise ValueError("empty audio: " + name)
            row.update(audio_bytes=len(audio), audio_sha256=sha(audio), audio_type=int(item.m_Type))
            if audio.startswith(b"RIFF"):
                row["pcm"] = pcm_proof(audio)
        else:
            raise ValueError("unsupported target type")
        proof.append(row)
    return dict(archive=archive, objects=proof, structural_readback=True, native_player_verified=False)


def image_from_source(rec: dict):
    from PIL import Image
    data = load_source(rec)
    if rec["kind"] == "raster":
        return Image.open(io.BytesIO(data)).convert("RGBA")
    import UnityPy
    matches = [o for o in UnityPy.load(data).objects if o.path_id == rec["path_id"]
               and o.type.name == "Texture2D" and o.read().m_Name == rec["object"]
               and sha(o.get_raw_data()) == rec["raw_sha256"]]
    if len(matches) != 1:
        raise ValueError("ambiguous or changed source object")
    return matches[0].read().image.convert("RGBA")


def fallback_image(name: str, logical: str, suffix: str, cfg: dict, font_path: Path):
    from PIL import Image, ImageDraw, ImageFont
    width, height = cfg["fallback_sizes"][suffix]
    image = Image.new("RGBA", (width, height), (25, 34, 51, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((4, 4, width-5, height-5), outline=(249, 185, 75), width=max(2, width//80))
    size = max(12, width//10)
    font = ImageFont.truetype(str(font_path), size)
    small = ImageFont.truetype(str(font_path), max(9, width//19))
    # Text is rasterized directly at every output size, never shrunk to an unreadable card.
    draw.text((width//12, height//12), cfg["fallback_label"], font=font, fill=(255, 202, 87))
    lines, current = [], ""
    for char in name:
        if draw.textlength(current + char, font=font) > width * .82 and current:
            lines.append(current)
            current = ""
        current += char
    lines.append(current)
    for index, line in enumerate(lines[:6]):
        draw.text((width//12, height//3 + index*(size+3)), line, font=font, fill="white")
    # A visible compatibility card uses no unrelated character art or blank alpha.
    for index, line in enumerate([logical[:13], logical[13:], "ORIGINAL ART", "UNAVAILABLE"]):
        draw.text((width//12, height*.70 + index*(width//17)), line, font=small, fill=(182, 205, 234))
    return image


def avatar_image(image, cfg: dict):
    """Derive the auxiliary avatar with a centered crop and high-quality scaling."""
    from PIL import Image, ImageOps
    return ImageOps.fit(image, tuple(cfg["fallback_sizes"]["_1_01"]),
                        method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))


def build_texture_bundle(template: Path, target: dict, images: dict, cfg: dict) -> bytes:
    """Preserve required RGBA pixels and PC metadata; size the derived avatar."""
    import UnityPy
    from PIL import Image
    from tools.port_legacy_media import unpack_pc, pack_pc, repack_serialized
    blob = template.read_bytes()
    header, _old, raw = unpack_pc(blob)
    env = UnityPy.load(blob)
    media = [o for o in env.objects if o.type.name == "Texture2D"]
    container, = [o for o in env.objects if o.type.name == "AssetBundle"]
    replacements, entries = {}, []
    old_container = container.read_typetree()
    mapping = {v["asset"]["m_PathID"]: v for _k, v in old_container["m_Container"]}
    for obj in media:
        tree = obj.read_typetree()
        suffix = tree["m_Name"][-5:]
        name = target["logical"] + suffix
        # The PC character template has an avatar too; derive it only when the
        # template demands it, and keep that derivation separate from originals.
        image = images.get(name)
        if image is None:
            image = images[target["required"][0]]
        if suffix == "_1_01":
            image = avatar_image(image, cfg)
        pixels = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
        tree.update(m_Name=name, m_Width=image.width, m_Height=image.height,
                    m_TextureFormat=4, m_MipMap=False, m_CompleteImageSize=len(pixels))
        tree["image data"] = pixels
        replacements[obj.path_id] = obj.save_typetree(tree)
        entries.append((name.lower(), mapping[obj.path_id]))
    if not set(target["required"]) <= {name for name, _v in entries}:
        raise ValueError("template lacks required suffixes")
    old_container["m_Container"] = entries
    replacements[container.path_id] = container.save_typetree(old_container)
    node = repack_serialized(raw, media[0].assets_file, replacements)
    return pack_pc(header, "CustomAssetBundle-" + request_hash(target["logical"] + sha(node)), node)


def pcm_proof(wav: bytes) -> dict:
    with wave.open(io.BytesIO(wav)) as stream:
        frames = stream.readframes(stream.getnframes())
        if not frames or not any(frames):
            raise ValueError("empty/silent PCM original")
        return dict(sample_rate=stream.getframerate(), channels=stream.getnchannels(),
            sample_width=stream.getsampwidth(), frames=stream.getnframes(), pcm_sha256=sha(frames))


def decode_original_ape(data: bytes, command: Path, source_path: Path | None = None) -> tuple[bytes, dict]:
    """APE 3.98+ CD PCM16 -> PCM16 WAV, no resampling, gain or lossy encoder."""
    if len(data) < 76 or data[:4] != b"MAC " or struct.unpack_from("<H", data, 4)[0] < 3980:
        raise ValueError("verified modern Monkey's Audio source required")
    descriptor = struct.unpack_from("<I", data, 8)[0]
    if not 52 <= descriptor <= len(data)-24:
        raise ValueError("invalid APE descriptor")
    bits, channels, rate = struct.unpack_from("<HHI", data, descriptor+16)
    blocks, final_blocks, total_frames = struct.unpack_from("<III", data, descriptor+4)
    expected_samples = (total_frames-1)*blocks + final_blocks
    if bits != 16 or channels not in {1, 2} or not 8000 <= rate <= 192000:
        raise ValueError("only lossless PCM16 APE is supported")
    # Monkey's Audio demuxing needs a seekable input. FFmpeg can return zero
    # after a partial pipe decode, so also require the exact APE sample count.
    process = subprocess.run([str(command), "-hide_banner", "-loglevel", "error", "-nostdin",
        "-i", str(source_path) if source_path else "pipe:0", "-map", "0:a:0", "-c:a", "pcm_s16le", "-f", "s16le", "pipe:1"],
        input=None if source_path else data, capture_output=True, timeout=120, check=True)
    if len(process.stdout) != expected_samples*2*channels:
        raise ValueError("truncated PCM frame")
    stream = io.BytesIO()
    with wave.open(stream, "wb") as wav:
        wav.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(process.stdout)
    result = stream.getvalue()
    proof = pcm_proof(result)
    if proof["pcm_sha256"] != sha(process.stdout):
        raise ValueError("WAV changed decoded original PCM")
    return result, proof


def build_audio_bundle(source: dict, template: Path, logical: str, command: Path | None = None) -> tuple[bytes, str]:
    """Rewrap original PC clips or losslessly decoded original OST PCM."""
    import UnityPy
    from tools.port_legacy_media import unpack_pc, pack_pc, repack_serialized
    if source["kind"] == "OriginalOST":
        if command is None:
            raise ValueError("--ffmpeg required to losslessly decode the original OST")
        wav, proof = decode_original_ape(load_source(source), command, Path(source["path"]))
        src = dict(m_Format=0, m_Type=20, m_3D=False, m_UseHardware=False, m_Stream=0, m_AudioData=wav)
        source["lossless_pcm"] = proof
        source["decoder"] = fingerprint(command)
    else:
        original, = [o for o in UnityPy.load(load_source(source)).objects
                     if o.type.name == "AudioClip" and o.path_id == source["path_id"]
                     and o.read().m_Name == source["object"]]
        src = original.read_typetree()
        # PS3 FSB/Android codecs must not be mislabeled lossless PC originals.
        if int(original.platform) != 7:
            raise ValueError("original audio found but PC codec compatibility unverified")
    header, _old, raw = unpack_pc(template.read_bytes())
    env = UnityPy.load(str(template))
    target, = [o for o in env.objects if o.type.name == "AudioClip"]
    container, = [o for o in env.objects if o.type.name == "AssetBundle"]
    tree = target.read_typetree()
    for key in tree.keys() & src.keys():
        tree[key] = deepcopy(src[key])
    tree["m_Name"] = logical
    bundle = container.read_typetree()
    _key, entry = bundle["m_Container"][0]
    bundle["m_Container"] = [(logical.lower(), entry)]
    node = repack_serialized(raw, target.assets_file,
        {target.path_id: target.save_typetree(tree), container.path_id: container.save_typetree(bundle)})
    return pack_pc(header, "CustomAssetBundle-" + request_hash(logical + sha(node)), node), sha(bytes(src["m_AudioData"]))


def choose_image(records: list[dict]) -> tuple[object | None, dict | None, list[dict]]:
    errors = []
    for rec in sorted(records, key=lambda r: (r["kind"] != "raster", r["path"])):
        try:
            image = image_from_source(rec)
            if image.getchannel("A").getbbox() is None or all(a == b for a, b in image.convert("RGB").getextrema()):
                raise ValueError("original candidate is transparent/flat")
            return image, rec, errors
        except Exception as exc:
            errors.append(dict(path=rec["path"], error=str(exc)[:250]))
    return None, None, errors


def summarize(rows: list[dict], pools: dict) -> dict:
    by_key = {(r["category"], r["logical"]): r for r in rows}
    summary = {cat: dict(Counter(r["status"] for r in rows if r["category"] == cat)) for cat in sorted(CATEGORIES)}
    summary["pools"] = {pool: dict(slots=len(slots), **dict(Counter(
        by_key[("gacha_chara", s["logical"])]["status"] for s in slots))) for pool, slots in pools.items()}
    return summary


def verify_manifest(path: Path, *, containers: bool = True) -> dict:
    manifest = read_json(path)
    if manifest.get("schema_version") != 1 or manifest.get("reversible") is not True:
        raise ValueError("invalid manifest schema/reversibility")
    root, seen = path.resolve().parent, set()
    for row in manifest["files"]:
        rel = row["relative"]
        part = PurePosixPath(rel)
        if part.is_absolute() or ".." in part.parts or "\\" in rel or ":" in rel or rel in seen:
            raise ValueError("unsafe/duplicate output path")
        seen.add(rel)
        if (rel != relative_asset(row["category"], row["logical"])
                or row["request_hash"] != request_hash(request_name(row["category"], row["logical"]))):
            raise ValueError("incorrect request path/hash")
        if row["provenance"] not in {"repacked_original", "visual_fallback", "audio_fallback"} or row.get("reversible") is not True:
            raise ValueError("invalid provenance")
        if row["provenance"] == "audio_fallback" and not row.get("source_bundle"):
            raise ValueError("audio fallback requires source bundle")
        if row["provenance"] == "visual_fallback" and not any(
                s.get("provenance") == "visual_fallback" and s.get("label") == "COMPAT"
                for s in row["object_sources"].values()):
            raise ValueError("visual fallback requires explicit visible label evidence")
        output = root / rel
        if not inside(output, root):
            raise ValueError("output escaped review directory")
        data = output.read_bytes()
        if len(data) != row["bytes"] or sha(data) != row["sha256"]:
            raise ValueError("output byte count/SHA256 mismatch: " + rel)
        if containers:
            checked = inspect_bundle(data, row["required"])
            if checked != row["verification"]:
                raise ValueError("container verification differs: " + rel)
            if row["category"] == "gacha_chara":
                auxiliary = inspect_bundle(data, [row["logical"] + "_1_01"])
                avatar, = auxiliary["objects"]
                if (auxiliary != row["auxiliary_verification"]
                        or [avatar["width"], avatar["height"]] != row["avatar_size"]):
                    raise ValueError("avatar dimensions/verification differ: " + rel)
            for obj in checked["objects"]:
                original = row["object_sources"][obj["name"]]
                if original["provenance"] != "visual_fallback":
                    key = "audio_sha256" if obj["kind"] == "AudioClip" else "pixel_sha256"
                    if obj[key] != original[key]:
                        raise ValueError("lossless original evidence differs")
                    if original["source"].get("lossless_pcm") and obj.get("pcm") != original["source"]["lossless_pcm"]:
                        raise ValueError("original decoded PCM differs")
    if manifest["summary"] != summarize(manifest["targets"], manifest["pools"]):
        raise ValueError("manifest summary differs")
    expected = {r["relative"] for r in manifest["files"]}
    produced = {(r["category"], r["logical"]): r for r in manifest["files"]}
    if len(produced) != len(manifest["files"]):
        raise ValueError("duplicate logical output")
    for target in manifest["targets"]:
        row = produced.pop((target["category"], target["logical"]), None)
        if target["status"] in {"existing_valid", "unresolved"}:
            if row is not None:
                raise ValueError("unexpected output for skipped/existing target")
        elif row is None or row["provenance"] != target["status"]:
            raise ValueError("target/output provenance mismatch")
    if produced:
        raise ValueError("output has no planned target")
    actual = {p.relative_to(root).as_posix() for p in (root / "bundles").rglob("*.unity3d")}
    if expected != actual:
        raise ValueError("unlisted or missing output bundle")
    return dict(files=len(seen), verified=True, container_checks=containers)


def build(args) -> dict:
    cfg = load_config(args.config)
    categories = set(args.category or CATEGORIES) - set(args.disable_category)
    planned, pools = targets(args.tables, cfg, categories)
    protected = [args.tables, args.bundles, *args.source_root, *args.survey_root]
    if args.inventory:
        protected.extend(Path(r["path"]) for r in read_json(args.inventory)["inventory"]["roots"])
    if args.bundles.parent.name == "pc" and args.bundles.parent.parent.name == "assets":
        protected.append(args.bundles.parent.parent.parent)
    validate_output(args.output, protected)
    if not args.original_only and any(r["category"] != "battle_bgm" for r in planned) and not args.font:
        raise ValueError("--font with CJK glyphs required for named COMPAT fallbacks")
    args.output.mkdir(parents=True, exist_ok=True)
    wanted = {n for row in planned for n in row["required"]} | set(cfg["bgm"].values())
    wanted |= {alias for n in list(wanted) if (alias := source_alias(n))}
    if args.inventory:
        cache = read_json(args.inventory)
        if not wanted <= set(cache["wanted"]):
            raise ValueError("inventory does not cover the selected target names")
        sources, inventory = cache["sources"], cache["inventory"]
    else:
        sources, inventory = scan_sources(args.source_root, args.survey_root, wanted, cfg["original_ost"])
    (args.output / "source-inventory.json").write_text(json.dumps(
        dict(wanted=sorted(wanted), sources=sources, inventory=inventory),
        ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest = dict(schema_version=1, reversible=True, mounted=False, original_only=args.original_only,
        categories=sorted(categories), config=fingerprint(args.config), table_inputs=[],
        source_inventory=inventory, pools=pools, targets=[], files=[], native_player_verified=False,
        audio_scope=AUDIO_SCOPE)
    for file in sorted(args.tables.glob("*.json")):
        if file.stem in {*cfg["pools"], "character", "item01", "item01Message", "raidBoss", "monsterMessage", "onoff_table", "music"}:
            manifest["table_inputs"].append(fingerprint(file))
    template_chara = next(iter(sorted((args.bundles / "chara").glob("*.unity3d"))), None)
    template_raid = template_chara
    # Prefer a single-texture PC template, preserving the raid lookup suffix.
    import UnityPy
    for candidate in sorted((args.bundles / "cch").glob("*.unity3d")):
        if sum(o.type.name == "Texture2D" for o in UnityPy.load(str(candidate)).objects) == 1:
            template_raid = candidate
            break
    audio_template = args.bundles / "bgm" / (request_hash("mm_02") + ".unity3d")
    manifest["templates"] = [fingerprint(p) for p in {template_chara, template_raid, audio_template} if p and p.exists()]
    for target in planned:
        target = deepcopy(target)
        existing = args.bundles / Path(relative_asset(target["category"], target["logical"])).relative_to("bundles")
        if existing.exists():
            try:
                target.update(status="existing_valid", existing=dict(fingerprint(existing),
                    verification=inspect_bundle(existing.read_bytes(), target["required"])))
                manifest["targets"].append(target)
                continue
            except Exception as exc:
                target["existing_invalid"] = str(exc)
        object_sources, errors, data = {}, [], None
        if target["category"] == "battle_bgm":
            logical = target["logical"]
            originals = sorted([r for r in sources.get(logical, []) if r["kind"] in {"AudioClip", "OriginalOST"}],
                               key=lambda r: r["kind"] != "AudioClip")
            candidates = originals
            provenance = "repacked_original"
            if not candidates and not args.original_only:
                fallback = target["audio_fallback"]
                fallback_path = args.bundles / "bgm" / (request_hash(fallback) + ".unity3d")
                fallback_blob = fallback_path.read_bytes()
                clip, = [o for o in UnityPy.load(fallback_blob).objects if o.type.name == "AudioClip" and o.read().m_Name == fallback]
                candidates = [dict(fingerprint(fallback_path), payload_sha256=sha(fallback_blob),
                    path_id=clip.path_id, object=fallback, kind="AudioClip")]
                provenance = "audio_fallback"
            for rec in candidates:
                try:
                    if rec["kind"] == "OriginalOST":
                        music = json.loads(re.sub(r",(\s*[}\]])", r"\1", (args.tables / "music.json").read_text(encoding="utf-8-sig")))["music"]
                        if music[rec["music_key"]]["fileName"] != logical:
                            raise ValueError("original OST/music table mapping differs")
                    data, audio_sha = build_audio_bundle(rec, audio_template, logical, args.ffmpeg)
                    object_sources[logical] = dict(source=rec, audio_sha256=audio_sha, provenance=provenance)
                    break
                except Exception as exc:
                    errors.append(dict(path=rec["path"], error=str(exc)))
            if candidates and data is None:
                # Found-but-unusable true audio is an explicit unresolved rescue, never silently replaced.
                target["unresolved_original_audio"] = True
        else:
            images, fallback_names = {}, []
            for name in target["required"]:
                image, rec, failed = choose_image(sources.get(name, []) + sources.get(source_alias(name), []))
                errors.extend(failed)
                if image is None:
                    fallback_names.append(name)
                    if args.original_only:
                        continue
                    image = fallback_image(target["name"], target["logical"], name[-5:], cfg, args.font)
                    object_sources[name] = dict(provenance="visual_fallback", label="COMPAT", display_name=target["name"])
                else:
                    object_sources[name] = dict(provenance="repacked_original", source=rec, pixel_sha256=sha(image.tobytes()),
                        namespace_alias=rec["object"] != name)
                images[name] = image
            provenance = "visual_fallback" if fallback_names else "repacked_original"
            target["missing_original_objects"] = fallback_names
            if not (args.original_only and fallback_names):
                template = template_chara if target["category"] == "gacha_chara" else template_raid
                if template is None:
                    raise ValueError("PC texture template unavailable")
                data = build_texture_bundle(template, target, images, cfg)
        target["candidate_errors"] = errors
        if data is None:
            target["status"] = "unresolved"
            target["object_sources"] = object_sources
        else:
            target["status"] = provenance
            rel = relative_asset(target["category"], target["logical"])
            row = dict(category=target["category"], logical=target["logical"], relative=rel,
                request_name=request_name(target["category"], target["logical"]),
                request_hash=request_hash(request_name(target["category"], target["logical"])),
                required=target["required"], provenance=provenance,
                reversible=True, bytes=len(data), sha256=sha(data), object_sources=object_sources,
                verification=inspect_bundle(data, target["required"]))
            if target["category"] == "gacha_chara":
                row["avatar_size"] = cfg["fallback_sizes"]["_1_01"]
                row["auxiliary_verification"] = inspect_bundle(data, [target["logical"] + "_1_01"])
                row["auxiliary_texture_policy"] = "Template _1_01 avatar is center-cropped and LANCZOS-resized from the required portrait to configured dimensions; original claims cover only required objects"
            if target["category"] == "battle_bgm":
                row["source_bundle"] = object_sources[target["logical"]]["source"]
            output = args.output / rel
            output.parent.mkdir(parents=True, exist_ok=True)
            with output.open("xb") as stream:
                stream.write(data)
            manifest["files"].append(row)
        manifest["targets"].append(target)
    manifest["summary"] = summarize(manifest["targets"], pools)
    path = args.output / MANIFEST
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return dict(summary=manifest["summary"], unresolved=sum(r["status"] == "unresolved"
        for r in manifest["targets"]), verification=verify_manifest(path))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, default=CONFIG)
    ap.add_argument("--tables", type=Path)
    ap.add_argument("--bundles", type=Path)
    ap.add_argument("--source-root", action="append", type=Path, default=[])
    ap.add_argument("--survey-root", action="append", type=Path, default=[])
    ap.add_argument("--font", type=Path)
    ap.add_argument("--ffmpeg", type=Path, help="Optional local decoder for lossless original OST APE -> PCM WAV")
    ap.add_argument("--inventory", type=Path, help="Reuse a prior read-only source inventory; selected inputs are fingerprint-checked")
    ap.add_argument("--output", type=Path)
    ap.add_argument("--category", choices=sorted(CATEGORIES), action="append")
    ap.add_argument("--disable-category", choices=sorted(CATEGORIES), action="append", default=[])
    ap.add_argument("--original-only", action="store_true")
    ap.add_argument("--verify-manifest", type=Path)
    args = ap.parse_args(argv)
    try:
        if args.verify_manifest:
            result = verify_manifest(args.verify_manifest)
        else:
            if not args.tables or not args.bundles or not args.output:
                ap.error("build requires --tables, --bundles and --output")
            result = build(args)
    except (ValueError, OSError, ImportError, KeyError, TypeError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(json.dumps(result, ensure_ascii=False))
    if not args.verify_manifest and result["unresolved"] and not args.original_only:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
