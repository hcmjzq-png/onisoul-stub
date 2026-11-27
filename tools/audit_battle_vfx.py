"""Read-only, per-object PS3/PC battle color, texture and blend evidence."""
from __future__ import annotations

import argparse
from collections import Counter
import copy
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.port_ps3_battle_scene import NAMES, convert_color32, load, mesh_buffers, packed_colors, read_tree, sha
from tools.port_ps3_battle_dependencies import DEPENDENCIES
from tools.port_building_bundle import swap_words

PS3_MANAGED_TYPES = {"Vector3", "Vector2", "Color", "Rect"}


def managed_type_report(obj):
    """Scan every PC managed type tree, including structs in array elements."""
    nodes = obj.get_typetree_nodes()
    fields, parents = [], []
    for entry in nodes:
        parents = parents[:entry.m_Level]
        parents.append(entry.m_Name)
        if entry.m_Type in PS3_MANAGED_TYPES:
            fields.append(dict(path="/".join(parents), type=entry.m_Type))
    report = dict(path_id=obj.path_id, kind="MonoBehaviour", packed_fields=0, corrected=[],
                  type_tree_labels=sorted({entry.m_Type for entry in nodes}), legacy_fields=fields)
    issues = ([dict(kind="managed_ps3_type", path_id=obj.path_id, fields=fields)] if fields else [])
    if not nodes:
        issues.append(dict(kind="managed_missing_type_tree", path_id=obj.path_id))
    return report, issues


def rgba(number, endian):
    return list(struct.pack(endian + "I", number))


def clone(value):
    if isinstance(value, dict):
        return {key: clone(child) for key, child in value.items()}
    if isinstance(value, (list, tuple)):
        return type(value)(clone(child) for child in value)
    return bytes(value) if isinstance(value, memoryview) else value


def image_rgba(obj):
    texture = obj.read()
    # UnityPy 1.10 normalizes Xbox words but not PS3 RGB565. The existing
    # dependency porter already swaps this font's 16-bit texels correctly.
    if obj.assets_file.header.endian == ">" and texture.m_TextureFormat == 7:
        texture.image_data = swap_words(bytes(texture.image_data), 2)
    return texture.image.convert("RGBA")


def mesh_color_bytes(vertex):
    mask = vertex["m_CurrentChannels"]
    if not mask & 4:
        return b""
    stride = vertex["m_Streams[0]"]["stride"]
    raw = bytes(vertex["m_DataSize"])
    # Mask 13 omits normals: Color32 immediately follows the 12-byte position.
    offset = 12 if mask == 13 else 24
    return b"".join(raw[i + offset:i + offset + 4] for i in range(0, len(raw), stride))


