"""Build four visible, explicitly generated giant media bundles offline.

Menu _01 assets are Texture2D (AsyncLoadSprite.load<Texture2D>), battle
assets are GameObject prefabs plus 1024x1024 name textures. No original
giant model is claimed; shared PS3 scenery is reused with COMPAT labels.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.port_building_bundle import read_tree
from tools.port_ps3_battle_scene import ptrs
from tools.port_ps3_lottery_scene import encode
from tools.port_ps3_quest_scene import load, pack, serialize, sha
from tools.port_ps3_gigantic_scene import isolated_output

ART_KEY = "fb01ce789263f841e681f582cb313dff"
ART_SHA = "7a892869c6080ec17d00f98643a8226d3ed8eacb0f9501ea679e33d9efc27591"
BOSSES = {1: "大玄武教经", 2: "大菩仁"}
TARGETS = {
    ("menu", 1): "giganticRaidBoss/3ba7a94e58f282bd3b5161d3cad1d07b.unity3d",
    ("menu", 2): "giganticRaidBoss/b6f6acc32586487c954f38b62b31ca76.unity3d",
    ("battle", 1): "giganticBack/bf73136252cddb77ce36254babe71955.unity3d",
    ("battle", 2): "giganticBack/341c53b47ac6e0eceb33fb8ccb1c1d2d.unity3d",
}


def pointer(pid=0):
    return dict(m_FileID=0, m_PathID=pid)


def request_name(mode, boss):
    return f"giganticRaidBoss_{boss:05}" if mode == "menu" else f"eff_GiganticRaidBoss_{boss:03}_01"


def labelled_art(image, boss, font):
    from PIL import ImageDraw, ImageFont

    from PIL import Image
    # The _03 shared texture is only 32x32, not a full backdrop. Use the
    # original 512x512 Result scenery as a clearly labelled 1280x720 derivative.
    result = image.convert("RGBA").resize((1280, 720), Image.Resampling.LANCZOS)
    draw = ImageDraw.Draw(result)
    width, height = result.size
    draw.rectangle((0, height - 100, width, height), fill=(17, 22, 30, 245))
    draw.text((24, height - 92), BOSSES[boss] + " · COMPAT", font=ImageFont.truetype(str(font), 30), fill="#f8df94")
    draw.text((24, height - 47), "兼容背景 / 原版巨恶模型缺失", font=ImageFont.truetype(str(font), 22), fill="#ffffff")
    return result


def nameplate(boss, font):
    from PIL import Image, ImageDraw, ImageFont

    image = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle((80, 350, 944, 670), radius=28, fill=(23, 28, 39, 240), outline="#e5c877", width=5)
    draw.text((512, 435), BOSSES[boss], anchor="mm", font=ImageFont.truetype(str(font), 72), fill="#ffe8a7")
    draw.text((512, 550), "COMPAT · 兼容名称招牌", anchor="mm", font=ImageFont.truetype(str(font), 38), fill="#ffffff")
    return image


class MediaBuilder:
    def __init__(self, ps3_art: Path, pc_template: Path, pc_global: Path, font: Path):
        if sha(ps3_art.read_bytes()) != ART_SHA:
            raise ValueError("unverified PS3 shared giant art")
        self.ps3_art, self.pc_template, self.pc_global, self.font = ps3_art, pc_template, pc_global, font
        self.art, = load(ps3_art, 10).files.values()
        native = [*load(pc_template, 7).files.values(), *load(pc_global, 7).files.values()]
        self.templates = {}
        for sf in native:
            for obj in sf.objects.values():
                if obj.type.name in {"AssetBundle", "GameObject", "Transform", "MeshFilter", "MeshRenderer", "Mesh", "Material", "Shader", "Texture2D"}:
                    self.templates.setdefault(obj.type.name, obj)
        for pid, label in ((408, "btl_tex_back_GiganticRaidBoss_03"),
                           (241, "btl_tex_back_GiganticRaidBoss_Result_001_01")):
            if read_tree(self.art.objects[pid])[0]["m_Name"] != label:
                raise ValueError("unexpected original shared texture identity")

    def template(self, kind):
        # UnityPy's byte-array memoryviews cannot be deep-copied. Reading again
        # gives a fresh tree while immutable payload bytes remain unmodified.
        return read_tree(self.templates[kind])[0]

    def texture(self, name, image):
        from PIL import Image

        value = self.template("Texture2D")
        pixels = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
        value.update(m_Name=name, m_Width=image.width, m_Height=image.height, m_TextureFormat=4,
                     m_MipMap=False, m_CompleteImageSize=len(pixels), **{"image data": pixels})
        return value

    def build(self, mode, boss):
        logical = request_name(mode, boss)
        if hashlib.md5(logical.encode("utf-16-le")).hexdigest() != Path(TARGETS[mode, boss]).stem:
            raise ValueError("logical request hash differs")
        rows, pixels = [], {}

        def add(pid, kind, value):
            donor = self.templates[kind]
            nodes = donor.get_typetree_nodes()
            rows.append((pid, donor.class_id, donor.class_id, nodes, encode(value, nodes)))

        def tex(pid, name, image):
            add(pid, "Texture2D", self.texture(name, image))
            pixels[pid] = dict(name=name, size=list(image.size), pixel_sha256=sha(image.tobytes()))

        backdrop = labelled_art(self.art.objects[241].read().image, boss, self.font)
        exported = {}
        if mode == "menu":
            # The 2014 menu requests a Texture2D named with _01, never a prefab.
            tex(2, logical + "_01", backdrop)
            exported[logical + "_01"] = 2
        else:
            go = self.template("GameObject")
            go.update(m_Name=logical, m_IsActive=True, m_Layer=0,
                      m_Component=[dict(first=cls, second=pointer(pid)) for cls, pid in ((4, 3), (33, 4), (23, 5))])
            add(2, "GameObject", go)
            transform = self.template("Transform")
            # Same background depth as the shipped giant result backdrop.
            transform.update(m_GameObject=pointer(2), m_LocalPosition=dict(x=0., y=0., z=-1000.),
                             m_LocalRotation=dict(x=0., y=0., z=0., w=1.),
                             m_LocalScale=dict(x=1., y=1., z=1.), m_Children=[], m_Father=pointer())
            add(3, "Transform", transform)
            mf = self.template("MeshFilter")
            mf.update(m_GameObject=pointer(2), m_Mesh=pointer(6))
            add(4, "MeshFilter", mf)
            mr = self.template("MeshRenderer")
            mr.update(m_GameObject=pointer(2), m_Enabled=True, m_CastShadows=False, m_ReceiveShadows=False,
                      m_Materials=[pointer(7)], m_StaticBatchRoot=pointer(), m_LightProbeAnchor=pointer(),
                      m_UseLightProbes=False, m_SubsetIndices=[])
            add(5, "MeshRenderer", mr)
            mesh = self.template("Mesh")
            bounds = dict(m_Center=dict(x=0., y=0., z=0.), m_Extent=dict(x=640., y=360., z=.01))
            mesh.update(m_Name="COMPAT_generated_backdrop", m_MeshCompression=0, m_Skin=[], m_BindPose=[],
                        m_LocalAABB=bounds, m_IndexBuffer=list(struct.pack("<6H", 0, 1, 2, 0, 2, 3)),
                        m_SubMeshes=[dict(firstByte=0, indexCount=6, isTriStrip=0, triangleCount=2,
                                          firstVertex=0, vertexCount=4, localAABB=bounds)])
            vd = mesh["m_VertexData"]
            vd.update(m_CurrentChannels=11, m_VertexCount=4)
            vd["m_Streams[0]"].update(channelMask=11, offset=0, stride=32)
            for i in range(1, 4):
                vd[f"m_Streams[{i}]"].update(channelMask=0, offset=0, stride=0)
            vd["m_DataSize"] = b"".join(struct.pack("<8f", x, y, 0., 0., 0., -1., u, v)
                for x, y, u, v in ((-640., -360., 0., 0.), (640., -360., 1., 0.),
                                   (640., 360., 1., 1.), (-640., 360., 0., 1.)))
            if any(v["m_NumItems"] for v in mesh["m_CompressedMesh"].values()):
                raise ValueError("expected uncompressed native mesh donor")
            add(6, "Mesh", mesh)
            mat = self.template("Material")
            mat.update(m_Name="COMPAT_generated_material", m_Shader=pointer(8),
                       m_SavedProperties=dict(m_TexEnvs=[({"name": "_MainTex"}, dict(m_Texture=pointer(9),
                           m_Scale=dict(x=1., y=1.), m_Offset=dict(x=0., y=0.)))],
                           m_Floats=[], m_Colors=[({"name": "_Color"}, dict(r=1., g=1., b=1., a=1.))]))
            add(7, "Material", mat)
            shader = self.template("Shader")
            shader.update(m_Name="COMPAT Giant Backdrop", m_Script='Shader "Compat/GiantBackdrop" {\n'
                'Properties { _MainTex ("Backdrop", 2D) = "white" {} _Color ("Tint", Color) = (1,1,1,1) }\n'
                'SubShader { Tags { "Queue"="Background" } Pass { Lighting Off Cull Off ZWrite Off '
                'Blend SrcAlpha OneMinusSrcAlpha Fog { Mode Off } '
                'SetTexture [_MainTex] { ConstantColor [_Color] combine texture * constant } } }\n}\n',
                m_Dependencies=[])
            add(8, "Shader", shader)
            tex(9, "COMPAT_backdrop_from_Result_001_01", backdrop)
            plate_name = f"MONSTER_MSG_NAME_2_{boss:05}_01"
            tex(10, plate_name, nameplate(boss, self.font))
            # Preserve available result pixels under their actual original name.
            result = self.art.objects[241].read().image.convert("RGBA")
            tex(11, "btl_tex_back_GiganticRaidBoss_Result_001_01", result)
            exported = {logical: 2, plate_name: 10, "btl_tex_back_GiganticRaidBoss_Result_001_01": 11}
        index = self.template("AssetBundle")
        preload = [pointer(r[0]) for r in rows]
        index.update(m_Name=logical, m_PreloadTable=preload,
                     m_Container=[(name.lower(), dict(preloadIndex=0, preloadSize=len(preload), asset=pointer(pid)))
                                  for name, pid in sorted(exported.items())],
                     m_MainAsset=dict(preloadIndex=0, preloadSize=0, asset=pointer()),
                     m_ScriptCompatibility=[], m_ClassCompatibility=[])
        add(1, "AssetBundle", index)
        internal = "CustomAssetBundle-" + hashlib.md5((logical + ":compat-v1").encode()).hexdigest()
        data = pack({internal: serialize(rows, [])}, self.pc_template.read_bytes())
        proof = dict(origin="compat_generated", restored_original_model=False, logical_name=logical,
                     sha256=sha(data), exports=exported, textures=pixels, source_sha256=ART_SHA,
                     shared_art_path_ids=[241], shared_art_source_size=[512, 512],
                     objects=[dict(path_id=pid, class_id=cls, sha256=sha(raw),
                                   origin="orig_ps3" if pid == 11 else "compat_generated")
                              for pid, _, cls, _, raw in rows])
        return data, proof


def verify_media(path: Path, proof: dict) -> dict:
    if sha(path.read_bytes()) != proof["sha256"]:
        raise ValueError("media bundle SHA differs")
    sf, = load(path, 7).files.values()
    expected = {r["path_id"]: r for r in proof["objects"]}
    if set(sf.objects) != expected.keys():
        raise ValueError("media object inventory differs")
    counts = Counter()
    for pid, obj in sf.objects.items():
        value = read_tree(obj)[0]
        counts[obj.type.name] += 1
        if sha(obj.get_raw_data()) != expected[pid]["sha256"]:
            raise ValueError("media object hash differs")
        for ref in ptrs(value):
            if ref["m_FileID"] or ref["m_PathID"] and ref["m_PathID"] not in sf.objects:
                raise ValueError("media has an unresolved PPtr")
        if obj.type.name == "Texture2D":
            image = obj.read().image.convert("RGBA")
            tex = proof["textures"][str(pid)] if str(pid) in proof["textures"] else proof["textures"][pid]
            if image.getbbox() is None or sha(image.tobytes()) != tex["pixel_sha256"] or list(image.size) != tex["size"]:
                raise ValueError("media texture is empty or pixels differ")
            if pid == (9 if proof["logical_name"].startswith("eff_") else 2) and image.size != (1280, 720):
                raise ValueError("compat backdrop must be a full 1280x720 image")
        elif obj.type.name == "Shader":
            if any(token not in value["m_Script"] for token in (
                    "SetTexture [_MainTex]", "ZWrite Off", "Cull Off", "Lighting Off", "Blend SrcAlpha OneMinusSrcAlpha")) or any(
                    token in value["m_Script"] for token in ("sce_", "Program", "CGPROGRAM")):
                raise ValueError("media shader is not PC fixed-function")
    index = read_tree(sf.objects[1])[0]
    actual = {n: e["asset"]["m_PathID"] for n, e in index["m_Container"]}
    if actual != {n.lower(): pid for n, pid in proof["exports"].items()}:
        raise ValueError("requested container exports missing")
    if proof["logical_name"].startswith("eff_"):
        if counts["MeshRenderer"] != 1 or counts["Mesh"] != 1:
            raise ValueError("battle background has no visible geometry")
        mesh = read_tree(sf.objects[6])[0]
        if mesh["m_VertexData"]["m_VertexCount"] != 4 or len(mesh["m_IndexBuffer"]) != 12:
            raise ValueError("battle background is an empty shell")
        if not read_tree(sf.objects[5])[0]["m_Enabled"] or not read_tree(sf.objects[2])[0]["m_IsActive"]:
            raise ValueError("battle background renderer is disabled")
        if (read_tree(sf.objects[4])[0]["m_Mesh"] != pointer(6)
                or read_tree(sf.objects[5])[0]["m_Materials"] != [pointer(7)]
                or read_tree(sf.objects[7])[0]["m_Shader"] != pointer(8)
                or read_tree(sf.objects[7])[0]["m_SavedProperties"]["m_TexEnvs"][0][1]["m_Texture"] != pointer(9)):
            raise ValueError("battle visible geometry/material/texture chain is broken")
    return dict(objects=len(sf.objects), types=dict(counts), nonempty_pixels=True, pptrs_resolved=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    build = sub.add_parser("build")
    for name in ("ps3-art", "pc-template", "pc-global", "font", "out"):
        build.add_argument("--" + name, type=Path, required=True)
    check = sub.add_parser("verify")
    check.add_argument("--directory", type=Path, required=True)
    args = p.parse_args()
    if args.command == "verify":
        report = json.loads((args.directory / "manifest.json").read_bytes())
        for rel, proof in report["bundles"].items():
            if (args.directory / rel).resolve().parent.parent != args.directory.resolve():
                raise ValueError("unsafe manifest output path")
            verify_media(args.directory / rel, proof)
    else:
        isolated_output(args.out, [args.ps3_art, args.pc_template, args.pc_global, args.font])
        builder = MediaBuilder(args.ps3_art, args.pc_template, args.pc_global, args.font)
        report = dict(schema="gigantic-compat-media-v1", engine_verified=False, bundles={},
                      audio={"mm_16": "audio_fallback", "mm_17": "audio_fallback"},
                      inputs={k: dict(name=v.name, sha256=sha(v.read_bytes())) for k, v in vars(args).items()
                              if isinstance(v, Path) and v != args.out})
        args.out.mkdir(parents=True)
        for (mode, boss), rel in TARGETS.items():
            data, proof = builder.build(mode, boss)
            path = args.out / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            proof["verification"] = verify_media(path, proof)
            report["bundles"][rel] = proof
        (args.out / "manifest.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf8")
    print(json.dumps({rel: p["verification"] for rel, p in report["bundles"].items()}, ensure_ascii=False))


if __name__ == "__main__":
    main()
