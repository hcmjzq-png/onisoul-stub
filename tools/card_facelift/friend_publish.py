"""Publish friend v3 bundles to the existing local test profile and replay their URLs."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
from pathlib import Path
import re
import shutil

from app import environment
from app.assets.legacy_pc import request_file
from tools.card_facelift.batch import write_json
from tools.card_facelift.bundles import sha
from tools.card_facelift.deploy import disjoint_backup, merge_activation, require_runtime
from tools.card_facelift.friend_audit import read_json
from tools.card_facelift.friend_table import TABLE_FILE, TABLE_RELATIVE
from tools.card_facelift.friend_v3 import SCHEMA
from tools.card_facelift.rollback import rollback, under, write

PORTS = (80, 18081, 18082)
CARD = re.compile(r"chara\d+_\d{5}_(?:01|03|05|07)")
FINGERPRINT = re.compile(r"[0-9a-f]{32}\.unity3d")


def get(port: int, path: str) -> bytes:
    connection = HTTPConnection("127.0.0.1", port, timeout=45)
    try:
        connection.request("GET", path, headers={"Cache-Control": "no-cache"})
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError(f"HTTP {response.status} on {port} {path}")
            return response.read()
    finally:
        connection.close()


def health(instance: str, ports: tuple[int, ...] = PORTS) -> dict:
    result = {}
    for port in ports:
        body = json.loads(get(port, "/client/status"))
        if (body.get("instance_id") != instance or body.get("environment") != "local-test"
                or body.get("service") != "onisoul-stub" or body.get("status") != "up"):
            raise ValueError(f"port {port} is not the expected local test instance")
        result[port] = 200
    return result


def payload_rows(stage: Path) -> tuple[dict, list[dict]]:
    manifest = read_json(stage / "manifest.json")
    if manifest["schema"] != SCHEMA:
        raise ValueError("invalid friend v3 manifest")
    rows = [row for row in manifest["rows"] if row["status"] == "built"]
    seen = set()
    for row in rows:
        logical = row["logical"]
        if (not CARD.fullmatch(logical) or row["filename"] != request_file(logical)
                or row["filename"] in seen):
            raise ValueError("invalid or duplicate friend v3 target")
        seen.add(row["filename"])
    if not rows:
        raise ValueError("no approved v3 bundles")
    return manifest, rows


def clear_cache(assets: Path, names: list[str]) -> int:
    removed = 0
    for filename in names:
        if not FINGERPRINT.fullmatch(filename):
            raise ValueError("invalid character request hash")
        relative = f"derived-character-bundles/v1/chara/{Path(filename).stem}"
        folder = assets / relative
        if under(assets, relative) != folder:
            raise ValueError("derived card slot is redirected")
        if not folder.is_dir():
            continue
        for path in folder.iterdir():
            if path.is_file() and not path.is_symlink() and FINGERPRINT.fullmatch(path.name):
                path.unlink()
                removed += 1
    return removed


def install(stage: Path, root: Path, backup: Path, instance: str) -> dict:
    stage, root, backup = stage.resolve(), root.resolve(), backup.resolve()
    require_runtime(root)
    if environment.identity()["instance_id"] != instance:
        raise ValueError("operator profile and replay instance differ")
    disjoint_backup(backup, root, stage)
    health(instance, (18081,))
    manifest, rows = payload_rows(stage)
    release = manifest["release"]
    if not re.fullmatch(r"local-library-captured-r\d+-\d{8}", release):
        raise ValueError("invalid current catalogue release")
    assets = root / "assets/pc"
    active_path = f"{release}/active.json"
    active = under(assets, active_path).read_bytes()
    if sha(active) != manifest["active_before_sha256"]:
        raise ValueError("active catalogue changed after build")
    publication = json.loads(active)
    additions = {f"chara/{row['filename']}": row["sha256"] for row in rows}
    if additions.keys() & set(publication["bundles"]):
        raise ValueError("an audited missing slot is now in the catalogue")
    table = manifest.get("table")
    saved_files = {active_path: active}
    if table:
        if table["relative"] != TABLE_RELATIVE or TABLE_RELATIVE not in publication["bundles"]:
            raise ValueError("invalid published tableAssets target")
        table_path = f"{release}/{TABLE_RELATIVE}"
        original_table = under(assets, table_path).read_bytes()
        if sha(original_table) != table["before_sha256"]:
            raise ValueError("published tableAssets changed after build")
        saved_files[table_path] = original_table
        additions[TABLE_RELATIVE] = table["sha256"]
    updated = merge_activation(publication, additions, release)
    if table:
        updated["tableRevision"] += 1
    activation = (json.dumps(updated, ensure_ascii=False, indent=2) + "\n").encode()
    plan = []
    for row in rows:
        relative = f"{release}/chara/{row['filename']}"
        if under(assets, relative).exists() or under(assets, f"bundles/chara/{row['filename']}").exists():
            raise ValueError("an audited missing slot is now occupied: " + row["logical"])
        path = under(stage, f"payload/{row['filename']}")
        if sha(path.read_bytes()) != row["sha256"]:
            raise ValueError("staged payload digest differs: " + row["logical"])
        plan.append((relative, path, row["sha256"]))
    if table:
        path = under(stage, f"payload/{TABLE_FILE}")
        if sha(path.read_bytes()) != table["sha256"]:
            raise ValueError("staged tableAssets digest differs")
        plan.append((table_path, path, table["sha256"]))
    backup.mkdir(parents=True, exist_ok=False)
    for relative, original in saved_files.items():
        write(under(backup, f"files/{relative}"), original)
    state = dict(schema="card-facelift-rollback-v1", runtime_root=str(root), bundle_count=len(rows),
                 table_replaced=bool(table),
                 files=[dict(file=name, existed=name in saved_files,
                             before_sha256=sha(saved_files[name]) if name in saved_files else None,
                             applied_sha256=digest)
                        for name, _, digest in plan])
    state["files"].append(dict(file=active_path, existed=True, before_sha256=sha(active),
                               applied_sha256=sha(activation)))
    write_json(backup / "restore.json", state)
    shutil.copyfile(Path(__file__).with_name("rollback.py"), backup / "rollback.py")
    try:
        for relative, source, expected in plan:
            blob = source.read_bytes()
            target = under(assets, relative)
            current = target.read_bytes() if target.is_file() else None
            if sha(blob) != expected or current != saved_files.get(relative):
                raise ValueError("source or target changed during publication: " + relative)
            write(target, blob)
        if under(assets, active_path).read_bytes() != active:
            raise ValueError("active catalogue changed during publication")
        write(under(assets, active_path), activation)
    except BaseException:
        # The rollback checks any intervening writes before restoring a target.
        rollback(backup)
        raise
    removed = clear_cache(assets, [row["filename"] for row in rows])
    return dict(installed=len(rows), overwritten=len(saved_files), cleared_cache_files=removed,
                root_revision=updated["rootRevision"], table_revision=updated["tableRevision"])


def replay_row(row: dict) -> dict:
    for route in ("assets", "assets2"):
        url = f"/client/pc/jp/{route}/chara/{row['filename']}"
        if sha(get(80, url)) != row["sha256"]:
            raise ValueError(f"{url} returned different bytes from the verified v3 bundle")
    return dict(logical=row["logical"], assets=200, assets2=200, sha256=row["sha256"])


def replay(stage: Path, instance: str, workers: int) -> dict:
    status = health(instance)
    manifest, rows = payload_rows(stage)
    table = manifest.get("table")
    table_requests = 0
    if table:
        for route in ("assets", "assets2"):
            if sha(get(80, f"/client/pc/jp/{route}/{TABLE_RELATIVE}")) != table["sha256"]:
                raise ValueError(f"{route} returned different bytes from the verified tableAssets")
            table_requests += 1
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(replay_row, rows))
    return dict(health=status, resource_requests=2 * len(results), table_requests=table_requests, rows=results)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest="action", required=True)
    apply = modes.add_parser("install")
    verify = modes.add_parser("replay")
    for action in (apply, verify):
        action.add_argument("--stage", type=Path, required=True)
        action.add_argument("--instance", required=True)
    apply.add_argument("--runtime", type=Path, required=True)
    apply.add_argument("--backup", type=Path, required=True)
    verify.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    if args.action == "install":
        result = install(args.stage, args.runtime, args.backup, args.instance)
    else:
        result = replay(args.stage, args.instance, args.workers)
    write_json(args.stage / (args.action + ".json"), result)
    print(json.dumps({key: value for key, value in result.items() if key != "rows"}))


if __name__ == "__main__":
    main()
