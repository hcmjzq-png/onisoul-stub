"""Build an independent local selection scene from the archived Turf War panel.

The original releases share the streamed selection scene. The local copy keeps
the original Turf War controller, resources and battle actions and deactivates
the ordinary VS panel. It has private serialized-file and prefab identities.
"""
from __future__ import annotations

import argparse
from copy import copy
from hashlib import md5
import json
from pathlib import Path

from tools.port_ps3_gigantic_scene import isolated_output
from tools.port_ps3_lottery_scene import encode
from tools.port_ps3_quest_scene import load, pack, serialize, sha

FIELD = "turfWarFieldLocal"
MAIN = "BuildPlayer-vsSetting"
ASSETS = "vsSettingAssets.unity3d"


def filename(name: str) -> str:
    return md5(name.encode("utf-16-le")).hexdigest() + ".unity3d"


def patches(scene) -> dict:
    objects = scene.objects
    controller = objects[637].read_typetree()
    war_panel = objects[598].read_typetree()
    country = objects[controller["countryPanel_"]["m_PathID"]]
    situation = objects[controller["decisiveBattlePanel_"]["m_PathID"]]
    sprite = objects[war_panel["fieldSprite"]["m_PathID"]].read_typetree()
    nameplate = objects[sprite["m_GameObject"]["m_PathID"]]
    resource = objects[571].read_typetree()
    country_tree, field_tree, plate_tree = (o.read_typetree() for o in (country, situation, nameplate))
    empty_opponent = objects[567].read_typetree()
    if (resource["assetFileName_"] != [ASSETS] or
            tuple(t["m_Name"] for t in (country_tree, field_tree, plate_tree)) !=
            ("countryRanking", "decisiveBattleSituation", "field") or
            war_panel["m_GameObject"]["m_PathID"] != situation.path_id or
            war_panel["vsSetting_"]["m_PathID"] != 637 or
            empty_opponent["m_Text"] != "暂无邻国对手"):
        raise ValueError("unexpected archived PC Turf War bindings")
    # The new filename has no entry in the original app's assetbundle.json.
    resource.update(assetGroupName_=FIELD, assetFileName_=[f"assets/scene/{FIELD}Assets.unity3d"])
    # The panel binding is required by the PC controller's setUp method.
    country_tree["m_IsActive"] = plate_tree["m_IsActive"] = 0
    empty_opponent["m_Text"] = "暂无敌方对手"
    return {571: resource, country.path_id: country_tree, nameplate.path_id: plate_tree, 567: empty_opponent}


def repack(source: Path, bundle, aliases: dict, updates: dict) -> bytes:
    import UnityPy

    payload, expected = {}, {}
    for name, sf in bundle.files.items():
        alias = aliases[name.casefold()]
        links = [copy(link) for link in sf.externals]
        for link in links:
            if link.path.casefold() in aliases:
                link.path = aliases[link.path.casefold()].casefold()
        objects = []
        for obj in sf.objects.values():
            nodes = obj.get_typetree_nodes()
            tree = updates.get(obj.path_id) if name == MAIN else None
            raw = obj.get_raw_data() if tree is None else encode(tree, nodes)
            objects.append((obj.path_id, obj.type_id, obj.class_id, nodes, raw))
        payload[alias] = serialize(objects, links)
        expected[alias] = ([(pid, tid, cid, sha(raw)) for pid, tid, cid, _, raw in sorted(objects)],
                           [link.path for link in links])
    data = pack(payload, source.read_bytes())
    rebuilt, = UnityPy.load(data).files.values()
    for name, sf in rebuilt.files.items():
        actual = (sorted((o.path_id, o.type_id, o.class_id, sha(o.get_raw_data())) for o in sf.objects.values()),
                  [link.path for link in sf.externals])
        if (sf.target_platform, sf.header.endian, sf.header.version) != (7, "<", 9) or actual != expected[name]:
            raise ValueError(f"invalid asset readback: {name}")
    if set(rebuilt.files) != set(expected):
        raise ValueError("incomplete scene build")
    return data


def build(scene_path: Path, assets_path: Path) -> dict[str, bytes]:
    scene, assets = load(scene_path, 7), load(assets_path, 7)
    aliases = {name.casefold(): "CustomAssetBundle-" + md5(f"{FIELD}:{name}".encode()).hexdigest()
               for name in (*scene.files, *assets.files) if name.startswith("CustomAssetBundle-")}
    main = "BuildPlayer-" + FIELD
    aliases.update({MAIN.casefold(): main, (MAIN + ".sharedAssets").casefold(): main + ".sharedAssets"})
    return {
        filename(FIELD): repack(scene_path, scene, aliases, patches(scene.files[MAIN])),
        filename(FIELD + "Assets"): repack(assets_path, assets, aliases, {}),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("scene", "assets", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    isolated_output(args.out, [args.scene, args.assets])
    files = build(args.scene, args.assets)
    args.out.mkdir(parents=True)
    for name, data in files.items():
        (args.out / name).write_bytes(data)
    manifest = {name: sha(data) for name, data in files.items()}
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
