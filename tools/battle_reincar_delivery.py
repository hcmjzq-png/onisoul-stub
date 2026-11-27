"""One-bundle offline delivery with strict PR #152 preimage and atomic withdrawal."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import NamedTemporaryFile

BASE_SHA256 = "adab556ceb55cc01e8206ba77c9addfc0b7724771b0ce7ca30eed53a295ef2e2"
ORIGINAL_AUDIT = "47a0f116d45e601fd646d18da5397de1bdc915e173f2afa273ee9e0c6ca02f69"
RELATIVE = "assets/pc/bundles/scene/56f270161dfd00d357c585cd7c9f4407.unity3d"
MANIFEST = "battle-reincar-delivery.json"
BGM = {"1503116cde263b9b6f6f6feb140790ec": "41eeb09b0d9ede159b7726f84e0433670515775de34d802b29aac4f56a045ab7",
       "de5808c35b16c428b9426684a2a9135c": "1bc99386140d3032cb165b5f194bf3f08477fb2ce011693bea33013953973c24"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def dump(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def build(baseline_delivery, output):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from tools.battle_reincar_patch import repair
    from tools.audit_battle_reincar import scan
    baseline = baseline_delivery / RELATIVE
    old = baseline.read_bytes()
    original_audit = baseline_delivery / "vfx-audit.json"
    if sha(old) != BASE_SHA256 or sha(original_audit.read_bytes()) != ORIGINAL_AUDIT:
        raise ValueError("pinned PR #152 baseline delivery required")
    bgm = {}
    for key, expected in BGM.items():
        data = (baseline_delivery / "assets/pc/bundles/bgm" / (key + ".unity3d")).read_bytes()
        if sha(data) != expected:
            raise ValueError("original lossless BGM pin differs")
        bgm[key] = dict(sha256=expected, bytes=len(data), action="untouched")
    if output.exists() or output.resolve().is_relative_to(baseline_delivery.resolve()):
        raise ValueError("new offline output outside baseline required")
    new = repair(old)
    output.mkdir(parents=True)
    for prefix, data in ((output, new), (output / "previous", old)):
        dest = prefix / RELATIVE
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    shutil.copyfile(original_audit, output / "original-vfx-audit.json")
    result = scan(output / "previous" / RELATIVE, output / RELATIVE, output / "original-vfx-audit.json")
    dump(output / "reincar-audit.json", result)
    tooling = output / "tools"
    tooling.mkdir()
    for name in ("battle_reincar_delivery.py", "audit_battle_reincar.py"):
        shutil.copyfile(Path(__file__).with_name(name), tooling / name)
    manifest = dict(schema="battle-reincar-delivery-v1", installed=False, native_player_verified=False,
                    files=[dict(runtime_path=RELATIVE, bytes=len(new), sha256=sha(new),
                                previous=dict(bytes=len(old), sha256=BASE_SHA256), rollback="restore")],
                    audit_sha256=sha((output / "reincar-audit.json").read_bytes()),
                    original_audit_sha256=ORIGINAL_AUDIT, bgm_unchanged=bgm)
    dump(output / MANIFEST, manifest)
    verify(output)
    return manifest


def verify(root):
    manifest = json.loads((root / MANIFEST).read_bytes())
    rows = manifest.get("files", [])
    if manifest.get("schema") != "battle-reincar-delivery-v1" or len(rows) != 1 or rows[0].get("runtime_path") != RELATIVE:
        raise ValueError("exact one-bundle allowlist required")
    row = rows[0]
    if row.get("previous", {}).get("sha256") != BASE_SHA256 or row.get("rollback") != "restore":
        raise ValueError("PR #152 rollback preimage required")
    for prefix, expected in ((root, row), (root / "previous", row["previous"])):
        path = prefix / RELATIVE
        if not path.resolve().is_relative_to(root.resolve()):
            raise ValueError("delivery path escapes root")
        data = path.read_bytes()
        if len(data) != expected["bytes"] or sha(data) != expected["sha256"]:
            raise ValueError("payload/preimage checksum differs")
    audit = (root / "reincar-audit.json").read_bytes()
    evidence = json.loads(audit)
    expected = dict(schema="battle-reincar-audit-v1", baseline_sha256=BASE_SHA256, candidate_sha256=row["sha256"],
                    issues=[], objects=12551, unchanged_objects=12539, particle_systems=360,
                    unchanged_particle_systems=348, changed_serialized_bytes=24,
                    metadata_and_other_bytes_identical=True, managed_native_signatures_unchanged=1608,
                    rsx_count=0, forbidden_managed_labels=0, uncorrected_color32=0,
                    preserved_color32_objects=327, preserved_color32_corrections=770, dangling_local_references=0,
                    original_audit_sha256=ORIGINAL_AUDIT)
    if sha(audit) != manifest["audit_sha256"] or any(evidence.get(k) != v for k, v in expected.items()):
        raise ValueError("complete bound independent zero-issue audit required")
    targets = evidence.get("targets", [])
    target_ids = {10293, 10353, 10412, 10456, 10497, 10521, 10544, 10522, 10498, 10457, 10413, 10354}
    if (len(targets) != 12 or {r["path_id"] for r in targets} != target_ids
            or any(r["playOnAwake"] is not False or r["emission_enabled"] is not False for r in targets)):
        raise ValueError("twelve disabled portrait emitters required")
    if sha((root / "original-vfx-audit.json").read_bytes()) != ORIGINAL_AUDIT:
        raise ValueError("original color audit differs")
    if {k: v["sha256"] for k, v in manifest.get("bgm_unchanged", {}).items()} != BGM:
        raise ValueError("lossless BGM evidence differs")
    return manifest


def sync(delivery, target_root, *, rollback=False):
    manifest = verify(delivery)
    base = target_root.resolve()
    source_root = delivery.resolve()
    if base.is_relative_to(source_root) or source_root.is_relative_to(base):
        raise ValueError("delivery and target must not overlap")
    target = base / RELATIVE
    if not target.resolve().is_relative_to(base):
        raise ValueError("target escapes root")
    row = manifest["files"][0]
    expected = row if rollback else row["previous"]
    before = target.read_bytes()
    if len(before) != expected["bytes"] or sha(before) != expected["sha256"]:
        raise ValueError("target preimage drift; refusing overwrite")
    payload = (delivery / ("previous" if rollback else "") / RELATIVE).read_bytes()
    desired = row["previous"] if rollback else row
    if len(payload) != desired["bytes"] or sha(payload) != desired["sha256"]:
        raise ValueError("delivery payload changed after verification")
    temporary = None
    try:
        # Same-directory replacement is atomic on the target filesystem. A failed
        # staging write leaves the old file intact; no remove-then-copy window.
        with NamedTemporaryFile(dir=target.parent, prefix=".battle-reincar-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if target.read_bytes() != before or not target.resolve().is_relative_to(base):
            raise ValueError("target changed while staging; refusing overwrite")
        os.replace(temporary, target)
    finally:
        if temporary:
            temporary.unlink(missing_ok=True)
    return dict(files=1, rolled_back=rollback, sha256=sha(payload))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("build")
    p.add_argument("--baseline-delivery", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p = commands.add_parser("verify")
    p.add_argument("--delivery", type=Path, required=True)
    for name in ("install", "rollback"):
        p = commands.add_parser(name)
        p.add_argument("--delivery", type=Path, required=True)
        p.add_argument("--target-root", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "build":
        result = build(args.baseline_delivery, args.output)
    elif args.command == "verify":
        result = verify(args.delivery)
    else:
        result = sync(args.delivery, args.target_root, rollback=args.command == "rollback")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
