"""Add-only installation and ownership-checked rollback of a reviewed delivery.

Standard library only. Requires the externally reviewed manifest SHA256.
Keeps staged hardlinks as ownership evidence, including after interrupted installs.
Never overwrites an existing bundle, changes a service, or accesses a database.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import uuid

GROUPS = {"building00004": 528, "building00005": 437, "building00232": 34,
          "building00000": 8, "building00061": 7, "building00282": 7}
SOURCE = "repacked_original_ps3"
HEX = re.compile(r"[0-9a-f]{64}")


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def filename(logical: str) -> str:
    return hashlib.md5(logical.encode("utf-16le")).hexdigest() + ".unity3d"


def no_links(path: Path) -> Path:
    absolute = Path(os.path.abspath(path))
    for component in (absolute, *absolute.parents):
        if component.is_symlink() or getattr(component, "is_junction", lambda: False)():
            raise ValueError("symlink/junction path refused")
    return absolute


def load_delivery(root: Path, manifest_sha256: str) -> tuple[dict, dict[str, bytes]]:
    root = no_links(root)
    raw = (no_links(root / "manifest.json")).read_bytes()
    if not HEX.fullmatch(manifest_sha256) or sha(raw) != manifest_sha256:
        raise ValueError("reviewed manifest SHA256 differs")
    manifest = json.loads(raw)
    rows = manifest["bundles"]
    if (manifest["schema"] != 1 or manifest["source"] != SOURCE or len(rows) != 6
            or {r["logical"] for r in rows} != set(GROUPS)):
        raise ValueError("exactly six original PS3 building groups required")
    coverage = manifest["coverage"]
    if any(coverage.get(k) != n for k, n in {
            "groups": 289, "expected_groups": 289, "table_models": 2696,
            "direct_container_models": 2302, "new_table_models": 1021,
            "new_direct_container_models": 1015, "new_unreferenced_source_gaps": 6,
            "table_container_gaps": 394, "rsx": 0, "non_native_managed": 0,
            "unflipped_packed_colors": 0}.items()):
        raise ValueError("reviewed exact coverage differs")
    if len(manifest["table_container_gaps"]) != 394:
        raise ValueError("complete table/container gap inventory required")
    blobs = {}
    for row in rows:
        name = filename(row["logical"])
        if row["filename"] != name or row["source"] != SOURCE or row["models"] != GROUPS[row["logical"]]:
            raise ValueError("unsafe bundle name/provenance/count")
        blob = no_links(root / "bundles" / name).read_bytes()
        if not blob.startswith(b"UnityWeb\0") or len(blob) != row["bytes"] or sha(blob) != row["output_sha256"]:
            raise ValueError("bundle payload fingerprint differs")
        report = no_links(root / "reports" / (row["logical"] + ".json")).read_bytes()
        if sha(report) != row["report_sha256"]:
            raise ValueError("model report fingerprint differs")
        blobs[name] = blob
    baseline = no_links(root / "baseline-report.json").read_bytes()
    if sha(baseline) != manifest["baseline_report_sha256"]:
        raise ValueError("baseline report fingerprint differs")
    return manifest, blobs


def save_journal(path: Path, journal: dict, *, first: bool = False) -> None:
    raw = json.dumps(journal, sort_keys=True, indent=2) + "\n"
    if first:
        with path.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        return
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temp.open("x", encoding="utf-8", newline="\n") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def install(delivery: Path, target: Path, journal_path: Path, manifest_sha256: str) -> dict:
    manifest, blobs = load_delivery(delivery, manifest_sha256)
    target, journal_path = no_links(target), no_links(journal_path)
    if not target.is_dir() or not journal_path.parent.is_dir() or journal_path.exists():
        raise ValueError("existing target directory and fresh journal required")
    for name in blobs:
        if os.path.lexists(target / name):
            raise ValueError("existing bundle refused; add-only installation")
    # Sibling stage guarantees that hardlink source/target share a volume.
    stage = Path(tempfile.mkdtemp(prefix=".p1a-buildings-", dir=target.parent))
    journal = {"schema": 1, "source": SOURCE, "manifest_sha256": manifest_sha256,
               "target": str(target), "stage": str(stage), "state": "prepared",
               "files": [{"name": name, "sha256": sha(blob)} for name, blob in blobs.items()]}
    try:
        for name, blob in blobs.items():
            with (stage / name).open("xb") as stream:
                stream.write(blob)
                stream.flush()
                os.fsync(stream.fileno())
        save_journal(journal_path, journal, first=True)
    except BaseException:
        for name in blobs:
            (stage / name).unlink(missing_ok=True)
        stage.rmdir()
        raise
    try:
        for row in journal["files"]:
            os.link(stage / row["name"], target / row["name"])
        journal["state"] = "installed"
        save_journal(journal_path, journal)
    except BaseException:
        # Do not erase an existing file that won a race against our os.link.
        for row in journal["files"]:
            dest, token = target / row["name"], stage / row["name"]
            if dest.is_file() and not dest.is_symlink() and os.path.samefile(dest, token):
                dest.unlink()
        journal["state"] = "install_failed_rolled_back"
        save_journal(journal_path, journal)
        raise
    return {"installed": 6, "journal": str(journal_path), "manifest_sha256": manifest_sha256,
            "client_verified": manifest["coverage"]["client_verified"]}


def rollback(journal_path: Path) -> dict:
    journal_path = no_links(journal_path)
    journal = json.loads(journal_path.read_bytes())
    if journal.get("schema") != 1 or journal.get("source") != SOURCE:
        raise ValueError("unverified installation journal")
    target, stage = no_links(Path(journal["target"])), no_links(Path(journal["stage"]))
    if stage.parent != target.parent or not stage.name.startswith(".p1a-buildings-"):
        raise ValueError("unsafe ownership evidence directory")
    rows = journal["files"]
    if len(rows) != 6 or {r["name"] for r in rows} != {filename(n) for n in GROUPS}:
        raise ValueError("unsafe journal filenames")
    removals = []
    for row in rows:
        dest, token = no_links(target / row["name"]), no_links(stage / row["name"])
        if os.path.lexists(dest):
            if (not dest.is_file() or not token.is_file() or not os.path.samefile(dest, token)
                    or sha(dest.read_bytes()) != row["sha256"]):
                raise ValueError("installed bundle changed or ownership lost; rollback refused")
            removals.append(dest)
    for dest in removals:
        dest.unlink()
    journal["state"] = "rolled_back"
    save_journal(journal_path, journal)
    # Keep both journal and staged bytes for evidence and interrupted-run recovery.
    return {"removed": len(removals), "state": journal["state"]}


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    check = sub.add_parser("verify", help="verify reviewed file fingerprints only; use independent audit for source/pixels")
    add = sub.add_parser("install")
    for item in (check, add):
        item.add_argument("--delivery", type=Path, required=True)
        item.add_argument("--manifest-sha256", required=True)
    add.add_argument("--target-buildings", type=Path, required=True)
    add.add_argument("--journal", type=Path, required=True)
    undo = sub.add_parser("rollback")
    undo.add_argument("--journal", type=Path, required=True)
    args = p.parse_args()
    if args.action == "install":
        result = install(args.delivery, args.target_buildings, args.journal, args.manifest_sha256)
    elif args.action == "rollback":
        result = rollback(args.journal)
    else:
        manifest, _ = load_delivery(args.delivery, args.manifest_sha256)
        result = manifest["coverage"]
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
