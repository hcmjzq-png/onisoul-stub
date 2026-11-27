"""Build/verify a three-file offline delivery; explicit post-merge install/rollback.

Build only reads the existing installation. It captures each target's exact
preimage (including absence), so withdrawal restores bytes or removes a newly
introduced BGM. No server configuration, activation file or database is touched.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import NamedTemporaryFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_gacha_raid_media_assets import inspect_bundle, relative_asset, sha

PREFABS = "assets/pc/bundles/scene/56f270161dfd00d357c585cd7c9f4407.unity3d"
BGM = {
    "mm_14": "41eeb09b0d9ede159b7726f84e0433670515775de34d802b29aac4f56a045ab7",
    "mm_15": "1bc99386140d3032cb165b5f194bf3f08477fb2ce011693bea33013953973c24",
}
TARGET_LOGICAL = {PREFABS: "vsBattleAssets", **{"assets/pc/" + relative_asset("battle_bgm", name): name for name in BGM}}
TARGETS = set(TARGET_LOGICAL)
GATE_FILES = ("tools/port_ps3_battle_scene.py", "tools/audit_battle_vfx.py", "tools/battle_vfx_delivery.py")
REPO = Path(__file__).resolve().parents[1]
MANIFEST = "battle-vfx-delivery.json"


def digest_file(path):
    data = path.read_bytes()
    return dict(bytes=len(data), sha256=sha(data))


def source_fingerprint(path):
    # Git stores text as LF even when this Windows checkout uses CRLF.
    data = path.read_bytes().replace(b"\r\n", b"\n")
    return dict(bytes=len(data), sha256=sha(data))


def within(path, root):
    return path.resolve().is_relative_to(root.resolve())


def validate_audit(audit, prefab_sha256):
    if (audit.get("schema") != "battle-vfx-audit-v1" or audit.get("issues") != []
            or audit.get("builtin_alpha", {}).get("issues") != []):
        raise ValueError("complete zero-issue VFX audit required")
    if audit.get("pc_prefabs_sha256") != prefab_sha256:
        raise ValueError("VFX audit does not describe supplied prefabs")


def build(prefabs, media_manifest, runtime_root, audit_path, output):
    if (output.exists() or within(output, runtime_root) or within(runtime_root, output)
            or within(output, REPO) or within(prefabs, output) or within(media_manifest, output)):
        raise ValueError("delivery requires a new offline output outside runtime/repository/inputs")
    if not (runtime_root / "server/app").is_dir() or not (runtime_root / "assets/pc").is_dir():
        raise ValueError("existing local installation required for preimage capture")
    audit = json.loads(audit_path.read_text(encoding="utf-8"))
    validate_audit(audit, sha(prefabs.read_bytes()))
    media = json.loads(media_manifest.read_text(encoding="utf-8"))
    sources = [(PREFABS, prefabs, dict(logical="vsBattleAssets", provenance="repacked_original"))]
    for name, checksum in BGM.items():
        rows = [row for row in media["files"] if row["category"] == "battle_bgm" and row["logical"] == name]
        if len(rows) != 1:
            raise ValueError("missing/duplicate original BGM: " + name)
        row, = rows
        rel = relative_asset("battle_bgm", name)
        if row["relative"] != rel or row["sha256"] != checksum or row["provenance"] != "repacked_original":
            raise ValueError("PR #146 BGM pin/provenance differs")
        data = (media_manifest.parent / rel).read_bytes()
        if sha(data) != checksum or len(data) != row["bytes"]:
            raise ValueError("BGM bytes differ")
        proof = inspect_bundle(data, [name])
        if proof != row["verification"]:
            raise ValueError("BGM AudioClip/PCM evidence differs")
        source = row["object_sources"][name]
        if proof["objects"][0]["pcm"] != source["source"]["lossless_pcm"]:
            raise ValueError("BGM lossless PCM evidence differs")
        sources.append(("assets/pc/" + rel, media_manifest.parent / rel,
                        dict(logical=name, provenance=row["provenance"], verification=proof, object_source=source)))
    output.mkdir(parents=True, exist_ok=False)
    manifest = dict(schema="battle-vfx-delivery-v1", installed=False, native_player_verified=False,
                    audit_sha256=sha(audit_path.read_bytes()), files=[],
                    merge_gate=[dict(path=path, **source_fingerprint(REPO / path)) for path in GATE_FILES])
    for rel, source, evidence in sources:
        target = (runtime_root / rel).resolve()
        if not within(target, runtime_root):
            raise ValueError("runtime target escapes installation")
        payload = source.read_bytes()
        dest = output / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(payload)
        previous = None
        if target.exists():
            old = target.read_bytes()
            backup = output / "previous" / rel
            backup.parent.mkdir(parents=True, exist_ok=True)
            backup.write_bytes(old)
            previous = dict(bytes=len(old), sha256=sha(old))
        manifest["files"].append(dict(runtime_path=rel, bytes=len(payload), sha256=sha(payload),
                                      previous=previous, rollback="restore" if previous else "delete", **evidence))
    (output / "vfx-audit.json").write_bytes(audit_path.read_bytes())
    (output / MANIFEST).write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    verify(output)
    return manifest


def verify(root):
    manifest = json.loads((root / MANIFEST).read_text(encoding="utf-8"))
    rows = manifest["files"]
    if (manifest["schema"] != "battle-vfx-delivery-v1" or len(rows) != 3
            or {row["runtime_path"] for row in rows} != TARGETS):
        raise ValueError("delivery differs from exact three-file allowlist")
    audit_bytes = (root / "vfx-audit.json").read_bytes()
    if sha(audit_bytes) != manifest["audit_sha256"]:
        raise ValueError("VFX audit changed")
    validate_audit(json.loads(audit_bytes), next(row["sha256"] for row in rows if row["runtime_path"] == PREFABS))
    for row in rows:
        rel = row["runtime_path"]
        if row["logical"] != TARGET_LOGICAL[rel]:
            raise ValueError("delivery logical identity differs")
        if not within(root / rel, root) or digest_file(root / rel) != {key: row[key] for key in ("bytes", "sha256")}:
            raise ValueError("delivery payload differs")
        old = row["previous"]
        if row["rollback"] != ("restore" if old else "delete"):
            raise ValueError("rollback action differs")
        if old and (not within(root / "previous" / rel, root) or digest_file(root / "previous" / rel) != old):
            raise ValueError("preimage backup differs")
        if row["logical"] in BGM and (row["sha256"] != BGM[row["logical"]] or row["provenance"] != "repacked_original"):
            raise ValueError("original BGM pin differs")
    if {row["path"] for row in manifest["merge_gate"]} != set(GATE_FILES) or len(manifest["merge_gate"]) != len(GATE_FILES):
        raise ValueError("source merge gate differs")
    return manifest


def require_merged(repo, manifest):
    subprocess.run(["git", "-C", str(repo), "fetch", "origin", "main"], check=True, capture_output=True)
    for row in manifest["merge_gate"]:
        data = subprocess.check_output(["git", "-C", str(repo), "show", "origin/main:" + row["path"]])
        if sha(data) != row["sha256"]:
            raise ValueError("candidate source has not merged; rebuild from merged main")


def atomic_write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
        os.replace(temporary, path)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)


def sync(root, runtime_root, repo, *, rollback=False):
    manifest = verify(root)
    if within(root, runtime_root) or within(runtime_root, root):
        raise ValueError("delivery and installation must not overlap")
    if not (runtime_root / "server/app").is_dir() or not (runtime_root / "assets/pc").is_dir():
        raise ValueError("existing local installation required")
    if not rollback:
        require_merged(repo, manifest)
    operations = []
    for row in manifest["files"]:
        target = (runtime_root / row["runtime_path"]).resolve()
        if not within(target, runtime_root):
            raise ValueError("runtime target escapes installation")
        before = target.read_bytes() if target.exists() else None
        state = None if before is None else dict(bytes=len(before), sha256=sha(before))
        expected = {key: row[key] for key in ("bytes", "sha256")} if rollback else row["previous"]
        if state != expected:
            raise ValueError("target drift; refusing overwrite: " + row["runtime_path"])
        source = root / ("previous" if rollback else "") / row["runtime_path"]
        after = None if rollback and row["previous"] is None else source.read_bytes()
        operations.append((target, before, after))
    completed = []
    try:
        for target, before, after in operations:
            completed.append((target, before))
            if after is None:
                target.unlink()
            else:
                atomic_write(target, after)
    except Exception:
        for target, before in reversed(completed):
            if before is None:
                target.unlink(missing_ok=True)
            else:
                atomic_write(target, before)
        raise
    return dict(files=len(operations), rolled_back=rollback)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("build")
    for key in ("prefabs", "media-manifest", "runtime-root", "audit", "output"):
        p.add_argument("--" + key, type=Path, required=True)
    p = sub.add_parser("verify")
    p.add_argument("--delivery", type=Path, required=True)
    for command in ("install", "rollback"):
        p = sub.add_parser(command)
        for key in ("delivery", "runtime-root", "repo"):
            p.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    if args.command == "build":
        result = build(args.prefabs, args.media_manifest, args.runtime_root, args.audit, args.output)
    elif args.command == "verify":
        result = verify(args.delivery)
    else:
        result = sync(args.delivery, args.runtime_root, args.repo, rollback=args.command == "rollback")
    print(json.dumps(dict(files=len(result["files"]) if isinstance(result.get("files"), list) else result["files"],
                          issues=[])))


if __name__ == "__main__":
    main()
