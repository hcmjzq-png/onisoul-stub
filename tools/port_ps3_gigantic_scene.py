"""Read-only PS3 gigantic menu -> isolated PC bundle, with offline verification.

Requires the optional offline UnityPy/Pillow tooling used by the other ports.
Never installs assets or rewrites raidBossAssets / vsBattleAssets.
"""
from __future__ import annotations

import argparse
from collections import Counter
from copy import copy
import json
import math
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.port_building_bundle import read_tree
from tools.port_ps3_battle_scene import GLOBAL_KEY, convert_color32, managed_schema, ptrs, qualified
from tools.port_ps3_lottery_scene import LotteryScenePort, component_script, encode
from tools.port_ps3_quest_scene import load, mesh_pc, pack, read_managed, script_key, serialize, sha
from tools.p0_scene_repair import pc_managed_nodes, pc_rect_values, native_shaders, pc_shader

KEY = "16edff41b47bcfe014071d5fe97f335f"
SOURCE_SHA = "4042fef996a8faeae360f27b981033894b4c689304d538df07b347cd3680d0b2"
MAIN = "BuildPlayer-giganticRaidBoss"
COUNTS = {"GameObject": 62, "MonoBehaviour": 78, "Mesh": 47}
CLASSES = {"SpriteText", "SpriteTextSetFromMsgTable", "UIButton", "PackedSprite", "SimpleSprite",
           "UIManager", "SceneResources", "SceneStarter", "giganticRaidBossRankingPicker",
           "giganticRaidBossLogs", "AsyncLoadSprite", "giganticRaidBossStatus",
           "giganticRaidBossScene", "giganticRaidBossInfo", "NormRewardButtons"}


def isolated_output(out: Path, inputs: list[Path]) -> None:
    """Reject source/runtime overlap before creating any output."""
    resolved = out.resolve()
    if any(part.casefold() in {"oni-soul", "onisoul-local"} for part in resolved.parts):
        raise ValueError("output must be outside existing client/runtime roots")
    for source in inputs:
        source = source.resolve()
        if source == resolved or source in resolved.parents or resolved in source.parents:
            raise ValueError("output overlaps an input")
    if out.exists():
        raise ValueError("output must be a new isolated directory")


