"""Explicit preimage-gated install/rollback; default is a read-only plan.

Only the quest archive (and, explicitly, its presentation-manifest row) changes
when the original PC SE already contains title_L1_s. Every existing SE is
fingerprinted. Recovered PS3 title remains a separate inactive offline artifact.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
QUEST = "4313f662f5b84d1790d4e7f1836b45ad.unity3d"
SE = "8374ee1fba90f54f800a690c5dfa1976.unity3d"


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def within(root: Path, relative: str) -> Path:
    value = Path(relative)
    if value.is_absolute() or ".." in value.parts or not value.parts:
        raise ValueError("plain relative path required")
    root = root.resolve()
    path = (root / value).resolve()
    if not path.is_relative_to(root) or path == root:
        raise ValueError("target escapes assets root")
    return path


def atomic(path: Path, payload: bytes) -> None:
    # Replacement is on the same filesystem; keep the previous file untouched
    # until a completely written temporary file is ready.
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix=".p1b-", delete=False) as f:
            temporary = Path(f.name)
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temporary,path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def delivery(directory: Path) -> dict:
    raw = (directory / "manifest.json").read_bytes()
    data = json.loads(raw)
    proof = json.loads((directory / "independent-verification.json").read_bytes())
    if data.get("schema") != "p1b-quest-full-v1" or proof.get("manifest_sha256") != sha(raw) or proof.get("issues") != []:
        raise ValueError("independent verification does not bind this manifest")
    quest = proof["quest"]
    if (quest["container_rows"],quest["particles"],quest["particle_channel_differences"],
        quest["non_native_managed_tags"],quest["rsx_residuals"]) != (152,15,0,0,0):
        raise ValueError("independent quest gates failed")
    inventory = {r["file"]:r for r in data["files"]}
    if len(inventory) != 4 or set(inventory) != {"scene/"+QUEST,"se/"+SE,"title_L1_s.ogg","title/title_L1_s.unity3d"}:
        raise ValueError("unexpected delivery inventory")
    for rel,row in inventory.items():
        path = within(directory,rel)
        if path.stat().st_size != row["bytes"] or sha(path.read_bytes()) != row["sha256"]:
            raise ValueError("delivery changed: "+rel)
    return data


def plan(directory: Path, root: Path, quest_relative: str, se_relative: str,
         presentation_relative: str | None = None) -> list[tuple[str,bytes,bytes]]:
    data = delivery(directory)
    quest, se = within(root,quest_relative),within(root,se_relative)
    if quest.name != QUEST or se.name != SE or quest == se:
        raise ValueError("explicit quest/SE target names required")
    before_q,before_se = quest.read_bytes(),se.read_bytes()
    if sha(before_q) != data["inputs"]["baseline"]["sha256"]:
        raise ValueError("quest preimage is not the pinned #139 baseline")
    if sha(before_se) != data["inputs"]["pc_se"]["sha256"]:
        raise ValueError("SE preimage changed; no existing SE may be overwritten")
    changes = [(quest_relative,before_q,(directory / "scene" / QUEST).read_bytes())]
    new_se = (directory / "se" / SE).read_bytes()
    if new_se != before_se:
        if data["title"]["mode"] != "append_missing_title":
            raise ValueError("existing title must remain untouched")
        changes.append((se_relative,before_se,new_se))
    if "presentation" in quest.parts and presentation_relative is None:
        raise ValueError("presentation archive requires its explicit manifest target")
    if presentation_relative is not None:
        manifest_path = within(root,presentation_relative)
        if manifest_path in (quest,se):
            raise ValueError("manifest target overlaps archive")
        before = manifest_path.read_bytes()
        presentation = json.loads(before)
        # Resolve the original #139 manifest's relative rows, not arbitrary
        # similarly named rows elsewhere in the document.
        matches = [r for r in presentation.get("files",[]) if
                   (manifest_path.parent / r.get("staged_file",r["file"])).resolve() == quest]
        if len(matches) != 1 or matches[0].get("sha256") != sha(before_q) or matches[0].get("bytes") != len(before_q):
            raise ValueError("presentation row/preimage mismatch")
        matches[0].update(sha256=sha(changes[0][2]),bytes=len(changes[0][2]))
        # Keep the descriptive quest proof in step with the authoritative row.
        meta = presentation.get("quest_assets",{})
        if meta.get("sha256") == sha(before_q):
            meta.update(sha256=sha(changes[0][2]),bytes=len(changes[0][2]),
                        proof=data["quest"],source_status="repacked_original")
        changes.append((presentation_relative,before,(json.dumps(presentation,ensure_ascii=False,indent=2)+"\n").encode()))
    return changes


def install(directory: Path, root: Path, changes: list, backup: Path) -> Path:
    resolved_root, resolved_backup = root.resolve(),backup.resolve()
    if backup.exists() or resolved_backup.is_relative_to(resolved_root) or resolved_root.is_relative_to(resolved_backup):
        raise ValueError("new backup directory outside the target assets root required")
    if resolved_backup.is_relative_to(directory.resolve()) or directory.resolve().is_relative_to(resolved_backup):
        raise ValueError("backup overlaps immutable delivery")
    # Check every preimage before any target mutation or backup creation.
    for rel,before,_ in changes:
        if within(root,rel).read_bytes() != before:
            raise ValueError("preimage changed after plan: "+rel)
    backup.mkdir(parents=True)
    records = []
    for i,(rel,before,after) in enumerate(changes):
        name = f"{i:03}.before"
        (backup / name).write_bytes(before)
        records.append(dict(file=rel,backup=name,before_sha256=sha(before),after_sha256=sha(after)))
    receipt = backup / "receipt.json"
    receipt.write_text(json.dumps(dict(schema="p1b-rollback-v1",root=str(resolved_root),files=records),indent=2)+"\n",encoding="utf-8")
    done = []
    try:
        for rel,before,after in changes:
            if within(root,rel).read_bytes() != before:
                raise ValueError("preimage raced during apply: "+rel)
            atomic(within(root,rel),after)
            done.append((rel,before))
        for rel,_,after in changes:
            if within(root,rel).read_bytes() != after:
                raise ValueError("postimage verification failed: "+rel)
    except BaseException:
        for rel,before in reversed(done):
            atomic(within(root,rel),before)
        raise
    return receipt


def rollback(receipt: Path, apply: bool = False) -> list[str]:
    info = json.loads(receipt.read_bytes())
    if info.get("schema") != "p1b-rollback-v1":
        raise ValueError("unknown rollback receipt")
    root = Path(info["root"])
    restores = []
    seen = set()
    for row in info["files"]:
        target = within(root,row["file"])
        if target in seen:
            raise ValueError("duplicate rollback target")
        seen.add(target)
        before = within(receipt.parent,row["backup"]).read_bytes()
        if sha(before) != row["before_sha256"] or sha(target.read_bytes()) != row["after_sha256"]:
            raise ValueError("rollback fingerprint changed: "+row["file"])
        restores.append((target,before))
    if apply:
        applied = []
        try:
            for target,before in reversed(restores):
                current = target.read_bytes()
                atomic(target,before)
                applied.append((target,current))
        except BaseException:
            for target,current in reversed(applied):
                atomic(target,current)
            raise
    return [str(p) for p,_ in restores]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify",type=Path)
    p.add_argument("--ffmpeg",type=Path)
    p.add_argument("--delivery",type=Path)
    p.add_argument("--assets-root",type=Path)
    p.add_argument("--quest-relative")
    p.add_argument("--se-relative")
    p.add_argument("--presentation-relative")
    p.add_argument("--backup",type=Path)
    p.add_argument("--rollback",type=Path)
    p.add_argument("--apply",action="store_true")
    a = p.parse_args()
    if a.verify:
        if not a.ffmpeg or a.apply or a.rollback:
            p.error("--verify requires --ffmpeg and is read-only")
        from tools.verify_p1b_quest_assets import verify
        print(json.dumps(verify(a.verify,a.ffmpeg),indent=2))
    elif a.rollback:
        print(json.dumps(dict(restored=a.apply,files=rollback(a.rollback,a.apply)),indent=2))
    else:
        if not all((a.delivery,a.assets_root,a.quest_relative,a.se_relative)) or a.apply and not a.backup:
            p.error("install requires delivery/root/quest-relative/se-relative; --apply also requires --backup")
        changes = plan(a.delivery,a.assets_root,a.quest_relative,a.se_relative,a.presentation_relative)
        receipt = install(a.delivery,a.assets_root,changes,a.backup) if a.apply else None
        print(json.dumps(dict(applied=a.apply,files=[r[0] for r in changes],receipt=str(receipt) if receipt else None),indent=2))


if __name__ == "__main__":
    main()
