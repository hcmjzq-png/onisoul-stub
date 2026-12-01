"""Install absent COMPAT bundles or roll back only files owned by the receipt."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re

from tools.build_equip_bundles import MANIFEST, ROOT, overlap, protected_path, verify
from tools.build_gacha_skillplates import sha
from tools.manage_skillplates_v2 import receipt_write

RECEIPT = "equip-compat-receipt.json"


def install(delivery: Path, target: Path, receipt_dir: Path, expected: Path,
            protected_roots: list[Path] | None = None) -> dict:
    delivery = delivery.resolve(strict=True)
    target = target.resolve(strict=True)
    receipt_dir = receipt_dir.resolve()
    roots = [target, *(root.resolve(strict=True) for root in (protected_roots or []))]
    if any(not root.is_dir() for root in roots):
        raise ValueError("installation needs existing PC asset roots")
    if (receipt_dir.exists() or overlap(delivery, target) or overlap(target, ROOT)
            or any(overlap(receipt_dir, root) for root in [delivery, ROOT, *roots])):
        raise ValueError("use disjoint delivery, target and new external receipt directories")
    manifest = verify(delivery, expected)
    files = [dict(path=row["path"], sha256=row["sha256"]) for row in manifest["packages"]]
    for row in files:
        if any(os.path.lexists(protected_path(root, row["path"])) for root in roots):
            raise FileExistsError("preserving occupied bundle: " + row["path"])
    for row in manifest["preserved"]:
        if not any(protected_path(root, row["path"]).is_file() for root in roots):
            raise FileNotFoundError("reviewed inventory entry is missing: " + row["path"])

    receipt_dir.mkdir(parents=True)
    receipt = receipt_dir / RECEIPT
    state = dict(schema=1, target=str(target), status="installing", files=files,
                 manifest_sha256=sha((delivery / MANIFEST).read_bytes()))
    # Stage and fsync before publishing anything. The receipt retains the hard
    # link's identity so rollback can distinguish even a byte-identical replacement.
    for row in files:
        src = protected_path(delivery, row["path"])
        staged = protected_path(receipt_dir, row["path"])
        data = src.read_bytes()
        if sha(data) != row["sha256"]:
            raise ValueError("delivery changed during installation: " + row["path"])
        staged.parent.mkdir(parents=True, exist_ok=True)
        with staged.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
    receipt_write(receipt, state)
    try:
        for row in files:
            path = protected_path(target, row["path"])
            path.parent.mkdir(parents=True, exist_ok=True)
            staged = protected_path(receipt_dir, row["path"])
            os.link(staged, path)  # atomic creation with no overwrite, even on a race
        state["status"] = "installed"
        receipt_write(receipt, state)
    except BaseException:
        remove_owned(target, receipt_dir, files, preserve_foreign=True)
        state["status"] = "rolled_back"
        receipt_write(receipt, state)
        raise
    return dict(status="installed", files=len(files))


def remove_owned(target: Path, receipt_dir: Path, rows: list[dict], *, preserve_foreign: bool = False) -> int:
    owned = []
    for row in rows:
        path = protected_path(target, row["path"])
        staged = protected_path(receipt_dir, row["path"])
        if not os.path.lexists(path):
            continue
        owned_link = path.is_file() and staged.is_file() and path.samefile(staged)
        if preserve_foreign and not owned_link:
            continue
        if not owned_link or sha(path.read_bytes()) != row["sha256"]:
            raise ValueError("refusing rollback of changed or unowned bundle: " + row["path"])
        owned.append(path)
    for path in reversed(owned):
        path.unlink()
    return len(owned)


def rollback(receipt_dir: Path) -> dict:
    receipt_dir = receipt_dir.resolve(strict=True)
    receipt = receipt_dir / RECEIPT
    state = json.loads(receipt.read_bytes())
    target = Path(state["target"]).resolve(strict=True)
    if (state["schema"] != 1 or state["status"] not in ("installing", "installed", "rolled_back")
            or overlap(target, receipt_dir)):
        raise ValueError("invalid equipment receipt")
    seen = set()
    for row in state["files"]:
        protected_path(target, row["path"])
        if row["path"] in seen or not re.fullmatch("[a-f0-9]{64}", row["sha256"]):
            raise ValueError("invalid or duplicate equipment receipt row")
        seen.add(row["path"])
    if state["status"] == "rolled_back":
        return dict(status="rolled_back", files=0)
    count = remove_owned(target, receipt_dir, state["files"])
    state["status"] = "rolled_back"
    receipt_write(receipt, state)
    return dict(status="rolled_back", files=count)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    add = commands.add_parser("install")
    for arg in ("delivery", "target", "receipt-dir", "expected"):
        add.add_argument("--" + arg, type=Path, required=True)
    add.add_argument("--protected-root", type=Path, action="append")
    commands.add_parser("rollback").add_argument("--receipt-dir", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "install":
        result = install(args.delivery, args.target, args.receipt_dir, args.expected, args.protected_root)
    else:
        result = rollback(args.receipt_dir)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