class GiganticScenePort(LotteryScenePort):
    def __init__(self, args):
        super().__init__(args)
        self.shaders.update(native_shaders(args.pc_shader_bundle))

    def managed(self, obj, name):
        if name not in CLASSES or name not in self.to_layout:
            raise ValueError(f"class absent from verified 2014 PC menu: {name}")
        if name == "AsyncLoadSprite":
            if self.from_layout[name]:
                raise ValueError("unexpected PS3 AsyncLoadSprite fields")
            value = read_managed(obj, managed_schema(self.head, [], self.from_layout))
            # Source has no serialized values. PC defaults from AsyncLoadSprite.cs;
            # no load until giganticRaidBossScene.createBg supplies the texture.
            value.update(fileName_="", size_=dict(x=0.0, y=0.0), camera_=dict(m_FileID=0, m_PathID=0),
                         color_=dict(r=1.0, g=1.0, b=1.0, a=1.0), isValid_=False,
                         material_=dict(m_FileID=0, m_PathID=0))
            schema = managed_schema(self.head, self.to_layout[name], self.to_layout, pc=True)
        else:
            value, schema = super().managed(obj, name)
        pc_rect_values(value, schema)
        return value, pc_managed_nodes(schema)

    def native_object(self, obj, dropped):
        if obj.type.name == "Shader":
            return pc_shader(obj, self.shaders), self.builtin[obj.class_id]
        if obj.type.name == "Mesh":
            value = read_tree(obj)[0]
            mesh_pc(value)  # Includes verified empty placeholder; preserves Color32 bytes.
            return value, self.builtin.get(obj.class_id) or obj.get_typetree_nodes()
        if obj.type.name == "ParticleSystem":
            value = read_tree(obj)[0]
            convert_color32(value, obj.get_typetree_nodes(), obj.assets_file.header.endian, "<")
            return value, self.builtin.get(obj.class_id) or obj.get_typetree_nodes()
        value, schema = super().native_object(obj, dropped)
        convert_color32(value, obj.get_typetree_nodes(), obj.assets_file.header.endian, "<")
        # lastChainUser starts empty but setUp() writes its gold material color
        # before starting the chain countdown. Arial/Font Material are supplied
        # by unity default resources (10102/10100), not unity_web_old.
        # Preserve the original font, renderer and PreloadData references.
        return value, schema

    def build(self, source: Path):
        if sha(source.read_bytes()) != SOURCE_SHA:
            raise ValueError("unverified original gigantic scene")
        files = load(source, 10).files
        actual = Counter(o.type.name for o in files[MAIN].objects.values())
        if any(actual[k] != v for k, v in COUNTS.items()):
            raise ValueError("original gigantic menu inventory differs")
        sources = {f.name.casefold(): f for f in files.values()}
        sources[self.ps_global_name] = self.ps_global
        built, records, bindings = {}, [], Counter()
        for sf in files.values():
            refs = [e.name.casefold() for e in sf.externals]
            links = [copy(self.global_link if ref in self.external_ids else self.default_link
                          if ref == "unity default resources" else entry)
                     for ref, entry in zip(refs, sf.externals)]
            objects, used, bundle = [], {}, None
            for obj in sf.objects.values():
                kind, tid = obj.type.name, obj.class_id
                try:
                    if kind == "MonoBehaviour":
                        key = component_script(sf, obj, sources)
                        if key not in self.scripts:
                            raise ValueError(f"missing PC assembly/namespace/class: {key}")
                        value, nodes = self.managed(obj, qualified(key))
                        bindings[qualified(key)] += 1
                        tid = used.setdefault(key, -1 - len(used))
                    else:
                        value, nodes = self.native_object(obj, set())
                    for ref in ptrs(value):
                        fid, pid = ref["m_FileID"], ref["m_PathID"]
                        if fid and pid and refs[fid - 1] in self.external_ids:
                            ref["m_PathID"] = self.external_ids[refs[fid - 1]][pid]
                    if kind == "AssetBundle":
                        value["m_ClassCompatibility"] = []
                        bundle = len(objects), obj, value, nodes
                    raw = encode(value, nodes)
                    objects.append((obj.path_id, tid, obj.class_id, nodes, raw))
                    records.append(dict(file=sf.name, path_id=obj.path_id, type=kind,
                                        origin="orig_ps3", adaptation="pc_compat",
                                        source_object_sha256=sha(obj.get_raw_data()), sha256=sha(raw)))
                except (KeyError, ValueError, IndexError) as exc:
                    raise ValueError(f"{sf.name} PathID={obj.path_id} ({kind}): {exc}") from exc
            if bundle:
                i, obj, value, nodes = bundle
                value["m_ScriptCompatibility"] = [dict(assemblyName=a, nameSpace=n, className=c,
                    hash=self.scripts[a, n, c]["m_PropertiesHash"]) for a, n, c in sorted(used)]
                raw = encode(value, nodes)
                objects[i] = obj.path_id, obj.class_id, obj.class_id, nodes, raw
                next(r for r in records if r["file"] == sf.name and r["path_id"] == obj.path_id)["sha256"] = sha(raw)
            built[sf.name] = serialize(objects, links)
        if set(bindings) != CLASSES:
            raise ValueError(f"menu class inventory differs: {bindings}")
        data = pack(built, self.template)
        return data, dict(schema="gigantic-scene-v1", source_sha256=SOURCE_SHA, sha256=sha(data),
                          origin="orig_ps3", adaptation="pc_compat", engine_verified=False,
                          objects=records, menu_counts=dict(actual), scripts=dict(bindings),
                          compatibility_notes=["SpriteText.endlineWhiteSpace removed: absent in 2014 PC",
                              "AsyncLoadSprite filled from 2014 PC defaults",
                              "lastChainUser preserves native Arial/Font Material and enabled renderer"],
                          reuse_only=["raidBossAssets", "vsBattleAssets"],
                          audio={"mm_16": "audio_fallback", "mm_17": "audio_fallback"})


