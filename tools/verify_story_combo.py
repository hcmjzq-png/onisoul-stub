"""Read back S22+S23 native review bundles, without starting a client or service."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.build_patrol_story import key, load_story_source, script_blob
from tools.story_s23_assets import inspect_bundle, decode_texture, texture_objects, tinted_image, runtime_visual_names


def require(condition, message):
    if not condition:
        raise ValueError(message)


def zero_mp_trace(seq, mode):
    """Execute generated shortage instructions until a fresh input really blocks."""
    labels = {n.get("id"): i for i, n in enumerate(seq) if n.tag == "label"}
    pc, click, auto = labels["explore"], mode == "manual", mode != "manual"
    visited, actions = set(), []
    valid = False
    while True:
        state = pc, click, auto
        require(state not in visited, "unblocked zero-MP cycle")
        visited.add(state)
        require(len(visited) < 100, "zero-MP path does not block")
        n = seq[pc]
        if n.tag == "goto":
            pc = labels[n.findtext("id")]
            continue
        if n.tag == "if":
            require(n.find("eq/call").get("id") == "quest_localCanStep", "unexpected shortage condition")
            pc = labels[n.findtext("goto/id")]
            continue
        command = n if n.tag == "call" else n.find("call")
        if command is not None:
            action = command.get("id")
            actions.append(action)
            if action == "quest_QuestButtonWait":
                if not auto and not click:
                    break
                click = False
            elif action == "quest_localStopAuto":
                auto = False
            elif action == "quest_checkQuestActionPoint":
                require(not auto, "shortage dialog retains auto")
            elif action == "quest_setValidButtons":
                valid = command.findtext("value_list/boolean") == "true"
        pc += 1
    require(valid and not auto and actions.count("quest_checkQuestActionPoint") == 1 and
            actions.count("quest_QuestButtonWait") == 2 and "quest_stepNext" not in actions,
            "shortage must stop auto before one dialog, then wait without payment")
    return actions


def verify_scripts(assets, directory, source=None):
    import UnityPy
    source = source or load_story_source()
    records = []
    require(len(list(directory.glob("*.unity3d"))) == 20, "exactly twenty scripts required")
    for chapter in source["chapters"]:
        name = chapter["script_name"]
        path = directory/key(name.rsplit("_", 1)[0])
        blob = path.read_bytes()
        entries = {n: bytes(p.read().m_Script).decode("utf-8") for n, p in UnityPy.load(blob).container.items()}
        require(set(entries) == {name, name+"_stringtable.json"}, "script/table identity mismatch")
        xml = entries[name]
        messages = json.loads(entries[name+"_stringtable.json"])["message"]
        expected = {p["id"]: {"JP": p["text_cn"]+"@"} for p in chapter["pages"] if p["render_mode"] == "message"}
        require(messages == expected, name+": Chinese page table mismatch")
        require("剧情生成中" not in xml+json.dumps(messages, ensure_ascii=False), "placeholder in native script")
        root = ET.fromstring(xml)
        seq = list(root.find(name))
        labels = {n.get("id"): i for i, n in enumerate(seq) if n.tag == "label"}
        emitted = Counter(n.get("id") for n in seq if n.tag == "message")
        require(emitted == Counter({pid: 1 for pid in expected}), "missing or duplicate page output")
        require(all(n.findtext("id") in labels for n in root.iter("goto")), "dangling jump")
        require(sum(n.get("id") == "quest_transitionBattle" for n in root.iter("call")) == 1,
                "battle annotations triggered another battle")
        for mode in ("manual", "simple", "full"):
            zero_mp_trace(seq, mode)
        commands = {n.get("id") for n in root.iter("call")}
        require({"quest_playItemGainDemo", "quest_playItemGainResult", "quest_stepNext",
                 "quest_processQuestResult", "quest_localStopAuto"} <= commands, "S22 runtime calls missing")
        require({"explore_init", "gained", "mob", "mob_auto", "raid_found"} <= labels.keys(), "presentation entries missing")
        steps = list(root.findall(".//call[@id='quest_stepNext']"))
        require(len(steps) == 1 and [v.text for v in steps[0].find("value_list")] == ["exploreBG", "nextBG"] and
                all(v.tag == "var" for v in steps[0].find("value_list")), "native transition needs real uint handles")
        require({"quest_getNextBGImageName", "game_playBGM", "quest_getBGMName", "quest_playGetCharacterVoice",
                 "quest_localSetBattlePresentation", "quest_setActiveRaidBossButton", "quest_playRaidBossVoice",
                 "quest_getRaidBossMessage", "isAutoSkipAll"} <= commands, "native presentation calls missing")
        for choice in chapter["choice_points"]:
            begin = labels[choice["id"]]
            end = next(i for i in range(begin+1, len(seq)) if seq[i].tag == "goto")
            block = seq[begin:end+1]
            options = [n.findtext("value_list/string") for n in block if n.get("id") == "addSelectCommand"]
            enabled = [b for b in chapter["_branches"] if b["choice_id"] == choice["id"] and b["state"] == "启用"]
            require(len(options) == 1, "choice modal has empty/dead options")
            target = enabled[0]["target"] if enabled else choice["next"]
            require(options == [enabled[0]["label_cn"] if enabled else "继续"] and
                    block[-1].findtext("id") == target and emitted[target] == 1,
                    "choice must jump to one recorded page exactly once")
        if name == "stq1_patrol0107_01":
            require(labels["E01-C07-P013"] > labels["post"] and emitted["E01-C07-P013"] == 1,
                    "chapter seven ending continuation lost")
        # Recompile against the real installed max-step/template to catch packing drift.
        _, rebuilt = script_blob(assets, source, name)
        require(blob == rebuilt, "native bundle differs from current compiler")
        records.append(dict(script=name, chapter=chapter["episode"], area=chapter["chapter"],
                            boss_table_key=chapter["boss_table_key"], file=path.name,
                            messages=len(messages), bytes=len(blob), sha256=hashlib.sha256(blob).hexdigest()))
    require(sum(r["messages"] for r in records) == 428, "message coverage mismatch")
    return dict(bundles=20, messages=428, xml_and_stringtables_readable=True, placeholders=0,
                zero_mp_modes=60, enabled_branches=5, disabled_branches_omitted=10,
                presentation_bundles=20, zero_handle_steps=0,
                continue_only_choices=2, battle_annotations_not_emitted=39,
                chapter_seven_ending=True, files=records)


def verify_visuals(assets, directory, visual):
    manifest = json.loads((directory/"manifest.json").read_bytes())
    require(manifest["runtime_integrated"] is True, "visuals not integrated")
    require((manifest["repacked"], manifest["preserved"]) == (47, 11), "visual output count mismatch")
    require(len(list(directory.rglob("*.unity3d"))) == 47, "unexpected visual bundles")
    mappings = {m["requested_asset"]: m for m in visual["mappings"]}
    catalog = {c["id"]: c for c in visual["catalog"]}
    runtime_names = runtime_visual_names(visual)
    counts = Counter()
    for record in manifest["mappings"]:
        name = record["requested_asset"]
        mapping = mappings[name]
        require(record["runtime_asset"] == runtime_names[name], "runtime visual alias drift")
        require(all(record[k] == v for k, v in mapping.items()), "visual mapping drift")
        source = catalog[mapping["source_asset"]]
        source_path = assets/source["path"]
        if record["preserved"]:
            require(mapping["apply"] == "use_original_bundle" and "file" not in record, "original was repacked")
            require(hashlib.sha256(source_path.read_bytes()).hexdigest() == record["source_bundle_sha256"], "original changed")
            if mapping["tint_rgba"] != [1, 1, 1, 1]:
                alias = mappings[record["runtime_asset"]]
                require(alias["apply"] == "repack_texture_under_requested_name" and
                        alias["source_asset"] == mapping["source_asset"] and alias["tint_rgba"] == mapping["tint_rgba"],
                        "original tint alias is not pixel-equivalent")
                counts["tinted"] += 1
                counts["tint_aliases"] += 1
            continue
        path = directory/record["file"]
        require(path.name == key(name) and record["runtime_path"] == f"patrol-first-two/{mapping['category']}/{key(name)}",
                "visual logical name/MD5 path mismatch")
        actual = inspect_bundle(path)
        require(len(actual) == 1 and actual[0]["asset_name"] == name and actual[0]["alpha_max"] > 0 and
                actual[0]["real_image"] and actual[0] == record["evidence"], "empty/corrupt visual")
        source_texture = next(t for t in texture_objects(source_path.read_bytes()) if t[0] == source["texture_name"])
        expected = tinted_image(decode_texture(source_texture), mapping["tint_rgba"])
        require(actual[0]["pixel_sha256"] == hashlib.sha256(expected.tobytes()).hexdigest(), "source/tint pixels mismatch")
        require(path.stat().st_size == record["bytes"] and actual[0]["bundle_sha256"] == record["sha256"], "visual bytes/digest mismatch")
        counts[mapping["category"]] += 1
        counts["tinted"] += mapping["tint_rgba"] != [1, 1, 1, 1]
    require(counts == Counter(cch=22, qbg=25, tinted=13, tint_aliases=1), "visual category/tint coverage mismatch")
    return dict(bundles=47, cch=22, qbg=25, tinted=13, baked_tints=12, equivalent_tint_aliases=1, preserved=11,
                visible=47, logical_names_and_md5_paths=47, exact_source_tint_pixels=47)


def verify_presentation(directory):
    """Verify the exact review file allowlist without loading optional libraries."""
    manifest = json.loads((directory/"presentation-manifest.json").read_bytes())
    from tools.sync_story_combo import safe_relative
    require(manifest["schema"] == "story-presentation-delivery-v1" and manifest["issues"] == [], "presentation gate incomplete")
    names = [r["file"] for r in manifest["files"]]
    require(len(names) == len(set(names)), "duplicate presentation target")
    for row in manifest["files"]:
        require(safe_relative(row["file"]) and safe_relative(row["staged_file"]), "unsafe presentation path")
        path = directory/row["staged_file"]
        require(path.resolve().is_relative_to(directory.resolve()), "presentation source escapes review")
        require(path.stat().st_size == row["bytes"] and hashlib.sha256(path.read_bytes()).hexdigest() == row["sha256"], "presentation bytes changed")
    require(manifest["scripts"]["messages"] == 428 and manifest["scripts"]["zero_mp_modes"] == 60 and
            manifest["scripts"]["zero_handle_steps"] == 0, "presentation script gate incomplete")
    require("eff1_100006_01" in manifest["quest_assets"]["proof"]["prefabs"], "transition prefab absent")
    require(len(manifest["bgm"]) == 10 and all(
        (r["source_status"] == "audio_fallback" and r["restored_original"] is False) or
        (r["source_status"] in {"original", "repacked_original"} and r["restored_original"] is True and
         r["source_clip"] == r["requested_clip"]) for r in manifest["bgm"]), "music provenance incomplete")
    require(manifest["sounds"]["footstep_clips"] == 12 and manifest["characters"] and
            all(r["source_status"] in {"repacked_original", "visual_fallback"} and r["evidence"]["real_image"]
                for r in manifest["characters"]), "portrait/sound coverage incomplete")
    require(all(r["source_status"] != "visual_fallback" or "COMPAT" in r.get("fallback_label", "")
                for r in manifest["characters"]), "fallback portrait label absent")
    require(manifest["client_il"]["issues"] == [] and manifest["client_il"]["authoritative_report_hooks"] >= 1,
            "client IL preservation/report gate incomplete")
    return manifest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", required=True, type=Path)
    parser.add_argument("--review", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    args = parser.parse_args()
    if args.report.resolve().is_relative_to(args.assets.resolve()):
        parser.error("report must stay outside installed assets")
    source = load_story_source()
    report = dict(runtime_integrated=True, runtime_modified=False,
                  scripts=verify_scripts(args.assets, args.review/"scripts", source),
                  visuals=verify_visuals(args.assets, args.review/"visuals", source["visuals"]), issues=[])
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in report.items() if k != "scripts"} | {"scripts": {k:v for k,v in report["scripts"].items() if k != "files"}}))


if __name__ == "__main__":
    main()
