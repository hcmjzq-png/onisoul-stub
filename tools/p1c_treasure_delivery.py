"""Create-only P1-C release installer and atomic directory rollback.

Publishes an independent release directory, never merges into existing bundles.
Mounting/deployment is a separate owner action. A rollback is one directory rename
after complete hash/drift preflight; it retains all files in the requested archive.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import uuid

MANIFEST = "p1c-manifest.json"
RECEIPT = "p1c-install-receipt.json"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def safe_file(root: Path, relative: str) -> Path:
    if not isinstance(relative, str) or "\\" in relative or ":" in relative:
        raise ValueError("unsafe relative path")
    path = PurePosixPath(relative)
    if not relative or path.is_absolute() or any(p in {"", ".", ".."} for p in relative.split("/")):
        raise ValueError("unsafe relative path")
    result = root.joinpath(*path.parts)
    if not result.resolve().is_relative_to(root.resolve()):
        raise ValueError("path escapes release")
    if any(p.is_symlink() or p.is_junction() for p in (result, *result.parents) if p != root.parent):
        raise ValueError("symlink/junction not allowed")
    return result


def mutation_path(path: Path) -> Path:
    if path.is_symlink() or path.is_junction():
        raise ValueError("symlink/junction destination")
    resolved = path.resolve()
    if any(p.casefold() == "onisoul-local" for p in resolved.parts):
        raise ValueError("runtime writes forbidden")
    if resolved == resolved.parent:
        raise ValueError("filesystem root forbidden")
    return resolved


def load_manifest(root: Path) -> dict:
    manifest = json.loads(safe_file(root, MANIFEST).read_bytes())
    if manifest.get("schema") != "p1c-local-treasures-v1" or not manifest.get("records"):
        raise ValueError("invalid/empty P1-C manifest")
    seen = set()
    for rec in manifest["records"]:
        category, logical = rec["category"], rec["logical"]
        if category not in {"chara", "item", "bgm"} or not re.fullmatch(r"[A-Za-z0-9_]+", logical):
            raise ValueError("invalid category/logical name")
        name = hashlib.md5(logical.encode("utf-16le")).hexdigest() + ".unity3d"
        if rec["file"] != f"bundles/{category}/{name}" or rec["file"].casefold() in seen:
            raise ValueError("duplicate or noncanonical target")
        if rec.get("preimage", "missing") is not None:
            raise ValueError("replacement is never permitted")
        if category == "bgm" and (logical in {"mm_14", "mm_15"}
                or rec["source"] != "repacked_original_client_mp3"):
            raise ValueError("reserved/unattributed music")
        if category != "bgm" and rec["source"] != "captured_original_pc":
            raise ValueError("unattributed captured media")
        if not re.fullmatch(r"[a-f0-9]{64}", rec["sha256"]) or rec["bytes"] <= 0:
            raise ValueError("invalid payload fingerprint")
        safe_file(root, rec["file"])
        seen.add(rec["file"].casefold())
    protected = set()
    for rec in manifest["protected_preimages"]:
        safe_file(root, rec["file"])
        if rec["file"].casefold() in seen | protected:
            raise ValueError("protected target overlaps payload or duplicate")
        protected.add(rec["file"].casefold())
    for name in manifest["evidence_sha256"]:
        safe_file(root, name)
        if name in {MANIFEST, RECEIPT} or name.startswith("bundles/"):
            raise ValueError("evidence overlaps payload/control files")
    return manifest


def check_hash(path: Path, digest: str, length: int | None = None) -> None:
    data = path.read_bytes()
    if sha(data) != digest or (length is not None and len(data) != length):
        raise ValueError("file drift: " + path.name)


def files(manifest: dict) -> dict[str, str]:
    return {**manifest["evidence_sha256"], **{r["file"]: r["sha256"] for r in manifest["records"]}}


def preflight(source: Path, baseline: Path, manifest: dict) -> None:
    for rec in manifest["records"]:
        check_hash(safe_file(source, rec["file"]), rec["sha256"], rec["bytes"])
        target = safe_file(baseline, rec["file"])
        if os.path.lexists(target):
            raise FileExistsError("refusing existing baseline target: " + rec["file"])
    for name, digest in manifest["evidence_sha256"].items():
        check_hash(safe_file(source, name), digest)
    for rec in manifest["protected_preimages"]:
        check_hash(safe_file(baseline, rec["file"]), rec["sha256"], rec["bytes"])


@contextmanager
def lock(destination: Path):
    path = destination.parent / ("." + destination.name + ".p1c-lock")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, str(os.getpid()).encode("ascii"))
        os.close(fd)
        yield
    finally:
        path.unlink()


def install(source: Path, baseline: Path, destination: Path) -> dict:
    destination = mutation_path(destination)
    source, baseline = source.resolve(), baseline.resolve()
    if (destination.is_relative_to(source) or source.is_relative_to(destination)
            or destination.is_relative_to(baseline) or baseline.is_relative_to(destination)):
        raise ValueError("release destination must be disjoint from source and baseline")
    if not destination.parent.is_dir():
        raise ValueError("release parent must already exist")
    manifest = load_manifest(source)
    with lock(destination):
        if os.path.lexists(destination):
            raise FileExistsError("refusing existing release destination")
        preflight(source, baseline, manifest)
        staging = destination.parent / (".p1c-stage-" + uuid.uuid4().hex)
        staging.mkdir()
        try:
            expected = files(manifest)
            expected[MANIFEST] = sha((source / MANIFEST).read_bytes())
            for name, digest in expected.items():
                target = safe_file(staging, name)
                target.parent.mkdir(parents=True, exist_ok=True)
                with target.open("xb") as stream:
                    stream.write(safe_file(source, name).read_bytes())
                check_hash(target, digest)
            receipt = dict(schema="p1c-release-install-v1", release=str(destination),
                           manifest_sha256=expected[MANIFEST], files=expected)
            with (staging / RECEIPT).open("x", encoding="utf-8") as stream:
                json.dump(receipt, stream, indent=2)
                stream.flush()
                os.fsync(stream.fileno())
            # Recheck baseline immediately before the single publication rename.
            preflight(source, baseline, manifest)
            if os.path.lexists(destination):
                raise FileExistsError("release destination appeared during staging")
            os.rename(staging, destination)
            return dict(installed=len(manifest["records"]), atomic_directory_publication=True,
                        mounted=False, manifest_sha256=receipt["manifest_sha256"])
        finally:
            # Only our fresh UUID staging directory in this explicit parent.
            if staging.exists():
                if staging.resolve().parent != destination.parent or not staging.name.startswith(".p1c-stage-"):
                    raise ValueError("unsafe staging cleanup")
                shutil.rmtree(staging)


def rollback(destination: Path, archive: Path) -> dict:
    destination, archive = mutation_path(destination), mutation_path(archive)
    if archive.parent != destination.parent:
        raise ValueError("atomic rollback archive must be a sibling on the same filesystem")
    with lock(destination):
        if os.path.lexists(archive):
            raise FileExistsError("refusing existing rollback archive")
        receipt = json.loads(safe_file(destination, RECEIPT).read_bytes())
        if receipt.get("schema") != "p1c-release-install-v1" or receipt.get("release") != str(destination):
            raise ValueError("receipt destination mismatch")
        manifest = load_manifest(destination)
        expected = files(manifest)
        expected[MANIFEST] = receipt["manifest_sha256"]
        if expected != receipt["files"]:
            raise ValueError("receipt/manifest file list mismatch")
        for name, digest in expected.items():
            check_hash(safe_file(destination, name), digest)
        actual = set()
        for path in destination.rglob("*"):
            safe_file(destination, path.relative_to(destination).as_posix())
            if path.is_file():
                actual.add(path.relative_to(destination).as_posix())
        if actual != set(expected) | {RECEIPT}:
            raise ValueError("unexpected or missing release files; rollback refused")
        os.rename(destination, archive)
        return dict(rolled_back=len(manifest["records"]), atomic_directory_withdrawal=True,
                    deleted_files=0, archive=str(archive))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    put = sub.add_parser("install")
    put.add_argument("--source", type=Path, required=True)
    put.add_argument("--baseline", type=Path, required=True)
    put.add_argument("--destination", type=Path, required=True)
    undo = sub.add_parser("rollback")
    undo.add_argument("--destination", type=Path, required=True)
    undo.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    result = install(args.source, args.baseline, args.destination) if args.action == "install" else rollback(args.destination, args.archive)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
