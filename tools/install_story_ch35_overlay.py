"""Install or roll back the chapter 3–5 payload in a separate offline overlay."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.audit_story_ch35_references import COMPAT, KINDS, inspect_objects
from tools.build_story_ch35_bundles import CHAPTERS, bundle_file, digest, require, script_name, write_json

RECEIPT = "install-receipt.json"
SCHEMA = "story-ch35-offline-overlay-v1"
SCRIPT_FILES = {f"stq/{bundle_file(script_name(*chapter))}" for chapter in CHAPTERS}
BUNDLE = re.compile(r"(bgm|cch|item|qbg)/[a-f0-9]{32}\.unity3d")


def files_under(root: Path) -> set[str]:
    entries = list(root.rglob("*"))
    require(not any(p.is_symlink() or p.is_junction() for p in entries), "overlay contains a link")
    return {p.relative_to(root).as_posix() for p in entries if not p.is_dir()}


def verify_compat(blob: bytes, plan: dict) -> None:
    category = plan["category"]
    require(category in COMPAT and plan["provenance"] == "COMPAT", "invalid COMPAT manifest entry")
    proof = inspect_objects(blob, KINDS[category])
    require(set(plan["aliases"]) <= proof.keys(), f"{plan['file']}: replacement is missing requested objects")
    require(all(proof.get(name) == sha for name, sha in plan["preserve_objects"].items()),
            f"{plan['file']}: existing usable object changed")


def install(package: Path, target: Path, compat: Path | None = None) -> dict:
    require(not target.is_symlink() and not target.is_junction(), "overlay target is a link")
    package, target = package.resolve(), target.resolve()
    sources = (ROOT, package) if compat is None else (ROOT, package, compat.resolve())
    require(not any(target.is_relative_to(p) or p.is_relative_to(target) for p in sources),
            "choose a separate offline overlay path")
    require(target.parent.is_dir() and not target.exists(), "a new overlay with an existing parent is required")
    script_manifest = (package / "script-manifest.json").read_bytes()
    report = json.loads((package / "reference-audit.json").read_bytes())
    require(report["schema"] == "story-ch35-reference-audit-v1", "reference audit version differs")
    manifest = json.loads(script_manifest)
    scripts = manifest["files"]
    require(manifest["schema"] == "story-ch35-script-bundles-v1" and
            len(scripts) == len(SCRIPT_FILES) and {r["file"] for r in scripts} == SCRIPT_FILES
            and manifest["client_parser"]["scripts"] == 30 and manifest["client_parser"]["messages"] == 300,
            "offline package lacks the validated set of 30 scripts")
    content = {"script-manifest.json": script_manifest}
    for row in scripts:
        relative = "author_completed/" + row["file"]
        blob = (package / relative).read_bytes()
        require(row["provenance"] == "author_completed" and len(blob) == row["bytes"] and
                digest(blob) == row["sha256"], f"{relative}: build hash or provenance differs")
        content[relative] = blob
    plans = {row["file"]: row for row in report["compatibility"]}
    if compat is not None:
        require(compat.is_dir(), "COMPAT input must be a directory")
        for relative in sorted(files_under(compat)):
            require(BUNDLE.fullmatch(relative) is not None and relative in plans, f"unexpected COMPAT file {relative}")
            blob = (compat / relative).read_bytes()
            verify_compat(blob, plans[relative])
            content["COMPAT/" + relative] = blob

    receipt = dict(schema=SCHEMA, files={path: digest(data) for path, data in content.items()})
    with TemporaryDirectory(prefix=".story-ch35-", dir=target.parent) as tmp:
        stage = Path(tmp) / "overlay"
        for relative, data in content.items():
            path = stage / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        (stage / "COMPAT").mkdir(exist_ok=True)
        write_json(stage / "COMPAT/compat-map.json", {
            "schema": report["schema"],
            "compatibility": report["compatibility"],
        })
        receipt["files"]["COMPAT/compat-map.json"] = digest((stage / "COMPAT/compat-map.json").read_bytes())
        write_json(stage / RECEIPT, receipt)
        stage.rename(target)
    return receipt


def rollback(target: Path) -> None:
    require(not target.is_symlink() and not target.is_junction(), "overlay target is a link")
    target = target.resolve()
    require(not target.is_relative_to(ROOT) and not ROOT.is_relative_to(target), "target must be offline")
    parked = target.with_name("." + target.name + ".rollback")
    require(not parked.is_symlink() and not parked.is_junction(), "rollback directory is a link")
    location = target if target.exists() else parked
    active = location == target
    require(location.is_dir() and not (active and parked.exists()), "expected one installed overlay")
    actual = files_under(location)
    require(RECEIPT in actual, "overlay receipt is absent")
    receipt = json.loads((location / RECEIPT).read_bytes())
    mapping = receipt["files"]
    require(receipt["schema"] == SCHEMA and all(
        name in ("COMPAT/compat-map.json", "script-manifest.json")
        or name.removeprefix("author_completed/") in SCRIPT_FILES and name.startswith("author_completed/")
        or name.startswith("COMPAT/") and BUNDLE.fullmatch(name.removeprefix("COMPAT/")) is not None
        for name in mapping
    ), "invalid rollback receipt")
    actual.remove(RECEIPT)
    require(actual <= mapping.keys() and (not active or actual == mapping.keys()) and
            all(digest((location / name).read_bytes()) == mapping[name] for name in actual),
            "overlay content changed")
    folders = {parent.as_posix() for name in mapping for parent in Path(name).parents if parent != Path(".")}
    require(all(path.relative_to(location).as_posix() in folders
                for path in location.rglob("*") if path.is_dir()), "overlay contains an unknown directory")
    if active:
        target.rename(parked)
    for name in actual:
        (parked / name).unlink()
    for folder in sorted(folders, key=lambda name: -len(Path(name).parts)):
        path = parked / folder
        if path.is_dir():
            path.rmdir()
    (parked / RECEIPT).unlink()
    parked.rmdir()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    add = commands.add_parser("install")
    add.add_argument("--package", required=True, type=Path)
    add.add_argument("--compat", type=Path)
    add.add_argument("--target", required=True, type=Path)
    remove = commands.add_parser("rollback")
    remove.add_argument("--target", required=True, type=Path)
    args = parser.parse_args()
    if args.action == "install":
        receipt = install(args.package, args.target, args.compat)
        print(f"Installed {len(receipt['files'])} files to offline overlay")
    else:
        rollback(args.target)
        print("Rolled back the offline overlay")


if __name__ == "__main__":
    main()
