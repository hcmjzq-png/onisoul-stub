"""Build/verify a quest0 ten-cell delivery OFFLINE; never install or edit saves."""
from __future__ import annotations

import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from tools.build_patrol_story import assign, boolean, branch, call, integer, jump, string, value, var
from tools.build_tutorial_q0_assets import (
    CONTENT, MANIFEST, bundle_name, compile_entry, digest, entry_name, index_art,
    inspect_textures, load_originals, pack_scripts, relative_path, review_destination, source_file,
)

NAME = "stq0_original_01"
GROUP = "stq0_original"
SCHEMA = "tutorial10-offline-delivery-v1"


def compile_tutorial(content: dict) -> tuple[str, dict]:
    """Use the native IEnumerator/proxy flow, including native transition SE.

    quest_start consumes getQuestBossPunish. Native Boss recovery may bypass
    that RPC and set lastEventId=7 instead, so BOTH recovery paths are needed.
    transitionBattle refreshes the owned encounter when stepCount==0; calling
    stepNext here would animate/charge a click that the player never made.
    """
    root = ET.Element("root")
    seq = ET.SubElement(root, NAME)
    seq.extend([
        call("loadLayout", string("quest_layout")), call("quest_start"),
        call("setVisibleMessage", boolean(False)), call("quest_setVisibleMessageName", boolean(False)),
        call("quest_setValidButtons", boolean(False)), call("fadein", value("float", "0.2")),
        assign("recovery", call("quest_getPunishScriptName")),
        # Settlement wins over a stale native lastEventId after returning from battle.
        branch("eq", var("recovery"), string("stq0_100010_99"), "post"),
        branch("eq", var("recovery"), string("stq0_100010_05"), "battle"),
        branch("eq", var("recovery"), string("stq0_100010_98"), "battle"),
        branch("eq", call("quest_getLastEventId"), integer(6), "battle"),
        branch("eq", call("quest_getLastEventId"), integer(7), "battle"),
        branch("ge", call("quest_localCurrentStep"), integer(10), "post"),
        branch("eq", call("quest_localCurrentStep"), integer(5), "mob_won"),
        branch("gt", call("quest_localCurrentStep"), integer(0), "explore_init"),
        call("playScript", string("stq0_100010_00")), jump("explore_init"),
        ET.Element("label", id="mob_won"),
        call("playScript", string("stq0_100010_05_s24_after_win")),
        ET.Element("label", id="explore_init"),
        assign("exploreBG", call("loadObject", string("layer3"), call("quest_getNextBGImageName"))),
        assign("exploreAvatar", call("loadChara", string("player"), call("quest_getMyAvatorName"))),
        call("waitLoad"), call("setVisible", var("exploreBG"), boolean(True)),
        call("setVisible", var("exploreAvatar"), boolean(True)),
        call("game_playBGM", call("quest_getBGMName"), value("float", "0.5")),
        ET.Element("label", id="explore"),
        branch("ge", call("quest_localCurrentStep"), integer(10), "post"),
        call("quest_setVisibleStatus", boolean(True)), call("quest_setValidButtons", boolean(True)),
        ET.Element("label", id="wait_step"), call("quest_QuestButtonWait"),
        branch("eq", call("quest_localCanStep"), integer(0), "no_points"),
        call("quest_setValidButtons", boolean(False)),
        assign("nextBG", call("loadObject", string("layer3"), call("quest_getNextBGImageName"))),
        call("waitLoad"), call("quest_stepNext", var("exploreBG"), var("nextBG")),
        call("removeObject", var("exploreBG")), assign("exploreBG", var("nextBG")),
    ])
    # Explicit calls: stepNext yields the event script name, but the native VM
    # does not execute that yielded string as a script (same as patrol PR139).
    for section in content["sections"]:
        seq.append(branch("eq", call("quest_localCurrentStep"), integer(section["step"]),
                          "event_" + str(section["step"])))
    seq.append(jump("explore"))
    for section in content["sections"]:
        step, event = section["step"], section["event1"]
        seq.extend([ET.Element("label", id="event_" + str(step)), call("playScript", string(event[2]))])
        seq.extend([
            branch("eq", call("quest_getLastEventId"), integer(6), "battle"),
            branch("eq", call("quest_getLastEventId"), integer(7), "battle"),
            call("quest_playItemGainDemo"),
        ])
        if step == 8:
            seq.append(call("playScript", string("stq0_100010_07_s24_item_complete")))
        seq.append(jump("explore"))
    seq.extend([
        ET.Element("label", id="no_points"), assign("autoStopped", call("quest_localStopAuto")),
        call("quest_checkQuestActionPoint"), jump("wait_step"),
        ET.Element("label", id="battle"), assign("autoStopped", call("quest_localStopAuto")),
        call("quest_transitionBattle"),
        ET.Element("label", id="post"), assign("autoStopped", call("quest_localStopAuto")),
        # Native processQuestResult calls checkCompleteQuestEx and waits for it.
        call("quest_processQuestResult"),
        call("playScript", string("stq0_100010_98_s24_after_win")),
        call("playScript", string("stq0_100010_99")), call("quest_playItemGainResult"),
        call("quest_transitionQuestSelect"),
    ])
    for line, instruction in enumerate(seq, 1):
        for node in instruction.iter():
            node.set("line", str(line))
            node.set("prefix", NAME)
    return ET.tostring(root, encoding="unicode"), {}


