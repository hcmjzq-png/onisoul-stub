"""Build the twenty patrol scripts into PC-native bundles; no new client copy."""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
import xml.etree.ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_navigator_compat import rebuild
from tools.port_building_bundle import read_tree
from tools.port_legacy_media import pack_pc, repack_serialized
from tools.repair_unityweb_lzma import layout


TEXT = "剧情生成中"
ROLES = {"玩家": "player", "みの吉": "mino", "熊田": "danbei", "村人": "murabito",
         "女孩": "girl", "老人": "chourou_a", "氏子惣代": "chourou_a", "神主": "kannushi",
         "かえで": "kaede", "忍者": "kaede", "士兵": "heishi", "渔师": "fisherman",
         "僧": "sou", "高等幻魔": "gilden", "ギルデンスタン": "gilden"}
SCENES = {"寺院夕景": "qbg3_0016_01", "林地": "qbg3_0017_01", "秋色村路": "qbg5_1312_08",
          "樱花村路": "qbg5_1312_01", "暗森林": "qbg3_0027_01", "大树森林": "qbg3_0026_01",
          "洞口": "qbg4_0339_01", "林中": "qbg3_0026_01", "林间": "qbg3_0027_01"}
ROOT = Path(__file__).resolve().parents[1]


def load_story_source(path=None):
    """Resolve the S23 input manifest without changing its authoring JSON."""
    path = path or ROOT/"config/story-patrol-s23-inputs.json"
    source = json.loads(path.read_text(encoding="utf-8"))
    if source.get("schema") != "story-patrol-s23-inputs-v1":
        return source  # Explicit legacy schedule builds remain reproducible.
    from tools.verify_story_s23_content import relative_path
    def read(relative):
        if not relative_path(relative):
            raise ValueError("unsafe story input path")
        return json.loads((ROOT/relative).read_text(encoding="utf-8"))
    dialogue, visuals = read(source["dialogue"]), read(source["visuals"])
    from tools.story_s23_assets import runtime_visual_names
    visual_names = runtime_visual_names(visuals)
    if [c["id"] for c in dialogue["chapters"]] != source["chapter_order"]:
        raise ValueError("story chapter order mismatch")
    return {"chapters": [dict(c, _speakers=dialogue["speakers"],
                              _branches=dialogue["branches"], _visual_names=visual_names) for c in dialogue["chapters"]],
            "visuals": visuals, "runtime_integrated": True}


def key(name):
    return hashlib.md5(name.encode("utf-16le")).hexdigest() + ".unity3d"


def value(kind, text):
    n = ET.Element(kind); n.text = str(text); return n


def call(name, *args):
    n = ET.Element("call", id=name)
    if args: ET.SubElement(n, "value_list").extend(args)
    return n


def string(text): return value("string", text)
def var(text): return value("var", text)
def integer(text): return value("integer", text)
def boolean(flag): return value("boolean", str(flag).lower())
def assign(name, expr):
    n = ET.Element("assign", id=name); n.append(expr); return n
def jump(name):
    n = ET.Element("goto"); n.append(value("id", name)); return n
def branch(op, left, right, target):
    n = ET.Element("if"); ET.SubElement(n, op).extend((left, right)); n.append(jump(target)); return n


def bundle(template, name, xml, messages):
    import UnityPy
    src = template.read_bytes(); env = UnityPy.load(src)
    table = json.dumps({"message": messages}, ensure_ascii=False, separators=(",", ":"))
    mapping = {}; changed = {}; container = None
    for obj in env.objects:
        if obj.type.name != "TextAsset": continue
        tree = read_tree(obj)[0]; old = tree["m_Name"]
        is_table = old.endswith("_stringtable.json")
        new = name + "_stringtable.json" if is_table else name
        tree.update(m_Name=new, m_Script=table if is_table else xml, m_PathName="")
        changed[obj.path_id] = obj.save_typetree(tree); mapping[old] = new
    for obj in env.objects:
        if obj.type.name != "AssetBundle": continue
        container = obj; tree = read_tree(obj)[0]
        tree["m_Container"] = [(mapping[n], entry) for n, entry in tree["m_Container"]]
        changed[obj.path_id] = obj.save_typetree(tree)
    if len(mapping) != 2 or len(changed) != 3: raise ValueError("two-TextAsset template required")
    raw = repack_serialized(container.assets_file.reader.bytes, container.assets_file, changed)
    offset, _, _ = layout(src)
    blob = pack_pc(src[:offset], "CustomAssetBundle-" + hashlib.md5(raw).hexdigest(), raw)
    actual = {n: bytes(ref.read().m_Script).decode("utf-8") for n, ref in UnityPy.load(blob).container.items()}
    assert actual == {name: xml, name + "_stringtable.json": table}
    return blob


