"""Explicit local catalogue release, independent of experimental quest handlers."""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
import math
from pathlib import Path
import re

from app import environment

_CHARACTER_BUNDLE = re.compile(r"(?:chara|cch)/[0-9a-f]{32}\.unity3d")


@lru_cache(maxsize=8)
def _character_publication(path: Path, mtime_ns: int, size: int, inode: int, ctime_ns: int) -> frozenset[str] | None:
    try:
        bundles = json.loads(path.read_text(encoding="utf-8-sig"))["bundles"]
    except (OSError, ValueError, KeyError, TypeError):
        return None
    if not isinstance(bundles, (dict, list)):
        return None
    return frozenset(name for name in bundles if isinstance(name, str) and _CHARACTER_BUNDLE.fullmatch(name))


def require_local() -> None:
    if environment.identity().get("environment") != "local-test":
        raise ValueError("catalogue/patrol overlays require the local test profile")


@dataclass(frozen=True)
class LibraryOverlay:
    directory: Path
    published: frozenset[str]
    table_revision: float
    root_revision: float

    @classmethod
    def load(cls, asset_root: Path, release: str) -> LibraryOverlay:
        require_local()
        match = re.fullmatch(r"local-library-captured-r(\d+)-\d{8}", release)
        if match is None:
            raise ValueError("invalid local catalogue release name")
        root = asset_root.resolve()
        directory = (root / release).resolve()
        if not directory.is_relative_to(root):
            raise ValueError("catalogue release escapes asset root")
        manifest = json.loads((directory / "active.json").read_text(encoding="utf-8-sig"))
        bundles = manifest["bundles"]
        if not isinstance(bundles, (dict, list)) or not bundles:
            raise ValueError("catalogue manifest requires published bundles")
        for relative in bundles:
            if not isinstance(relative, str) or not re.fullmatch(r"[A-Za-z0-9_-]+/[A-Za-z0-9_.-]+\.unity3d", relative):
                raise ValueError("invalid published catalogue path")
            path = (directory / relative).resolve()
            if not path.is_relative_to(directory) or not path.is_file():
                raise ValueError("stub has no assets: catalogue release is incomplete")
        revisions = [manifest[key] for key in ("tableRevision", "rootRevision")]
        if any(type(value) not in (int, float) or not math.isfinite(value) or value < 0 for value in revisions):
            raise ValueError("invalid catalogue revisions")
        # The installed r25 launcher used table=25/root=25 even though the
        # inherited event manifest says root=5. Keep that cache invalidation,
        # without registering its quest or battle handlers.
        return cls(directory, frozenset(bundles), float(revisions[0]),
                   max(float(revisions[1]), float(match[1])))

    def relative(self, parts: list[str]) -> str | None:
        if (len(parts) == 6 and parts[:3] == ["client", "pc", "jp"]
                and parts[3] in {"assets", "assets2"}):
            relative = "/".join(parts[4:])
            published = self.published
            # Artwork can be installed into the active release independently
            # of its table/root revision, including after a fallback was served.
            if _CHARACTER_BUNDLE.fullmatch(relative):
                manifest = self.directory / "active.json"
                try:
                    stat = manifest.stat()
                    current = _character_publication(
                        manifest, stat.st_mtime_ns, stat.st_size, stat.st_ino, stat.st_ctime_ns)
                    if current is not None:
                        published = current
                except OSError:
                    pass
            if relative in published:
                return relative
        return None

    def register_revisions(self, registry) -> None:
        require_local()
        previous = registry._handlers["common/getRevisions"]
        registry.register("common/getRevisions", lambda params, session: {
            **previous(params, session), "table": self.table_revision, "root": self.root_revision})