def script_groups(content: dict) -> dict[str, dict]:
    groups = defaultdict(dict)
    groups[GROUP][NAME] = compile_tutorial(content)
    for entry in content["entries"]:
        groups["_".join(entry["script"].split("_")[:2])][entry_name(entry)] = compile_entry(entry, content["roles"])
    return dict(groups)


def validate_flow(xml: str, groups: dict) -> None:
    root = ET.fromstring(xml)
    seq = root.find(NAME)
    if seq is None:
        raise ValueError("missing tutorial entry")
    labels = {n.get("id") for n in seq if n.tag == "label"}
    if any(n.findtext("id") not in labels for n in root.iter("goto")):
        raise ValueError("dangling tutorial jump")
    steps = root.findall(".//call[@id='quest_stepNext']")
    if (len(steps) != 1 or [(v.tag, v.text) for v in steps[0].find("value_list")]
            != [("var", "exploreBG"), ("var", "nextBG")]):
        raise ValueError("stepNext requires two real background handles")
    prefixes = {p for scripts in groups.values() for p in scripts}
    if any(c.findtext("value_list/string") not in prefixes for c in root.findall(".//call[@id='playScript']")):
        raise ValueError("missing dialogue prefix")
    if not {"event_" + str(i) for i in range(1, 11)} <= labels:
        raise ValueError("ten event branches required")
    required = {"quest_getPunishScriptName", "quest_processQuestResult", "quest_playItemGainResult",
                "quest_transitionBattle", "quest_localStopAuto", "quest_getNextBGImageName"}
    if not required <= {c.get("id") for c in root.iter("call")}:
        raise ValueError("recovery/settlement/presentation call missing")
    for kind in (6, 7):
        if not any(n.findtext("eq/call[@id='quest_getLastEventId']/../integer") == str(kind)
                   and n.findtext("goto/id") == "battle" for n in root.iter("if")):
            raise ValueError("missing encounter branch")


def audit_footsteps(assets: Path) -> list[dict]:
    """Read back native ground=1 SE dependencies; keep existing sound bytes."""
    import UnityPy
    from tools.port_building_bundle import read_tree

    sections = json.loads(source_file(assets, "tables/quest_1_0000.json").read_bytes())["quest_1_0000"]
    if {r["groundMaterial"] for r in sections.values()} != {1}:
        raise ValueError("tutorial terrain changed; recheck native footstep mapping")
    effects = json.loads(source_file(assets, "tables/soundEffect.json").read_bytes())["soundEffect"]
    records, loaded = [], {}
    for ident in ("se100", "se101", "se102"):
        effect = effects[ident]
        relative = "bundles/se/" + bundle_name(effect["bundleName"])
        if relative not in loaded:
            blob = source_file(assets, relative).read_bytes()
            env = UnityPy.load(blob)
            loaded[relative] = digest(blob), {name: read_tree(obj)[0] for name, obj in env.container.items()
                                            if obj.type.name == "AudioClip"}
        sha256, clips = loaded[relative]
        clip = clips.get(effect["fileName"])
        if not clip or not clip["m_AudioData"]:
            raise ValueError("native tutorial footstep missing: " + ident)
        records.append(dict(id=ident, source="bundle", file=relative, clip=effect["fileName"],
                            sha256=sha256, audio_bytes=len(clip["m_AudioData"]), modified=False))
    return records


