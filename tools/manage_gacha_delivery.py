"""Explicit operator install/rollback of one audited offline gacha delivery.

This is never called by the builder. Uses create-only generated plates, guarded
scene replacement, and hash-checked rollback; preserves existing original plates.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_gacha_skillplates import MANIFEST, sha, validate_delivery
from tools.verify_gacha_scene import scene_record, verify_delivery
from tools.skillplate_calligraphy import protect_original


def target_path(root: Path, relative: str) -> Path:
    protect_original(relative)
    parts = PurePosixPath(relative)
    if parts.is_absolute() or ".." in parts.parts or "\\" in relative or ":" in relative:
        raise ValueError("unsafe delivery path")
    path = root.joinpath(*parts.parts)
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError("delivery escapes target")
    return path


def write_receipt(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2)+"\n", "utf-8")
    temporary.replace(path)


def publish(path: Path, blob: bytes, replace: bool) -> None:
    protect_original(str(path))
    temporary = path.with_name(path.name+".gacha-new")
    with temporary.open("xb") as stream:
        stream.write(blob)
        stream.flush()
        os.fsync(stream.fileno())
    if replace:
        temporary.replace(path)
    else:
        # Same-filesystem hard link is atomic and fails if the plate now exists.
        os.link(temporary, path)
        temporary.unlink()


def install(delivery: Path, target: Path, receipt: Path) -> dict:
    manifest = json.loads((delivery / MANIFEST).read_text("utf-8"))
    scene = scene_record(manifest)
    validate_delivery(delivery)
    verify_delivery(delivery)
    if receipt.exists() or receipt.parent.exists():
        raise ValueError("installation receipt directory must be new")
    for protected in (delivery, target):
        if receipt.parent.resolve().is_relative_to(protected.resolve()) or protected.resolve().is_relative_to(receipt.parent.resolve()):
            raise ValueError("receipt must be outside delivery and target")
    rows = [r for r in manifest["skillplates"] if r["install"]] + [scene]
    state = dict(schema_version=1, target=str(target.resolve()), status="installing", files=[])
    # Preflight every path and original before any target write.
    for index, row in enumerate(rows):
        path = target_path(target, row["path"])
        previous = row.get("previous_sha256")
        if previous:
            if not path.is_file() or sha(path.read_bytes()) != previous:
                raise ValueError("scene differs from audited baseline: " + row["path"])
        elif path.exists():
            raise ValueError("refusing to overwrite existing plate: " + row["path"])
        state["files"].append(dict(path=row["path"], sha256=row["sha256"], previous_sha256=previous,
                                   backup=f"backup-{index}.unity3d" if previous else None, installed=False))
    receipt.parent.mkdir(parents=True)
    for row in state["files"]:
        if row["backup"]:
            shutil.copyfile(target_path(target, row["path"]), receipt.parent / row["backup"])
    write_receipt(receipt, state)
    for row in state["files"]:
        path = target_path(target, row["path"])
        path.parent.mkdir(parents=True, exist_ok=True)
        blob = (delivery / row["path"]).read_bytes()
        if sha(blob) != row["sha256"]:
            raise ValueError("delivery changed during installation")
        # Persist intent before writing, so interrupted installation is recoverable.
        row["installed"] = True
        write_receipt(receipt, state)
        if row["previous_sha256"]:
            if sha(path.read_bytes()) != row["previous_sha256"]:
                raise ValueError("scene changed during installation")
            publish(path, blob, replace=True)
        else:
            publish(path, blob, replace=False)
    state["status"] = "installed"
    write_receipt(receipt, state)
    return dict(status="installed", files=len(rows))


def rollback(receipt: Path) -> dict:
    state = json.loads(receipt.read_text("utf-8"))
    if state["status"] == "rolled_back":
        return dict(status="rolled_back", files=0)
    target = Path(state["target"])
    rows = [r for r in state["files"] if r["installed"]]
    for row in rows:
        path = target_path(target, row["path"])
        if not path.exists() and row["previous_sha256"] is None:
            continue
        if not path.is_file() or sha(path.read_bytes()) not in {row["sha256"], row["previous_sha256"]}:
            raise ValueError("refusing rollback of a subsequently changed file: " + row["path"])
        if row["backup"] and sha((receipt.parent / row["backup"]).read_bytes()) != row["previous_sha256"]:
            raise ValueError("backup changed")
        temporary = path.with_name(path.name+".gacha-new")
        if temporary.exists() and sha(temporary.read_bytes()) != row["sha256"]:
            raise ValueError("interrupted temporary file differs; inspect before rollback")
    for row in reversed(rows):
        path = target_path(target, row["path"])
        temporary = path.with_name(path.name+".gacha-new")
        if temporary.exists():
            temporary.unlink()
        if row["backup"]:
            publish(path, (receipt.parent / row["backup"]).read_bytes(), replace=True)
        elif path.exists():
            path.unlink()
        row["installed"] = False
        write_receipt(receipt, state)
    state["status"] = "rolled_back"
    write_receipt(receipt, state)
    return dict(status="rolled_back", files=len(rows))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    install_parser = sub.add_parser("install")
    install_parser.add_argument("--delivery", type=Path, required=True)
    install_parser.add_argument("--target", type=Path, required=True, help="operator-selected PC asset root")
    install_parser.add_argument("--receipt", type=Path, required=True, help="new external directory/receipt.json")
    rollback_parser = sub.add_parser("rollback")
    rollback_parser.add_argument("--receipt", type=Path, required=True)
    args = parser.parse_args()
    result = install(args.delivery, args.target, args.receipt) if args.command == "install" else rollback(args.receipt)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
