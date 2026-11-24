"""Convert the archived ghost-lottery scene and prefabs for the local PC client."""
from __future__ import annotations

import argparse
from collections import defaultdict
from copy import copy, deepcopy
from pathlib import Path
import struct

from tools.port_building_bundle import read_tree
from tools.port_ps3_battle_scene import (
    GLOBAL_KEY, managed_schema, mesh_buffers, native_global_indices,
    native_managed_schemas, owner_script, ptrs, qualified, read_layout,
)
from tools.port_ps3_quest_scene import load, node, pack, read_managed, script_key, serialize, sha


SOURCES = {
    "05b174548f97aa098bd8659482d2b2db": "69a828079b55b73796234946953606a8db064bf0fe7024c88d2745aad574389c",
    "4e70b111df605cff46bdd3d6f775c150": "ff84e64026aa4356467a12f984ffddc89dad3625841b2e9faef6dc34f7a56942",
}
PS3_FONT = "customassetbundle-db42fdbc951a99140bc2753a0415c848"
PS3_SHADER = "customassetbundle-93d24dff681cc6d47bffb82416c85b83"
PS3_PRIZE_GUIDE = {"LotIndivisualBase", "LotListWindowBase", "LotListWindowPageIndivisual", "LotListWindowPages"}
POST_PROCESS = {"GlowCompose", "GlowEffectDownsample", "GlowConeTap", "MotionBlur"}
STRUCTURED_MENUS = {"onikuji", "onikujiMaster"}


def encode(value, schema) -> bytes:
    from UnityPy.helpers.TypeTreeHelper import write_typetree
    from UnityPy.streams import EndianBinaryWriter

    return write_typetree(value, schema, EndianBinaryWriter(endian="<")).bytes


def component_script(file, obj, sources) -> tuple | None:
    file_id, path_id = struct.unpack_from(">ii", obj.get_raw_data(), 12)
    if not path_id:
        return None
    owner = sources[file.externals[file_id - 1].name.casefold()] if file_id else file
    return script_key(owner_script(owner, path_id))


