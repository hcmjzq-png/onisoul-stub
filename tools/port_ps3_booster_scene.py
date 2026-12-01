"""Transcode the locally supplied booster scene and its prefabs for PC UnityWeb."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from copy import copy
import hashlib
import json
from pathlib import Path

from tools.audit_p0_migrated_scenes import managed_signature_issues
from tools.p0_scene_repair import pc_managed_nodes, pc_rect_values, pc_shader, repair_particle
from tools.port_building_bundle import read_tree
from tools.port_ps3_battle_dependencies import (
    BUILTIN, read_source, select_nodes, texture_payload, visit_references,
)
from tools.port_ps3_battle_scene import managed_schema, qualified
from tools.port_ps3_lottery_scene import LotteryScenePort, PS3_FONT, PS3_SHADER, POST_PROCESS, component_script
from tools.port_ps3_quest_scene import load, read_managed, script_key, sha


SCENE = "99ecf87ec471b94103b1db9e256eb5ad"
PREFABS = "19d6e77ab3d1da9265329d94e7c163b3"
SOURCES = {
    SCENE: "57a729d68973e9f9ca99c5282f0cba4aa3270824e91e94e14c35ef61698cb5da",
    PREFABS: "179d7c4bf94c88defc97e2d9f2cd778e4becde1be00c4cba21858f4f7669e764",
}
MAIN = "BuildPlayer-boosterPack"
REQUIRED_PREFABS = {"boosterobject", "boosterpackimage", "specicon", "boosterresultitemobject"}


class BoosterScenePort(LotteryScenePort):
    ignored_scripts = frozenset({"BoosterListIndivisualBase", "BoosterListLimitIcon", "BoosterListWindowBase",
                                 "BoosterPackSkillItem", "BoosterPackSkillWindow"})
    # These scripts exist in the PC app but lack a MonoScript row in its shared
    # global bundle. Rebind their references to the PC app's script metadata.
    local_global_scripts = frozenset({127, 129, 139})

    def __init__(self, args: argparse.Namespace):
        super().__init__(args)
        self.dependencies, _ = read_source(args.ps3_scene_dir)
        del self.external_ids[PS3_FONT]
        del self.external_ids[PS3_SHADER]

    def managed(self, obj, name: str):
        if name == "AsyncLoadSprite" and self.from_layout[name] != self.to_layout[name]:
            value = read_managed(obj, managed_schema(self.head, self.from_layout[name], self.from_layout))
            null = {"m_FileID": 0, "m_PathID": 0}
            value.update(fileName_="", size_={"x": 0, "y": 0}, camera_=dict(null),
                         color_={"r": 1, "g": 1, "b": 1, "a": 1}, isValid_=True, material_=dict(null))
            if value.keys() - {"m_GameObject", "m_Enabled", "m_Script", "m_Name"} != dict(self.to_layout[name]).keys():
                raise ValueError("unexpected PC AsyncLoadSprite layout")
            schema = managed_schema(self.head, self.to_layout[name], self.to_layout, pc=True)
        else:
            value, schema = super().managed(obj, name)
        pc_rect_values(value, schema)
        return value, pc_managed_nodes(schema)

    def native_object(self, obj, dropped):
        if obj.type.name == "Texture2D":
            value = read_tree(obj)[0]
            texture_payload(value)
            return value, self.builtin[obj.class_id]
        if obj.type.name == "Shader" and read_tree(obj)[0]["m_Name"] not in POST_PROCESS:
            return pc_shader(obj, self.shaders), self.builtin[obj.class_id]
        if obj.type.name == "ParticleSystem":
            return repair_particle(obj, obj), self.builtin.get(obj.class_id) or obj.get_typetree_nodes()
        return super().native_object(obj, dropped)

    def build(self, source: Path) -> bytes:
        roots = defaultdict(set)
        assets = load(source, 10).files.values()
        owners = {sf.name.casefold(): sf for sf in [*assets, self.ps_global]}
        for sf in assets:
            for obj in sf.objects.values():
                if obj.type.name == "MonoBehaviour":
                    identity = component_script(sf, obj, owners)
                    if identity is None or qualified(identity) in self.ignored_scripts:
                        continue
                    value, _ = self.managed(obj, qualified(identity))
                else:
                    value, _ = read_tree(obj)
                for name, pid in visit_references(value, sf):
                    if name in self.dependencies:
                        roots[name].add(pid)
        selected, _ = select_nodes(self.dependencies, [{"unportedDependencies": roots}])
        self.extra_sources = {}
        self.serialized_aliases = {}
        # Retain only the referenced source materials and textures. Rename the
        # files so the two packs can load together without colliding with each
        # other or another scene's copies of the same dependency.
        for name, ids in selected.items():
            original = self.dependencies[name]
            fragment = copy(original)
            fragment.objects = {pid: original.objects[pid] for pid in sorted(ids)}
            self.extra_sources[original.name] = fragment
            self.serialized_aliases[name] = "CustomAssetBundle-" + hashlib.md5(
                f"booster-pack:{source.stem}:{name}".encode("ascii")).hexdigest()
        return self.convert(source, expected_sha=SOURCES[source.stem])


def verify(path: Path, global_path: Path, app: Path, builtins: tuple[Path, ...]) -> dict:
    """Read back the exported platform, links, script identities and entry prefabs."""
    import UnityPy

    output = load(path, 7).files
    global_files = load(global_path, 7).files
    owners = {sf.name.casefold(): sf.objects for sf in [*output.values(), *global_files.values()]}
    builtin = {obj.path_id: obj for source in builtins for obj in UnityPy.load(source.read_bytes()).objects}
    scripts = {script_key(read_tree(obj)[0]) for obj in [*UnityPy.load(app.read_bytes()).objects,
               *(obj for sf in global_files.values() for obj in sf.objects.values())] if obj.type.name == "MonoScript"}
    classes, pointers, prefabs = Counter(), 0, set()
    for sf in output.values():
        for obj in sf.objects.values():
            value, _ = read_tree(obj)
            classes[obj.type.name] += 1
            resolved = {}
            for name, pid in visit_references(value, sf):
                objects = builtin if name in {BUILTIN, "unity default resources"} else owners[name]
                if pid not in objects:
                    raise ValueError(f"unresolved PC reference {sf.name}#{obj.path_id} -> {name}#{pid}")
                resolved[(name, pid)] = objects[pid]
                pointers += 1
            if obj.type.name == "MonoBehaviour":
                issues = list(managed_signature_issues(obj.get_typetree_nodes(), f"{sf.name}#{obj.path_id}"))
                if issues:
                    raise ValueError(issues)
                ref = value["m_Script"]
                name = sf.externals[ref["m_FileID"] - 1].path.casefold() if ref["m_FileID"] else sf.name.casefold()
                identity = script_key(read_tree(resolved[(name, ref["m_PathID"])])[0])
                if identity not in scripts or qualified(identity) in BoosterScenePort.ignored_scripts:
                    raise ValueError(f"unavailable PC script {identity}")
                if qualified(identity) == "SceneResources" and value["assetFileName_"] != ["boosterPackAssets.unity3d"]:
                    raise ValueError("incorrect booster scene prefab binding")
            elif obj.type.name == "AssetBundle":
                prefabs.update(name.casefold() for name, row in value["m_Container"]
                               if not row["asset"]["m_FileID"] and row["asset"]["m_PathID"]
                               and sf.objects[row["asset"]["m_PathID"]].type.name == "GameObject")
            elif obj.type.name == "Shader" and any(token in value["m_Script"] for token in ("sce_fp_rsx", "sce_vp_rsx")):
                raise ValueError("PS3 shader bytecode in PC output")
    if path.stem == SCENE and MAIN not in output:
        raise ValueError("missing native PC scene entry")
    if path.stem == PREFABS and not REQUIRED_PREFABS <= prefabs:
        raise ValueError(f"missing booster prefabs: {sorted(REQUIRED_PREFABS - prefabs)}")
    return {"sha256": sha(path.read_bytes()), "objects": sum(classes.values()), "pointers": pointers,
            "serialized_files": sorted(output), "entry_prefabs": sorted(prefabs & REQUIRED_PREFABS)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("ps3-scene-dir", "ps3-layout", "pc-layout", "pc-quest", "pc-global", "pc-app", "pc-builtins", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    converter = BoosterScenePort(args)
    args.out.mkdir(parents=True, exist_ok=False)
    report = {}
    for key, expected in SOURCES.items():
        name = key + ".unity3d"
        source = args.ps3_scene_dir / name
        target = args.out / name
        data = converter.build(source)
        with target.open("xb") as stream:
            stream.write(data)
        report[name] = {"source_sha256": expected, **verify(target, args.pc_global, args.pc_app,
                        (args.pc_builtins, args.pc_builtins.with_name("unity default resources")))}
    (args.out / "manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
