"""Package only reviewed Stage 2.2 runtime files; never install or include QA saves."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BACKEND = (
    "app/business/story_quest.py", "app/business/story_rewards.py", "app/business/skill_growth.py",
    "app/business/local_compat/local_player_reset.py", "app/tables.py", "app/transport/static.py",
    "app/transport/reward_icon_fallback.py", "config/story-quest-stage21.json",
    "config/story-reward-icon-fallback.json", "config/story-reward-icons-stage22.json",
    "docs/analysis/server_tables.tsv",
)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--review", required=True, type=Path)
    p.add_argument("--fallback", required=True, type=Path)
    p.add_argument("--original-icons", required=True, type=Path)
    p.add_argument("--commit", required=True)
    p.add_argument("--out", required=True, type=Path)
    a = p.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", a.commit):
        p.error("--commit must be a reviewed full commit SHA")
    manifest = json.loads((a.fallback/"manifest.json").read_bytes())
    if manifest["coverage"] != dict(original_asset=123, repacked_original=17, visual_fallback=537):
        p.error("677-item icon coverage has not passed")
    sources = {"server/"+name:ROOT/name for name in BACKEND}
    sources["assets/pc/tables/reward03_questIndex.json"] = a.review/"review-tables/reward03_questIndex.json"
    scripts = list((a.review/"scripts").glob("*.unity3d"))
    if len(scripts) != 20:
        p.error("exactly twenty reviewed scripts required")
    for path in scripts:
        sources["assets/pc/patrol-first-two/stq/"+path.name] = path
    sources["assets/pc/patrol-first-two/app.unity3d"] = a.review/"app.unity3d"
    repacked = json.loads((a.original_icons/"manifest.json").read_bytes())
    for row in repacked["icons"]:
        sources["assets/pc/bundles/item/"+row["file"]] = a.original_icons/row["file"]
    for row in manifest["items"]:
        if row["assetClass"] == "visual_fallback":
            sources["assets/pc/story-reward-visual-fallback/"+row["file"]] = a.fallback/row["file"]
    sources["assets/pc/story-reward-visual-fallback/manifest.json"] = a.fallback/"manifest.json"
    records = [dict(runtimePath=name, bytes=path.stat().st_size,
                    sha256=hashlib.sha256(path.read_bytes()).hexdigest()) for name,path in sorted(sources.items())]
    package = dict(sourceCommit=a.commit, runtimeFiles=len(records), originalTablesReplaced=["reward03_questIndex.json (new table only)"],
        rootAssetRevisionBumpRequired=True, originalRewardTablesChanged=False,
        activation="After merge only: back up touched files privately; sync this allowlist as one batch; raise the existing local root asset revision; restart only the existing local instance.",
        rollback="Restore touched backend/app/scripts from backup and disable the fallback policy; original assets always take precedence; bump the root revision on replacement/withdrawal.",
        containsPrivateSnapshots=False, files=records)
    with zipfile.ZipFile(a.out, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in sorted(sources.items()):
            archive.writestr(name, path.read_bytes())
        archive.writestr("deployment-manifest.json", json.dumps(package, ensure_ascii=False, indent=2)+"\n")
    with zipfile.ZipFile(a.out) as archive:
        if archive.testzip() is not None:
            raise ValueError("corrupt deployment archive")
        for row in records:
            if hashlib.sha256(archive.read(row["runtimePath"])).hexdigest() != row["sha256"]:
                raise ValueError("deployment archive readback mismatch")
    print(json.dumps(dict(runtimeFiles=len(records), archiveBytes=a.out.stat().st_size,
        archiveSha256=hashlib.sha256(a.out.read_bytes()).hexdigest(), runtimeModified=False)))


if __name__ == "__main__":
    main()
