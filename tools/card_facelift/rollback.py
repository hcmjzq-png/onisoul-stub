"""Standalone standard-library rollback, copied into the private backup directory."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
from tempfile import NamedTemporaryFile


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def under(root: Path, relative: str) -> Path:
    if (not isinstance(relative, str) or not relative or "\\" in relative or ":" in relative
            or PurePosixPath(relative).is_absolute() or any(p in ("", ".", "..") for p in relative.split("/"))):
        raise ValueError("unsafe rollback path")
    result = (root/relative).resolve()
    if not result.is_relative_to(root.resolve()):
        raise ValueError("rollback path escapes root")
    return result


def write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(content)
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def rollback(backup: Path) -> dict:
    backup = backup.resolve()
    state = json.loads((backup/"restore.json").read_text("utf-8"))
    if state["schema"] != "card-facelift-rollback-v1":
        raise ValueError("invalid rollback manifest")
    root = Path(state["runtime_root"]).resolve()
    if not (root/"server/app").is_dir() or backup.is_relative_to(root):
        raise ValueError("existing runtime and external backup required")
    assets = root/"assets/pc"
    table = "scene/" + hashlib.md5("tableAssets".encode("utf-16le")).hexdigest() + ".unity3d"
    plan = []
    seen = set()
    for row in state["files"]:
        name = row["file"]
        valid = r"local-library-captured-r\d+-\d{8}/(?:active\.json|chara/[a-f0-9]{32}\.unity3d|" + re.escape(table) + ")"
        if name in seen or not re.fullmatch(valid, name):
            raise ValueError("rollback allowlist differs")
        seen.add(name)
        target = under(assets, name)
        current = digest(target.read_bytes()) if target.is_file() else None
        # Already-restored files allow an interrupted rollback to resume.
        if current not in (row["applied_sha256"], row["before_sha256"]):
            raise ValueError("file changed after install; refusing to overwrite: "+name)
        saved = under(backup/"files", name) if row["existed"] else None
        if saved is not None and digest(saved.read_bytes()) != row["before_sha256"]:
            raise ValueError("backup digest differs")
        plan.append((target, saved, current != row["before_sha256"]))
    count = state.get("bundle_count", 19)
    table_replaced = state.get("table_replaced", False)
    if (type(count) is not int or count < 1 or type(table_replaced) is not bool
            or sum(path.parent.name == "chara" for path, _, _ in plan) != count
            or sum(path.name == "active.json" for path, _, _ in plan) != 1
            or sum(path.parent.name == "scene" for path, _, _ in plan) != table_replaced):
        raise ValueError("unexpected bundle or activation manifest count")
    for target, saved, changed in reversed(plan):
        if not changed:
            continue
        if saved is None:
            target.unlink(missing_ok=True)
        else:
            write(target, saved.read_bytes())
    return dict(restored=count, restart="Restart only the existing local stub and client.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup-dir", type=Path, required=True)
    print(json.dumps(rollback(parser.parse_args().backup_dir)))
