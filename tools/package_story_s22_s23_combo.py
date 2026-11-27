"""Package reviewed S22 gameplay and S23 dialogue/art; never install runtime files."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.package_story_stage22 import BACKEND
from tools.sync_story_combo import verify_archive

BASE = "31d89d32061ca12cd2ab9ee163d839a66ea8c5a7"


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def package(stage22: Path, combo: Path, commit: str, output: Path, presentation: Path | None = None):
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise ValueError("full source commit required")
    readback = json.loads((combo/"native-readback.json").read_bytes())
    visuals = json.loads((combo/"visuals/manifest.json").read_bytes())
    fallback = stage22/"visual-fallback"
    originals = stage22/"reward-icons-v2"
    icons = json.loads((fallback/"manifest.json").read_bytes())
    repacked = json.loads((originals/"manifest.json").read_bytes())
    if (readback["issues"] or readback["scripts"]["bundles"] != 20 or readback["scripts"]["messages"] != 428 or
            readback["visuals"]["bundles"] != 47 or not visuals["runtime_integrated"]):
        raise ValueError("native readback gate incomplete")
    if icons["coverage"] != dict(original_asset=123, repacked_original=17, visual_fallback=537):
        raise ValueError("677 reward icon gate incomplete")
    sources = {"server/"+name: ROOT/name for name in BACKEND}
    for name in ("story-patrol-s23-inputs.json", "story-patrol-dialogue-s23.json", "story-patrol-visual-fallback.json"):
        sources["server/config/"+name] = ROOT/"config"/name
    sources["assets/pc/tables/reward03_questIndex.json"] = stage22/"review-tables/reward03_questIndex.json"
    for row in readback["scripts"]["files"]:
        path = combo/"scripts"/row["file"]
        if digest(path) != row["sha256"]:
            raise ValueError("script changed since readback")
        sources["assets/pc/patrol-first-two/stq/"+path.name] = path
    app = stage22/"app.unity3d"
    if digest(app) != json.loads((stage22/"assets-readback.json").read_bytes())["appSha256"]:
        raise ValueError("S22 client app changed since reviewed IL validation")
    sources["assets/pc/patrol-first-two/app.unity3d"] = app
    if len(repacked["icons"]) != 13:
        raise ValueError("thirteen original icon bundles required")
    for row in repacked["icons"]:
        sources["assets/pc/bundles/item/"+row["file"]] = originals/row["file"]
    for row in icons["items"]:
        if row["assetClass"] == "visual_fallback":
            path = fallback/row["file"]
            if digest(path) != row["bundleSha256"]:
                raise ValueError("fallback icon changed")
            sources["assets/pc/story-reward-visual-fallback/"+row["file"]] = path
    sources["assets/pc/story-reward-visual-fallback/manifest.json"] = fallback/"manifest.json"
    for row in visuals["mappings"]:
        if not row["preserved"]:
            path = combo/"visuals"/row["file"]
            if digest(path) != row["sha256"]:
                raise ValueError("visual changed since readback")
            sources["assets/pc/"+row["runtime_path"]] = path
    sources["assets/pc/patrol-first-two/manifest.json"] = combo/"visuals/manifest.json"
    presentation_coverage = None
    if presentation is not None:
        from tools.verify_story_combo import verify_presentation
        candidate = verify_presentation(presentation)
        for row in candidate["files"]:
            sources["assets/pc/patrol-first-two/presentation/"+row["file"]] = presentation/row["staged_file"]
        sources["assets/pc/patrol-first-two/presentation/presentation-manifest.json"] = presentation/"presentation-manifest.json"
        sources["server/app/transport/patrol_assets.py"] = ROOT/"app/transport/patrol_assets.py"
        sources["server/config/story-presentation-assets.json"] = ROOT/"config/story-presentation-assets.json"
        presentation_coverage = dict(files=len(candidate["files"]), scripts=20,
                                     collectionPortraits=len(candidate["characters"]), bgm=10,
                                     footsteps=12, appearanceClips=candidate["sounds"]["appearance_clips"])
    records = [dict(runtimePath=name, bytes=path.stat().st_size, sha256=digest(path))
               for name, path in sorted(sources.items())]
    # Check actual merged source bytes, including new compiler/tests, so squash merges work too.
    changes = subprocess.check_output(["git", "diff", "--name-only", BASE, commit], cwd=ROOT).decode().splitlines()
    gates = [dict(path=name, sha256=hashlib.sha256(subprocess.check_output(
        ["git", "show", commit+":"+name], cwd=ROOT)).hexdigest())
        for name in merge_gate_paths(changes, sources)]
    if not gates or subprocess.call(["git", "diff", "--quiet", commit, "--", *sources_to_repo_paths(sources)], cwd=ROOT):
        raise ValueError("package source must be committed")
    manifest = dict(schema="story-s22-s23-combo-delivery-v1", sourceCommit=commit, baseCommit=BASE,
        runtime_integrated=True, runtimeFiles=len(records), runtimeBytes=sum(r["bytes"] for r in records),
        files=records, mergeGateFiles=gates, stage22AppSha256=digest(app),
        coverage=dict(scripts=20, messages=428, visualRepacked=47, visualPreserved=11,
                      rewardOriginalBundles=13, rewardFallbackBundles=537, rewardItems=677),
        rootAssetRevisionBumpRequired=True, containsPrivateSnapshots=False,
        activation="After merge: validate source bytes on origin/main; back up allowlisted files; sync together; raise existing local rootRevision; restart the existing local instance.",
        rollback="Use the private backup restore list, including rootRevision; original preserved images remain untouched.")
    if presentation_coverage:
        manifest["coverage"]["presentation"] = presentation_coverage
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, path in sorted(sources.items()):
            archive.writestr(name, path.read_bytes())
        archive.writestr("deployment-manifest.json", json.dumps(manifest, ensure_ascii=False, indent=2)+"\n")
        archive.writestr("sync-story-combo.py", (ROOT/"tools/sync_story_combo.py").read_bytes())
    verify_archive(output)
    return dict(sourceCommit=commit, runtimeFiles=len(records), runtimeBytes=manifest["runtimeBytes"],
                zipEntries=len(records)+2, archiveBytes=output.stat().st_size, archiveSha256=digest(output), runtimeModified=False)


def sources_to_repo_paths(sources):
    return [name.removeprefix("server/") for name in sources if name.startswith("server/")] + ["tools", "tests"]


def merge_gate_paths(changes, sources):
    # An unchanged payload can still overwrite newer main code at deployment.
    # Include every shipped server source, even docs carried by BACKEND.
    return sorted({name for name in changes if not name.startswith("docs/")} |
                  {name.removeprefix("server/") for name in sources if name.startswith("server/")})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ("stage22", "combo", "out"):
        parser.add_argument("--"+flag, required=True, type=Path)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--presentation", type=Path, help="include the complete read-back B presentation overlay, client and withdrawable music pack")
    args = parser.parse_args()
    print(json.dumps(package(args.stage22, args.combo, args.commit, args.out, args.presentation)))


if __name__ == "__main__":
    main()