def compare_source(source: Path, files) -> dict:
    """Independent channel oracle: compare float values, RGBA bytes and indices.

    Intentionally does not call mesh_pc/mesh_buffers/convert_color32.
    """
    from tools.audit_p0_migrated_scenes import decode

    if sha(source.read_bytes()) != SOURCE_SHA:
        raise ValueError("source proof checksum differs")
    original = load(source, 10).files
    meshes, vertices, colors, textures = 0, 0, 0, 0
    if set(original) != set(files):
        raise ValueError("serialized file inventory differs from PS3")
    for name, sf in files.items():
        if set(sf.objects) != set(original[name].objects):
            raise ValueError("source object inventory changed")
        for pid, obj in sf.objects.items():
            src = original[name].objects[pid]
            if src.class_id != obj.class_id:
                raise ValueError("source object class changed")
            if obj.type.name == "Mesh":
                before, after = read_tree(src)[0], read_tree(obj)[0]
                a, b = before["m_VertexData"], after["m_VertexData"]
                if a["m_VertexCount"] != b["m_VertexCount"] or a["m_CurrentChannels"] != b["m_CurrentChannels"]:
                    raise ValueError("mesh vertex inventory differs")
                ia, ib = bytes(before["m_IndexBuffer"]), bytes(after["m_IndexBuffer"])
                if list(struct.iter_unpack(">H", ia)) != list(struct.iter_unpack("<H", ib)):
                    raise ValueError("mesh indices changed")
                raw_a, raw_b = bytes(a["m_DataSize"]), bytes(b["m_DataSize"])
                if len(raw_a) != len(raw_b):
                    raise ValueError("mesh buffer size differs")
                for i in range(a["m_VertexCount"]):
                    start = i * 36
                    if a["m_CurrentChannels"] != 15 or a["m_Streams[0]"]["stride"] != 36:
                        raise ValueError("unverified source menu vertex channels")
                    for j in (*range(0, 24, 4), 28, 32):
                        f, = struct.unpack_from(">f", raw_a, start + j)
                        g, = struct.unpack_from("<f", raw_b, start + j)
                        if not math.isfinite(f) or f != g:
                            raise ValueError("mesh float changed")
                    if raw_a[start + 24:start + 28] != raw_b[start + 24:start + 28]:
                        raise ValueError("mesh Color32 RGBA bytes changed")
                    colors += 1
                vertices += a["m_VertexCount"]
                meshes += 1
            elif obj.type.name == "Texture2D":
                if src.read().image.convert("RGBA").tobytes() != obj.read().image.convert("RGBA").tobytes():
                    raise ValueError("original texture pixels changed")
                textures += 1
            elif obj.type.name not in {"MonoBehaviour", "AssetBundle", "MonoScript"} and any(
                    n.m_Type in {"ColorRGBA", "ColorRGBA32"} and n.m_ByteSize == 4 for n in src.get_typetree_nodes()):
                _, rgba_a = decode(src)
                _, rgba_b = decode(obj)
                if rgba_a != rgba_b:
                    raise ValueError("typed packed Color32 bytes changed")
                colors += len(rgba_a)
    return dict(meshes=meshes, vertices=vertices, rgba_byte_comparisons=colors, original_textures=textures)