def positions(stage, previous):
    result = dict(previous)
    if "全部退出" in stage: return {}
    if "仅玩家" in stage or "只有玩家" in stage: result = {"left": "player"}
    for token, actor in sorted(ROLES.items(), key=lambda x: -len(x[0])):
        for found in re.finditer(re.escape(token), stage):
            tail = stage[found.end():].split("；")[0].split("，")[0][:15]
            prefix = stage[max(0, found.start()-9):found.start()]
            if any(tail.startswith(s) for s in ("消失", "退出", "已不在场", "立绘也不在场")):
                result = {side: role for side, role in result.items() if role != actor}; continue
            side = None
            if "左" in tail or re.search(r"左侧换[^；，]*$", prefix): side = "left"
            elif "右" in tail or re.search(r"右侧换[^；，]*$", prefix): side = "right"
            if side:
                if "单独" in tail or "独自在" in tail: result = {}
                result[side] = actor
    return result


def compile_chapter(chapter, actor_images, available, initial_bg, max_step=15, *, journey_step=None):
    episode, area = chapter["episode"], chapter["chapter"]
    name = chapter.get("script_name", f"stq1_patrol{episode:02}{area:02}_01")
    root = ET.Element("root"); seq = ET.SubElement(root, name); messages = {}
    seq.extend([call("loadLayout", string("quest_layout")), call("quest_start"),
                call("setVisibleMessage", boolean(False)), call("quest_setVisibleMessageName", boolean(False)),
                call("quest_setValidButtons", boolean(False)), call("fadein", value("float", "0.2")),
                assign("recovery", call("quest_getPunishScriptName")),
                branch("eq", var("recovery"), string(name.rsplit("_", 1)[0]+"_pending"), "battle"),
                branch("eq", var("recovery"), string(name.rsplit("_", 1)[0]+"_explore"), "explore_init"),
                branch("eq", var("recovery"), string(name.rsplit("_", 1)[0]+"_completed"), "finished"),
                branch("eq", var("recovery"), string(name), "post"),
                branch("ge", call("quest_localCurrentStep"), integer(max_step), "resume"),
                branch("gl" if journey_step is not None else "gt",
                       call("quest_localCurrentStep"), integer(0), "explore_init")])
    parts = chapter.get("pages", chapter.get("sequence"))
    if "pages" in chapter:
        fights = [i for i, row in enumerate(parts) if row["render_mode"] == "battle_annotation"]
        fight, post = fights[0], fights[-1] + 1
    else:
        fight = next(i for i, row in enumerate(parts) if "遭遇" in row[2])
        post = fight + 1
        if post < len(parts) and "战斗" in parts[post][2]: post += 1
    used = set(); missing = set()

    def emit(rows, prefix, initial_state=None, phase_bg=None):
        state = dict(initial_state or {}); drawn = {}; bg = None; index = 0
        for start, end, label, stage in rows:
            state = positions(stage, state)
            next_bg = (phase_bg or initial_bg) if bg is None else bg
            for token, image in SCENES.items():
                if token in stage: next_bg = image
            if "黑底" in label or "黑底" in stage: next_bg = None
            if next_bg != bg or index == 0:
                if bg is not None: seq.append(call("removeObject", var(prefix+"Background")))
                if next_bg:
                    used.add(next_bg)
                    seq.extend([assign(prefix+"Background", call("loadObject", string("layer3"), string(next_bg))),
                                call("waitLoad"), call("setVisible", var(prefix+"Background"), boolean(True))])
                bg = next_bg
            for side in ("left", "right"):
                actor = state.get(side)
                if drawn.get(side) != actor:
                    if drawn.get(side): seq.append(call("removeObject", var(prefix+side)))
                    if actor:
                        image = actor_images.get(actor)
                        node = "player" if side == "left" else "target"
                        if actor == "player": expr = call("quest_getMyAvatorName")
                        else:
                            if image not in available: missing.add(actor)
                            used.add(image); expr = string(image)
                        seq.extend([assign(prefix+side, call("loadChara", string(node), expr)),
                                    call("waitLoad"), call("setVisible", var(prefix+side), boolean(True))])
                    drawn[side] = actor
                if actor:
                    bright = any(role == actor and token in label for token, role in ROLES.items())
                    seq.append(call("playEffect", var(prefix+side), integer(11 if bright else 12), value("float", 0)))
            if "选项" in label:
                if (episode, area) in ((1, 2), (1, 4)):
                    seq.extend([call("setVisibleMessage", boolean(True)), ET.Element("message", id=prefix+str(index))])
                    messages[prefix+str(index)] = {"JP": TEXT+"@"}
                else:
                    seq.extend([call("clearMessage"), call("addSelectCommand", string(TEXT)), call("showSelectCommandSkip", integer(0))])
                index += 1; continue
            speaker = re.sub(r"\d+页.*$", "", label)
            narration = "旁白" in label or "事件" in label
            seq.extend([call("setVisibleMessage", boolean(True)),
                        call("quest_setVisibleMessageName", boolean(not narration))])
            if not narration:
                shown = "???" if "姓名栏???" in stage or "姓名栏仍是???" in stage else speaker
                seq.append(call("quest_setMessageName", string(shown)))
            count = round((end-start)/chapter["panel_cadence_seconds"])
            for page in range(max(1, count)):
                mid = prefix+str(index); messages[mid] = {"JP": TEXT+"@"}
                seq.append(ET.Element("message", id=mid)); index += 1
        seq.extend([call("clearMessage"), call("setVisibleMessage", boolean(False)),
                    call("quest_setVisibleMessageName", boolean(False))])
        return state, bg

    def emit_pages(rows, prefix, initial_state=None, phase_bg=None):
        state, drawn, bg = dict(initial_state or {}), {}, None
        speakers = chapter["_speakers"]
        choices = {c["id"]: c for c in chapter["choice_points"]}
        for page in rows:
            pid = page["id"]
            if page["render_mode"] == "battle_annotation":
                continue
            seq.append(ET.Element("label", id=pid))
            state = positions(page["staging"], state)
            next_bg = chapter["_visual_names"].get(page["background"], page["background"])
            if page["intentional_black"]:
                next_bg, state = None, {}
            if next_bg != bg:
                if bg is not None: seq.append(call("removeObject", var(prefix+"Background")))
                if next_bg:
                    used.add(next_bg)
                    seq.extend([assign(prefix+"Background", call("loadObject", string("layer3"), string(next_bg))),
                                call("waitLoad"), call("setVisible", var(prefix+"Background"), boolean(True))])
                bg = next_bg
            for side in ("left", "right"):
                actor = state.get(side)
                if drawn.get(side) != actor:
                    if drawn.get(side): seq.append(call("removeObject", var(prefix+side)))
                    if actor:
                        # Stable speaker IDs select portraits; Chinese names are UI text only.
                        image = speakers.get(actor, {}).get("portrait") or actor_images.get(actor)
                        if actor == "player": expr = call("quest_getMyAvatorName")
                        else:
                            if image not in available: missing.add(actor)
                            used.add(image); expr = string(image)
                        seq.extend([assign(prefix+side, call("loadChara", string("player" if side == "left" else "target"), expr)),
                                    call("waitLoad"), call("setVisible", var(prefix+side), boolean(True))])
                    drawn[side] = actor
                if actor:
                    bright = page["show_name"] and (actor == page["speaker_id"] or
                        speakers.get(actor, {}).get("portrait") is not None and
                        speakers.get(actor, {}).get("portrait") == speakers.get(page["speaker_id"], {}).get("portrait"))
                    seq.append(call("playEffect", var(prefix+side), integer(11 if bright else 12), value("float", 0)))
            seq.extend([call("setVisibleMessage", boolean(True)),
                        call("quest_setVisibleMessageName", boolean(page["show_name"]))])
            if page["show_name"]:
                seq.append(call("quest_setMessageName", string(page["display_name"])))
            if page["render_mode"] == "choice":
                choice = choices[pid]
                enabled = [b for b in chapter["_branches"] if b["choice_id"] == pid and b["state"] == "启用"]
                if choice["enabled_option"] is None:
                    label, target = choice["continuation_label_cn"], choice["next"]
                else:
                    if len(enabled) != 1: raise ValueError("one recorded branch required: " + pid)
                    label, target = enabled[0]["label_cn"], enabled[0]["target"]
                # Only recorded options are emitted. No empty modal and no duplicate result text.
                seq.extend([call("clearMessage"), call("addSelectCommand", string(label)),
                            call("showSelectCommandSkip", integer(0)), jump(target)])
            else:
                text = page["text_cn"]
                if re.search(r"[A-Za-z@!\r\n\0]", text):
                    raise ValueError("native controls/non-Chinese body: " + pid)
                messages[pid] = {"JP": text + "@"}
                seq.append(ET.Element("message", id=pid))
        seq.extend([call("clearMessage"), call("setVisibleMessage", boolean(False)),
                    call("quest_setVisibleMessageName", boolean(False))])
        # The battle scene and resume entry reconstruct their own layout handles.
        for side, actor in drawn.items():
            if actor: seq.append(call("removeObject", var(prefix+side)))
        if bg: seq.append(call("removeObject", var(prefix+"Background")))
        return state, bg

    emitter = emit_pages if "pages" in chapter else emit
    if journey_step is None:
        pre_state, pre_bg = emitter(parts[:fight], "pre")
    else:
        pre_state, pre_bg = emitter([p for p in parts[:fight] if p["phase"] == "opening"], "pre")
    # These handles belong to exploration, never to an intentional-black story page.
    seq.extend([ET.Element("label", id="explore_init"),
                assign("exploreBG", call("loadObject", string("layer3"), call("quest_getNextBGImageName"))),
                assign("exploreAvatar", call("loadChara", string("player"), call("quest_getMyAvatorName"))),
                call("waitLoad"), call("setVisible", var("exploreBG"), boolean(True)),
                call("setVisible", var("exploreAvatar"), boolean(True)),
                call("game_playBGM", call("quest_getBGMName"), value("float", "0.5")),
                ET.Element("label", id="explore"), call("setVisibleMessage", boolean(False)),
                call("quest_setVisibleStatus", boolean(True)), call("quest_setValidButtons", boolean(True)),
                ET.Element("label", id="wait_step"), call("quest_QuestButtonWait"),
                branch("eq", call("quest_localCanStep"), integer(0), "no_points"),
                call("quest_setValidButtons", boolean(False)),
                assign("nextBG", call("loadObject", string("layer3"), call("quest_getNextBGImageName"))),
                call("waitLoad"), call("quest_stepNext", var("exploreBG"), var("nextBG")),
                call("removeObject", var("exploreBG")), assign("exploreBG", var("nextBG"))])
    if journey_step is not None:
        seq.extend([branch("ne", call("quest_localCurrentStep"), integer(journey_step), "step_event"),
                    call("setVisible", var("exploreAvatar"), boolean(False))])
        emitter([p for p in parts[:fight] if p["phase"] == "progression"], "journey")
        seq.extend([call("setVisible", var("exploreAvatar"), boolean(True)),
                    ET.Element("label", id="step_event")])
    seq.extend([
                # stepNext updates target/eventId but does not execute the
                # yielded original script inside Script.Interpreter's call.
                branch("eq", call("quest_getLastEventId"), integer(3), "gained"),
                branch("eq", call("quest_getLastEventId"), integer(6), "mob"),
                branch("eq", call("quest_getLastEventId"), integer(7),
                       "boss_intro" if journey_step is not None else "battle"),
                branch("eq", call("quest_getLastEventId"), integer(8), "raid_found"),
                call("quest_playItemGainDemo"), jump("explore"),
                # The shortage coroutine waits only for its dialog, not a new
                # explore click. Stop skip first (including full-auto refill),
                # then return to the real input wait with navigation enabled.
                ET.Element("label", id="no_points"), assign("autoStopped", call("quest_localStopAuto")),
                call("quest_checkQuestActionPoint"), jump("wait_step"),
                ET.Element("label", id="gained"),
                assign("gained", call("loadChara", string("target"), call("quest_getTargetCharacterName"))),
                call("waitLoad"), call("setVisible", var("gained"), boolean(True)),
                call("playEffect", var("gained"), var("SlideInR"), value("float", "0.3")),
                call("waitEffectEnd", var("gained")),
                call("quest_setMessageName", call("quest_getTargetName")),
                call("quest_setVisibleMessageName", boolean(True)), call("quest_playGetCharacterVoice"),
                # Minimum on-screen time also applies during auto. The native
                # reward popup reports whether this card went to the inbox.
                call("waitSec", value("float", "0.7")),
                call("setSelectTitle", call("quest_getTargetName")),
                call("addSelectCommand", string("确认武将奖励，继续探索")), call("showSelectCommandSkip", integer(0)),
                call("setSelectTitle", string("")), call("clearMessage"),
                call("quest_setVisibleMessageName", boolean(False)), call("quest_playItemGainDemo"),
                call("removeObject", var("gained")), jump("explore"),
                ET.Element("label", id="mob"),
                branch("eq", call("isAutoSkipAll"), boolean(True), "mob_auto"),
                assign("autoStopped", call("quest_localStopAuto")),
                call("setSelectTitle", string("遭遇杂兵，请选择战斗演出")),
                call("addSelectCommand", string("直接获得战斗结果")),
                call("addSelectCommand", string("看战斗动画")),
                assign("battleChoice", call("showSelectCommand")), jump("mob_present"),
                ET.Element("label", id="mob_auto"), assign("battleChoice", integer(0)),
                ET.Element("label", id="mob_present"), call("setSelectTitle", string("")),
                assign("battlePresentation", call("quest_localSetBattlePresentation", var("battleChoice"))), jump("battle_launch"),
                ET.Element("label", id="raid_found"), assign("autoStopped", call("quest_localStopAuto")),
                # Safe for an empty rewardInfo; native code consumes it exactly once.
                call("quest_playItemGainDemo"), call("quest_setActiveRaidBossButton"), call("quest_playRaidBossVoice"),
                call("setSelectTitle", call("quest_getRaidBossMessage")),
                call("addSelectCommand", string("前往恶鬼罗刹列表讨伐")),
                call("addSelectCommand", string("稍后再打，继续探索")),
                assign("raidChoice", call("showSelectCommand")), call("setSelectTitle", string("")),
                branch("ne", var("raidChoice"), integer(0), "explore"), call("quest_transitionRaidBossList"),
                jump("explore"),
                ET.Element("label", id="resume"),
                branch("ne", call("quest_getTargetCharacterName"), string(""), "battle"), jump("post")])
    if journey_step is not None:
        seq.extend([ET.Element("label", id="boss_intro"),
                    call("setVisible", var("exploreAvatar"), boolean(False))])
        emitter([p for p in parts[:fight] if p["phase"] == "before_battle"], "boss")
    seq.extend([
                ET.Element("label", id="battle"), assign("autoStopped", call("quest_localStopAuto")),
                ET.Element("label", id="battle_launch"), call("quest_transitionBattle"),
                ET.Element("label", id="post")])
    emitter(parts[post:], "post", pre_state, pre_bg)
    # Both are native IEnumerator calls: the script VM waits for settlement,
    # then for RewardMenu completion before changing the scene.
    seq.extend([assign("autoStopped", call("quest_localStopAuto")), call("quest_processQuestResult"), call("quest_playItemGainResult"), ET.Element("label", id="finished"),
                call("quest_transitionQuestSelect")])
    for suffix in ("pending", "explore", "completed"):
        ET.SubElement(root, name.rsplit("_", 1)[0]+"_"+suffix).append(call("playScript", string(name)))
    for line, instruction in enumerate(seq, 1):
        for n in instruction.iter(): n.set("line", str(line)); n.set("prefix", name)
    return name, ET.tostring(root, encoding="unicode"), messages, used, missing


