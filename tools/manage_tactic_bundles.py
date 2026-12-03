"""Install verified COMPAT tactic cards create-only, or remove owned copies."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
from typing import Iterator

from tools.build_tactic_bundles import digest, entries, occupied, verify_delivery


STATE = ".onisoul-tactic-compat"
HASH = re.compile(r"[0-9a-f]{64}")
FILENAME = re.compile(r"[0-9a-f]{32}\.unity3d")


def ordinary(path: Path, file_type: int) -> bool:
    info = path.lstat()
    return (stat.S_IFMT(info.st_mode) == file_type
            and not getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def directory(path: Path) -> None:
    path.mkdir(exist_ok=True)
    if not ordinary(path, stat.S_IFDIR):
        raise ValueError(f"expected real directory: {path.name}")


@contextmanager
def locked(root: Path) -> Iterator[None]:
    lock = root / "lock"
    if occupied(lock) and not ordinary(lock, stat.S_IFREG):
        raise ValueError("invalid COMPAT lock")
    with lock.open("ab") as stream:
        if os.name == "nt":
            import msvcrt
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield  # The OS releases the lock on close, including on process failure.


def publish(path: Path, data: bytes) -> None:
    """Publish complete bytes atomically without replacing a directory entry."""
    with NamedTemporaryFile(dir=path.parent, prefix=".tmp-", delete=False) as stream:
        temp = Path(stream.name)
    try:
        with temp.open("wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temp, path)
    finally:
        temp.unlink()


def receipt_payload(files: dict[str, str]) -> bytes:
    if not files or any(not FILENAME.fullmatch(name) or not HASH.fullmatch(sha)
                        for name, sha in files.items()):
        raise ValueError("invalid COMPAT ownership receipt")
    return json.dumps({"provenance": "COMPAT", "files": files}, sort_keys=True).encode("utf-8") + b"\n"


def matches(path: Path, sha: str) -> bool:
    return ordinary(path, stat.S_IFREG) and digest(path.read_bytes()) == sha


def owned(target: Path, backing: Path) -> bool:
    return (occupied(target) and occupied(backing) and ordinary(target, stat.S_IFREG)
            and ordinary(backing, stat.S_IFREG) and target.samefile(backing))


def install(delivery: Path, bundle_root: Path, cache_root: Path) -> dict:
    files = verify_delivery(delivery)
    payload = receipt_payload(files)
    receipt = digest(payload)
    bundle_root = bundle_root.resolve(strict=True)
    cache_root = cache_root.resolve()
    if not bundle_root.is_dir() or (occupied(cache_root) and not cache_root.is_dir()):
        raise ValueError("bundle root must exist and both roots must be directories")
    if bundle_root.is_relative_to(delivery.resolve()):
        raise ValueError("installation root points into the delivery")
    state = bundle_root / STATE
    directory(state)
    added, already_installed, preserved = [], [], []
    with locked(state):
        card_dir = bundle_root / "card"
        directory(card_dir)
        storage = state / receipt
        directory(storage)
        record = storage / "receipt.json"
        if not occupied(record):
            publish(record, payload)
        if not matches(record, receipt):
            raise ValueError("COMPAT ownership receipt was changed")
        try:
            for name, sha in sorted(files.items()):
                target, backing = card_dir / name, storage / name
                if owned(target, backing) and matches(backing, sha):
                    already_installed.append(name)
                    continue
                if any(occupied(p) for root in (bundle_root, cache_root) for p in entries(root, name)):
                    preserved.append(name)
                    continue
                if not occupied(backing):
                    data = (delivery / "bundles" / "card" / name).read_bytes()
                    if digest(data) != sha:
                        raise ValueError(f"COMPAT delivery changed during install: {name}")
                    publish(backing, data)
                if not matches(backing, sha):
                    raise ValueError(f"COMPAT backing file was changed: {name}")
                try:
                    os.link(backing, target)
                except FileExistsError:
                    preserved.append(name)
                else:
                    added.append(name)
        except BaseException:
            for name in reversed(added):
                if owned(card_dir / name, storage / name) and matches(storage / name, files[name]):
                    (card_dir / name).unlink()
            raise
    return {"receipt": receipt, "added": len(added), "already_installed": len(already_installed),
            "preserved": preserved}


def rollback(bundle_root: Path, receipt: str) -> dict:
    if not HASH.fullmatch(receipt):
        raise ValueError("invalid COMPAT receipt ID")
    bundle_root = bundle_root.resolve(strict=True)
    state = bundle_root / STATE
    if not ordinary(state, stat.S_IFDIR):
        raise ValueError("invalid COMPAT ownership directory")
    removed, changed = 0, []
    with locked(state):
        storage, card_dir = state / receipt, bundle_root / "card"
        if not ordinary(storage, stat.S_IFDIR) or not ordinary(card_dir, stat.S_IFDIR):
            raise ValueError("invalid COMPAT receipt or card directory")
        record = storage / "receipt.json"
        if not matches(record, receipt):
            raise ValueError("COMPAT ownership receipt was changed")
        payload = record.read_bytes()
        files = json.loads(payload)["files"]
        if digest(payload) != receipt or payload != receipt_payload(files):
            raise ValueError("invalid COMPAT receipt contents")
        for name, sha in sorted(files.items()):
            target, backing = card_dir / name, storage / name
            if owned(target, backing):
                if not matches(backing, sha):
                    changed.append(name)
                    continue
                target.unlink()
                removed += 1
            if occupied(backing) and matches(backing, sha):
                backing.unlink()
    return {"receipt": receipt, "removed": removed, "modified_owned_files": changed}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("install")
    add.add_argument("delivery", type=Path)
    add.add_argument("--cache-root", type=Path, required=True)
    remove = commands.add_parser("rollback")
    remove.add_argument("--receipt", required=True)
    for cmd in (add, remove):
        cmd.add_argument("--bundle-root", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "install":
        result = install(args.delivery, args.bundle_root, args.cache_root)
    else:
        result = rollback(args.bundle_root, args.receipt)
    print(json.dumps(result, sort_keys=True))
    if result.get("modified_owned_files"):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
