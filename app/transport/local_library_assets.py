"""Explicit local catalogue release, independent of experimental quest handlers."""
from __future__ import annotations

from dataclasses import dataclass
import json
import math
from pathlib import Path
import re

from app import environment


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
            if relative in self.published:
                return relative
        return None

    def register_revisions(self, registry) -> None:
        require_local()
        previous = registry._handlers["common/getRevisions"]
        registry.register("common/getRevisions", lambda params, session: {
            **previous(params, session), "table": self.table_revision, "root": self.root_revision})