def audit_pair(source, target):
    """Match stable path IDs; compare packed colors as four physical bytes."""
    rows, counts, affected, issues = [], Counter(), Counter(), []
    # PC 2014 has no reincarnation switch. Permit only this explicit portrait
    # compatibility change, while retaining the original source-color proof.
    portrait_paths = hierarchy(source) if {1181, 1182, 2724, 2299} <= set(source.objects) else {}
    portrait_children = {f"btl_Chara_{s}_001/chara_{s}_001_A/Reincar_eff_{s}/{child}"
                         for s in ("L", "R") for child in ("Particleshock", "Particlebackupperline",
                         "Particlewave", "Particlefire", "Particleupperline", "Particlebackmist")}
    if not set(source.objects) <= set(target.objects):
        raise ValueError("source object missing from PC bundle")
    for pid, obj in source.objects.items():
        other = target.objects[pid]
        kind = obj.type.name
        if other.type.name != kind:
            raise ValueError(f"object class differs: {pid}")
        counts[kind] += 1
        if kind == "MonoBehaviour":
            row, findings = managed_type_report(other)
            rows.append(row)
            issues.extend(findings)
            continue
        original, actual = read_tree(obj)[0], read_tree(other)[0]
        colors = dict(packed_colors(original, obj.get_typetree_nodes()))
        pc_colors = dict(packed_colors(actual, other.get_typetree_nodes()))
        if colors.keys() != pc_colors.keys():
            raise ValueError(f"packed color layout differs: {pid}")
        changed = []
        for path, number in colors.items():
            expected = rgba(number, source.header.endian)
            if rgba(pc_colors[path], target.header.endian) != expected:
                raise ValueError(f"RGBA channel mismatch: {pid} {path}")
            if rgba(number, "<") != expected:
                changed.append(dict(path=list(path), ps3_hex=f"{number:08X}", rgba=expected))
        if changed:
            affected[kind] += 1
        row = dict(path_id=pid, kind=kind, packed_fields=len(colors), corrected=changed)
        if kind == "ParticleSystem":
            # Stronger than checking colors alone: every numeric/module value
            # must survive, including seeds, curves, flags and disabled keys.
            expected = clone(original)
            convert_color32(expected, obj.get_typetree_nodes(), source.header.endian, target.header.endian)
            if portrait_paths.get(original["m_GameObject"]["m_PathID"]) in portrait_children:
                if actual["playOnAwake"] is False and actual["EmissionModule"]["enabled"] is False:
                    expected["playOnAwake"] = False
                    expected["EmissionModule"]["enabled"] = False
                    row["pc2014_portrait_halo_disabled"] = True
            if expected != actual:
                raise ValueError(f"non-color particle data changed: {pid}")
            row["game_object"] = original["m_GameObject"]["m_PathID"]
        elif kind == "Material":
            if original["m_SavedProperties"] != actual["m_SavedProperties"]:
                # Texture pointers may be remapped; float/vector/ColorRGBA16
                # properties themselves must remain bit-semantically equal.
                for key in ("m_Colors", "m_Floats"):
                    if original["m_SavedProperties"][key] != actual["m_SavedProperties"][key]:
                        raise ValueError(f"material color/float differs: {pid}")
            row["properties"] = actual["m_SavedProperties"]
        elif kind == "AnimationClip":
            if original != actual:
                raise ValueError(f"animation curve differs: {pid}")
            row["color_curves"] = [c for c in actual.get("m_FloatCurves", [])
                                   if any(s in c.get("attribute", "").lower() for s in ("color", "alpha"))]
        elif kind == "Mesh":
            expected = clone(original)
            convert_color32(expected, obj.get_typetree_nodes(), source.header.endian, target.header.endian)
            mesh_buffers(expected)
            if expected != actual:
                raise ValueError(f"mesh/vertex color differs: {pid}")
            vertex = original["m_VertexData"]
            mask = vertex["m_CurrentChannels"]
            color_bytes = mesh_color_bytes(vertex)
            row.update(vertex_count=vertex["m_VertexCount"], channel_mask=mask,
                       color32_bytes=len(color_bytes), color32_sha256=sha(color_bytes))
        elif kind == "Texture2D":
            src_image = image_rgba(obj)
            dst_image = image_rgba(other)
            if src_image.size != dst_image.size or src_image.tobytes() != dst_image.tobytes():
                raise ValueError(f"texture RGBA pixels differ: {pid} {original['m_Name']}")
            alpha = src_image.getchannel("A")
            row.update(name=original["m_Name"], size=list(src_image.size),
                       pixel_sha256=sha(src_image.tobytes()), alpha_extrema=list(alpha.getextrema()),
                       zero_alpha_pixels=alpha.histogram()[0])
        else:
            continue
        rows.append(row)
    return dict(counts=dict(counts), affected_objects=dict(affected), objects=rows, issues=issues,
                packed_fields=sum(r["packed_fields"] for r in rows),
                corrected_fields=sum(len(r["corrected"]) for r in rows))


def hierarchy(sf):
    names, parents, transforms = {}, {}, {}
    for pid, obj in sf.objects.items():
        if obj.type.name == "GameObject":
            names[pid] = read_tree(obj)[0]["m_Name"]
        elif obj.type.name == "Transform":
            data = read_tree(obj)[0]
            transforms[pid] = data["m_GameObject"]["m_PathID"]
            parents[pid] = data["m_Father"]["m_PathID"]
    def path(tid):
        return (path(parents[tid]) + "/" if parents[tid] else "") + names[transforms[tid]]
    return {gid: path(tid) for tid, gid in transforms.items()}


def audit_builtins(ps3_path, pc_path):
    """Compare shipped engine particle blend state and default-particle alpha."""
    import UnityPy
    from UnityPy.streams import EndianBinaryReader
    src, = UnityPy.load(ps3_path.read_bytes()).files.values()
    dst, = UnityPy.load(pc_path.read_bytes()).files.values()
    shaders = []
    for pid in (30, 200, 203, 205, 207):
        states = []
        for sf in (src, dst):
            obj = sf.objects[pid]
            if obj.type.name != "Shader":
                raise ValueError("builtin shader identity differs")
            reader = EndianBinaryReader(bytes(obj.get_raw_data()), endian=sf.header.endian)
            name, script = reader.read_aligned_string(), reader.read_aligned_string()
            lines = sorted({line.strip() for line in script.splitlines()
                            if any(s in line.lower() for s in ("blend ", "alphatest", "colormask", "zwrite"))})
            states.append(dict(name=name, blend_state=lines))
        if states[0] != states[1]:
            raise ValueError(f"builtin blend/alpha state differs: {pid}")
        shaders.append(dict(path_id=pid, **states[0]))
    source_material, pc_material = read_tree(src.objects[10301])[0], read_tree(dst.objects[10301])[0]
    for field in ("m_Name", "m_Shader", "m_SavedProperties"):
        if source_material[field] != pc_material[field]:
            raise ValueError("builtin default-particle material differs")
    a, b = image_rgba(src.objects[10300]), image_rgba(dst.objects[10300])
    if a.size != b.size or a.tobytes() != b.tobytes():
        raise ValueError("builtin default-particle texture differs")
    return dict(source_sha256=sha(ps3_path.read_bytes()), pc_sha256=sha(pc_path.read_bytes()),
                source_engine=str(src.unity_version), pc_engine=str(dst.unity_version), shaders=shaders,
                default_particle=dict(size=list(a.size), pixel_sha256=sha(a.tobytes()),
                                      alpha_extrema=list(a.getchannel("A").getextrema())), issues=[])


