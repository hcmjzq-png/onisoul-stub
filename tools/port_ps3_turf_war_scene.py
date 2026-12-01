"""Repackage the two supplied PS3 selection-map bundles for PC WebPlayer."""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.p0_scene_repair import pc_managed_nodes, pc_rect_values
from tools.port_ps3_battle_scene import managed_schema
from tools.port_ps3_gigantic_scene import GiganticScenePort, isolated_output
from tools.port_ps3_lottery_scene import LotteryScenePort
from tools.port_ps3_quest_scene import load, read_managed, sha

SCENES = {
    "5681a4de57685807f9206f20191c2866": (
        "turfWarBrief", "a41321481f9bd82c0b3ac1c765ab8cd488d6f6520eb0f37c606adf001f7d86f1"),
    "825ebc6d5c57c8a0c2ff3ee847c9e028": (
        "turfWarBriefAssets", "584735c391422d4b81813d796f624e5525286b1a6b742a66a4236c674e3a60ec"),
}
CONSOLE_FIELDS = {
    "TurfWarDetail": {"normReward_"},
    "TurfWarDetailSide": {"rankingTextsPS3_"},
    "TurfWarInformation": {"normrwardButton_"},
}


class TurfWarPort(GiganticScenePort):
    def managed(self, obj, name):
        source, destination = self.from_layout[name], self.to_layout[name]
        if name == "AsyncLoadSprite":
            value, nodes = super().managed(obj, name)
        elif name in CONSOLE_FIELDS:
            removed = CONSOLE_FIELDS[name]
            if [field for field in source if field[0] not in removed] != destination:
                raise ValueError(f"unexpected PC layout for {name}")
            # This prefab predates the PS3 assembly's trailing ranking-text array.
            serialized = destination if name == "TurfWarDetailSide" and obj.path_id == 384 else source
            value = read_managed(obj, managed_schema(self.head, serialized, self.from_layout))
            for field in removed:
                value.pop(field, None)
            nodes = managed_schema(self.head, destination, self.to_layout, pc=True)
        else:
            value, nodes = LotteryScenePort.managed(self, obj, name)
        pc_rect_values(value, nodes)
        return value, pc_managed_nodes(nodes)


def verify_objects(source, candidate):
    import UnityPy

    original = load(source, 10).files
    output, = UnityPy.load(candidate).files.values()
    if set(output.files) != set(original):
        raise ValueError(f"serialized file inventory changed: {source.name}")
    counts = Counter()
    for name, output_file in output.files.items():
        source_file = original[name]
        if set(output_file.objects) != set(source_file.objects):
            raise ValueError(f"original object inventory changed: {name}")
        for path_id, obj in output_file.objects.items():
            original_obj = source_file.objects[path_id]
            if obj.class_id != original_obj.class_id:
                raise ValueError(f"original object type changed: {name}#{path_id}")
            if obj.type.name == "Texture2D":
                if obj.read().image.convert("RGBA").tobytes() != original_obj.read().image.convert("RGBA").tobytes():
                    raise ValueError(f"original texture pixels changed: {name}#{path_id}")
            counts[obj.type.name] += 1
    return dict(counts)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("ps3-scene-dir", "ps3-layout", "pc-layout", "pc-quest", "pc-global", "pc-app", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--pc-shader-bundle", action="append", default=[], type=Path)
    args = parser.parse_args()
    inputs = [args.ps3_scene_dir, args.ps3_layout, args.pc_layout, args.pc_quest,
              args.pc_global, args.pc_app, *args.pc_shader_bundle]
    isolated_output(args.out, inputs)
    port = TurfWarPort(args)
    files, records = {}, {}
    for key, (name, expected) in SCENES.items():
        filename = f"{key}.unity3d"
        source = args.ps3_scene_dir / filename
        data = port.convert(source, expected_sha=expected)
        counts = verify_objects(source, data)
        files[filename] = data
        records[filename] = {"scene": name, "source_sha256": expected, "sha256": sha(data),
                             "objects": counts}
    args.out.mkdir(parents=True)
    for filename, data in files.items():
        (args.out / filename).write_bytes(data)
    manifest = {"source": "PS3", "target": "PC WebPlayer", "engine_verified": False, "files": records}
    (args.out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Converted {len(files)} original scene bundles")


if __name__ == "__main__":
    main()
