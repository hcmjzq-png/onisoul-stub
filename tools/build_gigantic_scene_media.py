"""Build generated giant menu textures and safe empty battle prefabs offline.

Menu _01 assets are Texture2D (AsyncLoadSprite.load<Texture2D>), battle
assets are empty GameObject prefabs plus nameplate and Result textures. No original
giant model is claimed; shared PS3 scenery is reused with COMPAT labels.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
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


def export_preloads(trees, exported):
    """Give each export its own local dependency closure, including cycles."""
    preload, container = [], []
    for name, pid in sorted(exported.items()):
        closure, pending = set(), [pid]
        while pending:
            current = pending.pop()
            if current in closure:
                continue
            if current not in trees:
                raise ValueError("media export has an unresolved PPtr")
            closure.add(current)
            for ref in ptrs(trees[current]):
                if ref["m_FileID"]:
                    raise ValueError("media export has an external PPtr")
                if ref["m_PathID"]:
                    pending.append(ref["m_PathID"])
        container.append((name.lower(), dict(preloadIndex=len(preload), preloadSize=len(closure), asset=pointer(pid))))
        preload.extend(pointer(dep) for dep in sorted(closure))
    return preload, container


def verify_structure(trees, kinds, logical, exported):
    """Check loader-facing exports independently of the byte/hash proof."""
    index = trees[1]
    preload, container = export_preloads(trees, exported)
    if (index["m_Name"] != logical or index["m_PreloadTable"] != preload
            or index["m_Container"] != container):
        raise ValueError("media export preload closures differ")
    if logical.startswith("eff_"):
        boss = next((boss for boss in BOSSES if request_name("battle", boss) == logical), None)
        if boss is None:
            raise ValueError("unexpected battle logical name")
        expected = {logical: 2, f"MONSTER_MSG_NAME_2_{boss:05}_01": 10,
                    "btl_tex_back_GiganticRaidBoss_Result_001_01": 11}
        if exported != expected:
            raise ValueError("battle nameplate/Result exports differ")
        if kinds != {1: "AssetBundle", 2: "GameObject", 3: "Transform", 10: "Texture2D", 11: "Texture2D"}:
            raise ValueError("battle must contain only an empty root and two textures; rendering objects forbidden")
        go, transform = trees[2], trees[3]
        if (go["m_Name"] != logical or not go["m_IsActive"]
                or go["m_Component"] != [dict(first=4, second=pointer(3))]
                or transform["m_GameObject"] != pointer(2) or transform["m_Children"]
                or transform["m_Father"] != pointer()
                or transform["m_LocalPosition"] != dict(x=0., y=0., z=-1000.)
                or transform["m_LocalRotation"] != dict(x=0., y=0., z=0., w=1.)
                or transform["m_LocalScale"] != dict(x=1., y=1., z=1.)):
            raise ValueError("battle background is not a valid empty GO+Transform root")
        for pid, size in ((10, (1024, 1024)), (11, (512, 512))):
            texture = trees[pid]
            if (texture["m_Name"] != next(name for name, target in expected.items() if target == pid)
                    or (texture["m_Width"], texture["m_Height"]) != size
                    or texture["m_TextureFormat"] != 4 or texture["m_MipMap"]
                    or texture["m_CompleteImageSize"] != size[0] * size[1] * 4
                    or len(texture["image data"]) != size[0] * size[1] * 4):
                raise ValueError("battle nameplate/Result RGBA32 texture differs")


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
                if obj.type.name in {"AssetBundle", "GameObject", "Transform", "Texture2D"}:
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
        rows, pixels, trees = [], {}, {}

        def add(pid, kind, value):
            donor = self.templates[kind]
            nodes = donor.get_typetree_nodes()
            rows.append((pid, donor.class_id, donor.class_id, nodes, encode(value, nodes)))
            trees[pid] = value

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
                      m_Component=[dict(first=4, second=pointer(3))])
            add(2, "GameObject", go)
            transform = self.template("Transform")
            # Wave 3's instantiated background was an empty GO+Transform root.
            transform.update(m_GameObject=pointer(2), m_LocalPosition=dict(x=0., y=0., z=-1000.),
                             m_LocalRotation=dict(x=0., y=0., z=0., w=1.),
                             m_LocalScale=dict(x=1., y=1., z=1.), m_Children=[], m_Father=pointer())
            add(3, "Transform", transform)
            plate_name = f"MONSTER_MSG_NAME_2_{boss:05}_01"
            tex(10, plate_name, nameplate(boss, self.font))
            # Preserve available result pixels under their actual original name.
            result = self.art.objects[241].read().image.convert("RGBA")
            tex(11, "btl_tex_back_GiganticRaidBoss_Result_001_01", result)
            exported = {logical: 2, plate_name: 10, "btl_tex_back_GiganticRaidBoss_Result_001_01": 11}
        index = self.template("AssetBundle")
        preload, container = export_preloads(trees, exported)
        index.update(m_Name=logical, m_PreloadTable=preload,
                     m_Container=container,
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
    trees, kinds = {}, {}
    for pid, obj in sf.objects.items():
        value = read_tree(obj)[0]
        counts[obj.type.name] += 1
        trees[pid], kinds[pid] = value, obj.type.name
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
            if value["m_Name"] != tex["name"]:
                raise ValueError("media texture name differs")
            if not proof["logical_name"].startswith("eff_") and image.size != (1280, 720):
                raise ValueError("compat backdrop must be a full 1280x720 image")
    index = read_tree(sf.objects[1])[0]
    actual = {n: e["asset"]["m_PathID"] for n, e in index["m_Container"]}
    if actual != {n.lower(): pid for n, pid in proof["exports"].items()}:
        raise ValueError("requested container exports missing")
    if hashlib.md5(proof["logical_name"].encode("utf-16-le")).hexdigest() != path.stem:
        raise ValueError("logical request hash differs")
    verify_structure(trees, kinds, proof["logical_name"], proof["exports"])
    return dict(objects=len(sf.objects), types=dict(counts), nonempty_pixels=True,
                pptrs_resolved=True, export_preloads_exact=True)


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