def verify(scene: Path, manifest: dict, pc_global: Path, pc_app: Path, pc_builtins: Path, source: Path,
           pc_default_resources: Path | None = None) -> dict:
    """Separate readback gate: native metadata, all PPtrs, scripts and hashes."""
    import UnityPy
    from tools.audit_p0_migrated_scenes import managed_signature_issues

    if sha(scene.read_bytes()) != manifest["sha256"]:
        raise ValueError("scene output SHA256 differs")
    for key, path in (("pc_global", pc_global), ("pc_app", pc_app), ("pc_builtins", pc_builtins)):
        if sha(path.read_bytes()) != manifest["inputs"][key]["sha256"]:
            raise ValueError(f"PC donor checksum differs: {key}")
    files = load(scene, 7).files
    globals_ = load(pc_global, 7).files
    owners = {f.name.casefold(): f for f in [*files.values(), *globals_.values()]}
    pc_default_resources = pc_default_resources or pc_builtins.with_name("unity default resources")
    if "pc_default_resources" in manifest["inputs"] and sha(pc_default_resources.read_bytes()) != manifest["inputs"]["pc_default_resources"]["sha256"]:
        raise ValueError("PC donor checksum differs: pc_default_resources")
    builtin = {o.path_id: o for path in (pc_builtins, pc_default_resources)
               for o in UnityPy.load(path.read_bytes()).objects}
    chain_user = verify_chain_user(files[MAIN], builtin)
    scripts = {script_key(read_tree(o)[0]) for o in UnityPy.load(pc_app.read_bytes()).objects
               if o.type.name == "MonoScript"}
    scripts.update(script_key(read_tree(o)[0]) for f in globals_.values()
                   for o in f.objects.values() if o.type.name == "MonoScript")
    seen, classes, counts, pointers, shaders = set(), Counter(), Counter(), 0, 0
    expected = {(r["file"], r["path_id"]): r for r in manifest["objects"]}
    for sf in files.values():
        for obj in sf.objects.values():
            key = sf.name, obj.path_id
            seen.add(key)
            if key not in expected or sha(obj.get_raw_data()) != expected[key]["sha256"]:
                raise ValueError(f"object hash/inventory mismatch: {key}")
            value = read_tree(obj)[0]
            if sf.name == MAIN:
                counts[obj.type.name] += 1
            if obj.type.name == "MonoBehaviour":
                nodes = obj.get_typetree_nodes()
                if not nodes or any(n.m_Type in {"Color", "Vector2", "Vector3", "Rect"} for n in nodes):
                    raise ValueError(f"non-native/missing PC TypeTree: {key}")
                issues = list(managed_signature_issues(nodes, str(key)))
                if issues:
                    raise ValueError(issues)
                for i, entry in enumerate(nodes):
                    if entry.m_Type == "Rectf" and [n.m_Name for n in nodes[i + 1:i + 5]] != ["x", "y", "width", "height"]:
                        raise ValueError("non-native Rectf members")
                ref = value["m_Script"]
                owner = owners[sf.externals[ref["m_FileID"] - 1].path.casefold()] if ref["m_FileID"] else sf
                identity = script_key(read_tree(owner.objects[ref["m_PathID"]])[0])
                if identity not in scripts or qualified(identity) not in CLASSES:
                    raise ValueError(f"PS3-only/invalid managed binding: {identity}")
                classes[qualified(identity)] += 1
                if identity[2] == "AsyncLoadSprite" and not {"fileName_", "size_", "camera_", "color_", "isValid_", "material_"} <= value.keys():
                    raise ValueError("missing PC AsyncLoadSprite fields")
            if obj.type.name == "Shader":
                shaders += 1
                if any(x in value["m_Script"] for x in ("sce_vp_rsx", "sce_fp_rsx")):
                    raise ValueError("PS3 shader bytecode survived")
            for ref in ptrs(value):
                fid, pid = ref["m_FileID"], ref["m_PathID"]
                if fid < 0 or fid > len(sf.externals):
                    raise ValueError(f"bad PPtr FileID: {key}/{ref}")
                if not pid:
                    continue
                pointers += 1
                name = sf.externals[fid - 1].path.casefold() if fid else sf.name.casefold()
                target = builtin if name in {"library/unity default resources", "unity default resources"} else owners[name].objects
                if pid not in target:
                    raise ValueError(f"unresolved PPtr: {key}/{name}/{pid}")
                if target[pid].type.name == "Shader" and any(token in read_tree(target[pid])[0]["m_Script"]
                                                                          for token in ("sce_vp_rsx", "sce_fp_rsx")):
                    raise ValueError("external PS3 shader survived")
    if seen != expected.keys() or any(counts[k] != v for k, v in COUNTS.items()) or dict(classes) != manifest["scripts"]:
        raise ValueError("menu controls or object inventory changed")
    source_proof = compare_source(source, files)
    return dict(objects=len(seen), menu_counts=dict(counts), pptrs=pointers, source_comparison=source_proof,
                native_typetrees=True, pc_scripts=True, local_shader_count=shaders,
                pc_global_shader_path=True, last_chain_user=chain_user, engine_verified=False)


