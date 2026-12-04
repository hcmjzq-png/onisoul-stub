"""Local static fallback for known character grades and costume busts."""
from __future__ import annotations

from dataclasses import dataclass
from hashlib import sha256
import logging
import os
from pathlib import Path
import re
import tempfile
from threading import BoundedSemaphore, Lock
from typing import TYPE_CHECKING
from weakref import WeakValueDictionary

from app import paths
from app.assets.legacy_pc import request_file
from app.minijson import parse_json_document

if TYPE_CHECKING:
    from app.transport.static import StaticFiles, StaticResource

LOGGER = logging.getLogger(__name__)
VERSION = "v1"
_HASH = re.compile(r"[0-9a-f]{32}\.unity3d")
_CHARACTER = re.compile(r"chara[0-9]+_[0-9]{5}")
_LOCKS = WeakValueDictionary()
_LOCKS_GUARD = Lock()
# UnityWeb/LZMA expands before texture decoding. Bound concurrent cold builds.
_BUILD_SLOTS = BoundedSemaphore(2)


TABLE_SCENE = request_file("tableAssets")


def is_character_bundle(parts: list[str]) -> bool:
    return (len(parts) == 6 and parts[:3] == ["client", "pc", "jp"]
            and parts[3] in {"assets", "assets2"} and parts[4] in {"chara", "cch"}
            and _HASH.fullmatch(parts[5]) is not None)


def _stamp(path: Path) -> tuple[Path, int, int, int, int]:
    stat = path.stat()
    return path, stat.st_mtime_ns, stat.st_size, stat.st_ino, stat.st_ctime_ns


@dataclass(frozen=True)
class Target:
    kind: str
    prefix: str
    level: int

    @property
    def g1(self) -> str:
        return self.prefix + "_01"

    def costume(self, level: int) -> str:
        return f"cch{self.prefix[5:]}_{level:02d}"


def _reverse_index(path: Path) -> dict[tuple[str, str], Target]:
    if path.suffix == ".unity3d":
        import UnityPy

        asset = UnityPy.load(path.read_bytes()).container["character.json"].read()
        contents = bytes(asset.m_Script)
    else:
        contents = path.read_bytes()
    rows = parse_json_document(contents)["character"]
    prefixes = {row.get("images") for row in rows.values() if isinstance(row, dict)
                and isinstance(row.get("images"), str)}
    index = {}
    for prefix in sorted(prefixes):
        if not _CHARACTER.fullmatch(prefix) or prefix == "chara1_99999":
            continue
        for grade in range(2, 11):
            index["chara", request_file(f"{prefix}_{grade:02d}")] = Target("chara", prefix, grade)
        for costume in range(1, 6):
            target = Target("cch", prefix, costume)
            logical = target.costume(costume)
            for request in (logical + "_3_01", logical):
                index["cch", request_file(request)] = target
    return index


def _publish(path: Path, blob: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(blob)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class DynamicCharacterAssets:
    def __init__(self, files: StaticFiles) -> None:
        self.files = files
        self.root = files.bundle_dir.parent / "derived-character-bundles"
        self._index_lock = Lock()
        self._table_stamp = None
        self._index = {}

    def _table(self) -> Path | None:
        parts = ["client", "pc", "jp", "assets", "scene", TABLE_SCENE]
        _, published = self.files._library_bundle(parts, "no-store")
        if published is not None:
            return published.path
        extracted = Path(paths.TABLE_DIR) / "character.json"
        if extracted.is_file():
            return extracted
        bundled = self.files._bundle(parts)
        return bundled.path if bundled is not None else None

    def _target(self, kind: str, filename: str) -> Target | None:
        table = self._table()
        if table is None:
            return None
        signature = _stamp(table)
        with self._index_lock:
            if signature != self._table_stamp:
                try:
                    self._index = _reverse_index(table)
                except Exception as exc:
                    stage = "read" if isinstance(exc, OSError) else "decode_or_parse"
                    LOGGER.warning(
                        "character_index_unavailable stage=%s reason=%s table=%s; "
                        "character requests cannot be resolved until the table stamp changes",
                        stage, type(exc).__name__, table.name,
                    )
                    self._index = {}
                self._table_stamp = signature
            return self._index.get((kind, filename))

    def _costumes(self, target: Target) -> list[tuple[str, Path]]:
        candidates = []
        # Try the other URL form for the same costume, then nearest lower.
        # A higher original is usable if the character has no lower original.
        order = [*range(target.level, 0, -1), *range(target.level + 1, 6)]
        for level in order:
            logical = target.costume(level)
            for suffix in ("_3_01", ""):
                source, _ = self.files.character_source("cch", request_file(logical + suffix))
                if source is not None:
                    candidates.append((logical, source))
        return candidates

    def _build(self, target: Target, g1: Path, base: Path | None,
               costumes: list[tuple[str, Path]]) -> bytes:
        from app.assets.character_bundles import BUST, Source, derive_card, derive_portrait

        with _BUILD_SLOTS:
            if target.kind == "chara":
                return derive_card(g1.read_bytes(), target.g1, target.level,
                                   base.read_bytes() if base is not None else None)
            source = Source.read(g1.read_bytes())
            source.texture(target.g1, BUST)
            logical = target.costume(target.level)
            for name, path in costumes:
                try:
                    return derive_portrait(Source.read(path.read_bytes()), name, logical)
                except Exception:
                    LOGGER.warning("Skipping unreadable costume source %s", name, exc_info=True)
            return derive_portrait(source, target.g1, logical)

    def resolve(self, kind: str, filename: str) -> StaticResource | None:
        from app.transport.static import NO_STORE

        try:
            target = self._target(kind, filename)
            if target is None:
                return None
            with _LOCKS_GUARD:
                lock = _LOCKS.setdefault((self.root, kind, filename), Lock())
            with lock:
                g1, base = self.files.character_source("chara", request_file(target.g1))
                if g1 is None:
                    return None
                base = base if target.kind == "chara" and base != g1 else None
                costumes = self._costumes(target) if target.kind == "cch" else []
                sources = [g1, *(path for _, path in costumes)]
                if base is not None:
                    sources.append(base)
                stamps = [_stamp(path) for path in sources]
                fingerprint = sha256(repr(stamps).encode()).hexdigest()[:32]
                relative = Path(VERSION, kind, filename.removesuffix(".unity3d"), fingerprint + ".unity3d")
                path = self.root / relative
                if path.resolve() != path:
                    raise ValueError("derived cache path must stay in its dedicated directory")
                resource = self.files._file(self.root, relative, cache_control=NO_STORE)
                if resource is not None:
                    return resource
                blob = self._build(target, g1, base, costumes)
                if [_stamp(source) for source in sources] != stamps:
                    return None  # A concurrent publication changed the inputs; the next request can retry.
                _publish(path, blob)
                return self.files._file(self.root, relative, cache_control=NO_STORE)
        except Exception:
            LOGGER.warning("Unable to derive %s/%s", kind, filename, exc_info=True)
            return None
