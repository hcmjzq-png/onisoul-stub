"""Create the complete offline questAssets and append-only title SE candidate.

No server, database, client or runtime directory is opened. Optional analysis
dependencies are imported only during a build. Use verify_p1b_quest_assets.py
for independent source/output comparison, never this builder's readback alone.
"""
from __future__ import annotations

import argparse
from collections import defaultdict, deque
from copy import copy, deepcopy
import hashlib
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.port_building_bundle import read_tree
from tools.port_ps3_battle_scene import managed_schema, mesh_buffers, native_global_indices, ptrs, qualified, read_layout
from tools.port_ps3_battle_dependencies import DEPENDENCIES, texture_payload
from tools.port_ps3_quest_scene import HEAD_FIELDS, load, node, pack, read_managed, script_key, serialize, sha

QUEST = "4313f662f5b84d1790d4e7f1836b45ad.unity3d"
TITLE = "6fcc0e4e98d15157406b90361c9eabff.unity3d"
GLOBAL = "7536912f38fca927a22a16bdbefcdc07.unity3d"
SE = "8374ee1fba90f54f800a690c5dfa1976.unity3d"
QUEST_SHA = "47044ff1c0f5f96175c4d5c920ce51449fbb7ba0110e4e969d53109528b099eb"
TITLE_SHA = "e3e6a5cb61f3dd67d0aa00c255502c0aeb9a2b707b98a8b8ce85b7fe1d9a54c1"
BASELINE_SHA = "b42af083e9b6d6395518de044c3d534dedf3723a9488cf7b9db3d888b5bae909"
SOURCE_ONLY = {"TreasureIndivisualBase", "TreasureIconAmountItem", "TreasureWindowBase"}
LABELS = {"Color": "ColorRGBA", "Vector2": "Vector2f", "Vector3": "Vector3f", "Rect": "Rectf"}


def encode(value: dict, nodes: list) -> bytes:
    from UnityPy.helpers.TypeTreeHelper import write_typetree
    from UnityPy.streams import EndianBinaryWriter
    return write_typetree(value, nodes, EndianBinaryWriter(endian="<")).bytes


def pc_schema(nodes: list) -> list:
    return [node(n, m_Type=LABELS.get(n.m_Type, n.m_Type)) for n in nodes]


