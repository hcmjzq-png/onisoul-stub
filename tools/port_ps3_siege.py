"""Rebind the supplied PS3 Siege scenes and brief prefabs to PC WebPlayer."""
from __future__ import annotations

import argparse
from collections import defaultdict
from copy import copy
from hashlib import md5
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.p0_scene_repair import pc_managed_nodes, pc_rect_values
from tools.port_ps3_battle_dependencies import reduce_index, visit_references
from tools.port_ps3_battle_scene import managed_schema, ptrs, qualified
from tools.port_building_bundle import read_tree
from tools.port_ps3_gigantic_scene import GiganticScenePort, isolated_output
from tools.port_ps3_lottery_scene import LotteryScenePort, component_script
from tools.port_ps3_vs_setting import VsSettingPort
from tools.port_ps3_quest_scene import load, sha

SOURCES = {
    "67a3ff8f732d3d5eb063cb1825c0d2c9": "a4f2a7fa9d7147c27945a7fe2413b840aa2a25524454f16b4528e37cf525244e",
    "840cd6afcb8eb35947fc678aea3d9d19": "9ca85e44a42e9476b90857f335d06053121e78ab61d549459d432595ac5e4bad",
    "a4bd99d05d6cbafa8617c05990d7b17c": "0197f24606482c3b5462d7d06a39d51ac660a2629a2cfba3fb6a5422f14f76aa",
}


class SiegeLayouts:
    # The console's pairings panel has no PC script. PC opens HTMLSiege instead.
    ignored_scripts = LotteryScenePort.ignored_scripts | {"SiegeVSListListItem", "SiegeVSListWindow"}

    def managed(self, obj, name):
        value, nodes = LotteryScenePort.managed(self, obj, name)
        if name not in self.native:
            nodes = managed_schema(self.head, self.to_layout[name], self.to_layout, pc=True)
        pc_rect_values(value, nodes)
        return value, pc_managed_nodes(nodes)


class SiegePort(SiegeLayouts, GiganticScenePort):
    ignored_scripts = SiegeLayouts.ignored_scripts | {"UIScrollList", "UISlider", "UIListItemContainer"}

    def native_object(self, obj, dropped):
        value, nodes = super().native_object(obj, dropped)
        if obj.type.name == "AssetBundle":
            for ref in ptrs(value):
                fid, pid = ref["m_FileID"], ref["m_PathID"]
                if not fid or not pid or obj.assets_file.externals[fid - 1].name.casefold() != self.ps_global_name:
                    continue
                script = self.ps_global.objects[pid]
                if (script.type.name == "MonoScript"
                        and read_tree(script)[0]["m_ClassName"] in self.ignored_scripts):
                    ref.update(m_FileID=0, m_PathID=0)
        return value, nodes


class SiegeBattlePort(SiegeLayouts, VsSettingPort):
    def prepare_dependencies(self, source):
        # Keep the original atlas, materials and shaders referenced by this
        # particular scene. The rest of the shared console atlas stays out.
        main = load(source, 10).files
        files = {name.casefold(): file for name, file in main.items()}
        extras = {name.casefold(): file for name, file in self.extra_sources.items()}
        files.update(extras)
        files[self.ps_global_name] = self.ps_global
        needed = defaultdict(set)
        pending = []
        for file in main.values():
            for obj in file.objects.values():
                if obj.type.name == "MonoBehaviour":
                    key = component_script(file, obj, files)
                    if not key:
                        continue
                    value, _ = self.managed(obj, qualified(key))
                else:
                    value = read_tree(obj)[0]
                pending.extend(visit_references(value, file))
        while pending:
            name, pid = pending.pop()
            if name in extras and pid not in needed[name]:
                file = extras[name]
                needed[name].add(pid)
                pending.extend(visit_references(read_tree(file.objects[pid])[0], file))
        self.extra_sources = {}
        self.serialized_aliases = {}
        self.dependency_ids = dict(needed)
        for name, retained in needed.items():
            dep = copy(extras[name])
            dep.objects = {pid: obj for pid, obj in dep.objects.items()
                           if pid in retained or obj.type.name == "AssetBundle"}
            self.extra_sources[dep.name] = dep
            self.serialized_aliases[name] = "CustomAssetBundle-" + md5(("siege:" + name).encode()).hexdigest()

    def native_object(self, obj, dropped):
        value, nodes = super().native_object(obj, dropped)
        name = obj.assets_file.name.casefold()
        if obj.type.name == "AssetBundle" and name in self.dependency_ids:
            reduce_index(value, self.dependency_ids[name])
        return value, nodes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("ps3-scene-dir", "ps3-layout", "pc-layout", "pc-quest", "pc-global", "pc-app", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--pc-shader-bundle", action="append", default=[], type=Path)
    args = parser.parse_args()
    isolated_output(args.out, [args.ps3_scene_dir, args.ps3_layout, args.pc_layout, args.pc_quest,
                             args.pc_global, args.pc_app, *args.pc_shader_bundle])
    port = SiegePort(args)
    battle_port = SiegeBattlePort(args)
    files = {}
    for key, digest in SOURCES.items():
        name = key + ".unity3d"
        path = args.ps3_scene_dir / name
        converter = battle_port if key.startswith("840cd6") else port
        if converter is battle_port:
            battle_port.prepare_dependencies(path)
        blob = converter.convert(path, expected_sha=digest)
        import UnityPy
        before, after = load(path, 10).files, next(iter(UnityPy.load(blob).files.values())).files
        dependencies = set(getattr(converter, "serialized_aliases", {}).values())
        if set(before) | dependencies != set(after):
            raise ValueError("unexpected change to serialized files")
        for filename, file in before.items():
            other = after[filename]
            allowed = {k: v.class_id for k, v in file.objects.items()
                       if k in other.objects or v.type.name not in ("MonoScript", "MonoBehaviour")}
            if allowed != {k: v.class_id for k, v in other.objects.items()}:
                raise ValueError("unexpected change to serialized objects: " + filename)
        files[name] = blob
    args.out.mkdir(parents=True)
    for name, blob in files.items():
        (args.out / name).write_bytes(blob)
        print(name, sha(blob))


if __name__ == "__main__":
    main()
