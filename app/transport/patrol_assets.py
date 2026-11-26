"""Local-only native story overlay; original assets remain on disk untouched."""
from app import environment
from pathlib import Path


def resolve(files, parts):
    if environment.identity().get("environment") != "local-test":
        return None
    stage = files.bundle_dir.parent / "patrol-first-two"
    if not (stage / "active.json").is_file():
        return None
    if parts == ["client", "app.unity3d"]:
        return files._file(stage, Path("app.unity3d"), cache_control="no-store")
    if (len(parts) == 6 and parts[:3] == ["client", "pc", "jp"]
            and parts[3] in {"assets", "assets2"} and parts[4] in {"stq", "cch", "qbg"}):
        return files._file(stage, Path(*parts[4:]), cache_control="no-store")
    return None
