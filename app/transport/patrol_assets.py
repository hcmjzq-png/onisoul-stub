"""Local-only native story overlay; original assets remain on disk untouched."""
from app import environment
from pathlib import Path
import json
import re


def presentation_file(stage, relative):
    """Removing the manifest withdraws the entire compatibility presentation."""
    root = stage / "presentation"
    try:
        manifest = json.loads((root / "presentation-manifest.json").read_bytes())
    except (OSError, ValueError):
        return None
    if not isinstance(manifest, dict) or manifest.get("schema") != "story-presentation-delivery-v1" or manifest.get("issues") != []:
        return None
    records = manifest.get("files")
    if not isinstance(records, list) or not all(isinstance(row, dict) for row in records):
        return None
    if relative.split("/")[0] in manifest.get("disabled_categories", []):
        return None
    if relative == "app.unity3d" or re.fullmatch(r"(?:stq|cch|bgm)/[0-9a-f]{32}\.unity3d", relative) or relative == "scene/4313f662f5b84d1790d4e7f1836b45ad.unity3d":
        if any(row.get("file") == relative for row in records):
            return root, Path(relative)
    return None


def resolve(files, parts):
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
            result = files._file(*candidate, cache_control="no-store")
            if result is not None:
                return result
        if parts[4] in {"stq", "cch", "qbg"}:
            return files._file(stage, Path(*parts[4:]), cache_control="no-store")
    return None
