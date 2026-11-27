"""Port the archived native VS selection scene/prefabs for the local PC client."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from tools.port_building_bundle import read_tree
from tools.port_ps3_battle_scene import managed_schema
from tools.port_ps3_battle_dependencies import DEPENDENCIES, texture_payload
from tools.port_ps3_lottery_scene import LotteryScenePort, PS3_FONT, PS3_SHADER
from tools.port_ps3_quest_scene import load, read_managed, sha
from tools.p0_scene_repair import native_shaders, pc_shader, pc_managed_nodes, pc_rect_values, repair_particle

SOURCES = {
    "2d9a23a188c8a61f9e5e323fc8fadd0b": "25e7d463f9e7615097fa1092322337abfc4859b2f8299f66885cf98ab5e1602a",
    "3b8246799b20352170b461896903895d": "3fb268cb8fbffdebcaa56297ad7324533ca97896f9de147bf255ae20f86de249",
}


class VsSettingPort(LotteryScenePort):
    def __init__(self, args):
        super().__init__(args)
        self.shaders.update(native_shaders(getattr(args, "pc_shader_bundle", [])))
        # VS uses more of the archived UI atlases than the lottery menu. Embed
        # their converted objects so selecting a rival cannot wait on PS3 URLs.
        self.extra_sources = {}
        for key, _, checksum in DEPENDENCIES[:2]:
            path = args.ps3_scene_dir / (key + ".unity3d")
            if sha(path.read_bytes()) != checksum:
                raise ValueError("unexpected original VS dependency")
            self.extra_sources.update(load(path, 10).files)
        self.external_ids.pop(PS3_FONT)
        self.external_ids.pop(PS3_SHADER)
        self.serialized_aliases = {name.casefold(): "CustomAssetBundle-" + hashlib.md5(
            ("normal-vs-ui:" + name.casefold()).encode()).hexdigest() for name in self.extra_sources}
        pc, = load(args.pc_global, 7).files.values()
        for obj in self.ps_global.objects.values():
            if obj.type.name == "Mesh":
                name = read_tree(obj)[0]["m_Name"]
                matches = [o.path_id for o in pc.objects.values()
                           if o.type.name == "Mesh" and read_tree(o)[0]["m_Name"] == name]
                if len(matches) == 1:
                    self.external_ids[self.ps_global_name][obj.path_id] = matches[0]

    def native_object(self, obj, dropped):
        if (obj.type.name == "TextMesh" and obj.assets_file.name == "BuildPlayer-vsSetting"
                and obj.path_id == 567):
            value, schema = super().native_object(obj, dropped)
            value["m_Text"] = "暂无邻国对手"
            return value, schema
        if (obj.type.name == "Transform" and obj.assets_file.name == "BuildPlayer-vsSetting"
                and obj.path_id == 274):
            value, schema = super().native_object(obj, dropped)
            owner = read_tree(obj.assets_file.objects[value["m_GameObject"]["m_PathID"]])[0]
            if owner["m_Name"] != "recordText":
                raise ValueError("unexpected original personal-record value transform")
            # PC setSelfRecord writes a short win count, while the PS3 layout
            # reserves a longer right-anchored record beside the points label.
            value["m_LocalPosition"]["x"] = 150.0
            return value, schema
        if obj.type.name == "Texture2D":
            value = read_tree(obj)[0]
            if value["m_TextureFormat"] in (3, 7, 10, 12):
                texture_payload(value)
                return value, self.builtin[obj.class_id]
        if obj.type.name == "Shader":
            return pc_shader(obj, self.shaders), self.builtin[obj.class_id]
        if obj.type.name == "ParticleSystem":
            return repair_particle(obj, obj), self.builtin.get(obj.class_id) or obj.get_typetree_nodes()
        return super().native_object(obj, dropped)

    def managed(self, obj, name):
        if (name == "SpriteText" and obj.assets_file.name == "BuildPlayer-vsSetting"
                and obj.path_id in (597, 609)):
            value, schema = super().managed(obj, name)
            # Empty matching never calls StatusSprites.setAll. Replace the
            # archived editor examples, which otherwise show 1234567890 points.
            value["text"] = ""
            return value, schema
        if name not in ("AsyncLoadSprite", "decisiveBattleSituation", "vsSetting"):
            value, schema = super().managed(obj, name)
            if name not in self.native:
                schema = managed_schema(self.head, self.to_layout[name], self.to_layout, pc=True)
            pc_rect_values(value, schema)
            return value, pc_managed_nodes(schema)
        value = read_managed(obj, managed_schema(self.head, self.from_layout[name], self.from_layout))
        if name == "AsyncLoadSprite":
            value.update(fileName_="", size_=dict(x=0, y=0), camera_=dict(m_FileID=0, m_PathID=0),
                         color_=dict(r=1, g=1, b=1, a=1), isValid_=True, material_=dict(m_FileID=0, m_PathID=0))
        elif name == "decisiveBattleSituation":
            del value["battleFieldId_"]
        # PC Unity expects its native Vector3f type tree for panelPosition_.
        # A generic PS3 Vector3 silently becomes zero at runtime, placing the
        # country panel and its reparented reward controls over both decks.
        schema = managed_schema(self.head, self.to_layout[name], self.to_layout, pc=True)
        pc_rect_values(value, schema)
        return value, pc_managed_nodes(schema)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("ps3-scene-dir", "ps3-layout", "pc-layout", "pc-quest", "pc-global", "pc-app", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--only", choices=("all", "scene", "prefabs"), default="all")
    parser.add_argument("--pc-shader-bundle", type=Path, action="append", default=[],
                        help="original PC shader donor bundle; unknown shader names fail closed")
    args = parser.parse_args()
    converter = VsSettingPort(args)
    args.out.mkdir(parents=True, exist_ok=True)
    proof = {}
    for key, expected in SOURCES.items():
        is_scene = key == next(iter(SOURCES))
        if args.only != "all" and (args.only == "scene") != is_scene:
            continue
        if not is_scene:
            # The selected scene already owns the shared UI dependencies.
            converter.extra_sources = {}
        data = converter.convert(args.ps3_scene_dir / (key + ".unity3d"), expected_sha=expected)
        with (args.out / (key + ".unity3d")).open("xb") as stream:
            stream.write(data)
        proof[key] = dict(source_sha256=expected, sha256=sha(data))
    (args.out / "manifest.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf8")
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
