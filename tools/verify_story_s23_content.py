"""Validate the independent S2.3 manuscript and asset overrides; never install.

Offline checks require only the standard library. --assets additionally decodes
the real installed PC bundles using Pillow; a missing decoder fails that check.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import json
from pathlib import Path, PurePosixPath
import re
import struct
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

TEXT_SOURCES = {"video_verified", "author_completed", "branch_unverified"}
ASSET_SOURCES = {"original_asset", "repacked_original", "visual_fallback", "transparent_placeholder"}
DATA_FILES = (
    "config/story-patrol-dialogue-s23.json", "config/story-patrol-visual-fallback.json",
    "config/story-patrol-s23-inputs.json", "docs/story-authoring/s23-asset-inventory.json",
)
MANUSCRIPT = "docs/story-authoring/s23-dialogue.cn.txt"
PLACEHOLDER = "剧情生成中"
ABSOLUTE = re.compile(r"(?i)(?:(?<![\w])[a-z]:[\\/]|(?<![\w:/])/(?!/)[^\s，；。<>\"']+|\\\\[^\\\s]+\\)")


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def relative_path(value: str) -> bool:
    return (isinstance(value, str) and bool(value) and "\\" not in value
            and ":" not in value and not PurePosixPath(value).is_absolute()
            and all(part not in ("..", ".") for part in value.split("/")))


def walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield str(key)
            yield from walk_strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_strings(child)


def validate(dialogue: dict, visual: dict, inputs: dict, inventory: dict,
             reference: dict, manuscript: str, sections: list[dict]) -> list[str]:
    """Collect actionable identifiers only; never print machine paths or secrets."""
    issues: list[str] = []

    def require(condition: bool, message: str) -> None:
        if not condition:
            issues.append(message)

    for name, data, schema in (
        ("dialogue", dialogue, "story-patrol-dialogue-s23-v1"),
        ("visual", visual, "story-patrol-visual-fallback-s23-v1"),
        ("inputs", inputs, "story-patrol-s23-inputs-v1"),
        ("inventory", inventory, "story-s23-asset-inventory-v1"),
    ):
        require(data.get("schema") == schema, name + ": schema")
        for value in walk_strings(data):
            require(PLACEHOLDER not in value, name + ": placeholder text")
            require(not ABSOLUTE.search(value), name + ": absolute machine path")
            require(not re.search(r"gh[pousr]_[A-Za-z0-9]{20,}|-----BEGIN .*PRIVATE KEY", value), name + ": credential material")
        if name != "inventory":
            require(data.get("runtime_integrated") is False, name + ": runtime integration must remain explicit")
    require(not ABSOLUTE.search(manuscript), "manuscript: absolute path")
    require(PLACEHOLDER not in manuscript, "manuscript: placeholder text")
    require(dialogue.get("chapter_count") == 20 and dialogue.get("page_count") == 474, "dialogue: declared coverage")
    chapters = dialogue.get("chapters", [])
    expected_order = [f"story/1/{ep}/{ch}" for ep in (1, 2) for ch in range(1, 11)]
    require([c["id"] for c in chapters] == expected_order, "dialogue: chapter identity/order")
    require(inputs.get("chapter_order") == expected_order, "inputs: chapter order")
    require(inputs.get("dialogue") == DATA_FILES[0] and inputs.get("visuals") == DATA_FILES[1], "inputs: data files")
    require(inputs.get("base_schedule") == "config/patrol-story.json", "inputs: base schedule")
    require(inputs.get("native_text_suffix") == "@", "inputs: native text suffix")
    groups = re.split(r"(?m)^## (\d)/(\d+)\n", manuscript)
    manuscripts = {(int(groups[i]), int(groups[i+1])): groups[i+2].strip().splitlines()
                   for i in range(1, len(groups), 3)}
    refs = {(c["episode"], c["chapter"]): c for c in reference["chapters"]}
    speakers = dialogue.get("speakers", {})
    for sid, speaker in speakers.items():
        require(bool(speaker.get("display_name")), "speaker: " + sid)
        require(speaker.get("name_source") in TEXT_SOURCES, "speaker name source: " + sid)
        require(speaker.get("identity_source") in TEXT_SOURCES, "speaker identity source: " + sid)
    pages, choices, needs = {}, {}, set()
    total_battles = total_choices = 0
    for chapter in chapters:
        cid = chapter["id"]
        key = (chapter["episode"], chapter["chapter"])
        ref = refs.get(key, {"pages": [], "choice_points": []})
        require(chapter.get("source") in TEXT_SOURCES and chapter.get("structure_source") == "video_verified", cid + ": chapter sources")
        require(chapter.get("script_name") == f"stq1_patrol{key[0]:02}{key[1]:02}_01", cid + ": script name")
        require(chapter.get("boss_portrait_source") == "bundle", cid + ": boss source")
        require(chapter.get("boss_table_key") == f"q_boss_0001_{(key[0]-1)*10+key[1]:02}", cid + ": boss identity")
        needs.add(chapter.get("boss_portrait"))
        rows = chapter.get("pages", [])
        require([p["id"] for p in rows] == [p["id"] for p in ref["pages"]], cid + ": complete ordered page IDs")
        require([p.get("text_cn") for p in rows] == manuscripts.get(key), cid + ": manuscript/JSON drift")
        require([x["id"] for x in chapter.get("choice_points", [])] == [x["id"] for x in ref["choice_points"]], cid + ": choice IDs")
        chapter_choices = {x["id"]: x for x in chapter.get("choice_points", [])}
        choices.update(chapter_choices)
        encounters = 0
        for index, page in enumerate(rows):
            pid = page["id"]
            require(pid not in pages, pid + ": duplicate page")
            pages[pid] = page
            text = page.get("text_cn")
            require(isinstance(text, str) and bool(text.strip()) and bool(re.search(r"[\u3400-\u9fff]", text)), pid + ": empty/non-Chinese body")
            require(isinstance(text, str) and not any(c in text for c in "@!\r\n\0"), pid + ": native controls in plaintext")
            require(page.get("source") in TEXT_SOURCES, pid + ": body source")
            # This edition contains no claimed transcript. Promotion needs a new evidence review.
            require(page.get("source") == "author_completed", pid + ": manuscript provenance drift")
            require(bool(page.get("source_note")), pid + ": provenance note")
            if index < len(ref["pages"]):
                original = ref["pages"][index]
                for field in ("id", "kind", "source_segment", "staging", "next", "source_url"):
                    require(page.get(field) == original.get(field), pid + ": reference " + field)
            require(page.get("next") == (rows[index+1]["id"] if index+1 < len(rows) else None), pid + ": next link")
            sid = page.get("speaker_id")
            actor = speakers.get(sid, {})
            require(bool(actor) and page.get("display_name") == actor.get("display_name"), pid + ": speaker/display mismatch")
            require(page.get("show_name") is (sid != "narrator"), pid + ": name visibility")
            require(page.get("staging_source") == "video_verified", pid + ": staging source")
            require(page.get("background_binding_source") in TEXT_SOURCES and bool(page.get("background_binding_status")), pid + ": background binding source")
            seg = page.get("source_segment", "")
            expected_speaker = None
            if "旁白" in seg or page.get("kind") == "战斗" or pid in chapter_choices:
                expected_speaker = "narrator"
            elif index < len(ref["pages"]) and ref["pages"][index]["display_name"] == "???":
                expected_speaker = "unknown"
            else:
                for token, role in (("熊田", "danbei"), ("みの吉", "mino"), ("かえで", "kaede"),
                    ("氏子", "chourou_a"), ("老人", "elder"), ("神主", "kannushi"), ("女孩", "girl"),
                    ("获救", "rescued_villager"), ("求救", "attacked_villager"), ("村人", "murabito"),
                    ("士兵", "heishi"), ("渔", "fisherman"), ("僧", "sou"), ("ギルデン", "gilden"), ("高等", "high_demon")):
                    if token in seg:
                        expected_speaker = role
                        break
            require(sid == expected_speaker, pid + ": reference speaker mismatch")
            require(page.get("phase") in {"opening", "progression", "before_battle", "battle", "after_battle", "ending"}, pid + ": phase")
            mode = "battle_annotation" if page.get("kind") == "战斗" else "choice" if pid in chapter_choices else "message"
            require(page.get("render_mode") == mode, pid + ": render mode")
            if mode == "battle_annotation":
                total_battles += 1
                encounters += seg == "遭遇界面"
            if mode == "choice":
                total_choices += 1
            if actor.get("portrait"):
                needs.add(actor["portrait"])
            bg = page.get("background")
            require(page.get("intentional_black") is (bg is None), pid + ": background/black mismatch")
            require(bg is not None or (cid == "story/1/2/10" and "黑底" in seg), pid + ": unintended empty background")
            if bg:
                needs.add(bg)
        require(encounters == 1, cid + ": one encounter required")
        for choice in chapter_choices.values():
            require(choice.get("source") in TEXT_SOURCES and choice.get("continuation_source") in TEXT_SOURCES, choice["id"] + ": choice source")
    require(len(pages) == 474 and total_battles == 39 and total_choices == 7, "dialogue: actual page/battle/choice coverage")
    expected_branches = {(b["choice_id"], b["option_no"]): b for b in reference["branches"]}
    actual = dialogue.get("branches", [])
    require(len(actual) == len(expected_branches) == 15, "branches: count")
    require(len({(b["choice_id"], b["option_no"]) for b in actual}) == 15, "branches: duplicate option")
    for branch in actual:
        key = (branch["choice_id"], branch["option_no"])
        name = f"{key[0]} option {key[1]}"
        original = expected_branches.get(key, {})
        for field in ("state", "target", "recorded_continuation", "continuation_mode"):
            require(branch.get(field) == original.get(field), name + ": recorded branch " + field)
        require(branch.get("source") in TEXT_SOURCES and branch.get("label_source") in TEXT_SOURCES and branch.get("result_source") in TEXT_SOURCES, name + ": source")
        require(bool(branch.get("label_cn")), name + ": label")
        choice = choices.get(key[0], {})
        labels = choice.get("labels", [])
        require(0 < key[1] <= len(labels) and labels[key[1]-1] == branch.get("label_cn"), name + ": choice label drift")
        continuation = pages.get(branch.get("recorded_continuation"), {})
        require(bool(continuation) and choice.get("next") == branch.get("recorded_continuation"), name + ": continuation")
        if branch.get("state") == "启用":
            require(branch.get("target") in pages and branch.get("result_text_cn") == pages.get(branch.get("target"), {}).get("text_cn"), name + ": enabled result")
            require(choice.get("enabled_option") == key[1]-1, name + ": selected index")
        else:
            require(branch.get("source") == branch.get("result_source") == "branch_unverified", name + ": unverified source")
            require(branch.get("result_text_cn") is None and not branch.get("target") and bool(branch.get("unverified_note_cn")), name + ": disabled branch must not invent a result")

    catalog = visual.get("catalog", [])
    by_asset = {a["id"]: a for a in catalog}
    require(len(by_asset) == len(catalog) and bool(catalog), "visual: duplicate/empty catalog")
    observations = {(x["path"], x["asset_name"]): x for x in inventory.get("images", [])}
    require(not inventory.get("failures"), "inventory: decode failures")
    require(inventory.get("quest_character_rows") == 844, "inventory: questCharacter coverage")
    excluded = {x["name"] for x in visual.get("excluded_assets", [])}
    require({"cch2_99015_01_3_01", "qbg3_9015_01", "qbg3_9015_01_advance_01"} <= excluded, "visual: synthetic exclusions")
    for asset in catalog:
        name, path = asset["id"], asset.get("path")
        require(name not in excluded, name + ": synthetic art in catalog")
        require(relative_path(path), name + ": invalid asset path")
        require(asset.get("source") in {"original_asset", "repacked_original"}, name + ": catalog source")
        require(asset.get("texture_name") == name, name + ": texture identity")
        evidence = asset.get("evidence", {})
        require(evidence.get("real_image") is True and evidence.get("visible_pixels", 0) > 0 and evidence.get("rgb_span", 0) >= 16, name + ": non-image catalog entry")
        observed = observations.get((path, name), {})
        require(bool(observed) and all(observed.get(k) == v for k, v in evidence.items()), name + ": inventory evidence mismatch")
    mappings = visual.get("mappings", [])
    by_request = {m["requested_asset"]: m for m in mappings}
    require(len(by_request) == len(mappings), "visual: duplicate requested asset")
    needs.update(s["bgImage"] for s in sections if s["bgImage"] not in ("", "none"))
    needs.update(x["asset_name"] for x in inventory.get("images", []) if x["path"].startswith("patrol-first-two/"))
    require(needs <= set(by_request), "visual: missing referenced assets " + ",".join(sorted(str(x) for x in needs-set(by_request))))
    for mapping in mappings:
        name = mapping["requested_asset"]
        target = by_asset.get(mapping.get("source_asset"), {})
        require(mapping.get("source") in ASSET_SOURCES, name + ": source level")
        require(mapping.get("category") == ("cch" if name.startswith("cch") else "qbg"), name + ": category")
        require(bool(target), name + ": unresolved source asset")
        require(mapping.get("source_asset_grade") == target.get("source"), name + ": underlying asset grade")
        require(bool(mapping.get("limitations")) and bool(mapping.get("rollback")), name + ": fallback limitations/rollback")
        require(mapping.get("source") != "transparent_placeholder", name + ": transparent override")
        if mapping.get("source") == "visual_fallback":
            require(name != mapping.get("source_asset") and mapping.get("apply") == "repack_texture_under_requested_name", name + ": fallback application")
        else:
            require(name == mapping.get("source_asset") and mapping.get("source") == target.get("source"), name + ": false original claim")
        observed_transparent = any(x["asset_name"] == name and not x["real_image"] for x in inventory.get("images", []))
        require(mapping.get("original_was_transparent") is observed_transparent, name + ": original transparency claim")
        tint = mapping.get("tint_rgba", [])
        require(len(tint) == 4 and all(isinstance(v, (int, float)) and 0 < v <= 1 for v in tint), name + ": invisible tint")
    require(sum(m.get("original_was_transparent") and m.get("category") == "cch" for m in mappings) == 22, "visual: transparent cch coverage")
    require(sum(m.get("original_was_transparent") and m.get("category") == "qbg" for m in mappings) == 25, "visual: transparent qbg coverage")
    return issues


def verify_assets(root: Path, visual: dict) -> list[str]:
    """Every mapping resolves through a verified catalog entry, never a bare filename."""
    from tools.story_s23_assets import inspect_bundle
    issues, cache = [], {}
    resolved = root.resolve()
    for entry in visual["catalog"]:
        name, relative = entry["id"], entry["path"]
        if not relative_path(relative):
            issues.append(name + ": unsafe source path")
            continue
        path = (resolved / relative).resolve()
        if not path.is_relative_to(resolved):
            issues.append(name + ": source escapes assets root")
            continue
        try:
            if relative not in cache:
                cache[relative] = inspect_bundle(path)
            matches = [x for x in cache[relative] if x["asset_name"] == entry["texture_name"]]
            if len(matches) != 1 or not matches[0]["real_image"]:
                issues.append(name + ": missing/transparent/flat image")
            elif any(matches[0].get(k) != v for k, v in entry["evidence"].items()):
                issues.append(name + ": installed image digest/metrics changed")
        except (OSError, ValueError, EOFError, ImportError, struct.error) as exc:
            issues.append(name + ": image read failed (" + type(exc).__name__ + ")")
    return issues


def load_inputs(root: Path = ROOT) -> tuple:
    data = [read_json(root / name) for name in DATA_FILES]
    reference = read_json(root / "docs/story-authoring/patrol-first-two.draft.json")
    manuscript = (root / MANUSCRIPT).read_text(encoding="utf-8")
    with (root / "docs/analysis/story-recovery-20261119/patrol-first-two-sections.tsv").open(encoding="utf-8", newline="") as stream:
        sections = list(csv.DictReader(stream, delimiter="\t"))
    return (*data, reference, manuscript, sections)


def summary(dialogue: dict, visual: dict) -> dict:
    pages = [p for c in dialogue["chapters"] for p in c["pages"]]
    return {"chapters": len(dialogue["chapters"]), "pages": len(pages),
            "body_sources": dict(Counter(p["source"] for p in pages)),
            "render_modes": dict(Counter(p["render_mode"] for p in pages)),
            "branches": len(dialogue["branches"]),
            "disabled_branches": sum(b["state"] == "禁用" for b in dialogue["branches"]),
            "mapped_assets": len(visual["mappings"]), "real_catalog_assets": len(visual["catalog"]),
            "visual_sources": dict(Counter(m["source"] for m in visual["mappings"])),
            "remaining_transparent_overrides": sum(m["source"] == "transparent_placeholder" for m in visual["mappings"]),
            "intentional_black_pages": sum(p["intentional_black"] for p in pages),
            "runtime_integrated": False, "client_acceptance": "待接线后本地批次回归"}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, help="explicit installed PC asset root; read only")
    parser.add_argument("--inventory", action="store_true", help="also rescan every installed cch/qbg folder")
    parser.add_argument("--report", type=Path, help="optional report outside the installed assets")
    args = parser.parse_args()
    if args.inventory and not args.assets:
        parser.error("--inventory requires --assets")
    if args.report and args.assets and args.report.resolve().is_relative_to(args.assets.resolve()):
        parser.error("reports must be outside installed assets")
    try:
        data = load_inputs()
        issues = validate(*data)
        report = summary(data[0], data[1])
        if args.assets:
            issues.extend(verify_assets(args.assets, data[1]))
            report["live_catalog_checked"] = len(data[1]["catalog"])
        else:
            report["live_assets"] = "not requested; offline evidence checks only"
        if args.inventory:
            from tools.story_s23_assets import inventory
            live = inventory(args.assets)
            report["inventory"] = {k: v for k, v in live.items() if k != "images"}
            if live != data[3]:
                issues.append("inventory: installed snapshot changed; review new evidence")
        report["issues"] = issues
        if args.report:
            # Create-only prevents accidentally replacing a source or earlier evidence.
            with args.report.open("x", encoding="utf-8") as stream:
                json.dump(report, stream, ensure_ascii=False, indent=2)
                stream.write("\n")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return int(bool(issues))
    except (OSError, ValueError, KeyError, TypeError, ImportError) as exc:
        print("story-s23: validation failed (" + type(exc).__name__ + ")", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