def actor_images(assets):
    characters = json.loads((assets/"tables/questCharacter.json").read_text(encoding="utf-8"))["questCharacter"]
    actors = {role: row["image1"] for role in set(ROLES.values()) if role != "player"
              if (row := characters.get("QCods_"+role))}
    actors.update(gilden="cch2_00147_01_3_01", fisherman="cch1_90001_01_3_01")
    return actors


def script_blob(assets, source, script):
    """Build from an installed template without modifying any runtime file."""
    chapter = next((row for row in source["chapters"]
                    if row.get("script_name", f"stq1_patrol{row['episode']:02}{row['chapter']:02}_01") == script), None)
    if chapter is None:
        raise ValueError("unknown patrol script")
    target = assets/"patrol-first-two/stq"/key(script.rsplit("_", 1)[0])
    if not target.is_file():
        raise ValueError("installed patrol script required")
    sections = json.loads((assets/"tables/quest_1_0001.json").read_text(encoding="utf-8"))["quest_1_0001"]
    actors = actor_images(assets)
    actors.update({sid: s["portrait"] for sid, s in chapter.get("_speakers", {}).items() if s["portrait"]})
    bg = sections[f"{chapter['episode']}_{chapter['chapter']}_1"]["bgImage"]
    counts = [row["stepCount"] for key, row in sections.items()
              if key.startswith(f"{chapter['episode']}_{chapter['chapter']}_")]
    maximum = sum(1 if count == -1 else count for count in counts) if counts else 15
    name, xml, messages, _, _ = compile_chapter(chapter, actors, set(actors.values()), bg, maximum)
    # Validate before writing, then close a same-directory temporary file before
    # replacing the installed bundle (also required by Windows).
    blob = bundle(target, name, xml, messages)
    return target, blob


