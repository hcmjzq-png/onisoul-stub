"""Explicit local-only installation and conflict-aware one-command rollback.

Never starts/stops services. Run only after review/merge; the Item 58 development
stage does not invoke this module against a live installation.
"""
from __future__ import annotations

import json
import math
from pathlib import Path
import re
import shutil
import sys
from app import environment
from tools.card_facelift.bundles import sha
from tools.card_facelift.pilot import read_json, verify
from tools.optimize_pc_media import inside, json_write
from tools.sync_story_combo import atomic_write


def merge_activation(active: dict, additions: dict[str, str], release: str) -> dict:
    active = json.loads(json.dumps(active))
    bundles = active["bundles"]
    if isinstance(bundles, dict):
        bundles.update(additions)
    elif isinstance(bundles, list):
        bundles.extend(key for key in additions if key not in bundles)
    else:
        raise ValueError("invalid existing whitelist")
    revision = active["rootRevision"]
    if type(revision) not in (int, float) or not math.isfinite(revision) or not 0 <= revision < 10**12:
        raise ValueError("invalid current rootRevision")
    match = re.fullmatch(r"local-library-captured-r(\d+)-\d{8}", release)
    if match is None:
        raise ValueError("invalid local catalogue release")
    active["rootRevision"] = max(revision, int(match[1]))+1
    return active


def require_runtime(root: Path) -> None:
    if environment.identity().get("environment") != "local-test":
        raise ValueError("--apply-local requires the existing local-test operator profile")
    if not (root/"server/app").is_dir() or not (root/"assets/pc").is_dir():
        raise ValueError("existing local server and assets/pc required; no new runtime is created")


def disjoint_backup(backup: Path, root: Path, stage: Path) -> None:
    for source in (root, stage, Path(__file__).resolve().parents[2]):
        if backup == source or backup.is_relative_to(source) or source.is_relative_to(backup):
            raise ValueError("backup must be outside runtime, staging and source checkout")
    # cmd expands these even inside quotes; generated rollback must be literal.
    if any(c in str(backup) for c in ('%', '!', '\r', '\n', '"')):
        raise ValueError("backup path cannot be represented by a literal rollback.cmd")


def apply_local(stage: Path, runtime_root: Path, backup: Path) -> dict:
    stage, root, backup = stage.resolve(), runtime_root.resolve(), backup.resolve()
    require_runtime(root)
    disjoint_backup(backup, root, stage)
    verify(stage)
    manifest = read_json(stage/"manifest.json")
    assets = root/"assets/pc"
    active_relative = manifest["release"]+"/active.json"
    active_path = inside(assets, active_relative)
    active_bytes = active_path.read_bytes()
    if sha(active_bytes) != manifest["active_before_sha256"]:
        raise ValueError("active.json changed since staging; rebuild before installing")
    additions = {row["file"]: row["sha256"] for row in manifest["files"]}
    activation = merge_activation(json.loads(active_bytes.decode("utf-8-sig")), additions, manifest["release"])
    payload = {}
    for row in manifest["files"]:
        target = inside(assets, row["install"])
        previous = sha(target.read_bytes()) if target.is_file() else None
        if previous != row["previous_sha256"]:
            raise ValueError("target changed since staging: "+row["install"])
        payload[row["install"]] = inside(stage/"payload"/manifest["release"], row["file"]).read_bytes()
    payload[active_relative] = (json.dumps(activation, ensure_ascii=False, indent=2)+"\n").encode()
    backup.mkdir(parents=True, exist_ok=False)
    undo = []
    for relative, content in payload.items():
        target = inside(assets, relative)
        previous = target.read_bytes() if target.is_file() else None
        if previous is not None:
            saved = inside(backup/"files", relative)
            saved.parent.mkdir(parents=True, exist_ok=True)
            saved.write_bytes(previous)
        undo.append(dict(file=relative, existed=previous is not None,
                         before_sha256=sha(previous) if previous is not None else None, applied_sha256=sha(content)))
    state = dict(schema="card-facelift-rollback-v1", runtime_root=str(root), files=undo)
    json_write(backup/"restore.json", state)
    # Keep rollback independent of the source worktree's continued existence.
    rollback_script = Path(__file__).with_name("rollback.py")
    shutil.copyfile(rollback_script, backup/"rollback.py")
    executable = str(Path(sys.executable).resolve())
    if any(c in executable for c in ('%', '!', '\r', '\n', '"')):
        raise ValueError("Python path cannot be represented by rollback.cmd")
    (backup/"rollback.cmd").write_text(
        '@echo off\r\nsetlocal DisableDelayedExpansion\r\n"'+executable+'" "%~dp0rollback.py" --backup-dir "%~dp0."\r\nexit /b %errorlevel%\r\n',
        encoding="utf-8", newline="")
    written = []
    try:
        for relative, content in payload.items():
            target = inside(assets, relative)
            # Record before write: even a readback failure must restore this file.
            written.append(relative)
            atomic_write(target, content)
            if sha(target.read_bytes()) != sha(content):
                raise ValueError("installed readback mismatch")
    except BaseException:
        for relative in reversed(written):
            saved, target = inside(backup/"files", relative), inside(assets, relative)
            if saved.is_file():
                atomic_write(target, saved.read_bytes())
            else:
                target.unlink(missing_ok=True)
        raise
    return dict(installed=19, rootRevision=activation["rootRevision"], rollback=str(backup/"rollback.cmd"),
                restart="Restart the existing local stub and client to reload active.json/revisions; no automatic restart.")
