"""Verify a combo ZIP by default; explicitly sync an existing local installation after merge."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
from tempfile import NamedTemporaryFile
import zipfile


def sha(content):
    return hashlib.sha256(content).hexdigest()


def safe_relative(name):
    return (isinstance(name, str) and bool(name) and "\\" not in name and ":" not in name and
            not PurePosixPath(name).is_absolute() and all(p not in ("", ".", "..") for p in name.split("/")))


def verify_archive(path):
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if len(names) != len(set(names)) or archive.testzip() is not None:
            raise ValueError("duplicate or corrupt archive entries")
        manifest = json.loads(archive.read("deployment-manifest.json"))
        records = manifest["files"]
        expected = {r["runtimePath"] for r in records} | {"deployment-manifest.json", "sync-story-combo.py"}
        if set(names) != expected or len(records) != manifest["runtimeFiles"] or len(records) != len(expected)-2:
            raise ValueError("archive does not match exact deployment allowlist")
        for record in records:
            name = record["runtimePath"]
            if not safe_relative(name) or not name.startswith(("server/", "assets/pc/")):
                raise ValueError("unsafe runtime path")
            content = archive.read(name)
            if len(content) != record["bytes"] or sha(content) != record["sha256"]:
                raise ValueError("archive file digest/length mismatch")
        if manifest["runtimeBytes"] != sum(r["bytes"] for r in records):
            raise ValueError("runtime byte total mismatch")
        if manifest.get("coverage", {}).get("presentation"):
            prefix = "assets/pc/patrol-first-two/presentation/"
            proof = json.loads(archive.read(prefix+"presentation-manifest.json"))
            if proof.get("schema") != "story-presentation-delivery-v1" or proof.get("issues") != []:
                raise ValueError("presentation readback gate incomplete")
            files = proof["files"]
            expected_overlay = {prefix+r["file"] for r in files} | {prefix+"presentation-manifest.json"}
            if {n for n in names if n.startswith(prefix)} != expected_overlay:
                raise ValueError("partial presentation overlay")
            for row in files:
                if not safe_relative(row["file"]):
                    raise ValueError("unsafe presentation target")
                content = archive.read(prefix+row["file"])
                if len(content) != row["bytes"] or sha(content) != row["sha256"]:
                    raise ValueError("presentation overlay changed since readback")
        return manifest


def require_merged(repo, manifest):
    if not manifest.get("mergeGateFiles"):
        raise ValueError("missing merge proof")
    server_paths = {row["runtimePath"].removeprefix("server/") for row in manifest["files"]
                    if row["runtimePath"].startswith("server/")}
    if not server_paths <= {gate["path"] for gate in manifest["mergeGateFiles"]}:
        raise ValueError("server payload missing merge proof; rebuild delivery from merged main")
    subprocess.run(["git", "-C", str(repo), "fetch", "origin", "main"], check=True)
    for gate in manifest["mergeGateFiles"]:
        if not safe_relative(gate["path"]):
            raise ValueError("unsafe merge gate path")
        content = subprocess.check_output(["git", "-C", str(repo), "show", "origin/main:"+gate["path"]])
        if sha(content) != gate["sha256"]:
            raise ValueError("candidate source has not merged, or main changed; rebuild delivery")


def atomic_write(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        os.replace(temporary, path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def sync(path, runtime_root, active, backup, repo):
    manifest = verify_archive(path)
    require_merged(repo, manifest)
    root = runtime_root.resolve()
    # Never create a new instance. The operator must identify the existing local installation.
    if not (root/"server/app").is_dir() or not (root/"assets/pc/patrol-first-two/active.json").is_file():
        raise ValueError("existing local server/patrol installation required")
    if not safe_relative(active) or not re.fullmatch(r"assets/pc/local-library-captured-r\d+-\d{8}/active.json", active):
        raise ValueError("existing local catalogue active.json required")
    targets = {row["runtimePath"]: (root/row["runtimePath"]).resolve() for row in manifest["files"]}
    targets[active] = (root/active).resolve()
    if any(not p.is_relative_to(root) for p in targets.values()) or backup.resolve().is_relative_to(root):
        raise ValueError("target escapes installation or backup is inside runtime")
    activation = json.loads(targets[active].read_text(encoding="utf-8-sig"))
    # Both values are native revisions; only rootRevision changes.
    revision = activation["rootRevision"]
    if type(revision) not in (int, float) or not 0 <= revision < 10**12:
        raise ValueError("invalid root revision")
    activation["rootRevision"] = revision+1
    backup.mkdir(parents=True, exist_ok=False)
    undo = []
    for name, target in targets.items():
        existed = target.is_file()
        if existed:
            saved = backup/name
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_bytes(target.read_bytes())
        undo.append(dict(runtimePath=name, existed=existed))
    (backup/"restore-list.json").write_text(json.dumps(undo, indent=2)+"\n", encoding="utf-8")
    written = []
    try:
        with zipfile.ZipFile(path) as archive:
            for row in manifest["files"]:
                name = row["runtimePath"]
                atomic_write(targets[name], archive.read(name))
                written.append(name)
                if sha(targets[name].read_bytes()) != row["sha256"]:
                    raise ValueError("installed readback mismatch")
        atomic_write(targets[active], (json.dumps(activation, ensure_ascii=False, indent=2)+"\n").encode("utf-8"))
        written.append(active)
    except BaseException:
        for name in reversed(written):
            saved = backup/name
            if saved.is_file():
                atomic_write(targets[name], saved.read_bytes())
            else:
                targets[name].unlink(missing_ok=True)
        raise
    return dict(synced=manifest["runtimeFiles"], rootRevision=activation["rootRevision"],
                sourceCommit=manifest["sourceCommit"], restart="Restart only the existing local stub instance.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--apply", action="store_true", help="after merge only; backs up and syncs allowlisted local files")
    parser.add_argument("--runtime-root", type=Path)
    parser.add_argument("--active", help="relative catalogue activation manifest")
    parser.add_argument("--backup", type=Path)
    parser.add_argument("--repo", type=Path, help="source checkout used to verify merged origin/main bytes")
    args = parser.parse_args()
    if args.apply:
        if not all((args.runtime_root, args.active, args.backup, args.repo)):
            parser.error("--apply requires --runtime-root, --active, --backup and --repo")
        result = sync(args.archive, args.runtime_root, args.active, args.backup, args.repo)
    else:
        manifest = verify_archive(args.archive)
        result = dict(verified=manifest["runtimeFiles"], bytes=manifest["runtimeBytes"], runtimeModified=False)
    print(json.dumps(result))


if __name__ == "__main__":
    main()
