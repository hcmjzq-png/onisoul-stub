"""Explicit, hash-gated, per-file atomic install/rollback for v2 plates only.

No services, database, cache or scene operations. A durable external receipt and
verified backups allow recovery after interruption. Concurrent operators must
not edit the target during a transaction; later edits fail closed on rollback.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.skillplate_calligraphy import ORIGINAL_PATH, ORIGINAL_SHA256, protect_original
from tools.verify_skillplates_v2 import MANIFEST, digest, verify


def target_path(root: Path, relative: str) -> Path:
    protect_original(relative)
    if not re.fullmatch(r"bundles/skillplate/[a-f0-9]{32}\.unity3d",relative):
        raise ValueError("only canonical skillplate paths may be mutated")
    path=root/relative
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        raise ValueError("skillplate path escapes target or is a symlink")
    return path


def original_guard(target: Path) -> None:
    path=target/ORIGINAL_PATH
    if not path.is_file() or path.is_symlink() or digest(path.read_bytes())!=ORIGINAL_SHA256:
        raise ValueError("protected original is missing or changed; no writes allowed")


def receipt_write(path: Path, state: dict) -> None:
    temp=path.with_suffix(".tmp")
    with temp.open("w",encoding="utf-8") as stream:
        json.dump(state,stream,ensure_ascii=False,indent=2)
        stream.write("\n")
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


def publish(path: Path, blob: bytes) -> None:
    protect_original(str(path))
    temp=path.with_name(path.name+".skillplate-v2-new")
    with temp.open("xb") as stream:
        stream.write(blob)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp,path)


def install(delivery: Path, target: Path, receipt: Path) -> dict:
    # Do the cheap protected-path checks before any potentially expensive scan.
    manifest=json.loads((delivery/MANIFEST).read_text("utf-8"))
    for row in manifest["skillplates"]:
        protect_original(row["path"],row["images"])
    original_guard(target)
    if receipt.parent.exists():
        raise ValueError("receipt directory must be new")
    for protected in (delivery,target):
        if receipt.parent.resolve().is_relative_to(protected.resolve()) or protected.resolve().is_relative_to(receipt.parent.resolve()):
            raise ValueError("receipt must be outside delivery and target")
    state=dict(schema_version=2,target=str(target.resolve()),status="installing",files=[],
               manifest_sha256=digest((delivery/MANIFEST).read_bytes()),original_sha256=ORIGINAL_SHA256)
    # Full preflight: an unknown/missing file refuses the ENTIRE transaction.
    backups={}
    for index,row in enumerate(manifest["skillplates"]):
        path=target_path(target,row["path"])
        if not path.is_file():
            raise ValueError("strict preimage missing: "+row["path"])
        blob=path.read_bytes()
        old=digest(blob)
        if old not in row["preimages"]:
            raise ValueError("strict preimage refusal: "+row["path"])
        if path.with_name(path.name+".skillplate-v2-new").exists():
            raise ValueError("unfinished transaction temporary file exists")
        backup=f"backup-{index:03d}.unity3d"
        backups[backup]=blob
        state["files"].append(dict(path=row["path"],sha256=row["sha256"],previous_sha256=old,
                                   backup=backup,installed=False))
    verify(delivery,write_report=False)
    receipt.parent.mkdir(parents=True)
    for name,blob in backups.items():
        with (receipt.parent/name).open("xb") as stream:
            stream.write(blob)
    receipt_write(receipt,state)
    try:
        for row in state["files"]:
            path=target_path(target,row["path"])
            blob=(delivery/row["path"]).read_bytes()
            if digest(blob)!=row["sha256"] or digest(path.read_bytes())!=row["previous_sha256"]:
                raise ValueError("delivery or preimage changed during installation")
            row["installed"]=True
            receipt_write(receipt,state)  # intent is durable BEFORE publication
            publish(path,blob)
        original_guard(target)
    except BaseException:
        # A crash still uses the same receipt when the operator resumes rollback.
        rollback(receipt)
        raise
    state["status"]="installed"
    receipt_write(receipt,state)
    return dict(status="installed",files=len(state["files"]))


def rollback(receipt: Path) -> dict:
    state=json.loads(receipt.read_text("utf-8"))
    if state.get("schema_version")!=2 or state.get("original_sha256")!=ORIGINAL_SHA256:
        raise ValueError("invalid v2 rollback receipt")
    target=Path(state["target"])
    original_guard(target)
    seen=set()
    for row in state["files"]:
        target_path(target,row["path"])  # protect even uninstalled forged rows
        if row["path"] in seen or not re.fullmatch(r"backup-\d{3}\.unity3d",row["backup"]):
            raise ValueError("unsafe/duplicate receipt record")
        seen.add(row["path"])
    if state["status"]=="rolled_back":
        return dict(status="rolled_back",files=0)
    rows=[r for r in state["files"] if r["installed"]]
    # Refuse all writes if ANY current byte or backup changed.
    for row in rows:
        path=target_path(target,row["path"])
        if not path.is_file() or digest(path.read_bytes()) not in (row["sha256"],row["previous_sha256"]):
            raise ValueError("refusing rollback of subsequently changed file: "+row["path"])
        backup=receipt.parent/row["backup"]
        if backup.is_symlink() or digest(backup.read_bytes())!=row["previous_sha256"]:
            raise ValueError("rollback backup changed")
        temp=path.with_name(path.name+".skillplate-v2-new")
        if temp.exists() and digest(temp.read_bytes()) not in (row["sha256"],row["previous_sha256"]):
            raise ValueError("interrupted temporary file differs")
    for row in reversed(rows):
        path=target_path(target,row["path"])
        temp=path.with_name(path.name+".skillplate-v2-new")
        if temp.exists():
            temp.unlink()
        publish(path,(receipt.parent/row["backup"]).read_bytes())
        row["installed"]=False
        receipt_write(receipt,state)
    original_guard(target)
    state["status"]="rolled_back"
    receipt_write(receipt,state)
    return dict(status="rolled_back",files=len(rows))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    add=sub.add_parser("install")
    for arg in ("delivery","target","receipt"):
        add.add_argument("--"+arg,type=Path,required=True)
    sub.add_parser("rollback").add_argument("--receipt",type=Path,required=True)
    args=parser.parse_args()
    result=install(args.delivery,args.target,args.receipt) if args.command=="install" else rollback(args.receipt)
    print(json.dumps(result))
