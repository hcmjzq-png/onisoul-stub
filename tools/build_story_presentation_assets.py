"""Create-only presentation delivery. Never installs or changes original assets.

UnityPy/Pillow/IL readers are optional and imported only by offline build paths.
All output bundles are read back; structural proof is not PC runtime acceptance.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import lzma
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
CONFIG = ROOT / "config/story-presentation-assets.json"


def sha(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def key(name: str) -> str:
    return hashlib.md5(name.encode("utf-16le")).hexdigest() + ".unity3d"


def review_destination(output: Path, protected: list[Path], resume: bool = False) -> None:
    target = output.resolve()
    if (output.exists() and not resume) or "review" not in output.name.lower():
        raise ValueError("new explicitly named review directory required")
    if any(target.is_relative_to(p.resolve()) or p.resolve().is_relative_to(target) for p in protected):
        raise ValueError("review output overlaps source assets")
    if any(p.name.casefold() == "onisoul-local" or (p / "server/app").is_dir() for p in (target, *target.parents)):
        raise ValueError("review output must be outside the existing runtime")


def table(assets: Path, name: str) -> dict:
    return json.loads((assets / "tables" / (name + ".json")).read_bytes())[name]


def collection_characters(assets: Path) -> dict[str, dict]:
    """Original four slots plus the complete event-3 reward pools, not a guess."""
    sections = [r for r in table(assets, "quest_1_0001").values() if r["chapterNo"] in (1, 2)]
    items, characters = table(assets, "item01"), table(assets, "character")
    rewards = table(assets, "quest_1_0001_reward")
    ids = {row.get(f"item{i}") for row in sections for i in range(1, 5)}
    for row in sections:
        for i in range(1, 11):
            event = row.get(f"event{i}", [])
            if len(event) >= 4 and event[1] == 3:
                reward = rewards[event[3]]
                ids.update(v for k, v in reward.items() if k.startswith("itemId"))
    return {items[i]["parameterId"]: characters[items[i]["parameterId"]]
            for i in sorted(ids, key=str) if i in items and items[i]["parameterId"] in characters}


def repack_audio(blob: bytes, source: str, requested: str) -> bytes:
    import UnityPy
    from tools.port_building_bundle import read_tree
    from tools.port_legacy_media import pack_pc, repack_serialized
    from tools.repair_unityweb_lzma import layout, MAX_PAYLOAD
    # These original music archives have padded level data beyond the declared
    # LZMA size. Use UnityPy's bounded serialized-file node, then emit a strict
    # known-length PC archive. Never relax the general-purpose strict unpacker.
    header = blob[:layout(blob)[0]]
    env = UnityPy.load(blob)
    clip, = [o for o in env.objects if o.type.name == "AudioClip"]
    bundle, = [o for o in env.objects if o.type.name == "AssetBundle"]
    raw = bytes(clip.assets_file.reader.bytes)
    if len(raw) > MAX_PAYLOAD or len(list(env.objects)) != 2:
        raise ValueError("bounded single original audio node required")
    tree, container = read_tree(clip)[0], read_tree(bundle)[0]
    if tree["m_Name"] != source or set(env.container) != {source} or not tree["m_AudioData"]:
        raise ValueError("named original PC audio required")
    original_audio = bytes(tree["m_AudioData"])
    tree["m_Name"] = requested
    container["m_Container"] = [(requested, entry) for _, entry in container["m_Container"]]
    data = repack_serialized(raw, clip.assets_file, {clip.path_id: clip.save_typetree(tree),
                                                   bundle.path_id: bundle.save_typetree(container)})
    result = pack_pc(header, "CustomAssetBundle-" + hashlib.md5(data).hexdigest(), data)
    after = UnityPy.load(result)
    if set(after.container) != {requested}:
        raise ValueError("audio container readback failed")
    for obj in after.objects:
        read_tree(obj)
    actual = read_tree(after.container[requested])[0]
    if actual != tree or bytes(actual["m_AudioData"]) != original_audio:
        raise ValueError("audio is not lossless")
    return result


def portrait_image(image, status: str):
    if status != "visual_fallback":
        return image
    from PIL import ImageDraw
    image = image.convert("RGBA").copy()
    draw = ImageDraw.Draw(image)
    height = max(24, image.height // 24)
    draw.rectangle((0, image.height-height, image.width, image.height), fill=(30, 0, 0, 240))
    draw.text((6, image.height-height+6), "COMPAT: substitute portrait", fill=(255, 240, 190, 255))
    return image


def required_texture(textures, name: str, context: str):
    matches = [texture for texture in textures if texture[0] == name]
    if len(matches) != 1:
        available = ", ".join(texture[0] for texture in textures)
        raise ValueError(f"expected one Texture2D {name} for {context}; found {len(matches)}; available: {available}")
    return matches[0]


def stage_characters(assets: Path, policy: dict, output: Path) -> list[dict]:
    import UnityPy
    from tools.build_navigator_compat import rebuild
    from tools.story_s23_assets import decode_texture, inspect_bundle, texture_objects
    characters = collection_characters(assets)
    fallback = policy["collection"]["fallback_source"]
    template = (assets / "bundles/cch/0ff63c49ee6ae845d8645aa799c9795a.unity3d").read_bytes()
    records = []
    for ident, row in sorted(characters.items()):
        requested = row["images"].replace("chara", "cch", 1) + "_01_3_01"
        source_name = row["images"] + "_01"
        source_path = assets / "bundles/chara" / key(source_name)
        status = "repacked_original"
        if not source_path.is_file():
            source_name, status = fallback, "visual_fallback"
            source_path = assets / "bundles/chara" / key(source_name)
        textures = texture_objects(source_path.read_bytes())
        texture = required_texture(textures, source_name + "_3_01",
                                   f"character {ident}, requested {requested}, bundle {source_path}")
        image = portrait_image(decode_texture(texture), status)
        path = output / "cch" / key(requested)
        path.parent.mkdir(exist_ok=True)
        if path.exists():
            blob = path.read_bytes()
        else:
            blob, _ = rebuild(template, {requested: image})
            path.write_bytes(blob)
        for obj in UnityPy.load(blob).objects:
            obj.read_typetree()
        proof, = inspect_bundle(path)
        if not proof["real_image"] or proof["pixel_sha256"] != sha(image.convert("RGBA").tobytes()):
            raise ValueError("collection portrait is invisible or changed: " + ident)
        records.append(dict(character=ident, requested_asset=requested, source_asset=source_name + "_3_01",
                            source_status=status, restored_original=status == "repacked_original",
                            source_path=source_path.relative_to(assets).as_posix(), source_sha256=sha(source_path.read_bytes()),
                            file=path.relative_to(output).as_posix(), sha256=sha(blob), bytes=len(blob), evidence=proof,
                            fallback_label="COMPAT: substitute portrait" if status == "visual_fallback" else "",
                            reason="" if status == "repacked_original" else policy["collection"]["fallback_reason"]))
    return records


def audit_sounds(assets: Path, characters: dict, policy: dict) -> dict:
    import UnityPy
    from tools.port_building_bundle import read_tree
    voices = table(assets, "characterVoice")
    requested = {name for row in characters.values() for name in voices.get(row["voice"], {}).get("12", [])}
    se = table(assets, "soundEffect")
    records = []
    cache = {}
    requests = [("vse", name, name, "Appearance=12") for name in sorted(requested)]
    requests += [("se", se[name]["bundleName"], se[name]["fileName"], name) for name in policy["footsteps"]]
    for category, bundle, name, role in requests:
        path = assets / "bundles" / category / key(bundle)
        if path not in cache:
            blob = path.read_bytes()
            env = UnityPy.load(blob)
            cache[path] = sha(blob), {n: read_tree(o)[0] for n, o in env.container.items() if o.type.name == "AudioClip"}
        digest, clips = cache[path]
        if name not in clips or not clips[name]["m_AudioData"]:
            raise ValueError("original sound missing: " + role + "/" + name)
        records.append(dict(category=category, clip=name, role=role, source_status="original",
                            file=path.relative_to(assets).as_posix(), sha256=digest))
    return dict(appearance_clips=len(requested), footstep_clips=len(policy["footsteps"]), records=records)


def stage_app(assets: Path, output: Path, cecil: Path, references: tuple[Path, ...] = ()) -> dict:
    from tools.build_country_fix import pack_app, replace_entry
    from tools.oni_il import parse_unity_web_data
    from tools.repair_unityweb_lzma import layout
    original = (assets / "patrol-first-two/app.unity3d").read_bytes()
    offset, _, _ = layout(original)
    raw = lzma.decompress(original[offset:], format=lzma.FORMAT_ALONE)
    parsed = parse_unity_web_data(raw)
    managed = output / "managed"
    managed.mkdir(exist_ok=True)
    for entry in parsed.entries:
        if entry.name.endswith(".dll"):
            (managed / Path(entry.name).name).write_bytes(raw[entry.offset:entry.end])
    for reference in references:
        if reference.name in {Path(e.name).name for e in parsed.entries if e.name.endswith(".dll")}:
            raise ValueError("reference must not replace an app assembly")
        target = managed / reference.name
        if target.exists() and target.read_bytes() != reference.read_bytes():
            raise ValueError("managed reference changed during review")
        if not target.exists():
            target.write_bytes(reference.read_bytes())
    patched = output / "Assembly-CSharp.dll"
    subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ROOT / "tools/patch_patrol_client.ps1"),
                    "-InputAssembly", str(managed / "Assembly-CSharp.dll"), "-OutputAssembly", str(patched),
                    "-CecilPath", str(cecil)], check=True)
    changed, first = replace_entry(raw, "Assembly-CSharp.dll", patched.read_bytes())
    blob = pack_app(original, changed, first)
    at, _, _ = layout(blob)
    after = lzma.decompress(blob[at:], format=lzma.FORMAT_ALONE)
    entries = parse_unity_web_data(after).entries
    if {e.name for e in entries} != {e.name for e in parsed.entries}:
        raise ValueError("app entries changed")
    for entry in entries:
        before = next(e for e in parsed.entries if e.name == entry.name)
        expected = patched.read_bytes() if entry.name == "Assembly-CSharp.dll" else raw[before.offset:before.end]
        if after[entry.offset:entry.end] != expected:
            raise ValueError("app entry changed unexpectedly: " + entry.name)
    path = output / "app.unity3d"
    path.write_bytes(blob)
    return dict(file="app.unity3d", sha256=sha(blob), bytes=len(blob), source_sha256=sha(original),
                source_status="compatibility_patch", preserved_entries=len(entries)-1,
                assembly_sha256=sha(patched.read_bytes()), engine_verified=False)


def verify_client_bridge(directory: Path) -> dict:
    """Read actual patched IL and prove every existing patrol/unlock helper survives."""
    from tools.oni_il import AssemblyModel
    before = AssemblyModel(directory / "managed/Assembly-CSharp.dll")
    after = AssemblyModel(directory / "Assembly-CSharp.dll")
    def methods(model):
        return {(owner, str(row.Name)): rid for rid, owner, row in model.iter_method_rows() if row.Rva}
    old, new = methods(before), methods(after)
    def normalized(model, rid):
        body = model.body_for_rid(rid).body
        indices = {i.offset: n for n, i in enumerate(body.instructions)}
        result = []
        for instruction in body.instructions:
            op = instruction.opcode.name
            operand = getattr(instruction.operand, "value", instruction.operand)
            target = model.instruction_target(instruction)
            if target:
                operand = target.display_name
            elif op == "ldstr":
                operand = model.instruction_string(instruction)
            elif op in {"ldfld", "stfld", "ldsfld", "stsfld", "ldflda", "ldsflda"}:
                operand = model.resolve_field_token(operand)
            elif op.startswith(("br", "beq", "bne", "bgt", "bge", "blt", "ble", "leave")):
                operand = indices[operand]
            elif op == "switch":
                operand = tuple(indices[n] for n in operand)
            else:
                operand = str(operand)
            result.append((op, operand))
        return result
    preserved = []
    for (owner, name), rid in old.items():
        if owner == "OniNativeStory" or owner.startswith(("BattleEventList_", "BattleResourceLoader", "BattleTextureCreator", "BattleVoiceManager")):
            if (owner, name) not in new or normalized(before, rid) != normalized(after, new[owner, name]):
                raise ValueError("existing client patch changed: " + owner + "::" + name)
            preserved.append(owner + "::" + name)
    required = {"SetPatrolBattlePresentation", "MarkPatrolBattleReport", "ConsumePatrolBattlePresentation"}
    if not all(("OniNativeStory", n) in new for n in required):
        raise ValueError("presentation bridge methods missing")
    report_hooks = 0
    for rid, owner, row in after.iter_method_rows():
        if not row.Rva or "setParameter_as_Quest" not in owner+str(row.Name):
            continue
        instructions = after.body_for_rid(rid).body.instructions
        for index, instruction in enumerate(instructions):
            target = after.instruction_target(instruction)
            if target and target.name == "MarkPatrolBattleReport":
                prior = after.instruction_target(instructions[index-1])
                if prior is None or prior.name != "setParametersFromHash":
                    raise ValueError("presentation armed before authoritative report parse")
                report_hooks += 1
    if not report_hooks:
        raise ValueError("quest report hooks absent")
    return dict(existing_methods_preserved=len(preserved), preserved_methods=preserved,
                authoritative_report_hooks=report_hooks, bridge_methods=sorted(required), issues=[])


def build(assets: Path, ps3: Path, output: Path, cecil: Path, policy_path: Path = CONFIG, resume: bool = False,
          references: tuple[Path, ...] = (), original_bgm: Path | None = None) -> dict:
    from tools.build_patrol_story import load_story_source, script_blob
    from tools.port_ps3_quest_prefabs import convert
    from tools.verify_story_combo import verify_scripts
    review_destination(output, [assets, ps3.parent.parent, *([original_bgm] if original_bgm else [])], resume)
    policy = json.loads(policy_path.read_bytes())
    if policy["schema"] != "story-presentation-assets-v1":
        raise ValueError("unknown presentation policy")
    output.mkdir(parents=True, exist_ok=resume)
    def checkpoint(name, produce, refresh=False):
        path = output / (name + "-readback.json")
        if resume and path.is_file() and not refresh:
            return json.loads(path.read_bytes())
        proof = produce()
        path.write_text(json.dumps(proof, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
        return proof
    scripts = output / "scripts"
    scripts.mkdir(exist_ok=resume)
    source = load_story_source()
    script_changed = False
    for chapter in source["chapters"]:
        target, blob = script_blob(assets, source, chapter["script_name"])
        staged = scripts / target.name
        if staged.exists():
            if staged.read_bytes() != blob:
                staged.write_bytes(blob)
                script_changed = True
        else:
            staged.write_bytes(blob)
    script_proof = checkpoint("scripts", lambda: verify_scripts(assets, scripts, source), script_changed)
    scene = assets / "bundles/scene"
    def quest_bundle():
        blob, proof = convert(ps3, scene / "7536912f38fca927a22a16bdbefcdc07.unity3d",
                          assets / "patrol-first-two/app.unity3d", scene / key("quest"),
                          scene / "21f922c997e0ce6d37edd5d592364480.unity3d",
                          scene / "7f963973463ed3cf3318cd5c9cce5b58.unity3d")
        path = output / "scene" / key("questAssets")
        path.parent.mkdir(exist_ok=True)
        if path.exists() and path.read_bytes() != blob:
            raise ValueError("staged quest assets changed")
        if not path.exists():
            path.write_bytes(blob)
        return dict(file=path.relative_to(output).as_posix(), bytes=len(blob), sha256=sha(blob),
                 source_status="repacked_original", proof=proof)
    quest = checkpoint("quest", quest_bundle)
    portraits = checkpoint("characters", lambda: stage_characters(assets, policy, output))
    sounds = checkpoint("sounds", lambda: audit_sounds(assets, collection_characters(assets), policy))
    music = []
    for row in policy["bgm"]:
        row = dict(row)
        original_path = assets / "bundles/bgm" / key(row["source_clip"])
        original_relative = original_path.relative_to(assets).as_posix()
        if original_bgm is not None and (original_bgm / key(row["requested_clip"])).is_file():
            original_path = original_bgm / key(row["requested_clip"])
            original_relative = "original-bgm/" + original_path.name
            row.update(source_clip=row["requested_clip"], source_status="repacked_original", restored_original=True)
        original = original_path.read_bytes()
        blob = repack_audio(original, row["source_clip"], row["requested_clip"])
        path = output / "bgm" / key(row["requested_clip"])
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(blob)
        music.append(dict(row, source_sha256=sha(original), sha256=sha(blob), bytes=len(blob),
                          file=path.relative_to(output).as_posix(), source_path=original_relative))
    app = checkpoint("client", lambda: stage_app(assets, output, cecil, references))
    client_il = checkpoint("client-il", lambda: verify_client_bridge(output))
    files = [dict(file="stq/" + row["file"], staged_file="scripts/" + row["file"],
                  bytes=row["bytes"], sha256=row["sha256"]) for row in script_proof["files"]]
    files += [dict(file=r["file"], staged_file=r["file"], bytes=r["bytes"], sha256=r["sha256"])
              for r in [quest, *portraits, *music, app]]
    manifest = dict(schema="story-presentation-delivery-v1", runtime_modified=False, engine_verified=False,
                    scripts=script_proof, quest_assets=quest, characters=portraits, bgm=music, sounds=sounds,
                    client=app, client_il=client_il, files=files, issues=[], rollback=policy["rollback"],
                    music_table_sha256=sha((assets / "tables/music.json").read_bytes()))
    (output / "presentation-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+"\n", encoding="utf-8")
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume", action="store_true", help="resume only this explicit review output using completed readback checkpoints")
    parser.add_argument("--managed-reference", action="append", type=Path, default=[], help="original UnityEngine metadata reference for Cecil; never packaged into app")
    parser.add_argument("--original-bgm", type=Path, help="optional recovered originals named by UTF-16LE MD5; replaces only available requested tracks without code/table changes")
    for name in ("assets", "ps3", "out", "cecil"):
        parser.add_argument("--" + name, required=True, type=Path)
    args = parser.parse_args()
    try:
        result = build(args.assets, args.ps3, args.out, args.cecil, resume=args.resume,
                       references=tuple(args.managed_reference), original_bgm=args.original_bgm)
    except ModuleNotFoundError as exc:
        parser.exit(2, "Optional offline analysis dependency missing: " + exc.name + "; server/tests need no UnityPy.\n")
    print(json.dumps(dict(files=len(result["files"]), characters=len(result["characters"]),
                          sounds=result["sounds"]["appearance_clips"], bgm=len(result["bgm"]), issues=result["issues"])))


if __name__ == "__main__":
    main()
