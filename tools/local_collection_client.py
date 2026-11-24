"""Install/undo the collection intent extension over the current local F8 bundle."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil

from tools.local_debug_surface import digest, health, recorded_target, replace, served_digest, target_path


def record_path(settings, extension="collection-client"):
    if extension not in ("collection-client", "paid-pack-client", "national-power-client", "gigantic-client", "cog-client", "raid-client", "vs-client"):
        raise ValueError("unknown local client extension")
    return Path(settings["runtime_root"]) / "backups" / extension / "installed.local.json"


def install(settings, bundle, *, extension="collection-client"):
    health(settings)
    target = target_path(settings)
    manifest = json.loads(bundle.with_suffix(".manifest.json").read_text(encoding="utf-8"))
    if digest(bundle) != manifest["sha256"] or digest(target) != manifest["source_sha256"]:
        raise ValueError("collection candidate or current bundle changed")
    if served_digest() != manifest["source_sha256"]:
        raise ValueError("served client differs from the installation target")
    record = record_path(settings, extension)
    if record.exists():
        raise ValueError("collection extension already has a rollback record")
    record.parent.mkdir(parents=True, exist_ok=True)
    backup = record.parent / (datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".unity3d")
    with backup.open("xb") as stream, target.open("rb") as original:
        shutil.copyfileobj(original, stream)
    value = {"source_sha256": manifest["source_sha256"], "sha256": manifest["sha256"],
             "backup": str(backup), "target": str(target.relative_to(Path(settings["runtime_root"]).resolve()))}
    with record.open("x", encoding="utf-8") as stream:
        json.dump(value, stream, indent=2)
    replace(target, bundle)
    try:
        if served_digest() != manifest["sha256"]:
            raise ValueError("installed collection bundle was not served")
    except Exception:
        if digest(target) == manifest["sha256"]:
            replace(target, backup)
        record.rename(record.with_name("failed-" + backup.stem + ".local.json"))
        raise
    return {"installed": True, "sha256": manifest["sha256"]}


def rollback(settings, *, extension="collection-client"):
    health(settings)
    record = record_path(settings, extension)
    value = json.loads(record.read_text(encoding="utf-8"))
    backup, target = Path(value["backup"]), recorded_target(settings, value)
    if not backup.resolve().is_relative_to(record.parent.resolve()) or digest(backup) != value["source_sha256"]:
        raise ValueError("collection backup changed")
    if digest(target) != value["sha256"] or served_digest() != value["sha256"]:
        raise ValueError("current client changed; refusing to overwrite it")
    replace(target, backup)
    if served_digest() != value["source_sha256"]:
        raise ValueError("restored collection client was not served")
    record.rename(record.with_name("restored-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".local.json"))
    return {"installed": False, "sha256": value["source_sha256"]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("install", "rollback"))
    parser.add_argument("--bundle", type=Path)
    parser.add_argument("--extension", choices=("collection-client", "paid-pack-client", "national-power-client", "gigantic-client", "cog-client", "raid-client", "vs-client"), default="collection-client")
    parser.add_argument("--config", type=Path, default=Path(os.environ["LOCALAPPDATA"]) / "OniSoul/environments/profiles.local.json")
    args = parser.parse_args()
    if args.action == "install" and args.bundle is None:
        parser.error("install requires --bundle")
    settings = json.loads(args.config.read_text(encoding="utf-8-sig"))
    print(json.dumps(install(settings, args.bundle, extension=args.extension) if args.action == "install"
                     else rollback(settings, extension=args.extension)))
