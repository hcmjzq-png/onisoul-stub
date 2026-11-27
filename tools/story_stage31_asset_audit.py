"""Read-only Stage 3.1 request/object audit; never installs or starts anything.

The report distinguishes an HTTP-resolvable object from original artwork.
The merged S31 provenance remains unchanged even if later packs added files.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.tables import TableCatalog
from app.transport.static import StaticFiles
from tools.build_patrol_story import key
from tools.story_stage22_preflight import local_icon_identity


def requests(catalog: TableCatalog, pack: dict, visual: dict, icons: dict) -> list[dict]:
    result = {}

    def add(category: str, name: str, object_name: str, source: str, **metadata) -> None:
        identity = (category, name, object_name)
        row = result.setdefault(identity, dict(category=category, bundle=name, object=object_name,
            file=f"{category}/{key(name)}", sources=[]))
        row["sources"].append(source)
        row.update(metadata)

    for chapter in pack["chapters"]:
        script = chapter["script_name"]
        base = script.rsplit("_", 1)[0]
        for obj in (script, script + "_stringtable.json"):
            add("stq", base, obj, chapter["id"], provenance="author_completed")
    mappings = list(visual["backgrounds"].values()) + list(visual["monster_portraits"].values()) + list(visual["dialogue_portraits"].values())
    for row in mappings:
        name = row["requested_asset"]
        category = "qbg" if name.startswith("qbg") else "cch"
        add(category, name, name, "S31 visual mapping", provenance=row["status"],
            selected_asset=row["selected_asset"], asset_proof=row["asset_proof"])
    for row in icons["icons"].values():
        name = row["requested_asset"]
        for object_name in row["object_aliases"]:
            add("item", name, object_name, "S31 reward closure", provenance=row["status"],
                selected_asset=row["selected_asset"])
    for row in pack["audit"]["music"].values():
        name = row["fileName"]
        add("bgm", name, name, "original section/Boss BGM", provenance="bundle reference")
    for group, scenes in pack["audit"]["voice_groups"].items():
        # The audit stores complete original scene/variant mappings.
        for clips in scenes.values():
            for name in clips if isinstance(clips, list) else []:
                add("vse", name, name, "monster voice " + group, provenance="bundle reference")
    # Every recruitable portrait, not just the right-hand four visible slots.
    items, characters = catalog.load("item01"), catalog.load("character")
    reward_rows = catalog.load("quest_1_0001_reward")
    recruit_items = set()
    for row in pack["audit"]["sections"].values():
        for slot in range(1, 16):
            event = row.get(f"event{slot}", [0])
            if event[0] and event[1] == 3:
                reward = reward_rows[event[3]]
                recruit_items.update(reward.get(f"itemId{i}") for i in range(1, 11))
    voices = catalog.load("characterVoice")
    for item in sorted(recruit_items - {None, "", "none"}):
        character = characters[items[item]["parameterId"]]
        name = character["images"].replace("chara", "cch", 1) + "_01_3_01"
        add("cch", name, name, "recruit " + item, provenance="bundle reference")
        for name in voices.get(character["voice"], {}).get("12", []):
            add("vse", name, name, "recruit Appearance=12 " + item, provenance="bundle reference")
    return sorted(result.values(), key=lambda r: (r["file"], r["object"]))


def audit(assets: Path) -> dict:
    import UnityPy
    pack = json.loads((ROOT/"config/story-patrol-ch3-5-dialogue.json").read_bytes())
    visual = json.loads((ROOT/"config/story-patrol-visual-s31.json").read_bytes())
    icons = json.loads((ROOT/"config/story-patrol-icons-s31.json").read_bytes())
    catalog = TableCatalog(assets/"tables")
    with local_icon_identity():
        files = StaticFiles(assets/"web", assets/"bundles", assets/"cache", local_patrol_assets=True)
        cache, records = {}, []
        for row in requests(catalog, pack, visual, icons):
            row = dict(row)
            paths = [files.resolve(f"/client/pc/jp/{ns}/" + row["file"]) for ns in ("assets", "assets2")]
            row["namespaces"] = {ns: bool(resource) for ns, resource in zip(("assets", "assets2"), paths)}
            row["status"] = "missing_bundle"
            if all(paths):
                resource = paths[0]
                if resource.path not in cache:
                    try:
                        blob = resource.path.read_bytes()
                        env = UnityPy.load(blob)
                        objects = {}
                        for name, pointer in env.container.items():
                            obj = pointer.read()
                            if obj.type.name == "Texture2D":
                                image = obj.image.convert("RGBA")
                                valid = min(image.size) > 0 and image.getchannel("A").getextrema()[1] > 0
                            elif obj.type.name == "AudioClip":
                                valid = bool(obj.m_AudioData)
                            elif obj.type.name == "TextAsset":
                                valid = bool(obj.m_Script)
                            else:
                                valid = True
                            objects[name] = dict(type=obj.type.name, valid=valid)
                        cache[resource.path] = dict(sha256=hashlib.sha256(blob).hexdigest(), objects=objects)
                    except Exception as exc:
                        cache[resource.path] = dict(error=type(exc).__name__)
                proof = cache[resource.path]
                found = proof.get("objects", {}).get(row["object"])
                row["status"] = ("loadable" if found and found["valid"] else
                                 "bad_bundle" if "error" in proof else "missing_or_empty_object")
                row["sha256"] = proof.get("sha256")
                if "error" in proof:
                    row["error"] = proof["error"]
            records.append(row)
    return dict(schema="story-stage31-request-audit-v1", runtime_modified=False, client_verified=False,
        chapters=30, sections=450, authored_pages=300,
        client_gate=dict(status="separate_followup_required", evidence="tools/patch_patrol_client.cs",
            methods=["PreviewDialogueChapter", "DisablePreviewActions"], maximum_episode=2),
        summary={category: dict(Counter(r["status"] for r in records if r["category"] == category))
                 for category in sorted({r["category"] for r in records})},
        request_objects=len(records), unique_bundles=len({r["file"] for r in records}),
        original_script_references=len(pack["audit"]["original_scripts"]), records=records,
        limitations=["Loadable files can still be compatibility art; provenance is retained from the merged content pack.",
            "No install, client patch, GUI, listener or runtime write; this is not PC playtest acceptance.",
            "Original stq references are evidence only; the authored 30 native bundles still need separate packing/dispatch integration."])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.output.exists() or args.output.resolve().is_relative_to(args.assets.resolve()):
        parser.error("new report outside runtime assets required")
    result = audit(args.assets)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({k: result[k] for k in ("summary", "request_objects", "unique_bundles", "runtime_modified")}))
    return 0  # Inventory deliverable; missing objects are explicitly counted.


if __name__ == "__main__":
    raise SystemExit(main())
