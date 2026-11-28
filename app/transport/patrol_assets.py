"""Local-only native story overlay; original assets remain on disk untouched."""
from app import environment
from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re
import stat


def _allowed_file(relative):
    return isinstance(relative, str) and (relative == "app.unity3d" or
        re.fullmatch(r"(?:stq|cch|bgm)/[0-9a-f]{32}\.unity3d", relative) is not None or
        relative == "scene/4313f662f5b84d1790d4e7f1836b45ad.unity3d")


@lru_cache(maxsize=8)
def _load_manifest(path, mtime_ns, size):
    """Parse once per manifest revision; never cache a file's existence here."""
    try:
        manifest = json.loads(path.read_bytes())
        current = path.stat()
        if (current.st_mtime_ns, current.st_size) != (mtime_ns, size):
            return None
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict) or manifest.get("schema") != "story-presentation-delivery-v1" or manifest.get("issues") != []:
        return None
    records = manifest.get("files")
    if not isinstance(records, list) or not records:
        return None
    checked = []
    for row in records:
        if (not isinstance(row, dict) or not _allowed_file(row.get("file")) or
                type(row.get("bytes")) is not int or row["bytes"] <= 0 or
                not isinstance(row.get("sha256"), str) or not re.fullmatch(r"[0-9a-f]{64}", row["sha256"])):
            return None
        checked.append((row["file"], row["bytes"], row["sha256"]))
    names = [row[0] for row in checked]
    disabled = manifest.get("disabled_categories", [])
    if (len(names) != len(set(names)) or "app.unity3d" not in names or
            not isinstance(disabled, list) or not all(isinstance(c, str) for c in disabled) or
            "app.unity3d" in disabled):
        return None
    # App is the dependency shared by every new script/asset in this overlay.
    checked.sort(key=lambda row: row[0] != "app.unity3d")
    return tuple(checked), frozenset(disabled)


@lru_cache(maxsize=512)
def _file_matches(path, mtime_ns, size, ctime_ns, expected_sha256, inode=0):
    try:
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == expected_sha256
    except OSError:
        return False


def _metadata(info):
    return (info.st_mtime_ns, info.st_ctime_ns, info.st_size, info.st_ino,
            info.st_mode, getattr(info, "st_file_attributes", 0))


@lru_cache(maxsize=8)
def _path_index(root, records):
    """Lexical allowlisted children, built once per manifest revision."""
    files = {name: (root / name, size, digest) for name, size, digest in records}
    parents = tuple(sorted({target.parent for target, _, _ in files.values()}))
    return files, parents


@lru_cache(maxsize=512)
def _inside(root, path, metadata):
    # Resolve only changed directories/reparse points, not every ordinary file.
    return path.resolve().is_relative_to(root)


def _is_link(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & 0x400)


def presentation_file(stage, relative):
    """Enable the complete verified set together; missing/corrupt app disables all."""
    if not _allowed_file(relative):
        return None
    root = (stage / "presentation").resolve()
    path = root / "presentation-manifest.json"
    try:
        info = path.stat()
        loaded = _load_manifest(path, info.st_mtime_ns, info.st_size)
        if loaded is None:
            return None
        records, disabled = loaded
        index, parents = _path_index(root, records)
        # Keep the complete delivery gate on EVERY request. Check ancestors before
        # opening children; changed junctions/symlinks cannot bypass containment.
        for parent in parents:
            info = parent.lstat()
            if not _inside(root, parent, _metadata(info)):
                return None
        for target, expected_size, digest in index.values():
            info = target.lstat()
            if _is_link(info):
                if not _inside(root, target, _metadata(info)):
                    return None
                info = target.stat()
            if (not stat.S_ISREG(info.st_mode) or info.st_size != expected_size or
                    not _file_matches(target, info.st_mtime_ns, info.st_size, info.st_ctime_ns, digest, info.st_ino)):
                return None
    except OSError:
        return None
    if relative.split("/")[0] not in disabled and relative in index:
        return root, Path(relative)
    return None


def resolve(files, parts, *, asset_cache="no-store"):
    if environment.identity().get("environment") != "local-test":
        return None
    stage = files.bundle_dir.parent / "patrol-first-two"
    if not (stage / "active.json").is_file():
        return None
    if parts == ["client", "app.unity3d"]:
        candidate = presentation_file(stage, "app.unity3d")
        if candidate:
            result = files._file(*candidate, cache_control="no-store")
            if result is not None:
                return result
        return files._file(stage, Path("app.unity3d"), cache_control="no-store")
    if (len(parts) == 6 and parts[:3] == ["client", "pc", "jp"]
            and parts[3] in {"assets", "assets2"}):
        candidate = presentation_file(stage, "/".join(parts[4:]))
        if candidate:
            result = files._file(*candidate, cache_control=asset_cache)
            if result is not None:
                return result
        if parts[4] in {"stq", "cch", "qbg"}:
            return files._file(stage, Path(*parts[4:]), cache_control=asset_cache)
    return None
