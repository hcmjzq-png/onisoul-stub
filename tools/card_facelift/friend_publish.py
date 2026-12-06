"""Publish and verify the v12 batch on the existing local test instance."""
from __future__ import annotations

import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
import json
import math
import os
from pathlib import Path
import re
import shutil

from app import environment
from app.assets.legacy_pc import request_file
from tools.card_facelift.batch import write_json
from tools.card_facelift.bundles import inspect_bundle, sha
from tools.card_facelift.deploy import disjoint_backup, merge_activation, require_runtime
from tools.card_facelift.friend_table import TABLE_FILE, TABLE_RELATIVE, character_document
from tools.card_facelift.friend_v12 import CARD, COUNTS, DIGEST, RELEASE, SCHEMA, TABLE_ROWS
from tools.card_facelift.rollback import rollback, under, write

PORTS = (80, 18081, 18082)
FINGERPRINT = re.compile(r"[0-9a-f]{32}\.unity3d")
CARD_SUFFIXES = ("_1_03", "_1_02")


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


def health(instance: str, ports: tuple[int, ...] = PORTS) -> dict[int, int]:
    for port in ports:
        body = json.loads(get(port, "/client/status"))
        if (body.get("instance_id") != instance or body.get("environment") != "local-test"
                or body.get("service") != "onisoul-stub" or body.get("status") != "up"):
            raise ValueError(f"port {port} is not the expected local test instance")
    return dict.fromkeys(ports, 200)


def read_manifest(stage: Path) -> dict:
    manifest = json.loads((stage / "manifest.json").read_bytes())
    rows = manifest["rows"]
    if (manifest["schema"] != SCHEMA or not RELEASE.fullmatch(manifest["release"])
            or Counter(row["grade"] for row in rows) != COUNTS
            or len({row["filename"] for row in rows}) != sum(COUNTS.values())):
        raise ValueError("invalid v12 release or cohort")
    for row in rows:
        logical = row["logical"]
        match = CARD.fullmatch(logical)
        if (not match or int(match[3]) != row["grade"] or row["filename"] != request_file(logical)
                or not all(DIGEST.fullmatch(row[key]) for key in ("sha256", "v3_sha256"))):
            raise ValueError(f"invalid v12 publication target: {logical}")
    table = manifest["table"]
    if table["relative"] != TABLE_RELATIVE or len(table["restored"]) != TABLE_ROWS:
        raise ValueError("invalid v12 table target or image key count")
    return manifest


def clear_cache(assets: Path, names: list[str]) -> int:
    removed = 0
    for filename in names:
        if not FINGERPRINT.fullmatch(filename):
            raise ValueError("invalid character request hash")
        relative = f"derived-character-bundles/v1/chara/{Path(filename).stem}"
        folder = under(assets, relative)
        if folder != assets / relative:
            raise ValueError("derived card slot is redirected")
        if folder.is_dir():
            for path in folder.iterdir():
                if path.is_file() and not path.is_symlink() and FINGERPRINT.fullmatch(path.name):
                    path.unlink()
                    removed += 1
    return removed


def sample_rows(rows: list[dict]) -> list[dict]:
    by_style = {}
    for row in rows:
        by_style.setdefault((row["grade"], row["faction"]), row)
    return list(by_style.values())


def file_hash(path: Path) -> str | None:
    return sha(path.read_bytes()) if path.is_file() else None


