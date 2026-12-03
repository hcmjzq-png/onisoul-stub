"""Read offline patrol assets and resolve exact bundle/object pairs for COMPAT."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.tables import TableCatalog
from tools.build_patrol_story import key
from tools.build_story_ch35_bundles import SOURCE, digest, require, write_json
from tools.story_stage31_asset_audit import requests

KINDS = {"qbg": "Texture2D", "cch": "Texture2D", "item": "Texture2D", "chara": "Texture2D",
         "bgm": "AudioClip", "vse": "AudioClip", "se": "AudioClip", "stq": "TextAsset"}
FALLBACK = {
    "qbg": ("qbg4_0339_01", "qbg3_0017_01", "qbg5_1312_01"),
    "cch": ("cch1_80008_01_3_01", "cch2_00007_01_3_01"),
    "mm_06_rhythm": ("mm_06", "mm_01"),
    "mm_08_pad_bell_mute": ("mm_08", "mm_02"),
    "mm_10": ("mm_03",),
}
COMPAT = frozenset(("qbg", "cch", "bgm", "item"))
HISTORICAL = ROOT / "docs/analysis/story-stage31-patrol35-pending-assets-20261127.json"


def inspect_objects(blob: bytes, kind: str) -> dict[str, str]:
    """Return payload fingerprints under the exact keys that LoadAsset reads."""
    import UnityPy

    env = UnityPy.load(blob)
    if not env.container:
        raise ValueError("empty Unity container")
    result = {}
    for name, pointer in env.container.items():
        if pointer.type.name != kind or int(pointer.platform) != 7:
            continue
        asset = pointer.read()
        if asset.m_Name != name:
            continue
        if kind == "Texture2D":
            img = asset.image.convert("RGBA")
            if min(img.size) <= 0 or not img.getchannel("A").getextrema()[1]:
                continue
            payload = f"{img.width}x{img.height}:".encode("ascii") + img.tobytes()
        else:
            payload = bytes(asset.m_AudioData if kind == "AudioClip" else asset.m_Script)
        if payload:
            result[name] = digest(payload)
    return result


class Inventory:
    def __init__(self, roots: list[Path]) -> None:
        require(all(root.is_dir() for root in roots), "each offline bundle root must be a directory")
        self.roots = [root.resolve() for root in roots]
        self.cache: dict[str, dict] = {}

    def bundle(self, category: str, name: str) -> dict:
        relative = f"{category}/{key(name)}"
        if relative not in self.cache:
            proof = dict(file=relative, bundle=name, status="missing_bundle", objects={})
            for index, root in enumerate(self.roots, 1):
                path = root / relative
                if not path.is_file():
                    continue
                blob = path.read_bytes()
                proof.update(root=f"input_{index}", sha256=digest(blob), status="readable")
                try:
                    proof["objects"] = inspect_objects(blob, KINDS[category])
                except (ValueError, OSError, TypeError, AttributeError, IndexError, KeyError, EOFError, struct.error) as error:
                    proof.update(status="bad_bundle", error=type(error).__name__)
                break
            self.cache[relative] = proof
        return self.cache[relative]

    def object(self, category: str, name: str, object_name: str) -> dict | None:
        proof = self.bundle(category, name)
        if object_name not in proof["objects"]:
            return None
        return {k: proof[k] for k in ("file", "bundle", "root", "sha256")} | {
            "object": object_name, "payload_sha256": proof["objects"][object_name]
        }


def options(row: dict, visual: dict, icons: dict) -> list[tuple[str, str, str]]:
    category, name, target = row["category"], row["bundle"], row["object"]
    if category == "item":
        icon = icons["icons"][name]
        source = icon["selected_asset"]
        # Existing first frame is the best candidate for a missing grade alias.
        return [(category, name, name + "_01"), (category, source, icon["object_aliases"][target])]
    if category == "bgm":
        return [(category, candidate, candidate) for candidate in FALLBACK.get(name, ("mm_01",))]
    if category in ("qbg", "cch"):
        candidates = []
        if category == "cch" and any(s.startswith("recruit ") for s in row["sources"]):
            candidates.append(("chara", name.replace("cch", "chara", 1).removesuffix("_3_01"),
                               name.replace("cch", "chara", 1)))
        configured = [m["selected_asset"] for m in visual if m["requested_asset"] == name]
        candidates.extend((category, candidate, candidate) for candidate in [*configured, *FALLBACK[category]])
        return candidates
    return []


def make_report(tables: Path, roots: list[Path], package: Path) -> dict:
    pack = json.loads(SOURCE.read_bytes())
    script_manifest = json.loads((package / "script-manifest.json").read_bytes())
    require(script_manifest["manuscript_sha256"] == digest(SOURCE.read_bytes()),
            "script package and reference audit must use the same manuscript")
    visual = json.loads((ROOT / "config/story-patrol-visual-s31.json").read_bytes())
    icons = json.loads((ROOT / "config/story-patrol-icons-s31.json").read_bytes())
    visual_rows = [row for group in ("backgrounds", "monster_portraits", "dialogue_portraits")
                   for row in visual[group].values()]
    historical = json.loads(HISTORICAL.read_bytes())
    pending = {row["file"]: row["objects"] for row in historical["pending"]}
    source_proofs = visual["asset_proofs"] | icons["asset_proofs"]
    rows = requests(TableCatalog(tables), pack, visual, icons)
    rows.extend(dict(category="se", bundle=clip["bundleName"], object=clip["fileName"],
                     file=f"se/{key(clip['bundleName'])}", sources=[f"terrain {terrain}/{clip['id']}"])
                for terrain, clips in pack["audit"]["footsteps"]["mapping"].items() for clip in clips)
    declared = {row["object"] for row in rows if row["category"] in ("qbg", "cch")}
    require(all(set(script["references"]) <= declared for script in script_manifest["files"]),
            "compiled scripts contain media names absent from the patrol reference inventory")
    scripts = Inventory([package / "author_completed"])
    inventory = Inventory(roots)
    compat = {}
    summary = {category: Counter() for category in sorted({row["category"] for row in rows})}
    records = []
    for row in rows:
        category, name, object_name = row["category"], row["bundle"], row["object"]
        storage = scripts if category == "stq" else inventory
        proof = storage.bundle(category, name)
        target = storage.object(category, name, object_name)
        status = ("author_completed" if category == "stq" else "loadable") if target else (
            "missing_or_empty_object" if proof["status"] == "readable" else proof["status"]
        )
        summary[category][status] += 1
        prior = pending.get(row["file"], {}).get(object_name)
        record = dict(row, status=status, observed=target, historical_gap=prior)
        records.append(record)
        if target or category not in COMPAT:
            continue
        candidates = list(dict.fromkeys(options(row, visual_rows, icons)))
        source = next((found for kind, bundle_name, obj in candidates
                       if (category, name, object_name) != (kind, bundle_name, obj) and
                       (found := inventory.object(kind, bundle_name, obj)) is not None), None)
        state = "matched" if source else "unresolved"
        if source is None:
            for kind, bundle_name, obj in candidates:
                evidence = source_proofs.get(f"{kind}/{bundle_name}")
                if evidence and obj in evidence["container_names"] and obj != object_name:
                    source = dict(file=f"{kind}/{key(bundle_name)}", bundle=bundle_name, object=obj,
                                  sha256=evidence["sha256"], root="S31_historical_evidence")
                    state = "historical_only"
                    break
        file = row["file"]
        entry = compat.setdefault(file, {
            "file": file, "bundle": name, "category": category, "provenance": "COMPAT",
            "base_sha256": proof.get("sha256"), "preserve_objects": proof["objects"],
            "urls": [f"/client/pc/jp/{ns}/{file}" for ns in ("assets", "assets2")],
            "aliases": {},
        })
        entry["aliases"][object_name] = dict(source=source, status=state, historical_gap=prior,
                                            candidate_objects=[{"category": k, "bundle": b, "object": o}
                                                               for k, b, o in candidates])
    require(summary["stq"] == {"author_completed": 60}, "a compiled script or string table is missing")
    require(all(scripts.bundle("stq", script["bundle"]).get("sha256") == script["sha256"]
                for script in script_manifest["files"]), "compiled script hash differs from build manifest")
    original_scripts = []
    for name in sorted(pack["audit"]["original_scripts"]):
        bundle_name = name.rsplit("_", 1)[0]
        original_scripts.append(dict(name=name, script=inventory.object("stq", bundle_name, name),
                                     stringtable=inventory.object("stq", bundle_name, name + "_stringtable.json")))
    return dict(schema="story-ch35-reference-audit-v1", summary=summary, records=records,
                request_objects=len(rows), unique_bundles=len({row["file"] for row in rows}),
                historical_summary=historical["summary"],
                original_script_references=original_scripts,
                compatibility=list(compat.values()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tables", required=True, type=Path)
    parser.add_argument("--bundles", required=True, action="append", type=Path)
    parser.add_argument("--package", required=True, type=Path)
    args = parser.parse_args()
    package = args.package.resolve()
    require(not any(package.is_relative_to(path.resolve()) for path in (ROOT, args.tables, *args.bundles)),
            "package must be offline and outside the inputs")
    output = package / "reference-audit.json"
    mapping = package / "compat-map.json"
    require(not output.exists() and not mapping.exists(), "reference audit output already exists")
    report = make_report(args.tables, args.bundles, package)
    write_json(output, report)
    write_json(mapping, {key: report[key] for key in ("schema", "compatibility")})
    print(json.dumps({key: report[key] for key in ("summary", "request_objects", "unique_bundles")}))


if __name__ == "__main__":
    main()
