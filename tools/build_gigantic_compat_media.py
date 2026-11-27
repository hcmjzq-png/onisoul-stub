"""Build reviewed gigantic atlases and native Plane001 backdrops offline.

The CLI builds both bosses using explicit approved paintings; it never installs.
The empty_root mode emits no renderer, material, mesh or shader objects.
"""
from __future__ import annotations
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.port_building_bundle import read_tree
from tools.port_ps3_battle_scene import ptrs
from tools.port_ps3_lottery_scene import encode
from tools.port_ps3_quest_scene import load, pack, serialize, sha
from tools.port_ps3_gigantic_scene import isolated_output
from tools.build_gigantic_scene_media import MediaBuilder, TARGETS, pointer, request_name
from tools.gigantic_visual_art import (
    compose_subject, extract_subject, lettering, menu_atlas, menu_preview,
    display_names_from_table, names_from_table, verify_atlas,
)
from tools.skillplate_fonts import font_chain, provenance


def battle_nameplate(source):
    """Fixed Mesh305 samples only the top-left 512x128 of the 1024 atlas."""
    from PIL import Image
    box = source.getbbox()
    if box is None:
        raise ValueError("empty battle nameplate")
    small = source.crop(box)
    if small.width > 512 or small.height > 128:
        raise ValueError("battle nameplate exceeds fixed 512x128 slot")
    plate = Image.new("RGBA", (1024, 1024))
    plate.alpha_composite(small, ((512-small.width)//2, (128-small.height)//2))
    return plate


def export_preloads(trees: dict, exported: dict, external: set[tuple[int, int]]) -> tuple[list, list]:
    """Separate transitive closures; built-in shaders belong only to eff_* roots."""
    preload, container = [], []
    for name, pid in sorted(exported.items()):
        closure, pending = set(), [(0, pid)]
        while pending:
            key = pending.pop()
            if key in closure:
                continue
            fid, target = key
            if fid:
                if key not in external:
                    raise ValueError("unresolved external PPtr")
            elif target not in trees:
                raise ValueError("unresolved local PPtr")
            else:
                pending.extend((r["m_FileID"], r["m_PathID"]) for r in ptrs(trees[target]) if r["m_PathID"])
            closure.add(key)
        container.append((name.lower(), dict(preloadIndex=len(preload), preloadSize=len(closure), asset=pointer(pid))))
        preload.extend(dict(m_FileID=fid, m_PathID=target) for fid, target in sorted(closure))
    return preload, container


def plane_uv_oracle(mesh: dict, transform: dict) -> dict:
    """Project native vertices through the measured camera, independently of PIL.

    Plane001 local +Z becomes world +Y, while the Y-180 camera maps world +X
    to screen left. Thus its native u/v already map left->right/bottom->top.
    Texture2D storage needs the usual single vertical flip, no horizontal flip.
    """
    import struct
    vertex = mesh["m_VertexData"]
    if vertex["m_VertexCount"] != 4 or vertex["m_Streams[0]"]["stride"] != 32:
        raise ValueError("unverified Plane001 layout")
    values = list(struct.iter_unpack("<8f", bytes(vertex["m_DataSize"])))
    expected = [(640., 0., -360., 0., -1., 0., 0., 0.),
                (-640., 0., -360., 0., -1., 0., 1., 0.),
                (640., 0., 360., 0., -1., 0., 0., 1.),
                (-640., 0., 360., 0., -1., 0., 1., 1.)]
    if values != expected:
        raise ValueError("native Plane001 position/normal/UV bytes differ")
    rotation = transform["m_LocalRotation"]
    if (transform["m_LocalPosition"] != dict(x=0., y=0., z=-1000.)
            or transform["m_LocalScale"] != dict(x=1., y=1., z=1.)
            or abs(rotation["x"] + .7071068) > 1e-6 or abs(rotation["w"] - .7071068) > 1e-6
            or rotation["y"] != 0 or rotation["z"] != 0):
        raise ValueError("native Plane001 transform differs")
    return dict(mesh="Plane001", vertices=4, normal_world="+Z", camera_forward="-Z",
                screen_left_u=0, screen_top_v=1, horizontal_flip=False, storage_vertical_flip=True)


class NativeMediaBuilder(MediaBuilder):
    def __init__(self, ps3_art: Path, pc_template: Path, pc_global: Path,
                 paintings: dict[int, Path], names: dict[int, str], fonts: list[Path],
                 pc_builtins: Path, backdrop_mode: str = "native_plane"):
        super().__init__(ps3_art, pc_template, pc_global, fonts[0])
        import UnityPy
        from PIL import Image
        if backdrop_mode not in {"native_plane", "empty_root"}:
            raise ValueError("unknown backdrop mode")
        self.backdrop_mode, self.fonts, self.names = backdrop_mode, fonts, names
        self.painting_sources = {boss: dict(name=p.name, sha256=sha(p.read_bytes())) for boss, p in paintings.items()}
        self.backgrounds, self.battle_backgrounds, self.compositions = {}, {}, {}
        self.plates, self.lettering_proofs = {}, {}
        for boss, path in paintings.items():
            with Image.open(path) as image:
                subject = extract_subject(image, boss)
            self.backgrounds[boss], menu_proof = compose_subject(subject,boss,"menu")
            self.battle_backgrounds[boss], battle_proof = compose_subject(subject,boss,"battle")
            self.compositions[boss] = dict(menu=menu_proof,battle=battle_proof)
            self.plates[boss], self.lettering_proofs[boss] = lettering(names[boss], fonts)
        sf, = load(pc_template, 7).files.values()
        self.native_mesh = sf.objects[70]
        if read_tree(self.native_mesh)[0]["m_Name"] != "Plane001":
            raise ValueError("vsBattleAssets pid70 must be Plane001")
        donor_go = read_tree(sf.objects[1158])[0]
        if donor_go["m_Name"] != "btl_Back_GiganticRaidBoss_Result_001_fbx":
            raise ValueError("native battle background donor differs")
        for component in donor_go["m_Component"]:
            obj = sf.objects[component["second"]["m_PathID"]]
            if obj.type.name in {"Transform", "MeshFilter", "MeshRenderer"}:
                self.templates[obj.type.name] = obj
        self.templates["Mesh"] = self.native_mesh
        global_sf, = load(pc_global, 7).files.values()
        self.templates["Material"] = next(o for o in global_sf.objects.values() if o.type.name == "Material")
        self.external = next(e for e in sf.externals if e.path.casefold() == "library/unity default resources")
        builtins = {o.path_id: o for o in UnityPy.load(pc_builtins.read_bytes()).objects}
        if 7 not in builtins or builtins[7].type.name != "Shader" or read_tree(builtins[7])[0]["m_Name"] != "Normal-Diffuse":
            raise ValueError("native built-in pid7 Diffuse not found")
        self.builtin_shader_sha = sha(builtins[7].get_raw_data())
        self.uv = plane_uv_oracle(read_tree(self.native_mesh)[0], self.template("Transform"))

    def build(self, mode: str, boss: int) -> tuple[bytes, dict]:
        logical = request_name(mode, boss)
        rows, trees, textures, kinds, exported = [], {}, {}, {}, {}
        def add(pid, kind, tree, raw=None):
            obj = self.templates[kind]
            nodes = obj.get_typetree_nodes()
            rows.append((pid, obj.class_id, obj.class_id, nodes, raw if raw is not None else encode(tree, nodes)))
            trees[pid], kinds[pid] = tree, kind
        def tex(pid, name, image):
            add(pid, "Texture2D", self.texture(name, image))
            textures[pid] = dict(name=name, size=list(image.size), pixel_sha256=sha(image.tobytes()))
        if mode == "menu":
            atlas = menu_atlas(self.backgrounds[boss], self.plates[boss])
            tex(2, logical + "_01", atlas)
            exported[logical + "_01"] = 2
        elif mode == "battle":
            go = self.template("GameObject")
            go.update(m_Name=logical, m_IsActive=True, m_Layer=0,
                      m_Component=[dict(first=4, second=pointer(3))])
            transform = self.template("Transform")
            transform.update(m_GameObject=pointer(2), m_Father=pointer(), m_Children=[])
            if self.backdrop_mode == "native_plane":
                go["m_Component"] += [dict(first=33, second=pointer(4)), dict(first=23, second=pointer(5))]
                mesh_filter = self.template("MeshFilter")
                mesh_filter.update(m_GameObject=pointer(2), m_Mesh=pointer(6))
                add(4, "MeshFilter", mesh_filter)
                renderer = self.template("MeshRenderer")
                renderer.update(m_GameObject=pointer(2), m_Materials=[pointer(7)], m_Enabled=True,
                                m_CastShadows=False, m_ReceiveShadows=False,
                                m_StaticBatchRoot=pointer(), m_LightProbeAnchor=pointer())
                add(5, "MeshRenderer", renderer)
                add(6, "Mesh", read_tree(self.native_mesh)[0], self.native_mesh.get_raw_data())
                material = self.template("Material")
                material.update(m_Name=logical + "_Diffuse", m_Shader=dict(m_FileID=1, m_PathID=7),
                                m_SavedProperties=dict(m_TexEnvs=[({"name": "_MainTex"}, dict(m_Texture=pointer(8),
                                    m_Scale=dict(x=1., y=1.), m_Offset=dict(x=0., y=0.)))],
                                    m_Floats=[], m_Colors=[({"name": "_Color"}, dict(r=1., g=1., b=1., a=1.))]))
                add(7, "Material", material)
                tex(8, logical + "_Backdrop", self.battle_backgrounds[boss])
            else:
                # Retain the previously accepted empty-root transform exactly.
                transform["m_LocalRotation"] = dict(x=0., y=0., z=0., w=1.)
            add(2, "GameObject", go)
            add(3, "Transform", transform)
            plate_name = f"MONSTER_MSG_NAME_2_{boss:05}_01"
            plate = battle_nameplate(self.plates[boss])
            tex(10, plate_name, plate)
            tex(11, "btl_tex_back_GiganticRaidBoss_Result_001_01", self.art.objects[241].read().image.convert("RGBA"))
            exported = {logical: 2, plate_name: 10, "btl_tex_back_GiganticRaidBoss_Result_001_01": 11}
        else:
            raise ValueError("expected menu or battle")
        links = [self.external] if mode == "battle" and self.backdrop_mode == "native_plane" else []
        preload, container = export_preloads(trees, exported, {(1, 7)} if links else set())
        index = self.template("AssetBundle")
        index.update(m_Name=logical, m_PreloadTable=preload, m_Container=container,
                     m_MainAsset=dict(preloadIndex=0, preloadSize=0, asset=pointer()),
                     m_ScriptCompatibility=[], m_ClassCompatibility=[])
        add(1, "AssetBundle", index)
        serialized = serialize(rows, links)
        internal = "CustomAssetBundle-" + hashlib.md5(serialized).hexdigest()
        data = pack({internal: serialized}, self.pc_template.read_bytes())
        proof = dict(logical_name=logical, boss=boss, mode=mode, backdrop_mode=self.backdrop_mode,
                     origin="capcom_original_render_owner_supplied", restored_original_model=False,
                     sha256=sha(data), exports=exported, textures=textures, kinds=kinds,
                     painting=self.painting_sources[boss], lettering=self.lettering_proofs[boss],
                     composition=self.compositions[boss][mode],title_policy="owner_requested_traditional",
                     mesh_sha256=sha(self.native_mesh.get_raw_data()), uv=self.uv,
                     native_shader_sha256=self.builtin_shader_sha,
                     objects=[dict(path_id=pid, sha256=sha(raw)) for pid, _, _, _, raw in rows])
        return data, proof


def verify_media(path: Path, proof: dict, pc_builtins: Path) -> dict:
    """Reopen generated UnityWeb bytes; reject hash-consistent unsafe structures."""
    import UnityPy
    if sha(path.read_bytes()) != proof["sha256"]:
        raise ValueError("media bundle SHA differs")
    sf, = load(path, 7).files.values()
    trees = {pid: read_tree(o)[0] for pid, o in sf.objects.items()}
    kinds = {pid: o.type.name for pid, o in sf.objects.items()}
    if kinds != {int(pid): kind for pid, kind in proof["kinds"].items()} or "Shader" in kinds.values():
        raise ValueError("media inventory differs or contains a local Shader")
    if {pid: sha(o.get_raw_data()) for pid, o in sf.objects.items()} != {r["path_id"]: r["sha256"] for r in proof["objects"]}:
        raise ValueError("media object bytes differ")
    links = [e.path.casefold() for e in sf.externals]
    native = proof["mode"] == "battle" and proof["backdrop_mode"] == "native_plane"
    if links != (["library/unity default resources"] if native else []):
        raise ValueError("unexpected media externals")
    builtin = {o.path_id: o for o in UnityPy.load(pc_builtins.read_bytes()).objects}
    allowed = {(1, 7)} if native else set()
    for tree in trees.values():
        for ref in ptrs(tree):
            fid, pid = ref["m_FileID"], ref["m_PathID"]
            if not pid:
                continue
            if fid:
                if (fid, pid) not in allowed or pid not in builtin or builtin[pid].type.name != "Shader":
                    raise ValueError("unresolved builtin PPtr")
            elif pid not in trees:
                raise ValueError("unresolved local PPtr")
    expected_exports = ({request_name("menu", proof["boss"]) + "_01": 2} if proof["mode"] == "menu" else
        {request_name("battle", proof["boss"]): 2, f"MONSTER_MSG_NAME_2_{proof['boss']:05}_01": 10,
         "btl_tex_back_GiganticRaidBoss_Result_001_01": 11})
    if proof["exports"] != expected_exports:
        raise ValueError("loader exports differ")
    preload, container = export_preloads(trees, expected_exports, allowed)
    index = trees[1]
    if index["m_Name"] != proof["logical_name"] or index["m_PreloadTable"] != preload or index["m_Container"] != container:
        raise ValueError("independent export preload closures differ")
    if hashlib.md5(proof["logical_name"].encode("utf-16-le")).hexdigest() != path.stem:
        raise ValueError("request filename hash differs")
    checks = {}
    for pid, obj in sf.objects.items():
        if obj.type.name != "Texture2D":
            continue
        tree = trees[pid]
        image = obj.read().image.convert("RGBA")
        record = proof["textures"].get(str(pid), proof["textures"].get(pid))
        if (record is None or image.size != tuple(record["size"]) or sha(image.tobytes()) != record["pixel_sha256"]
                or tree["m_Name"] != record["name"] or tree["m_TextureFormat"] != 4 or tree["m_MipMap"]
                or tree["m_CompleteImageSize"] != image.width * image.height * 4
                or len(tree["image data"]) != image.width * image.height * 4):
            raise ValueError("RGBA32 texture name/bytes/orientation differs")
        if proof["mode"] == "menu":
            checks["atlas"] = verify_atlas(image)
    if native:
        if kinds != {1: "AssetBundle", 2: "GameObject", 3: "Transform", 4: "MeshFilter", 5: "MeshRenderer",
                     6: "Mesh", 7: "Material", 8: "Texture2D", 10: "Texture2D", 11: "Texture2D"}:
            raise ValueError("native plane object inventory differs")
        if (sha(sf.objects[6].get_raw_data()) != proof["mesh_sha256"]
                or trees[7]["m_Shader"] != dict(m_FileID=1, m_PathID=7)
                or sha(builtin[7].get_raw_data()) != proof["native_shader_sha256"]
                or read_tree(builtin[7])[0]["m_Name"] != "Normal-Diffuse"
                or trees[4]["m_Mesh"] != pointer(6) or trees[4]["m_GameObject"] != pointer(2)
                or trees[5]["m_Materials"] != [pointer(7)] or not trees[5]["m_Enabled"]
                or trees[5]["m_GameObject"] != pointer(2)
                or trees[5]["m_CastShadows"] or trees[5]["m_ReceiveShadows"]
                or trees[2]["m_Name"] != proof["logical_name"] or not trees[2]["m_IsActive"]
                or trees[3]["m_GameObject"] != pointer(2) or trees[3]["m_Father"] != pointer()
                or trees[3]["m_Children"] or trees[2]["m_Component"] != [dict(first=c, second=pointer(p)) for c,p in ((4,3),(33,4),(23,5))]
                or tuple(proof["textures"].get("8",proof["textures"].get(8))["size"]) != (1280,720)):
            raise ValueError("native Plane001 rendering chain differs")
        props = trees[7]["m_SavedProperties"]
        if (props["m_TexEnvs"] != [({"name":"_MainTex"},dict(m_Texture=pointer(8),
                m_Scale=dict(x=1.,y=1.),m_Offset=dict(x=0.,y=0.)))]
                or props["m_Colors"] != [({"name":"_Color"},dict(r=1.,g=1.,b=1.,a=1.))]
                or props["m_Floats"]):
            raise ValueError("native backdrop texture/UV transform/tint differs")
        checks["uv"] = plane_uv_oracle(trees[6], trees[3])
    elif proof["mode"] == "battle":
        from tools.build_gigantic_scene_media import verify_structure
        verify_structure(trees, kinds, proof["logical_name"], expected_exports)
    return dict(objects=len(trees), local_shaders=0, dangling_pptrs=0, rgba32_single_flip=True,
                independent_preloads=True, native_plane=native, **checks)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    create = sub.add_parser("build")
    for key in ("ps3-art", "pc-template", "pc-global", "pc-builtins", "painting-001", "painting-002",
                "monster-message", "out"):
        create.add_argument("--" + key, type=Path, required=True)
    font_group = create.add_mutually_exclusive_group(required=True)
    font_group.add_argument("--title-font",type=Path,help="explicit installed legible brush/clerical face")
    font_group.add_argument("--font-dir",type=Path,help="legacy approved Zhi Mang Xing directory")
    create.add_argument("--fallback-font", type=Path, action="append", default=[])
    create.add_argument("--backdrop-mode", choices=("native_plane", "empty_root"), default="native_plane")
    create.add_argument("--only", choices=("all", "menu", "battle"), default="all",
                        help="build just battle packages for the empty-root fallback")
    check = sub.add_parser("verify")
    check.add_argument("--directory", type=Path, required=True)
    check.add_argument("--pc-builtins", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "verify":
        report = json.loads((args.directory / "manifest.json").read_bytes())
        for rel, proof in report["bundles"].items():
            target = (args.directory / rel).resolve()
            if args.directory.resolve() not in target.parents:
                raise ValueError("unsafe media manifest path")
            verify_media(target, proof, args.pc_builtins)
    else:
        inputs = [v for k,v in vars(args).items() if isinstance(v,Path) and k != "out"] + args.fallback_font
        isolated_output(args.out, inputs)
        if args.title_font:
            from tools.skillplate_fonts import face,select_glyph
            fonts = [args.title_font,*args.fallback_font]
            for char in "大玄武教經菩仁":
                if select_glyph(fonts,char) != args.title_font:
                    raise ValueError("title font must itself cover all traditional name glyphs")
            font_proof = dict(file=args.title_font.name,sha256=sha(args.title_font.read_bytes()),
                              family=list(face(str(args.title_font),64).getname()),
                              distribution="installed_external_font_not_redistributed")
        else:
            fonts = font_chain(args.font_dir, args.fallback_font)
            font_proof = provenance(fonts, args.font_dir)
        names = display_names_from_table(args.monster_message)
        builder = NativeMediaBuilder(args.ps3_art, args.pc_template, args.pc_global,
            {1:args.painting_001, 2:args.painting_002}, names, fonts, args.pc_builtins, args.backdrop_mode)
        args.out.mkdir(parents=True)
        report = dict(schema="gigantic-native-media-v3", engine_verified=False, runtime_modified=False,
                      font=font_proof, source_table_names=names_from_table(args.monster_message),
                      title_policy="owner_requested_traditional",bundles={},
                      inputs={p.name:sha(p.read_bytes()) for p in inputs if p.is_file()})
        for (mode,boss), rel in TARGETS.items():
            if args.only != "all" and mode != args.only:
                continue
            blob, proof = builder.build(mode,boss)
            path = args.out / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(blob)
            proof["verification"] = verify_media(path, proof, args.pc_builtins)
            report["bundles"][rel] = proof
        for boss in (1,2):
            if args.only != "battle":
                atlas = menu_atlas(builder.backgrounds[boss], builder.plates[boss])
                atlas.save(args.out / f"menu-atlas-{boss:03}.png")
                menu_preview(atlas).save(args.out / f"clean-menu-{boss:03}.png")
            if args.only != "menu" and args.backdrop_mode == "native_plane":
                builder.battle_backgrounds[boss].save(args.out / f"clean-battle-{boss:03}.png")
        (args.out / "manifest.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n", encoding="utf8")
    print(json.dumps({rel:p["verification"] for rel,p in report["bundles"].items()},ensure_ascii=False))


if __name__ == "__main__":
    main()