def install(stage: Path, root: Path, backup: Path, instance: str) -> dict:
    stage, root, backup = stage.resolve(), root.resolve(), backup.resolve()
    require_runtime(root)
    if environment.identity()["instance_id"] != instance:
        raise ValueError("operator profile and replay instance differ")
    disjoint_backup(backup, root, stage)
    health(instance, (18081,))
    manifest = read_manifest(stage)
    release = manifest["release"]
    assets = root / "assets/pc"
    active_path = f"{release}/active.json"
    active = under(assets, active_path).read_bytes()
    if sha(active) != manifest["active_before_sha256"]:
        raise ValueError("active catalogue changed after build")
    publication = json.loads(active)
    published = publication["bundles"]
    rows = manifest["rows"]
    table = manifest["table"]
    if TABLE_RELATIVE not in published:
        raise ValueError("existing catalogue lacks the published supply table")
    revision = publication["tableRevision"]
    if type(revision) not in (int, float) or not math.isfinite(revision) or not 0 <= revision < 10**12:
        raise ValueError("invalid current tableRevision")
    additions = {f"chara/{row['filename']}": row["sha256"] for row in rows}
    additions[TABLE_RELATIVE] = table["sha256"]
    updated = merge_activation(publication, additions, release)
    updated["tableRevision"] = revision + 1

    plan = []
    previous_pixels = {}
    samples = {row["filename"] for row in sample_rows(rows)}
    for row in rows:
        filename = row["filename"]
        key = f"chara/{filename}"
        relative = f"{release}/{key}"
        target = under(assets, relative)
        current = file_hash(target)
        if (under(assets, f"bundles/{key}").exists() or (current is not None) != (key in published)
                or current not in {None, row["v3_sha256"]}
                or isinstance(published, dict) and key in published and published[key] != current):
            raise ValueError(f"target is neither missing nor the approved V3 bundle: {row['logical']}")
        if current is not None and filename in samples:
            info = inspect_bundle(target.read_bytes(), row["logical"], CARD_SUFFIXES)
            previous_pixels[filename] = {suffix: value["rgba_sha256"] for suffix, value in info["textures"].items()}
        plan.append((relative, under(stage, f"payload/{filename}"), current, row["sha256"]))
    table_path = f"{release}/{TABLE_RELATIVE}"
    if file_hash(under(assets, table_path)) != table["before_sha256"]:
        raise ValueError("published tableAssets changed after build")
    staged_table = under(stage, f"payload/{TABLE_FILE}")
    if file_hash(staged_table) != table["sha256"]:
        raise ValueError("staged tableAssets digest differs")
    if table["before_sha256"] != table["sha256"]:
        plan.append((table_path, staged_table, table["before_sha256"], table["sha256"]))
    if any(file_hash(source) != expected for _, source, _, expected in plan):
        raise ValueError("staged asset digest differs")

    backup.mkdir(parents=True, exist_ok=False)
    for relative, _, previous, _ in plan:
        if previous is not None:
            saved = under(backup, f"files/{relative}")
            saved.parent.mkdir(parents=True, exist_ok=True)
            # Atomic replacement leaves the previous file reachable via this link.
            os.link(under(assets, relative), saved)
            if file_hash(saved) != previous:
                raise ValueError(f"rollback link digest differs: {relative}")
    write(under(backup, f"files/{active_path}"), active)
    activation = (json.dumps(updated, ensure_ascii=False, indent=2) + "\n").encode()
    undo = [dict(file=relative, existed=previous is not None, before_sha256=previous,
                 applied_sha256=expected) for relative, _, previous, expected in plan]
    undo.append(dict(file=active_path, existed=True, before_sha256=sha(active),
                     applied_sha256=sha(activation)))
    write_json(backup / "restore.json", dict(schema="card-facelift-rollback-v1", runtime_root=str(root),
               bundle_count=len(rows), table_replaced=len(plan) != len(rows), files=undo))
    shutil.copyfile(Path(__file__).with_name("rollback.py"), backup / "rollback.py")
    try:
        for relative, source, previous, expected in plan:
            data = source.read_bytes()
            target = under(assets, relative)
            if sha(data) != expected or file_hash(target) != previous:
                raise ValueError(f"source or target changed during publication: {relative}")
            write(target, data)
        if (under(assets, active_path).read_bytes() != active
                or file_hash(under(assets, table_path)) != table["sha256"]):
            raise ValueError("publication baseline or installed table changed during install")
        write(under(assets, active_path), activation)
        cleared = clear_cache(assets, [row["filename"] for row in rows])
    except BaseException:
        rollback(backup)
        raise
    return dict(installed=len(rows), linked_previous=sum(item[2] is not None for item in plan),
                table_keys=len(table["restored"]), rewritten_table=table["changed"], cleared_cache_files=cleared,
                root_revision=updated["rootRevision"], table_revision=updated["tableRevision"],
                previous_pixels=previous_pixels)


def replay(stage: Path, root: Path, instance: str, workers: int) -> dict:
    status = health(instance)
    manifest = read_manifest(stage)
    installed = json.loads((stage / "install.json").read_bytes())
    raw = json.loads(get(80, "/api/common/getRevisions"))
    revisions = raw.get("result", raw)
    if (revisions.get("root") != installed["root_revision"]
            or revisions.get("table") != installed["table_revision"]):
        raise ValueError("local stub has not loaded the v12 resource revisions")

    def check(relative: str, digest: str) -> None:
        for route in ("assets", "assets2"):
            url = f"/client/pc/jp/{route}/{relative}"
            if sha(get(80, url)) != digest:
                raise ValueError(f"{url} returned different bytes from the v12 publication")

    table = manifest["table"]
    check(TABLE_RELATIVE, table["sha256"])
    directory = (root / "assets/pc" / manifest["release"]).resolve()
    chars = character_document(under(directory, TABLE_RELATIVE).read_bytes())["character"]
    if any(chars[key]["images"] != value for key, value in table["restored"].items()):
        raise ValueError("installed table image keys differ")

    def check_row(row: dict) -> None:
        check(f"chara/{row['filename']}", row["sha256"])

    rows = manifest["rows"]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(check_row, rows))
    samples = {}
    for row in sample_rows(rows):
        path = under(directory, f"chara/{row['filename']}")
        result = inspect_bundle(path.read_bytes(), row["logical"], CARD_SUFFIXES)
        pixels = {suffix: item["rgba_sha256"] for suffix, item in result["textures"].items()}
        previous = installed["previous_pixels"].get(row["filename"], {})
        for suffix in CARD_SUFFIXES:
            if pixels[suffix] != row["pixel_sha256"][suffix] or pixels[suffix] == previous.get(suffix):
                raise ValueError(f"installed pixels differ from v12 or equal V3: {row['logical']} {suffix}")
        samples[row["logical"]] = pixels
    return dict(health=status, resource_requests=2 * len(rows), table_requests=2, samples=samples,
                root_revision=revisions["root"], table_revision=revisions["table"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    publishing = commands.add_parser("install")
    verification = commands.add_parser("replay")
    for command in (publishing, verification):
        command.add_argument("--stage", type=Path, required=True)
        command.add_argument("--runtime", type=Path, required=True)
        command.add_argument("--instance", required=True)
    publishing.add_argument("--backup", type=Path, required=True)
    verification.add_argument("--workers", type=int, default=6)
    args = parser.parse_args()
    if args.action == "install":
        result = install(args.stage, args.runtime, args.backup, args.instance)
    else:
        result = replay(args.stage, args.runtime, args.instance, args.workers)
    write_json(args.stage / (args.action + ".json"), result)
    print(json.dumps({key: value for key, value in result.items() if key not in {"samples", "previous_pixels"}}))


if __name__ == "__main__":
    main()
