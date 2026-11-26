"""Local, optional reward icon overlay; genuine URLs take precedence.

The manifest is a per-item configuration/provenance ledger. No item/reward table
is rewritten. Removing this directory or disabling the policy withdraws it.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from app import environment, paths

POLICY_PATH = Path(paths.CONFIG_DIR) / "story-reward-icon-fallback.json"


def resolve(files, parts):
    if environment.identity().get("environment") != "local-test":
        return None
    if (len(parts) != 6 or parts[:3] != ["client", "pc", "jp"]
            or parts[3] not in {"assets", "assets2"} or parts[4] != "item"):
        return None
    policy_path = files.reward_icon_policy_path or POLICY_PATH
    if not policy_path.is_file():
        return None
    policy = json.loads(policy_path.read_text(encoding="utf-8"))
    if not policy.get("enabled"):
        return None
    directory_name = policy["directory"]
    if directory_name in {"", ".", ".."} or Path(directory_name).name != directory_name:
        raise ValueError("unsafe reward icon overlay directory")
    directory = files.reward_icon_fallback_dir or files.bundle_dir.parent / directory_name
    manifest_name = policy.get("manifest", "manifest.json")
    if (not isinstance(manifest_name, str) or manifest_name in {"", ".", ".."}
            or "/" in manifest_name or "\\" in manifest_name or Path(manifest_name).name != manifest_name):
        raise ValueError("unsafe reward icon manifest filename")
    manifest_path = directory / manifest_name
    if not manifest_path.resolve().is_relative_to(directory.resolve()):
        raise ValueError("unsafe reward icon manifest path")
    if not manifest_path.is_file():
        return None
    signature = (str(manifest_path), policy["policyVersion"], manifest_path.stat().st_mtime_ns,
                 manifest_path.stat().st_size)
    if getattr(files, "_reward_icon_signature", None) != signature:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not manifest.get("enabled"):
            return None
        if manifest.get("policyVersion") != policy["policyVersion"]:
            raise ValueError("reward icon manifest policy mismatch")
        published = {}
        for row in manifest["items"]:
            if row["assetClass"] != "visual_fallback":
                continue
            expected = hashlib.md5(row["icon"].encode("utf-16le")).hexdigest()+".unity3d"
            if row["file"] != "item/"+expected:
                raise ValueError("unsafe reward icon fallback binding")
            record = (row["file"], row["bundleSha256"])
            if expected in published and published[expected] != record:
                raise ValueError("conflicting reward icon fallback binding")
            published[expected] = record
        files._reward_icon_signature, files._reward_icon_published = signature, published
    record = files._reward_icon_published.get(parts[5])
    if record is None:
        return None
    # Do not cache substituted images across an original replacement/withdrawal.
    return files._file(directory, Path(record[0]), cache_control="no-store")