def audit(ps3_root, pc_prefabs, pc_scene, pc_global, ps3_builtins=None, pc_builtins=None):
    result = dict(schema="battle-vfx-audit-v1", native_player_verified=False, bundles={}, dependencies={}, issues=[],
                  pc_prefabs_sha256=sha(pc_prefabs.read_bytes()), pc_scene_sha256=sha(pc_scene.read_bytes()))
    target_prefabs, = load(pc_prefabs, 7).files.values()
    scene = load(pc_scene, 7)
    for group in ("prefabs", "scene"):
        key, checksum = NAMES[group]
        source_path = ps3_root / (key + ".unity3d")
        if sha(source_path.read_bytes()) != checksum:
            raise ValueError("source pin differs: " + group)
        for sf in load(source_path, 10).files.values():
            target = target_prefabs if group == "prefabs" else scene.files[sf.name]
            proof = audit_pair(sf, target)
            paths = hierarchy(sf)
            for row in proof["objects"]:
                if "game_object" in row:
                    row["hierarchy"] = paths[row["game_object"]]
            result["bundles"][sf.name] = proof
            result["issues"].extend(dict(bundle=sf.name, **issue) for issue in proof["issues"])
    # Embedded dependency namespaces are deterministic and already shared by
    # the installed VS scene and prefabs. Match by original dependency order.
    aliases = {}
    for key, archive, checksum in DEPENDENCIES:
        source_path = ps3_root / (key + ".unity3d")
        if sha(source_path.read_bytes()) != checksum:
            raise ValueError("dependency pin differs")
        src, = load(source_path, 10).files.values()
        import hashlib
        name = "customassetbundle-" + archive
        alias = "CustomAssetBundle-" + hashlib.md5(("vs-replay-scene:" + name).encode()).hexdigest()
        aliases[name] = alias
        dst = scene.files[alias]
        # Dependency archives intentionally retain only reachable objects.
        selected = copy.copy(src)
        selected.objects = {pid: src.objects[pid] for pid in dst.objects}
        result["dependencies"][name] = audit_pair(selected, dst)
        result["issues"].extend(dict(bundle=name, **issue) for issue in result["dependencies"][name]["issues"])
    # Full material/texture/shader graph, including all 360 particle renderers.
    source_prefabs, = load(ps3_root / (NAMES["prefabs"][0] + ".unity3d"), 10).files.values()
    source_files = {sf.name.casefold(): sf for sf in load(ps3_root / (NAMES["scene"][0] + ".unity3d"), 10).files.values()}
    source_files[source_prefabs.name.casefold()] = source_prefabs
    for key, _, _ in DEPENDENCIES:
        sf, = load(ps3_root / (key + ".unity3d"), 10).files.values()
        source_files[sf.name.casefold()] = sf
    from tools.port_ps3_battle_scene import GLOBAL_KEY
    sf, = load(ps3_root / (GLOBAL_KEY + ".unity3d"), 10).files.values()
    source_files[sf.name.casefold()] = sf
    target_files = {sf.name.casefold(): sf for sf in scene.files.values()}
    target_files[target_prefabs.name.casefold()] = target_prefabs
    sf, = load(pc_global, 7).files.values()
    target_files[sf.name.casefold()] = sf

    def resolve(owner, pointer, files):
        pid, fid = pointer["m_PathID"], pointer["m_FileID"]
        if not pid:
            return None
        archive = owner.externals[fid - 1].path.casefold() if fid else owner.name.casefold()
        if archive == "library/unity default resources":
            return dict(builtin=pid)  # Retain exact engine identity, do not invent shader source.
        sf = files[archive]
        obj = sf.objects[pid]
        return sf, obj, read_tree(obj)[0]

    renderers = []
    paths = hierarchy(source_prefabs)
    for pid, obj in source_prefabs.objects.items():
        if obj.type.name != "ParticleSystemRenderer":
            continue
        src = read_tree(obj)[0]
        dst = read_tree(target_prefabs.objects[pid])[0]
        row = dict(path_id=pid, hierarchy=paths[src["m_GameObject"]["m_PathID"]], materials=[])
        if len(src["m_Materials"]) != len(dst["m_Materials"]):
            raise ValueError("particle material slot differs")
        if {k: v for k, v in src.items() if k != "m_Materials"} != {k: v for k, v in dst.items() if k != "m_Materials"}:
            raise ValueError("non-material particle renderer data changed")
        for sp, dp in zip(src["m_Materials"], dst["m_Materials"]):
            sm, dm = resolve(source_prefabs, sp, source_files), resolve(target_prefabs, dp, target_files)
            if not isinstance(sm, tuple) and sm == dm:
                row["materials"].append(dict(original_slot=sm))
                continue
            if not isinstance(sm, tuple) or not isinstance(dm, tuple):
                raise ValueError(f"particle material differs: {pid} {sp} -> {dp}")
            ss, so, sv = sm
            ds, do, dv = dm
            if sv["m_Name"] != dv["m_Name"]:
                raise ValueError("particle material identity differs")
            material = dict(name=sv["m_Name"], source_archive=ss.name, path_id=so.path_id, textures=[])
            for key in ("m_Colors", "m_Floats"):
                if sv["m_SavedProperties"][key] != dv["m_SavedProperties"][key]:
                    raise ValueError("particle material colors/floats differ")
            shader = resolve(ds, dv["m_Shader"], target_files)
            source_shader = resolve(ss, sv["m_Shader"], source_files)
            if isinstance(source_shader, tuple):
                material.update(source_shader=source_shader[2]["m_Name"], source_blend_lines=[
                    line.strip() for line in source_shader[2]["m_Script"].splitlines()
                    if any(s in line.lower() for s in ("blend", "alphatest", "colormask", "zwrite"))])
            else:
                material["source_shader"] = source_shader
            if isinstance(shader, tuple):
                script = shader[2]["m_Script"]
                material.update(shader=shader[2]["m_Name"], shader_sha256=sha(script.encode()),
                                blend_lines=[line.strip() for line in script.splitlines()
                                             if any(s in line.lower() for s in ("blend", "alphatest", "colormask", "zwrite"))])
            else:
                material["shader"] = shader
                if shader != source_shader:
                    raise ValueError("particle builtin shader identity differs")
            src_tex = {key["name"]: value for key, value in sv["m_SavedProperties"]["m_TexEnvs"]}
            dst_tex = {key["name"]: value for key, value in dv["m_SavedProperties"]["m_TexEnvs"]}
            if src_tex.keys() != dst_tex.keys():
                raise ValueError("texture property set differs")
            for prop, env in src_tex.items():
                if any(env[key] != dst_tex[prop][key] for key in ("m_Scale", "m_Offset")):
                    raise ValueError("particle texture UV transform differs")
                st = resolve(ss, env["m_Texture"], source_files)
                dt = resolve(ds, dst_tex[prop]["m_Texture"], target_files)
                if st is None and dt is None:
                    continue
                if not isinstance(st, tuple) or not isinstance(dt, tuple):
                    raise ValueError("unresolved particle texture")
                si, di = image_rgba(st[1]), image_rgba(dt[1])
                if si.size != di.size or si.tobytes() != di.tobytes():
                    raise ValueError("particle texture pixels differ: " + st[2]["m_Name"])
                material["textures"].append(dict(property=prop, name=st[2]["m_Name"], pixel_sha256=sha(si.tobytes()),
                    alpha_extrema=list(si.getchannel("A").getextrema()), zero_alpha_pixels=si.getchannel("A").histogram()[0]))
            row["materials"].append(material)
        renderers.append(row)
    result["particle_renderers"] = renderers
    if bool(ps3_builtins) != bool(pc_builtins):
        raise ValueError("both source and PC builtin resources are required")
    if ps3_builtins:
        result["builtin_alpha"] = audit_builtins(ps3_builtins, pc_builtins)
        result["issues"].extend(result["builtin_alpha"]["issues"])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("ps3-root", "pc-prefabs", "pc-scene", "pc-global", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    for key in ("ps3-builtins", "pc-builtins"):
        parser.add_argument("--" + key, type=Path)
    args = parser.parse_args()
    report = audit(args.ps3_root, args.pc_prefabs, args.pc_scene, args.pc_global, args.ps3_builtins, args.pc_builtins)
    with args.output.open("x", encoding="utf-8") as stream:
        json.dump(report, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    print(json.dumps(dict(issues=report["issues"], particle_renderers=len(report["particle_renderers"]))))
    return int(bool(report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
