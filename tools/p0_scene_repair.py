"""Narrow, offline repairs for the six already migrated P0 scene bundles.

Keep the installed-compatible PC graph and raw managed values. Only packed
particle colours, managed type metadata and the three misbound shaders change.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
from pathlib import Path

from tools.port_building_bundle import read_tree
from tools.port_ps3_quest_scene import load, node, pack, serialize

SOURCES = {
    "2d9a23a188c8a61f9e5e323fc8fadd0b": ("BuildPlayer-vsSetting", "25e7d463f9e7615097fa1092322337abfc4859b2f8299f66885cf98ab5e1602a"),
    "3b8246799b20352170b461896903895d": ("vsSettingAssets", "3fb268cb8fbffdebcaa56297ad7324533ca97896f9de147bf255ae20f86de249"),
    "b4fb0f45bb4c91e903be8b9b20b7fb86": ("mypageAssets", "4bbbe29f692f9b5d2c305818af089e1edada280132428361a2bb2bb8cae8429b"),
    "cff3aca0d88fc63a9175ac98135b3145": ("BuildPlayer-raidBoss", "696e724e59197c6917286d389903dbcc715d90bff597c4ba296574b65073a3c3"),
    "245bc99adcc4c32b4204625f33ba9487": ("raidBossAssets", "178b8e3fe9d91207c83513a7d50e5efbcd2feb37e5c9e979a0ccb52fc23afabc"),
    "05b174548f97aa098bd8659482d2b2db": ("BuildPlayer-onikuji", "69a828079b55b73796234946953606a8db064bf0fe7024c88d2745aad574389c"),
}
NATIVE_TYPES = {"Color": "ColorRGBA", "Vector2": "Vector2f", "Vector3": "Vector3f", "Rect": "Rectf"}
NATIVE_SIGNATURES = {"ColorRGBA": (0x200800, 1), "Vector2f": (0x200800, 1),
                     "Vector3f": (0x200800, 1), "Rectf": (0x800, 2)}


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def pc_managed_nodes(nodes: list) -> list:
    """Use PC names, flags and versions, including Rectf width/height members."""
    result = []
    rect_level = None
    for entry in nodes:
        if rect_level is not None and entry.m_Level <= rect_level:
            rect_level = None
        typ, name = NATIVE_TYPES.get(entry.m_Type, entry.m_Type), entry.m_Name
        if entry.m_Type in ("Rect", "Rectf"):
            rect_level = entry.m_Level
        elif rect_level is not None and entry.m_Level == rect_level + 1:
            name = {"w": "width", "h": "height"}.get(name, name)
        flags, version = NATIVE_SIGNATURES.get(typ, (entry.m_MetaFlag, entry.m_Version))
        result.append(node(entry, m_Type=typ, m_Name=name, m_MetaFlag=flags, m_Version=version))
    return result


def pc_rect_values(value, nodes):
    """Match emitted Rectf members when a converter reserializes managed data."""
    for _, current in typed_values(nodes, value, lambda entry, kids: entry.m_Type in ("Rect", "Rectf")):
        if set(current) == {"x", "y", "w", "h"}:
            current["width"], current["height"] = current.pop("w"), current.pop("h")


def typed_values(nodes, value, predicate):
    """Walk schema/value pairs, retaining array indices and nested field names."""
    def children(index):
        level = nodes[index].m_Level
        return [i for i in range(index + 1, end[index]) if nodes[i].m_Level == level + 1]

    end = []
    for i, entry in enumerate(nodes):
        end.append(next((j for j in range(i + 1, len(nodes)) if nodes[j].m_Level <= entry.m_Level), len(nodes)))

    def walk(index, current, path):
        entry, kids = nodes[index], children(index)
        if predicate(entry, [nodes[i] for i in kids]):
            yield path, current
        elif entry.m_Type == "Array":
            if len(kids) != 2 or nodes[kids[0]].m_Name != "size":
                raise ValueError("unverified particle array schema")
            for i, child in enumerate(current):
                yield from walk(kids[1], child, path + (i,))
        elif len(kids) == 1 and nodes[kids[0]].m_Type == "Array":
            yield from walk(kids[0], current, path)
        elif kids:
            for child in kids:
                key = nodes[child].m_Name
                yield from walk(child, current[key], path + (key,))

    yield from walk(0, value, ())


def packed_colour_paths(nodes, value):
    """Select packed engine Color32, excluding 16-byte float ColorRGBA."""
    def packed(entry, kids):
        return (entry.m_Type in ("ColorRGBA", "ColorRGBA32") and entry.m_ByteSize == 4
                and len(kids) == 1 and kids[0].m_Type == "UInt32" and kids[0].m_Name == "rgba")

    for path, current in typed_values(nodes, value, packed):
        yield path + ("rgba",), current["rgba"]


def repair_particle(source, target):
    original = dict(packed_colour_paths(source.get_typetree_nodes(), read_tree(source)[0]))
    value = read_tree(target)[0]
    current = dict(packed_colour_paths(target.get_typetree_nodes(), value))
    if original.keys() != current.keys():
        raise ValueError("particle colour inventory differs")
    for path, colour in original.items():
        converted = int.from_bytes(colour.to_bytes(4, "big"), "little")
        if current[path] not in (colour, converted):
            raise ValueError(f"unrecognized preimage particle colour: {path}")
        parent = value
        for key in path[:-1]:
            parent = parent[key]
        parent[path[-1]] = converted
    return value


def native_shaders(paths: list[Path]) -> dict:
    shaders = {}
    for path in paths:
        for sf in load(path, 7).files.values():
            for obj in sf.objects.values():
                if obj.type.name == "Shader":
                    value = read_tree(obj)[0]
                    if any(marker in value["m_Script"] for marker in ("sce_vp_rsx", "sce_fp_rsx")):
                        raise ValueError("shader donor contains PS3 RSX bytecode")
                    shaders.setdefault(value["m_Name"], value)
    return shaders


def pc_shader(obj, shaders: dict) -> dict:
    source = read_tree(obj)[0]
    name = source["m_Name"]
    if name == "Transparent Constant":
        from tools.port_ps3_battle_dependencies import shader_value
        return shader_value(obj, source, {})
    if name not in shaders:
        raise ValueError(f"no verified native PC shader for {name!r} (pid={obj.path_id})")
    return deepcopy(shaders[name])


def rebuild(before: Path, source: Path, shader_dependency: Path, donors: list[Path]) -> bytes:
    from UnityPy.helpers.TypeTreeHelper import write_typetree
    from UnityPy.streams import EndianBinaryWriter

    key = source.stem
    if key not in SOURCES or digest(source.read_bytes()) != SOURCES[key][1]:
        raise ValueError(f"unverified PS3 source {source.name}")
    pc, ps = load(before, 7), load(source, 10)
    shaders = native_shaders(donors)
    dependency, = load(shader_dependency, 10).files.values()
    alias = "CustomAssetBundle-" + hashlib.md5(("normal-vs-ui:" + dependency.name.casefold()).encode()).hexdigest()
    built = {}
    for name, sf in pc.files.items():
        original = ps.files.get(name)
        records = []
        for obj in sf.objects.values():
            nodes, raw = obj.get_typetree_nodes(), obj.get_raw_data()
            if obj.type.name == "MonoBehaviour":
                nodes = pc_managed_nodes(nodes)
            elif obj.type.name == "ParticleSystem":
                if original is None or obj.path_id not in original.objects:
                    raise ValueError("missing original particle")
                value = repair_particle(original.objects[obj.path_id], obj)
                raw = write_typetree(value, nodes, EndianBinaryWriter(endian="<")).bytes
            elif obj.type.name == "Shader":
                if key != next(iter(SOURCES)) or name != alias:
                    raise ValueError(f"unmapped shader file {name}")
                value = pc_shader(dependency.objects[obj.path_id], shaders)
                raw = write_typetree(value, nodes, EndianBinaryWriter(endian="<")).bytes
            records.append((obj.path_id, obj.type_id, obj.class_id, nodes, raw))
        built[name] = serialize(records, sf.externals)
    return pack(built, before.read_bytes())