def stage_delivery(assets: Path, art: Path, out: Path, release: str) -> dict:
    """Only writes a NEW review directory outside source/runtime/art roots."""
    if not re.fullmatch(r"local-library-captured-r\d+-\d{8}", release):
        raise ValueError("explicit catalogue release required")
    out = review_destination(assets, art, out)
    content = json.loads(CONTENT.read_bytes())
    spec = json.loads(MANIFEST.read_bytes())
    from tools.verify_story_s24_tutorial_content import validate_content, verify_templates
    issues = validate_content(content, spec) + verify_templates(assets, spec)
    if issues:
        raise ValueError("source validation failed: " + "; ".join(issues))
    active = json.loads(source_file(assets, release + "/active.json").read_text("utf-8-sig"))
    if not isinstance(active["bundles"], (dict, list)):
        raise ValueError("invalid catalogue whitelist")
    groups = script_groups(content)
    validate_flow(groups[GROUP][NAME][0], groups)
    # Optional media imports remain below source/path preflight.
    from tools.build_navigator_compat import rebuild
    footsteps = audit_footsteps(assets)
    rows, payload = [], {}
    template = source_file(assets, spec["templates"]["script"]).read_bytes()
    for group, scripts in groups.items():
        relative = "stq/" + bundle_name(group)
        payload[relative] = pack_scripts(template, scripts)
        rows.append(dict(file=relative, kind="native_script", prefixes=sorted(scripts)))
    originals = [row for row in spec["visuals"] if row["action"] == "repack_named_original"]
    art_index = index_art(art, {r["logical_name"] for r in originals})
    for record in spec["visuals"]:
        if record["action"] == "reuse_existing":
            source = next((source_file(assets, p) for p in record["lookup_candidates"] if source_file(assets, p).is_file()), None)
            if source is None:
                raise ValueError("missing tutorial visual: " + record["logical_name"])
            blob = source.read_bytes()
            if digest(blob) != record["existing_sha256"]:
                raise ValueError("reused visual source changed: " + record["logical_name"])
        else:
            images = load_originals(record, art_index)
            blob, _ = rebuild(source_file(assets, spec["templates"]["portrait"]).read_bytes(), images)
        proof = inspect_textures(blob)
        expected = record["original_match"]["members"] if record["action"] == "repack_named_original" else record["textures"]
        if proof != sorted(expected, key=lambda r: r["name"]):
            raise ValueError("visual pixel readback differs: " + record["logical_name"])
        relative = record["bundle_path"]
        payload[relative] = blob
        rows.append(dict(file=relative, kind=record["action"], textures=proof))
    for row in rows:
        relative = row["file"]
        previous = source_file(assets, release + "/" + relative)
        blob = payload[relative]
        row.update(bytes=len(blob), sha256=digest(blob), install=release + "/" + relative,
                   previous_sha256=digest(previous.read_bytes()) if previous.is_file() else None,
                   previous_published=relative in active["bundles"],
                   urls=[f"/client/pc/jp/{route}/{relative}" for route in ("assets", "assets2")])
    report = dict(schema=SCHEMA, release=release, files=sorted(rows, key=lambda r: r["file"]),
                  issues=[], runtime_modified=False, client_verified=False,
                  content_sha256=digest(CONTENT.read_bytes()), script_groups=len(groups),
                  dialogue_entries=len(content["entries"]), dialogue_pages=sum(len(e["pages"]) for e in content["entries"]),
                  footsteps=footsteps,
                  install_policy="merge only these whitelist keys into release/active.json; preserve unrelated keys",
                  rollback_policy="restore backed-up bytes/whitelist entries; delete only newly added files/keys",
                  cache_policy="increase rootRevision above current value; restart existing local stub; restart client",
                  active_before_sha256=digest(source_file(assets, release + "/active.json").read_bytes()))
    # All inputs/builds pass before the first output is created. No runtime writes.
    out.mkdir(parents=True, exist_ok=False)
    for relative, blob in payload.items():
        path = out / "payload" / relative_path(release + "/" + relative)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
    for scripts in groups.values():
        for name, (xml, messages) in scripts.items():
            path = out / "xml" / (name + ".xml")
            path.parent.mkdir(exist_ok=True)
            path.write_text(xml + "\n", encoding="utf-8")
            path.with_suffix(".json").write_text(json.dumps({"message": messages}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, document in (("manifest.json", report), ("active-merge.json", {r["file"]: r["sha256"] for r in rows})):
        (out / name).write_text(json.dumps(document, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return verify_delivery(out)


def verify_delivery(directory: Path) -> dict:
    """Read back every PC bundle and exercise BOTH URL aliases at r25 priority."""
    import UnityPy
    from unittest.mock import patch
    from app.transport.local_library_assets import LibraryOverlay
    from app.transport.static import StaticFiles

    report = json.loads((directory / "manifest.json").read_bytes())
    if report.get("schema") != SCHEMA or report.get("issues") != []:
        raise ValueError("invalid tutorial delivery manifest")
    release = report["release"]
    if not re.fullmatch(r"local-library-captured-r\d+-\d{8}", release):
        raise ValueError("invalid catalogue release")
    content = json.loads(CONTENT.read_bytes())
    if report["content_sha256"] != digest(CONTENT.read_bytes()):
        raise ValueError("content changed since build")
    groups = script_groups(content)
    expected_paths = {"stq/" + bundle_name(g) for g in groups}
    spec = json.loads(MANIFEST.read_bytes())
    expected_paths |= {r["bundle_path"] for r in spec["visuals"]}
    rows = report["files"]
    if (report["script_groups"], report["dialogue_entries"], report["dialogue_pages"]) != (
            len(groups), len(content["entries"]), sum(len(e["pages"]) for e in content["entries"])):
        raise ValueError("dialogue counts drift")
    footsteps = report.get("footsteps", [])
    if ([r.get("id") for r in footsteps] != ["se100", "se101", "se102"]
            or any(type(r.get("audio_bytes")) is not int or r["audio_bytes"] <= 0
                   or not re.fullmatch(r"[0-9a-f]{64}", r.get("sha256", ""))
                   or r.get("modified") is not False for r in footsteps)):
        raise ValueError("native footstep dependency proof missing")
    if len(rows) != len(expected_paths) or {r["file"] for r in rows} != expected_paths:
        raise ValueError("incomplete or duplicate payload")
    actual_paths = {p.relative_to(directory / "payload" / release).as_posix()
                    for p in (directory / "payload" / release).rglob("*") if p.is_file()}
    if actual_paths != expected_paths:
        raise ValueError("unlisted payload file")
    validate_flow(groups[GROUP][NAME][0], groups)
    expected_scripts = {"stq/" + bundle_name(g): scripts for g, scripts in groups.items()}
    for row in rows:
        relative = row["file"]
        if row["install"] != release + "/" + relative:
            raise ValueError("install target drift")
        path = source_file(directory, "payload/" + row["install"])
        blob = path.read_bytes()
        if len(blob) != row["bytes"] or digest(blob) != row["sha256"]:
            raise ValueError("payload hash mismatch: " + relative)
        env = UnityPy.load(blob)
        if any(int(obj.platform) != 7 for obj in env.objects):
            raise ValueError("non-PC payload")
        if relative in expected_scripts:
            actual = {n: bytes(p.read().m_Script).decode("utf-8") for n, p in env.container.items()}
            expected = {}
            for name, (xml, messages) in expected_scripts[relative].items():
                expected[name] = xml
                expected[name + "_stringtable.json"] = json.dumps({"message": messages}, ensure_ascii=False, separators=(",", ":"))
            if actual != expected:
                raise ValueError("XML/stringtable drift")
        else:
            spec_row = next(r for r in spec["visuals"] if r["bundle_path"] == relative)
            expected = spec_row["original_match"]["members"] if spec_row["action"] == "repack_named_original" else spec_row["textures"]
            if inspect_textures(blob) != sorted(expected, key=lambda r: r["name"]):
                raise ValueError("texture fingerprint drift")
    additions = json.loads((directory / "active-merge.json").read_bytes())
    if additions != {r["file"]: r["sha256"] for r in rows}:
        raise ValueError("whitelist additions drift")
    # This is an offline resolver check against the payload, not an HTTP/GUI test.
    overlay = LibraryOverlay((directory / "payload" / release).resolve(), frozenset(additions), 0, 0)
    with patch("app.environment.identity", return_value={"environment": "local-test"}):
        files = StaticFiles(web_dir=directory / "absent-web", bundle_dir=directory / "absent-bundles",
                            cache_dir=directory / "absent-cache", library_overlay=overlay, local_patrol_assets=True)
        for row in rows:
            expected_urls = [f"/client/pc/jp/{route}/{row['file']}" for route in ("assets", "assets2")]
            if row["urls"] != expected_urls:
                raise ValueError("URL drift")
            for url in expected_urls:
                result = files.resolve(url)
                if result is None or result.path != (overlay.directory / relative_path(row["file"])).resolve():
                    raise ValueError("wrong effective overlay: " + url)
    return dict(files=len(rows), script_groups=len(groups), dialogue_entries=report["dialogue_entries"],
                dialogue_pages=report["dialogue_pages"], url_checks=len(rows) * 2,
                footstep_clips=len(footsteps),
                zero_handle_steps=0, runtime_modified=False, client_verified=False, issues=[])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path)
    parser.add_argument("--art", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--release")
    parser.add_argument("--verify", type=Path)
    args = parser.parse_args()
    if args.verify:
        if any((args.assets, args.art, args.out, args.release)):
            parser.error("--verify is read-only and takes no build arguments")
        result = verify_delivery(args.verify)
    else:
        if not all((args.assets, args.art, args.out, args.release)):
            parser.error("build requires explicit --assets --art --out --release")
        result = stage_delivery(args.assets, args.art, args.out, args.release)
    print(json.dumps(result, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