def verify_chain_user(sf, builtin: dict) -> dict:
    """Reject the specific setUp() NRE regression, independent of object hashes."""
    go = read_tree(sf.objects[63])[0]
    if go["m_Name"] != "lastChainUser":
        raise ValueError("GO 63 is not lastChainUser")
    components = {sf.objects[c["second"]["m_PathID"]].type.name:
                  read_tree(sf.objects[c["second"]["m_PathID"]])[0] for c in go["m_Component"]}
    font, renderer = components["TextMesh"]["m_Font"], components["MeshRenderer"]
    material = renderer["m_Materials"]
    if not renderer["m_Enabled"] or len(material) != 1:
        raise ValueError("lastChainUser has no enabled Font Material")
    for ref, pid, kind in ((font, 10102, "Font"), (material[0], 10100, "Material")):
        fid = ref["m_FileID"]
        if (ref["m_PathID"] != pid or not 1 <= fid <= len(sf.externals)
                or sf.externals[fid - 1].path.casefold() != "library/unity default resources"
                or pid not in builtin or builtin[pid].type.name != kind):
            raise ValueError("lastChainUser native font/material reference differs")
    return dict(game_object=63, enabled=True, font=font, material=material[0], references_resolved=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    for name in ("ps3-scene-dir", "ps3-layout", "pc-layout", "pc-quest", "pc-global", "pc-app", "pc-builtins", "out"):
        build.add_argument("--" + name, type=Path, required=True)
    build.add_argument("--pc-shader-bundle", type=Path, action="append", default=[])
    build.add_argument("--pc-default-resources", type=Path)
    check = sub.add_parser("verify")
    for name in ("scene", "manifest", "pc-global", "pc-app", "pc-builtins", "source"):
        check.add_argument("--" + name, type=Path, required=True)
    check.add_argument("--pc-default-resources", type=Path)
    args = parser.parse_args()
    if args.command == "verify":
        result = verify(args.scene, json.loads(args.manifest.read_bytes()), args.pc_global, args.pc_app, args.pc_builtins, args.source, args.pc_default_resources)
    else:
        inputs = [v for v in vars(args).values() if isinstance(v, Path) and v != args.out] + args.pc_shader_bundle
        isolated_output(args.out, inputs)
        data, manifest = GiganticScenePort(args).build(args.ps3_scene_dir / (KEY + ".unity3d"))
        manifest["inputs"] = {k: dict(name=v.name, sha256=sha(v.read_bytes()))
                              for k, v in vars(args).items() if isinstance(v, Path) and v.is_file()}
        ps_global = args.ps3_scene_dir / (GLOBAL_KEY + ".unity3d")
        manifest["inputs"]["ps3_global"] = dict(name=ps_global.name, sha256=sha(ps_global.read_bytes()))
        args.out.mkdir(parents=True)
        scene = args.out / (KEY + ".unity3d")
        scene.write_bytes(data)
        result = verify(scene, manifest, args.pc_global, args.pc_app, args.pc_builtins, args.ps3_scene_dir / (KEY + ".unity3d"), args.pc_default_resources)
        manifest["verification"] = result
        (args.out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
