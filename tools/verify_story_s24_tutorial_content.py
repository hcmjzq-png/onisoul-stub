"""Read-only validation of quest/0 stage 2.4 authored content and asset coverage.

Without --assets: stdlib-only offline structural checks. With --assets: read
existing tables/PC bundles (UnityPy/Pillow needed). --review verifies staged
packages, entry points, native XML/JP pairing, and lossless pixels. No HTTP/DB.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
from typing import Any
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.build_tutorial_q0_assets import (
    CONTENT, MANIFEST, bundle_name, compile_entry, digest, entry_name,
    inspect_textures, relative_path, source_file,
)

EVENT_TYPES = [1, 1, 3, 2, 6, 3, 1, 3, 1, 7]
SCRIPTS = [f"stq0_100010_{i:02d}" for i in range(1, 6)] + [
    "stq0_300001_01", "stq0_100010_06", "stq0_100010_07", "stq0_100010_08", "stq0_100010_98"]
GAINS = {3: "item01_0032401", 4: "item08_0102701", 6: "item01_0076701", 8: "item01_0094201"}
MISSION_ITEMS = {"item11_0000101", "item11_0000501", "item07_0040005", "item07_0040010", "item07_0040015",
                 "item07_0040020", "item07_0010002", "item07_0010004"}
BINDING_FIELDS = ("item1", "item2", "item3", "item4", "itemComplete", "firstClearReward", "clearReward", "startScriptId", "endScriptId")


def validate_content(content: dict[str, Any], manifest: dict[str, Any]) -> list[str]:
    """Validate schema boundaries and cross references; no optional dependencies."""
    issues = []
    def require(condition: bool, message: str) -> None:
        if not condition:
            issues.append(message)
    require(content.get("schema_version") == manifest.get("schema_version") == 1, "unsupported schema")
    source = content.get("source", {})
    require(source.get("status") == "author_completed" and source.get("original_xml_available") is False
            and "未拿到原版 XML 原文" in source.get("wording", ""), "authorship/original XML boundary missing")
    require((content.get("quest_id"), content.get("chapter_id"), content.get("area_id")) == (0, 1, 1), "wrong tutorial identity")
    sections = content.get("sections", [])
    require(len(sections) == 10, "tutorial must have exactly ten sections")
    for i, section in enumerate(sections, 1):
        if i > 10:
            break
        event = section.get("event1", [])
        require(section.get("id") == f"1_1_{i}" and section.get("step") == i, f"section order: {i}")
        require(section.get("nextId") == (f"1_1_{i+1}" if i < 10 else "none"), f"nextId: {i}")
        require(section.get("stepCount") == (1 if i < 10 else -1), f"stepCount terminal sentinel: {i}")
        require(section.get("cost") == (1 if i == 1 else "") and section.get("effective_cost") == 1, f"cost inheritance: {i}")
        require(section.get("source") == "bundle", f"section source: {i}")
        require(len(event) == 7 and event[:3] == [100, EVENT_TYPES[i-1], SCRIPTS[i-1]], f"event contract: {i}")
        background = "qbg3_0018_01" if i <= 2 else "qbg3_0019_01" if i <= 5 else "qbg3_0017_01"
        require(section.get("bgImage") == background, f"background contract: {i}")
        if i in (5, 10):
            require(section.get("monster", {}).get("maxHp") == (1000 if i == 5 else 1200), f"original monster HP: {i}")
    require(content.get("collection_items") == ["item08_0102701", "item01_0032401", "item01_0094201", "item01_0076701"], "four-slot order differs")
    bindings = content.get("first_section_bindings", {})
    expected_bindings = dict(zip((f"item{i}" for i in range(1, 5)), content.get("collection_items", []))) | dict(
        itemComplete="quest_1_0001_04_001", firstClearReward="quest_1_0001_09_001", clearReward="quest_1_0001_09_101",
        startScriptId="stq0_100010_00", endScriptId="stq0_100010_99")
    require(bindings.get("source") == "bundle" and bindings.get("source_ref") == "quest_1_0000.1_1_1"
            and all(bindings.get(key) == value for key, value in expected_bindings.items()), "first-section bindings differ")
    gains = content.get("gain_presentations", [])
    require({row.get("step"): row.get("item_id") for row in gains} == GAINS and len(gains) == 4, "gain presentations incomplete")
    require(all(row.get("count") == 1 and row.get("trigger") == "owned_gain_receipt" for row in gains), "gain presentation receipt guard missing")

    visuals = manifest.get("visuals", [])
    icons = manifest.get("reward_icons", [])
    visual_names = {row.get("logical_name") for row in visuals}
    require(len(visual_names) == len(visuals) == 8, "expected eight unique scene assets")
    roles = content.get("roles", {})
    require(set(roles) == {"mino", "akane", "nobunaga", "sword", "bow"}, "tutorial role coverage incomplete")
    require(all(role.get("image") in visual_names for role in roles.values()), "role image missing from manifest")
    entries = content.get("entries", [])
    phases = {(entry.get("script"), entry.get("phase")) for entry in entries}
    primary = {entry.get("script") for entry in entries if entry.get("phase") in {"opening", "event", "before_battle", "ending"}}
    require(primary == set(SCRIPTS) | {"stq0_100010_00", "stq0_100010_99"}, "twelve native entry points incomplete")
    require(len(phases) == len(entries) and len({entry_name(e) for e in entries}) == len(entries), "duplicate phase/native prefix")
    for script in (SCRIPTS[4], SCRIPTS[9]):
        require(all((script, phase) in phases for phase in ("before_battle", "after_win", "after_loss")), "battle pre/win/loss coverage incomplete")
    require((SCRIPTS[7], "item_complete") in phases, "four-slot reward dialogue missing")
    for entry in entries:
        name = entry_name(entry)
        safe_prefix = (entry.get("script") in set(SCRIPTS) | {"stq0_100010_00", "stq0_100010_99"}
                and entry.get("phase") in {"opening", "event", "before_battle", "after_win", "after_loss", "item_complete", "ending"}
                and re.fullmatch(r"stq0_(?:100010|300001)_[0-9]{2}(?:_s24_(?:after_win|after_loss|item_complete))?", name) is not None)
        require(safe_prefix, "unsafe/unknown native prefix: " + name)
        require(entry.get("source") == "author_completed" and bool(entry.get("cue", "").strip()), "entry authorship/staging missing: " + name)
        require(entry.get("background") in visual_names, "unknown entry background: " + name)
        require(0 < len(entry.get("actors", [])) <= 2 and all(actor in roles for actor in entry.get("actors", [])), "unknown/too many actors: " + name)
        require(bool(entry.get("trigger")), "phase receipt trigger missing: " + name)
        pages = entry.get("pages", [])
        require(bool(pages), "empty dialogue: " + name)
        for page in pages:
            text = page.get("text", "")
            require(bool(text.strip()) and "剧情生成中" not in text, "empty/placeholder text: " + name)
            # Native Messages.replaseVariable consumes bare Latin identifiers.
            require(not re.search(r"[A-Za-z_@<>]", text), "unsafe native text control/identifier: " + name)
            require(bool(page.get("speaker", "").strip()), "empty speaker: " + name)
        if entry.get("phase") in {"after_win", "after_loss", "item_complete", "ending"}:
            require(entry.get("trigger") != "event_receipt", "settlement phase lacks specific guard: " + name)
        if safe_prefix and entry.get("background") in visual_names and all(actor in roles for actor in entry.get("actors", [])):
            xml, messages = compile_entry(entry, roles)
            require({n.get("id") for n in ET.fromstring(xml).iter("message")} == set(messages), "XML/stringtable mismatch: " + name)
            require(all(set(row) == {"JP"} and row["JP"].endswith("@") and row["JP"].count("@") == 1 for row in messages.values()), "native JP terminator mismatch: " + name)

    item_ids = {row.get("item_id") for row in icons}
    require(len(item_ids) == len(icons), "duplicate reward icon")
    reward_ids = set()
    for row in content.get("reward_rows", []):
        require(row.get("table") == "quest_1_0000_reward" and row.get("source") == "bundle", "reward table qualification missing")
        require(bool(row.get("components")), "empty reward components")
        reward_ids.add(row.get("id"))
    require(len(reward_ids) == 9, "nine tutorial reward rows required")
    mission = content.get("mission_reward", {})
    require(mission.get("table") == "reward01_politic" and mission.get("id") == "reward01_04_00012_01"
            and mission.get("source") == "bundle" and len(mission.get("components", [])) == 8
            and {c.get("item_id") for c in mission.get("components", [])} == MISSION_ITEMS, "mission12 reward snapshot differs")
    needed = {c["item_id"] for row in content.get("reward_rows", []) for c in row.get("components", [])} - {"country_00101_random"}
    needed |= set(manifest.get("country_random", {}).get("resolved_item_ids", [])) | MISSION_ITEMS
    require(item_ids == needed, "reward icons do not cover tutorial/country/mission12 union")
    for row in visuals + icons:
        name = row["logical_name"]
        require(row.get("bundle_path") == row["category"] + "/" + bundle_name(name), "UTF-16LE MD5 path mismatch: " + name)
        require(row.get("url_path") == "/client/pc/jp/assets/" + row["bundle_path"], "download URL mapping mismatch: " + name)
        for path in [row["bundle_path"]] + row.get("lookup_candidates", []):
            try:
                relative_path(path)
            except ValueError:
                issues.append("unsafe manifest path: " + name)
        require(row.get("source") == "bundle", "logical-name provenance missing: " + name)
        require(row.get("action") in {"reuse_existing", "repack_named_original", "visual_fallback"}, "unknown media action: " + name)
        match = row.get("original_match", {})
        require(match.get("method") == "exact_stem", "exact-name art rule missing: " + name)
        if row.get("action") == "repack_named_original":
            expected = set(row.get("expected_members", [name]))
            require(not match.get("missing_members") and {m["name"] for m in match.get("members", [])} == expected, "incomplete original proof: " + name)
        fallback = row.get("visual_fallback")
        if row.get("action") == "visual_fallback":
            require(row["category"] == "item" and bool(fallback), "scene/character fallback forbidden: " + name)
            if fallback:
                donor = fallback.get("source_logical_name", "")
                require(fallback.get("status") == "visual_fallback" and fallback.get("reversible") is True
                        and bool(fallback.get("reason")) and bool(fallback.get("replacement_policy")), "fallback disclosure incomplete: " + name)
                require(donor.startswith(name.split("_")[0] + "_") and donor != name, "fallback donor category/identity invalid: " + name)
                require(fallback.get("source_bundle_path") == "item/" + bundle_name(donor), "fallback donor hash mismatch: " + name)
                donor_record = next((icon for icon in icons if icon["logical_name"] == donor), {})
                require(donor_record.get("label") == row.get("label") and donor_record.get("action") == "reuse_existing",
                        "fallback donor subtype differs: " + name)
        else:
            require(fallback is None, "unexpected fallback on original/existing media: " + name)
    groups = manifest.get("script_groups", [])
    require({g.get("logical_name") for g in groups} == {"stq0_100010", "stq0_300001"} and len(groups) == 2, "two standalone script groups required")
    for group in groups:
        require(group.get("bundle_path") == "stq/" + bundle_name(group["logical_name"]), "script group MD5 mismatch")
        require(group.get("original_xml_available") is False and group.get("source_status") == "author_completed", "script authorship disclosure missing")
    templates = manifest.get("templates", {})
    fingerprints = manifest.get("template_sha256", {})
    require(set(templates) == set(fingerprints) == {"portrait", "script", "item_character", "item_consumable"}, "template fingerprint coverage differs")
    for name, path in templates.items():
        try:
            relative_path(path)
        except ValueError:
            issues.append("unsafe template path: " + name)
        require(re.fullmatch(r"[0-9a-f]{64}", fingerprints.get(name, "")) is not None, "invalid template fingerprint: " + name)
    return issues


def reward_components(row: dict[str, Any]) -> list[dict[str, Any]]:
    return [dict(group=row.get(f"group{i}"), item_id=row.get(f"itemId{i}"),
                 weight=[row.get(f"ratio{i}min"), row.get(f"ratio{i}max")], count=[row.get(f"count{i}min"), row.get(f"count{i}max")])
            for i in range(1, 11) if row.get(f"itemId{i}") not in (None, "", 0, "none")]


def verify_completion_bindings(content: dict[str, Any], first: dict[str, Any], mission_row: dict[str, Any]) -> list[str]:
    """Cross-check content against actual table fields, independent of file SHA."""
    issues = []
    for field in BINDING_FIELDS:
        if first.get(field) != content["first_section_bindings"].get(field):
            issues.append("live first-section binding differs: " + field)
    reward = content["mission_reward"]
    if mission_row.get("id") != reward["id"] or reward_components(mission_row) != reward["components"]:
        issues.append("live mission12 reward differs: reward01_politic." + reward["id"])
    return issues


def verify_templates(assets: Path, manifest: dict[str, Any]) -> list[str]:
    """Template existence and byte digests require only the standard library."""
    issues = []
    for name, value in manifest["templates"].items():
        path = source_file(assets, value)
        if not path.is_file():
            issues.append("missing build template: " + value)
        elif digest(path.read_bytes()) != manifest.get("template_sha256", {}).get(name):
            issues.append("build template fingerprint changed: " + name)
    return issues


def verify_assets(assets: Path, content: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    """Inspect sources only. Recorded missing packages are gaps with explicit recipes."""
    issues, media = [], []
    tables = {}
    for row in manifest["source_tables"]:
        path = source_file(assets, row["path"])
        if not path.is_file():
            issues.append("missing source table: " + row["path"])
            continue
        raw = path.read_bytes()
        if digest(raw) != row["sha256"]:
            issues.append("source table fingerprint changed: " + row["path"])
        tables[path.stem] = json.loads(raw)[path.stem]
    quest = tables.get("quest_1_0000", {})
    issues.extend(verify_completion_bindings(content, quest.get("1_1_1", {}),
                  tables.get("reward01_politic", {}).get("reward01_04_00012_01", {})))
    for section in content["sections"]:
        original = quest.get(section["id"], {})
        for field in ("id", "nextId", "stepCount", "cost", "bgImage", "event1"):
            if original.get(field) != section[field]:
                issues.append("live section differs: " + section["id"] + "." + field)
        if section.get("monster"):
            monster = tables.get("monster_story_1", {}).get(section["event1"][3], {})
            if any(monster.get(key) != value for key, value in section["monster"].items()):
                issues.append("live monster differs: " + section["id"])
    for reward in content["reward_rows"]:
        row = tables.get(reward["table"], {}).get(reward["id"], {})
        actual = reward_components(row)
        if actual != reward["components"]:
            issues.append("live reward differs: " + reward["id"])
    country = tables.get("reward99_country", {}).get("country_00101", {})
    resolved = sorted({v for k, v in country.items() if k.startswith("country")})
    if resolved != manifest["country_random"]["resolved_item_ids"] or len(country) - 1 != 47:
        issues.append("country random icon expansion differs")
    for row in manifest["reward_icons"]:
        if tables.get(row["item_id"][:6], {}).get(row["item_id"], {}).get("iconName") != row["logical_name"]:
            issues.append("live icon mapping differs: " + row["item_id"])
    issues.extend(verify_templates(assets, manifest))
    if issues:
        return dict(issues=issues, tables=len(tables), media=[], bundle_inspection_skipped=True, runtime_modified=False, http_verified=False)
    for row in manifest["visuals"] + manifest["reward_icons"]:
        candidates = [value for value in row["lookup_candidates"] if source_file(assets, value).is_file()]
        record = dict(logical_name=row["logical_name"], local_candidates=candidates, action=row["action"], http_verified=False)
        media.append(record)
        if row["action"] == "reuse_existing":
            if not candidates:
                issues.append("missing existing bundle: " + row["logical_name"])
                continue
            blob = source_file(assets, candidates[0]).read_bytes()
            if digest(blob) != row.get("existing_sha256") or inspect_textures(blob) != sorted(row["textures"], key=lambda item: item["name"]):
                issues.append("existing bundle fingerprint differs: " + row["logical_name"])
        elif row["action"] == "visual_fallback":
            donor = source_file(assets, "bundles/" + row["visual_fallback"]["source_bundle_path"])
            if not donor.is_file():
                issues.append("missing fallback donor: " + row["logical_name"])
    return dict(issues=issues, tables=len(tables), media=media, local_existing=sum(bool(r["local_candidates"]) for r in media),
                pending_media=sum(not r["local_candidates"] for r in media), runtime_modified=False, http_verified=False)


def verify_review(assets: Path, review: Path, content: dict[str, Any], manifest: dict[str, Any]) -> dict[str, Any]:
    import UnityPy

    issues = []
    report = json.loads(source_file(review, "manifest.json").read_text(encoding="utf-8"))
    by_name = {row["logical_name"]: row for row in report["media"]}
    for row in manifest["visuals"] + manifest["reward_icons"]:
        proof = by_name.get(row["logical_name"], {})
        blob = source_file(review, row["bundle_path"]).read_bytes()
        actual = inspect_textures(blob)
        if row["action"] == "reuse_existing":
            expected = row["textures"]
            if digest(blob) != row["existing_sha256"]:
                issues.append("reused bytes changed: " + row["logical_name"])
        elif row["action"] == "repack_named_original":
            expected = row["original_match"]["members"]
        else:
            fallback = row["visual_fallback"]
            source = source_file(assets, "bundles/" + fallback["source_bundle_path"]).read_bytes()
            expected = [texture | {"name": texture["name"].replace(fallback["source_logical_name"], row["logical_name"], 1)}
                        for texture in inspect_textures(source)]
        if row["action"] != "reuse_existing":
            if any(int(pointer.read().m_TextureFormat) != 4 for pointer in UnityPy.load(blob).container.values()):
                issues.append("staged repack is not lossless RGBA32: " + row["logical_name"])
        if actual != sorted(expected, key=lambda item: item["name"]) or proof.get("sha256") != digest(blob):
            issues.append("staged pixel/member proof differs: " + row["logical_name"])
        if proof.get("visual_fallback") != row["visual_fallback"] or proof.get("action") != row["action"]:
            issues.append("staged provenance differs: " + row["logical_name"])
    paired = 0
    expected_entry_points = []
    for group in manifest["script_groups"]:
        blob = source_file(review, group["bundle_path"]).read_bytes()
        env = UnityPy.load(blob)
        expected = {}
        for entry in content["entries"]:
            if "_".join(entry["script"].split("_")[:2]) != group["logical_name"]:
                continue
            name = entry_name(entry)
            xml, messages = compile_entry(entry, content["roles"])
            expected[name] = xml
            expected[name + "_stringtable.json"] = json.dumps({"message": messages}, ensure_ascii=False, separators=(",", ":"))
            expected_entry_points.append(dict(script=entry["script"], phase=entry["phase"], native_prefix=name,
                                              bundle_path=group["bundle_path"], trigger=entry["trigger"]))
            paired += 1
        actual = {name: bytes(ptr.read().m_Script).decode("utf-8") for name, ptr in env.container.items()}
        if actual != expected or len(list(env.objects)) != len(expected) + 1 or any(int(o.platform) != 7 for o in env.objects):
            issues.append("native XML/JP members differ: " + group["logical_name"])
    entry_points = json.loads(source_file(review, "entry_points.json").read_text(encoding="utf-8"))
    if sorted(entry_points, key=lambda e: e["native_prefix"]) != sorted(expected_entry_points, key=lambda e: e["native_prefix"]):
        issues.append("staged phase trigger map differs")
    if report.get("runtime_modified") is not False or report.get("runtime_verified") is not False:
        issues.append("staged report overstates runtime validation")
    return dict(issues=issues, native_pairs=paired, media=len(by_name), **report["counts"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, help="read-only real pc asset root")
    parser.add_argument("--review", type=Path, help="read-only staged review directory; requires --assets")
    args = parser.parse_args()
    if args.review and not args.assets:
        parser.error("--review requires --assets")
    content = json.loads(CONTENT.read_text(encoding="utf-8"))
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    issues = validate_content(content, manifest)
    result: dict[str, Any] = dict(issues=issues, sections=len(content["sections"]), phases=len(content["entries"]),
                                  pages=sum(len(e["pages"]) for e in content["entries"]), reward_icons=len(manifest["reward_icons"]), runtime_modified=False)
    try:
        # Stage() already validates source tables/bundles before building. In
        # review mode inspect the NEW artifacts; do not repeat the source sweep.
        if not issues and args.assets and not args.review:
            result["assets"] = verify_assets(args.assets, content, manifest)
            issues.extend(result["assets"]["issues"])
        if not issues and args.review:
            result["review"] = verify_review(args.assets, args.review, content, manifest)
            issues.extend(result["review"]["issues"])
    except (OSError, ImportError, ValueError) as exc:
        issues.append(type(exc).__name__ + ": source/review unavailable or invalid (private paths omitted)")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return int(bool(issues))


if __name__ == "__main__":
    raise SystemExit(main())