def refresh_script(assets, source, script):
    """Rebuild only an already installed patrol script, using its own template."""
    target, blob = script_blob(assets, source, script)
    temporary = None
    try:
        with NamedTemporaryFile(dir=target.parent, prefix=target.name + ".", suffix=".tmp", delete=False) as output:
            temporary = Path(output.name)
            output.write(blob)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return target


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--assets", required=True, type=Path)
    p.add_argument("--source", type=Path, default=ROOT/"config/story-patrol-s23-inputs.json")
    p.add_argument("--refresh-script", help="rebuild only this existing patrol script bundle in place")
    p.add_argument("--stage-scripts", type=Path, help="build all twenty scripts into a review directory; never install")
    p.add_argument("--stage-visuals", type=Path, help="also repack S23 visuals to a new review directory")
    for opt in ("art", "assembly", "out"): p.add_argument("--"+opt, type=Path)
    a = p.parse_args()
    source = load_story_source(a.source)
    if a.stage_scripts:
        if a.refresh_script or any((a.art, a.assembly, a.out)):
            p.error("--stage-scripts cannot be combined with install/full-build arguments")
        if a.stage_scripts.resolve().is_relative_to(a.assets.resolve()):
            p.error("review output must be outside installed assets")
        a.stage_scripts.mkdir(parents=True, exist_ok=False)
        for chapter in source["chapters"]:
            script = chapter.get("script_name", f"stq1_patrol{chapter['episode']:02}{chapter['chapter']:02}_01")
            target, blob = script_blob(a.assets, source, script)
            (a.stage_scripts/target.name).write_bytes(blob)
        if a.stage_visuals:
            from tools.story_s23_assets import stage_visuals
            stage_visuals(a.assets, source["visuals"], a.stage_visuals)
        print(json.dumps({"staged_scripts": len(source["chapters"]), "runtime_modified": False}))
        return
    if a.stage_visuals:
        p.error("--stage-visuals requires --stage-scripts")
    if a.refresh_script:
        if any((a.art, a.assembly, a.out)):
            p.error("--refresh-script cannot be combined with --art, --assembly or --out")
        refresh_script(a.assets, source, a.refresh_script)
        print(json.dumps({"refreshed_script": a.refresh_script, "bundles": 1}))
        return
    if not all((a.art, a.assembly, a.out)):
        p.error("full build requires --art, --assembly and --out")
    import UnityPy
    from PIL import Image
    a.out.mkdir(parents=True, exist_ok=False)
    art = {p.stem: p for p in a.art.rglob("*.tga")}
    monsters = json.loads((a.assets/"tables/monster_story_1.json").read_text(encoding="utf-8"))["monster_story_1"]
    sections = json.loads((a.assets/"tables/quest_1_0001.json").read_text(encoding="utf-8"))["quest_1_0001"]
    actors = actor_images(a.assets)
    if source.get("runtime_integrated"):
        actors.update({sid: s["portrait"] for sid, s in source["chapters"][0]["_speakers"].items() if s["portrait"]})
    available = set(actors.values()) if source.get("runtime_integrated") else set(art)
    used = set(); replacements = []; report = []
    stq = a.assets/"bundles/stq"/key("stq0_main")
    old = UnityPy.load(stq.read_bytes()).container
    old_xml = bytes(old["stq0_main_01"].read().m_Script).decode("utf-8")
    old_table = json.loads(bytes(old["stq0_main_01_stringtable.json"].read().m_Script).decode("utf-8"))["message"]
    old_xml = old_xml.replace("stq0_main_01", "stq0_original_01")
    output = a.out/"stq"; output.mkdir()
    (output/key("stq0_original")).write_bytes(bundle(stq,"stq0_original_01",old_xml,old_table))
    main_root = ET.Element("root"); main_seq = ET.SubElement(main_root,"stq0_main_01")
    main_seq.append(assign("patrolArea",call("quest_previewDialogueChapter")))
    for c in source["chapters"]:
        bg = sections[f"{c['episode']}_{c['chapter']}_1"]["bgImage"]
        counts = [row["stepCount"] for row in sections.values() if row["chapterNo"] == c["episode"] and row["areaNo"] == c["chapter"]]
        name, xml, messages, media, missing = compile_chapter(c,actors,available,bg,sum(1 if n == -1 else n for n in counts))
        main_seq.append(branch("eq",var("patrolArea"),integer(c["episode"]*100+c["chapter"]),name))
        (output/key(name.rsplit("_",1)[0])).write_bytes(bundle(stq,name,xml,messages))
        (a.out/(name+".xml")).write_text(xml,encoding="utf-8")
        used.update(media)
        report.append({"chapter":c["episode"],"area":c["chapter"],"script":name,
                       "message_pages":len(messages),"missing_portrait_roles":sorted(missing)})
    main_seq.extend([call("playScript",string("stq0_original_01")),jump("end")])
    for row in report:
        main_seq.extend([ET.Element("label",id=row["script"]),call("playScript",string(row["script"])),jump("end")])
    main_seq.append(ET.Element("label",id="end"))
    for line, instruction in enumerate(main_seq,1):
        for n in instruction.iter():n.set("line",str(line));n.set("prefix","stq0_main_01")
    (output/key("stq0_main")).write_bytes(bundle(stq,"stq0_main_01",ET.tostring(main_root,encoding="unicode"),{}))
    for c in source["chapters"]:
        boss_key = c.get("boss_table_key", f"q_boss_0001_{(c['episode']-1)*10+c['chapter']:02}")
        used.add(monsters[boss_key]["images"]+"_01_3_01")
    used.update(row["bgImage"] for row in sections.values() if row["chapterNo"]<=2 and row["bgImage"] not in ("none",""))
    template = (a.assets/"bundles/cch/0ff63c49ee6ae845d8645aa799c9795a.unity3d").read_bytes()
    if source.get("runtime_integrated"):
        from tools.story_s23_assets import stage_visuals
        replacements = stage_visuals(a.assets, source["visuals"], a.out/"visuals")["mappings"]
    for name in sorted(used) if not source.get("runtime_integrated") else []:
        category = "qbg" if name.startswith("qbg") else "cch"
        if (a.assets/"bundles"/category/key(name)).is_file():continue
        target = a.out/category/key(name);target.parent.mkdir(exist_ok=True)
        image = Image.open(art[name]).convert("RGBA") if name in art else Image.new("RGBA",(1024,1024))
        # Preserve template lookup suffix while rebinding the exported object name.
        blob, proof = rebuild(template,{name:image});target.write_bytes(blob)
        replacements.append({"name":name,"placeholder":name not in art,"source":str(art.get(name,"")),"proof":proof})
    from tools.build_country_fix import pack_app, replace_entry
    app_path = "patrol-first-two/app.unity3d" if source.get("runtime_integrated") else "web/client/app.unity3d"
    app = (a.assets/app_path).read_bytes()
    offset,_,_ = layout(app); raw = lzma.decompress(app[offset:],format=lzma.FORMAT_ALONE)
    changed,first = replace_entry(raw,"Assembly-CSharp.dll",a.assembly.read_bytes())
    (a.out/"app.unity3d").write_bytes(pack_app(app,changed,first))
    manifest={"chapters":report,"media":replacements,"text":"全中文补写稿" if source.get("runtime_integrated") else TEXT,"runtime_verified":False,
              "runtime_integrated": bool(source.get("runtime_integrated")),
              "policy":"stage21 source steps/events, paid exploration and trusted encounters; missing art remains 待验证"}
    (a.out/"manifest.json").write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding="utf-8")
    print(json.dumps({"chapters":len(report),"media":len(replacements),"placeholders":sum(r.get('placeholder', False) for r in replacements)}))


if __name__=="__main__":main()