class LotteryScenePort:
    def __init__(self, args: argparse.Namespace) -> None:
        import UnityPy

        self.template = args.pc_quest.read_bytes()
        template = load(args.pc_quest, 7).files
        self.ps_global, = load(args.ps3_scene_dir / (GLOBAL_KEY + ".unity3d"), 10).files.values()
        pc_global, = load(args.pc_global, 7).files.values()
        self.ps_global_name = self.ps_global.name.casefold()
        pc_quest = template["BuildPlayer-quest"]
        self.head = pc_quest.objects[242].get_typetree_nodes()
        self.global_link = next(e for e in pc_quest.externals if e.name == pc_global.name.casefold())
        self.default_link = pc_global.externals[0]
        self.external_ids = {self.ps_global_name: native_global_indices(self.ps_global, pc_global),
                             PS3_FONT: {246: 64}, PS3_SHADER: {327: 110, 330: 110}}
        self.from_layout = read_layout(args.ps3_layout)
        self.to_layout = read_layout(args.pc_layout)
        native_files = [*template.values(), pc_global]
        self.native = native_managed_schemas(native_files, self.to_layout)
        self.builtin = {obj.class_id: obj.get_typetree_nodes()
                        for file in native_files for obj in file.objects.values()
                        if obj.type.name != "MonoBehaviour" and getattr(obj.serialized_type, "nodes", None)}
        self.scripts, self.shaders = {}, {}
        for obj in [*UnityPy.load(args.pc_app.read_bytes()).objects, *pc_global.objects.values()]:
            if obj.type.name == "MonoScript":
                value = read_tree(obj)[0]
                self.scripts[script_key(value)] = value
            elif obj.type.name == "Shader":
                value = read_tree(obj)[0]
                self.shaders[value["m_Name"]] = value

    def managed(self, obj, name: str) -> tuple:
        source, dest = self.from_layout[name], self.to_layout[name]
        native = self.native.get(name)
        if native and source == dest:
            schema = native
        elif native and name == "SpriteText":
            i = next(i for i, field in enumerate(native) if field.m_Level == 1 and field.m_Name == "isClone")
            schema = native[:i] + [node(native[i], m_Name="endlineWhiteSpace")] + native[i:]
        else:
            schema = managed_schema(self.head, source, self.from_layout)
        value = read_managed(obj, schema)
        if name == "SpriteText" and source != dest:
            del value["endlineWhiteSpace"]
        elif name == "onikujiMaster" and source != dest:
            value["booster_btn_g"] = {"m_FileID": 0, "m_PathID": 0}
        elif source != dest:
            raise ValueError(f"unexpected PC component layout: {name}")
        return value, native or managed_schema(self.head, dest, self.to_layout, pc=name in STRUCTURED_MENUS)

    def native_object(self, obj, dropped: set[int]) -> tuple:
        from PIL import Image

        kind = obj.type.name
        value = read_tree(obj)[0]
        schema = self.builtin.get(obj.class_id) or obj.get_typetree_nodes()
        if kind == "Mesh" and value["m_VertexData"]["m_VertexCount"]:
            mesh_buffers(value)
        elif kind == "MonoScript":
            value = deepcopy(self.scripts[script_key(value)])
        elif kind == "Texture2D":
            pixels = obj.read().image.convert("RGBA").transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
            value.update(m_TextureFormat=4, m_MipMap=False, m_CompleteImageSize=len(pixels))
            value["image data"] = pixels
        elif kind == "Shader":
            name = value["m_Name"]
            # These console-only post-processing programs have no PC shader in the reference.
            if name in POST_PROCESS and name not in self.shaders:
                name = "Sprite Vertex Colored, Fast"
            value = deepcopy(self.shaders[name])
        elif kind == "GameObject":
            value["m_Component"] = [component for component in value["m_Component"] if not any(
                not ref["m_FileID"] and ref["m_PathID"] in dropped for ref in ptrs(component))]
        return value, schema

    def convert(self, source: Path, *, expected_sha: str | None = None) -> bytes:
        import UnityPy

        if sha(source.read_bytes()) != (expected_sha or SOURCES[source.stem]):
            raise ValueError(f"unexpected original source checksum: {source.name}")
        files = dict(load(source, 10).files)
        files.update(getattr(self, "extra_sources", {}))
        sources = {file.name.casefold(): file for file in files.values()}
        sources[self.ps_global_name] = self.ps_global
        dropped, bindings = defaultdict(set), {}
        for file in files.values():
            name = file.name.casefold()
            for obj in file.objects.values():
                if obj.type.name == "MonoScript" and qualified(script_key(read_tree(obj)[0])) in PS3_PRIZE_GUIDE:
                    dropped[name].add(obj.path_id)
                if obj.type.name == "MonoBehaviour":
                    key = component_script(file, obj, sources)
                    if key is None or qualified(key) in PS3_PRIZE_GUIDE:
                        dropped[name].add(obj.path_id)
                    else:
                        bindings[name, obj.path_id] = key

        built, layout = {}, {}
        for file in files.values():
            name = file.name.casefold()
            references = [entry.name.casefold() for entry in file.externals]
            links = [copy(self.global_link if ref in self.external_ids else self.default_link
                          if ref == "unity default resources" else entry)
                     for ref, entry in zip(references, file.externals)]
            aliases = getattr(self, "serialized_aliases", {})
            for ref, link in zip(references, links):
                if ref in aliases:
                    link.path = aliases[ref].casefold()
            used, objects, asset = {}, [], None
            for obj in file.objects.values():
                if obj.path_id in dropped[name]:
                    continue
                kind, type_id = obj.type.name, obj.class_id
                try:
                    if kind == "MonoBehaviour":
                        key = bindings[name, obj.path_id]
                        type_id = used.setdefault(key, -1 - len(used))
                        value, schema = self.managed(obj, qualified(key))
                    else:
                        value, schema = self.native_object(obj, dropped[name])
                    for ref in ptrs(value):
                        file_id, path_id = ref["m_FileID"], ref["m_PathID"]
                        target = references[file_id - 1] if file_id else name
                        if path_id in dropped[target]:
                            ref.update(m_FileID=0, m_PathID=0)
                        elif path_id and target in self.external_ids:
                            ref["m_PathID"] = self.external_ids[target][path_id]
                    if kind == "AssetBundle":
                        asset = len(objects), obj.path_id, type_id, value, schema
                        value["m_ClassCompatibility"] = []
                    objects.append((obj.path_id, type_id, obj.class_id, schema, encode(value, schema)))
                except (KeyError, ValueError, IndexError) as exc:
                    raise ValueError(f"{file.name} object {obj.path_id} ({kind}): {exc}") from exc
            if asset:
                index, path_id, type_id, value, schema = asset
                value["m_ScriptCompatibility"] = [
                    dict(assemblyName=a, nameSpace=n, className=c, hash=self.scripts[a, n, c]["m_PropertiesHash"])
                    for a, n, c in sorted(used)]
                objects[index] = (path_id, type_id, type_id, schema, encode(value, schema))
            exported_name = aliases.get(name, file.name)
            built[exported_name] = serialize(objects, links)
            layout[exported_name] = {obj[0]: (obj[2], sha(obj[4])) for obj in objects}

        result = pack(built, self.template)
        checked, = UnityPy.load(result).files.values()
        for file in checked.files.values():
            actual = {obj.path_id: (obj.class_id, sha(obj.get_raw_data())) for obj in file.objects.values()}
            if file.header.endian != "<" or file.target_platform != 7 or actual != layout[file.name]:
                raise ValueError(f"PC export differs from conversion: {file.name}")
        return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("ps3-scene-dir", "ps3-layout", "pc-layout", "pc-quest", "pc-global", "pc-app", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    converter = LotteryScenePort(args)
    args.out.mkdir(parents=True, exist_ok=True)
    for name in SOURCES:
        path = Path(name + ".unity3d")
        data = converter.convert(args.ps3_scene_dir / path)
        with (args.out / path).open("xb") as output:
            output.write(data)
        print(path, sha(data))


if __name__ == "__main__":
    main()