def packed_colors(value: object) -> int:
    """The packed native ColorRGBA/UInt32 is four byte lanes, not a scalar.

    Unity 3.5 calls this node ColorRGBA, while modern trees call it ColorRGBA32.
    Do not reverse float ColorRGBA structs with separate r/g/b/a members.
    """
    count = 0
    if isinstance(value, dict):
        if set(value) == {"rgba"}:
            value["rgba"] = int.from_bytes(value["rgba"].to_bytes(4, "big"), "little")
            return 1
        for child in value.values():
            count += packed_colors(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            count += packed_colors(child)
    return count


def native_shader(value: dict, shaders: dict) -> dict:
    name = value["m_Name"]
    if name not in shaders:
        raise ValueError("no exact PC shader mapping: " + name)
    result = deepcopy(shaders[name])
    if any(token in result["m_Script"].lower() for token in ("sce_vp_rsx", "sce_fp_rsx", "!!rsx")):
        raise ValueError("PC reference contains RSX: " + name)
    return result


def quest_bundle(args: argparse.Namespace) -> tuple[bytes, dict]:
    import UnityPy
    from PIL import Image

    source, = load(args.ps3_scene / QUEST, 10).files.values()
    ps_global, = load(args.ps3_scene / GLOBAL, 10).files.values()
    pc_global, = load(args.pc_global, 7).files.values()
    guide = load(args.pc_quest, 7)
    files = [*guide.files.values(), pc_global, *load(args.pc_anim, 7).files.values(),
             *load(args.pc_audio, 7).files.values()]
    head = guide.files["BuildPlayer-quest"].objects[242].get_typetree_nodes()
    src_layout, dst_layout = read_layout(args.ps3_layout), read_layout(args.pc_layout)
    scripts, shaders, schemas, native, defaults, app_script_ids = {}, {}, {}, {}, {}, {}
    for obj in [*UnityPy.load(args.pc_app.read_bytes()).objects,
                *(o for f in files for o in f.objects.values())]:
        if obj.type.name == "MonoScript":
            val = read_tree(obj)[0]
            scripts[script_key(val)] = val
            app_script_ids[script_key(val)] = obj.path_id
        elif obj.type.name == "Shader":
            val = read_tree(obj)[0]
            shaders[val["m_Name"]] = val
        if obj.type.name != "MonoBehaviour" and obj.serialized_type and obj.serialized_type.nodes:
            schemas[obj.class_id] = obj.get_typetree_nodes()
    # Read actual native schemas, including EZGUI's private serialized shadows.
    owners = {f.name.casefold(): f for f in files}
    for f in files:
        for obj in f.objects.values():
            if obj.type.name != "MonoBehaviour":
                continue
            fid, pid = struct.unpack_from("<ii", obj.get_raw_data(), 12)
            owner = owners.get(f.externals[fid-1].path.casefold()) if fid else f
            if owner is None or pid not in owner.objects:
                continue
            identity = script_key(read_tree(owner.objects[pid])[0])
            name = qualified(identity)
            nodes = obj.get_typetree_nodes()
            if name in dst_layout and {n.m_Name for n in nodes if n.m_Level == 1} == HEAD_FIELDS | {k for k, _ in dst_layout[name]}:
                native.setdefault(name, nodes)
                defaults.setdefault(name, read_tree(obj)[0])
    # Three PS3-only treasure controller classes have no PC implementation.
    # Preserve their original scripts and fields; never silently remove them or
    # pretend that retaining the visuals implements the PC treasure controller.
    dependencies = {}
    for key, internal, digest in DEPENDENCIES:
        path = args.ps3_scene / (key + ".unity3d")
        if sha(path.read_bytes()) != digest:
            raise ValueError("dependency fingerprint changed: " + key)
        f, = load(path, 10).files.values()
        if f.name.casefold() != "customassetbundle-" + internal:
            raise ValueError("dependency identity changed")
        dependencies[f.name.casefold()] = f
    global_map = native_global_indices(ps_global, pc_global)
    # Preserve #139's exact external slots 1 (builtin) and 2 (PC global).
    global_link = next(e for e in guide.files["BuildPlayer-quest.sharedAssets"].externals
                       if e.path.casefold() == pc_global.name.casefold())
    builtin_link = pc_global.externals[0]
    dep_names = sorted(dependencies)
    aliases = {name: "CustomAssetBundle-" + hashlib.md5(("p1b-quest-full:" + name).encode()).hexdigest()
               for name in dep_names}
    dep_slots = {name: i+3 for i, name in enumerate(dep_names)}
    pending, selected, links_seen = deque(), defaultdict(set), set()
    extra_scripts = {}
    script_alias = "CustomAssetBundle-" + hashlib.md5(b"p1b-quest-full:pc-scripts").hexdigest()

    def route(owner, fid, pid):
        if not fid or not pid:
            return fid, pid
        name = owner.externals[fid-1].path.casefold()
        if name == ps_global.name.casefold():
            if pid not in global_map:
                original = ps_global.objects[pid]
                if original.type.name != "MonoScript":
                    raise ValueError(f"missing PC global {pid}")
                identity = script_key(read_tree(original)[0])
                if identity not in scripts:
                    raise ValueError(f"missing PC script {identity}")
                target_id = app_script_ids[identity]
                extra_scripts[target_id] = scripts[identity]
                return len(dep_names)+3, target_id
            return 2, global_map[pid]
        # #139 already validated these original identities against PC globals.
        known = {("customassetbundle-93d24dff681cc6d47bffb82416c85b83", 330): 110,
                 ("customassetbundle-db42fdbc951a99140bc2753a0415c848", 246): 64}
        if (name, pid) in known:
            return 2, known[name, pid]
        if name in ("library/unity default resources", "unity default resources"):
            return 1, pid
        if name not in dependencies:
            raise ValueError(f"unmapped dependency {name} #{pid}")
        pending.append((name, pid))
        return dep_slots[name], pid

    def rebind(value, owner):
        for ref in ptrs(value):
            fid, pid = ref["m_FileID"], ref["m_PathID"]
            if not fid and pid and pid not in owner.objects:
                raise ValueError(f"dangling local {owner.name} #{pid}")
            new = route(owner, fid, pid)
            if fid and pid:
                links_seen.add((owner.name, fid, pid, *new))
            ref.update(m_FileID=new[0], m_PathID=new[1])

    used, objects, warnings, color_counts = {}, [], {}, {}
    asset = None
    for pid, obj in sorted(source.objects.items()):
        kind, tid = obj.type.name, obj.class_id
        try:
            if kind == "MonoBehaviour":
                fid, sid = struct.unpack_from(">ii", obj.get_raw_data(), 12)
                owner = ps_global if fid == 2 else source if fid == 0 else None
                if owner is None:
                    raise ValueError("unrecognized script owner")
                record = read_tree(owner.objects[sid])[0]
                identity, name = script_key(record), qualified(script_key(record))
                fields = src_layout[name]
                target = dst_layout.get(name)
                ns = native.get(name)
                if target is None:
                    if name not in SOURCE_ONLY:
                        raise ValueError("unrecognized source-only script: " + name)
                    scripts[identity] = record
                    target = fields
                    warnings[name] = "PS3 original fields retained; PC assembly has no controller class; client acceptance pending"
                if ns and fields == target:
                    read_nodes = ns
                elif ns and name == "SpriteText":
                    i = next(i for i,n in enumerate(ns) if n.m_Level == 1 and n.m_Name == "isClone")
                    read_nodes = ns[:i] + [node(ns[i], m_Name="endlineWhiteSpace")] + ns[i:]
                else:
                    read_nodes = managed_schema(head, fields, src_layout)
                value = read_managed(obj, read_nodes)
                if fields != target:
                    if name == "SpriteText" and [r for r in fields if r[0] != "endlineWhiteSpace"] == target:
                        del value["endlineWhiteSpace"]
                    elif name == "AsyncLoadSprite" and not fields:
                        value.update({k: deepcopy(v) for k,v in defaults[name].items() if k not in HEAD_FIELDS})
                    else:
                        raise ValueError("unexpected managed fields: " + name)
                schema = pc_schema(ns or managed_schema(head, target, dst_layout if name not in SOURCE_ONLY else src_layout, pc=True))
                tid = used.setdefault(identity, -1-len(used))
            else:
                value = read_tree(obj)[0]
                schema = schemas.get(obj.class_id) or obj.get_typetree_nodes()
                if kind == "MonoScript":
                    identity = script_key(value)
                    if identity not in scripts and qualified(identity) in SOURCE_ONLY:
                        scripts[identity] = value
                    value = deepcopy(scripts[identity])
                elif kind == "Mesh":
                    mesh_buffers(value)
                elif kind == "Texture2D":
                    image = obj.read().image.convert("RGBA")
                    payload = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
                    value.update(m_TextureFormat=4, m_MipMap=False, m_CompleteImageSize=len(payload))
                    value["image data"] = payload
                elif kind == "ParticleSystem":
                    color_counts[str(pid)] = packed_colors(value)
                elif kind == "AnimationClip" and (value["m_Compressed"] or value["m_CompressedRotationCurves"]):
                    raise ValueError("compressed animation unsupported")
                elif kind == "Shader":
                    value = native_shader(value, shaders)
                elif kind == "AssetBundle":
                    if len(value["m_Container"]) != 152:
                        raise ValueError("original container count changed")
                    value["m_ClassCompatibility"] = []
                    asset = len(objects), obj, schema, value
            rebind(value, source)
            objects.append((pid, tid, obj.class_id, schema, encode(value, schema)))
        except (ValueError, KeyError, IndexError) as exc:
            raise ValueError(f"questAssets #{pid} {kind}: {exc}") from exc
    index, obj, schema, value = asset
    value["m_ScriptCompatibility"] = [dict(assemblyName=a, nameSpace=n, className=c,
                                         hash=scripts[a,n,c]["m_PropertiesHash"]) for a,n,c in sorted(used)]
    objects[index] = (obj.path_id, obj.class_id, obj.class_id, schema, encode(value, schema))
    # Every output file shares this explicit table; dependency-local references
    # stay local, external ones use the same remapped slots as the main file.
    links = [copy(builtin_link), copy(global_link)]
    for name in dep_names:
        link = copy(global_link)
        link.path = aliases[name].casefold()
        links.append(link)
    script_link = copy(global_link)
    script_link.path = script_alias.casefold()
    links.append(script_link)
    built = {"CustomAssetBundle-" + hashlib.md5(serialize(objects, links)).hexdigest(): serialize(objects, links)}
    dep_values = {}
    while pending:
        name, pid = pending.popleft()
        if pid in selected[name]:
            continue
        f = dependencies[name]
        obj = f.objects[pid]
        val = read_tree(obj)[0]
        if obj.type.name == "Shader":
            val = native_shader(val, shaders)
        elif obj.type.name == "Texture2D":
            texture_payload(val)
        elif obj.type.name not in ("Material", "TextAsset"):
            raise ValueError("unverified dependency class: " + obj.type.name)
        selected[name].add(pid)
        # Local dependency edges must also enter the work queue.
        for ref in ptrs(val):
            if not ref["m_FileID"] and ref["m_PathID"]:
                pending.append((name, ref["m_PathID"]))
        rebind(val, f)
        nodes = schemas[obj.class_id]
        dep_values[name, pid] = (pid, obj.class_id, obj.class_id, nodes, encode(val, nodes))
    for name, ids in selected.items():
        built[aliases[name]] = serialize([dep_values[name,pid] for pid in sorted(ids)], links)
    if extra_scripts:
        nodes = schemas[115]
        built[script_alias] = serialize([(pid,115,115,nodes,encode(val,nodes))
                                        for pid,val in sorted(extra_scripts.items())], [])
    return pack(built, args.pc_quest.read_bytes()), dict(
        containers=152, main_objects=len(objects), particle_color_fields=color_counts,
        source_container_inventory=read_tree(source.objects[1])[0]["m_Container"],
        pc_container_inventory=value["m_Container"],
        source_only_controllers=warnings, dependency_objects={aliases[n]: len(ids) for n,ids in selected.items()},
        dependency_object_ids={aliases[n]: sorted(ids) for n,ids in selected.items()},
        serialized_files={name:dict(bytes=len(raw),sha256=sha(raw)) for name,raw in built.items()},
        dependency_aliases=aliases, extra_pc_scripts={str(pid):v["m_ClassName"] for pid,v in extra_scripts.items()},
        external_bindings=sorted(links_seen), runtime_verified=False)


def title_se(args: argparse.Namespace) -> tuple[bytes, dict, bytes, bytes]:
    from tools.port_legacy_media import transcode
    sf, = load(args.pc_se, 7).files.values()
    title = load(args.ps3_scene / TITLE, 10)
    clip, = [o for f in title.files.values() for o in f.objects.values() if o.type.name == "AudioClip"]
    data = read_tree(clip)[0]
    if data["m_Name"] != "title_L1_s":
        raise ValueError("original title sound changed")
    audio, proof = transcode(args.ffmpeg, bytes(data["m_AudioData"]))
    ab, = [o for o in sf.objects.values() if o.type.name == "AssetBundle"]
    index = read_tree(ab)[0]
    exists = any(name.casefold() == "title_l1_s" for name, _ in index["m_Container"])
    template = next(o for o in sf.objects.values() if o.type.name == "AudioClip")
    val = read_tree(template)[0]
    val.update(m_Name="title_L1_s", m_Format=2, m_Type=14, m_3D=False,
               m_UseHardware=False, m_Stream=0, m_AudioData=audio)
    pid = max(sf.objects)+1
    start = len(index["m_PreloadTable"])
    index["m_PreloadTable"].append(dict(m_FileID=0, m_PathID=pid))
    index["m_Container"].append(("title_l1_s", dict(preloadIndex=start, preloadSize=1,
                                                  asset=dict(m_FileID=0, m_PathID=pid))))
    objects = [(o.path_id, o.type_id, o.class_id, o.get_typetree_nodes(),
                encode(index, o.get_typetree_nodes()) if o is ab else o.get_raw_data()) for o in sf.objects.values()]
    objects.append((pid, template.type_id, template.class_id, template.get_typetree_nodes(), encode(val, template.get_typetree_nodes())))
    raw = serialize(objects, sf.externals)
    result = pack({"CustomAssetBundle-" + hashlib.md5(raw).hexdigest(): raw}, args.pc_se.read_bytes())
    # The archived official PC se00001 actually contains title_L1_s. Preserve
    # that whole archive byte-for-byte instead of replacing an existing SE on
    # the basis of an incorrect inventory claim. Rescue PS3 as an inactive,
    # separately loadable original clip; append only for truly missing inputs.
    standalone_index = deepcopy(index)
    standalone_index["m_PreloadTable"] = [dict(m_FileID=0, m_PathID=pid)]
    standalone_index["m_Container"] = [("title_l1_s", dict(preloadIndex=0, preloadSize=1,
                                                       asset=dict(m_FileID=0, m_PathID=pid)))]
    standalone_index["m_MainAsset"].update(preloadIndex=0, preloadSize=0, asset=dict(m_FileID=0,m_PathID=0))
    standalone_index["m_ScriptCompatibility"] = []
    standalone_raw = serialize([(ab.path_id,ab.type_id,ab.class_id,ab.get_typetree_nodes(),
                                 encode(standalone_index,ab.get_typetree_nodes())), objects[-1]], [])
    standalone = pack({"CustomAssetBundle-"+hashlib.md5(standalone_raw).hexdigest():standalone_raw},args.pc_se.read_bytes())
    return (args.pc_se.read_bytes() if exists else result), dict(proof,
                        mode="existing_pc_title_preserved" if exists else "append_missing_title",
                        original_clips=sum(o.type.name == "AudioClip" for o in sf.objects.values()),
                        original_objects=len(sf.objects), appended_path_id=pid, source_clip_path_id=clip.path_id,
                        source_clip_bytes=len(data["m_AudioData"]), runtime_verified=False), audio, standalone


def build(args: argparse.Namespace) -> dict:
    from tools.verify_p1b_quest_assets import verify
    inputs = {k: getattr(args, k) for k in ("pc_global", "pc_quest", "pc_anim", "pc_audio", "pc_app", "pc_se",
                                         "ps3_layout", "pc_layout", "baseline")}
    inputs.update(ps3_quest=args.ps3_scene / QUEST, ps3_title=args.ps3_scene / TITLE)
    inputs["ps3_global"] = args.ps3_scene / GLOBAL
    inputs.update({"ps3_dependency_"+key: args.ps3_scene / (key+".unity3d") for key,_,_ in DEPENDENCIES})
    for path in [args.out, *inputs.values(), args.ps3_scene]:
        if any(p.name.casefold() == "onisoul-local" for p in (path.resolve(), *path.resolve().parents)):
            raise ValueError("runtime directory is forbidden")
    if args.out.exists():
        raise ValueError("create-only new delivery directory required")
    if any(args.out.resolve().is_relative_to(p.resolve()) or p.resolve().is_relative_to(args.out.resolve()) for p in inputs.values()):
        raise ValueError("output overlaps inputs")
    for key, expected in (("ps3_quest", QUEST_SHA), ("ps3_title", TITLE_SHA), ("baseline", BASELINE_SHA)):
        if sha(inputs[key].read_bytes()) != expected:
            raise ValueError("input fingerprint mismatch: " + key)
    quest, qp = quest_bundle(args)
    se, sp, ogg, title = title_se(args)
    args.out.mkdir(parents=True)
    (args.out / "scene").mkdir()
    (args.out / "se").mkdir()
    (args.out / "title").mkdir()
    (args.out / "scene" / QUEST).write_bytes(quest)
    (args.out / "se" / SE).write_bytes(se)
    (args.out / "title_L1_s.ogg").write_bytes(ogg)
    (args.out / "title/title_L1_s.unity3d").write_bytes(title)
    manifest = dict(schema="p1b-quest-full-v1", runtime_modified=False, engine_verified=False,
                    inputs={k: dict(path=str(p.resolve()), sha256=sha(p.read_bytes()), bytes=p.stat().st_size) for k,p in inputs.items()},
                    quest=qp, title=sp, files=[dict(file=f, sha256=sha(blob), bytes=len(blob)) for f,blob in
                                             (("scene/"+QUEST, quest), ("se/"+SE, se), ("title_L1_s.ogg", ogg),
                                              ("title/title_L1_s.unity3d", title))])
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2)+"\n", encoding="utf-8")
    proof = verify(args.out, args.ffmpeg)
    (args.out / "independent-verification.json").write_text(json.dumps(proof, indent=2)+"\n", encoding="utf-8")
    return proof


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("ps3-scene", "pc-global", "pc-quest", "pc-anim", "pc-audio", "pc-app", "pc-se",
                 "ps3-layout", "pc-layout", "baseline", "ffmpeg", "out"):
        p.add_argument("--"+name, type=Path, required=True)
    print(json.dumps(build(p.parse_args()), indent=2))


if __name__ == "__main__":
    main()
