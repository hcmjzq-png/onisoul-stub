"""Build/verify/install/rollback the six P0 bundles; no runtime defaults.

Build reads archived PC preimages. Verify reruns the independent binary oracle.
Install and rollback are explicit, preflight all six hashes and require merged
tool sources. No game processes, databases, caches or services are operated.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from tools.audit_p0_migrated_scenes import audit_bundle
from tools.p0_scene_repair import SOURCES, rebuild

TOOL_FILES = ("tools/p0_scene_repair.py", "tools/audit_p0_migrated_scenes.py",
              "tools/p0_migrated_scene_delivery.py", "tools/port_ps3_vs_setting.py",
              "tools/dump_p0_scene_layouts.ps1")
DEPENDENCY = "cf0be0e7a5a33ecb2dad5c7ee625bb1f"
DEPENDENCY_SHA = "16917c6948f3509558d403545062682c3de6e11588d48fb23a619ec176a1c5de"


def fingerprint(path):
    raw = path.read_bytes()
    return dict(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())


def tool_digest(raw):
    # Git stores LF; Windows checkouts commonly materialize CRLF.
    return hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest()


def safe_path(root, relative):
    path = root / relative
    if Path(relative).is_absolute() or not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError(f"unsafe delivery path {relative!r}")
    return path


def separate_paths(delivery, runtime_root):
    package, runtime = delivery.resolve(), runtime_root.resolve()
    if package.is_relative_to(runtime) or runtime.is_relative_to(package):
        raise ValueError("delivery and runtime_root must not overlap (交付目录与运行目录不得相同或互为子目录)")


def checked_copy(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb") as stream:
        stream.write(source.read_bytes())
    return fingerprint(target)


def write_json(path, value):
    with path.open("x", encoding="utf8", newline="\n") as stream:
        json.dump(value, stream, indent=2, ensure_ascii=False)
        stream.write("\n")


def build(args):
    out = args.delivery
    # Refuse partial reuse; source-layout extraction can live outside delivery.
    out.mkdir(parents=True, exist_ok=False)
    evidence = {}

    def archive(source, relative):
        evidence[relative] = checked_copy(source, out / relative)
        return relative

    layouts_rel = archive(args.layouts, "evidence/ps3-target-layouts.json")
    dependency_rel = archive(args.ps3_scene_dir / (DEPENDENCY + ".unity3d"), "evidence/" + DEPENDENCY + ".unity3d")
    if evidence[dependency_rel]["sha256"] != DEPENDENCY_SHA:
        raise ValueError("unverified original shader dependency")
    donors = [archive(path, f"evidence/donor-{i}.unity3d") for i, path in enumerate(args.donor)]
    layouts = json.loads((out / layouts_rel).read_bytes())
    manifest = dict(format="onisoul-p0-scenes-v1", entries=[], evidence=evidence,
                    layouts=layouts_rel, shader_dependency=dependency_rel, donors=donors,
                    source_gate_format="sha256-lf",
                    source_gate={name: tool_digest((Path(__file__).resolve().parents[1] / name).read_bytes()) for name in TOOL_FILES})
    for key, (logical, expected) in SOURCES.items():
        filename = key + ".unity3d"
        source = args.ps3_scene_dir / filename
        before = args.preimages / filename
        source_rel = archive(source, "evidence/ps3/" + filename)
        if evidence[source_rel]["sha256"] != expected:
            raise ValueError(f"PS3 checksum differs: {key}")
        previous_rel = "previous/" + filename
        previous = checked_copy(before, out / previous_rel)
        candidate_rel = "bundles/scene/" + filename
        candidate = out / candidate_rel
        candidate.parent.mkdir(parents=True, exist_ok=True)
        data = rebuild(before, source, out / dependency_rel, [out / p for p in donors])
        with candidate.open("xb") as stream:
            stream.write(data)
        report = audit_bundle(out / source_rel, out / previous_rel, candidate, layouts,
                              [out / p for p in donors], out / dependency_rel)
        report_rel = "audit/" + key + ".json"
        (out / "audit").mkdir(exist_ok=True)
        write_json(out / report_rel, report)
        if report["issues"]:
            raise ValueError(f"independent audit failed for {key}: {report['issues']}")
        manifest["entries"].append(dict(key=key, logical=logical, target="assets/pc/" + candidate_rel,
                                        candidate=candidate_rel, after=fingerprint(candidate),
                                        previous=previous_rel, before=previous, source=source_rel,
                                        report=report_rel, report_fingerprint=fingerprint(out / report_rel)))
        print(f"{logical}: {report['objects']} objects, {report['managed']} managed, "
              f"{len(report['particles'])} particles, {sum(p['corrected'] for p in report['particles'])} colours corrected, 0 issues", flush=True)
    write_json(out / "p0-scenes-manifest.json", manifest)
    return manifest


def verify(delivery, *, check_tools=True):
    manifest = json.loads((delivery / "p0-scenes-manifest.json").read_bytes())
    if manifest["format"] != "onisoul-p0-scenes-v1" or len(manifest["entries"]) != 6 or {e["key"] for e in manifest["entries"]} != set(SOURCES):
        raise ValueError("delivery must contain exactly the six P0 bundles")
    if set(manifest["source_gate"]) != set(TOOL_FILES) or manifest.get("source_gate_format") != "sha256-lf":
        raise ValueError("incomplete tool source gate")
    if check_tools:
        repo = Path(__file__).resolve().parents[1]
        for name, expected in manifest["source_gate"].items():
            if tool_digest((repo / name).read_bytes()) != expected:
                raise ValueError(f"tool source differs: {name}")
    for relative, expected in manifest["evidence"].items():
        if fingerprint(safe_path(delivery, relative)) != expected:
            raise ValueError(f"evidence fingerprint differs: {relative}")
    if manifest["shader_dependency"] != "evidence/" + DEPENDENCY + ".unity3d" or fingerprint(safe_path(delivery, manifest["shader_dependency"]))["sha256"] != DEPENDENCY_SHA:
        raise ValueError("unverified PS3 shader evidence")
    layouts = json.loads(safe_path(delivery, manifest["layouts"]).read_bytes())
    for entry in manifest["entries"]:
        key = entry["key"]
        if entry["target"] != f"assets/pc/bundles/scene/{key}.unity3d" or entry["candidate"] != f"bundles/scene/{key}.unity3d" or entry["previous"] != f"previous/{key}.unity3d" or entry["source"] != f"evidence/ps3/{key}.unity3d":
            raise ValueError("unexpected delivery target/source path")
        for field, expected in (("candidate", entry["after"]), ("previous", entry["before"]), ("report", entry["report_fingerprint"])):
            if fingerprint(safe_path(delivery, entry[field])) != expected:
                raise ValueError(f"delivery fingerprint differs: {entry[field]}")
        if fingerprint(safe_path(delivery, entry["source"]))["sha256"] != SOURCES[key][1]:
            raise ValueError("PS3 source fingerprint differs")
        report = audit_bundle(safe_path(delivery, entry["source"]), safe_path(delivery, entry["previous"]),
                              safe_path(delivery, entry["candidate"]), layouts,
                              [safe_path(delivery, p) for p in manifest["donors"]], safe_path(delivery, manifest["shader_dependency"]))
        recorded = json.loads(safe_path(delivery, entry["report"]).read_bytes())
        if report["issues"] or report != recorded:
            raise ValueError(f"independent audit differs: {key}: {report['issues']}")
    return manifest


def merged_source_gate(manifest, repo):
    for name, expected in manifest["source_gate"].items():
        try:
            raw = subprocess.run(["git", "-C", str(repo), "show", "origin/main:" + name], check=True, capture_output=True).stdout
        except subprocess.CalledProcessError as exc:
            raise ValueError(f"Cannot read merged P0 tool origin/main:{name}; "
                             "fetch origin and merge this PR before install/rollback (合并源码门禁未满足)") from exc
        if tool_digest(raw) != expected:
            raise ValueError(f"P0 source has not been merged into origin/main: {name}")


def replace_bytes(target, data):
    # Same-directory replacement avoids a partially written .unity3d.
    handle, temporary = tempfile.mkstemp(prefix=".p0-scene-", dir=target.parent)
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)


def apply_delivery(delivery, runtime_root, repo, *, rollback=False):
    separate_paths(delivery, runtime_root)
    manifest = verify(delivery)
    merged_source_gate(manifest, repo)
    return apply_verified(manifest, delivery, runtime_root, rollback=rollback)


def apply_verified(manifest, delivery, runtime_root, *, rollback=False):
    """All-target preflight and transactional recovery, also tested synthetically."""
    separate_paths(delivery, runtime_root)
    writes = []
    for entry in manifest["entries"]:
        target = safe_path(runtime_root, entry["target"])
        expected = entry["after"] if rollback else entry["before"]
        if not target.is_file() or fingerprint(target) != expected:
            raise ValueError(f"{'postimage' if rollback else 'preimage'} gate refused: {entry['target']}")
        payload = safe_path(delivery, entry["previous"] if rollback else entry["candidate"]).read_bytes()
        required = entry["before"] if rollback else entry["after"]
        if dict(bytes=len(payload), sha256=hashlib.sha256(payload).hexdigest()) != required:
            raise ValueError("replacement payload changed after verification")
        writes.append((target, target.read_bytes(), payload))
    written = []
    try:
        for target, previous, payload in writes:
            replace_bytes(target, payload)
            written.append((target, previous))
    except BaseException:
        for target, previous in reversed(written):
            replace_bytes(target, previous)
        raise
    return len(writes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    action = parser.add_mutually_exclusive_group(required=True)
    for name in ("build", "verify", "install", "rollback"):
        action.add_argument("--" + name, action="store_true")
    parser.add_argument("--delivery", type=Path, required=True)
    for name in ("ps3-scene-dir", "preimages", "layouts", "runtime-root", "repo"):
        parser.add_argument("--" + name, type=Path)
    parser.add_argument("--donor", type=Path, action="append")
    args = parser.parse_args()
    try:
        if args.build:
            if not all((args.ps3_scene_dir, args.preimages, args.layouts, args.donor)):
                parser.error("build requires --ps3-scene-dir, --preimages, --layouts and --donor")
            build(args)
        elif args.verify:
            manifest = verify(args.delivery)
            print(f"verified {len(manifest['entries'])} bundles; independent audit: 0 issues")
        else:
            if args.runtime_root is None or args.repo is None:
                parser.error("install/rollback require explicit --runtime-root and --repo")
            count = apply_delivery(args.delivery, args.runtime_root, args.repo, rollback=args.rollback)
            print(f"{'rolled back' if args.rollback else 'installed'} {count} bundles")
    except (ValueError, OSError) as exc:
        print(f"p0-scene-delivery: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
