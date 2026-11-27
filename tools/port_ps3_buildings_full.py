"""Create the six missing original PS3 building groups as an offline PC delivery.

Uses original PC class metadata; preserves all source objects, names, clips,
collision masks and DXT data. No installed asset is ever written.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.port_building_bundle import mesh_to_pc, read_tree, swap_words
from tools.port_ps3_quest_scene import serialize
from tools.port_legacy_media import pack_pc
from tools.repair_unityweb_lzma import layout
from tools.verify_ps3_buildings_full import (
    CLASSES, GROUPS, SOURCE, baseline_audit, coverage_report, filename, load_sf, sha, table_groups,
    texture_pixels, verify_pair,
)


def convert(source: bytes, template: bytes, logical: str, models: list[str]) -> tuple[bytes, dict]:
    from UnityPy.helpers.TypeTreeHelper import write_typetree
    from UnityPy.streams import EndianBinaryWriter
    sf, pc = load_sf(source, 10), load_sf(template, 7)
    if logical not in GROUPS or len(models) != GROUPS[logical]:
        raise ValueError("unsupported group/model inventory")
    schemas = {o.class_id: o.get_typetree_nodes() for o in pc.objects.values()}
    objects = []
    masks = []
    for obj in sf.objects.values():
        if obj.class_id not in CLASSES or obj.type_id != obj.class_id or obj.class_id not in schemas:
            raise ValueError("unverified source class/type mapping")
        if any(n.m_Type == "ColorRGBA32" for n in obj.get_typetree_nodes()):
            raise ValueError("unexpected packed color in static building")
        tree, _ = read_tree(obj)
        if obj.type.name == "Mesh":
            mesh_to_pc(tree)
        elif obj.type.name == "Texture2D":
            texture_pixels(tree, ps3=True)
            if tree["m_TextureFormat"] == 7:
                tree["image data"] = swap_words(bytes(tree["image data"]), 2)
        elif obj.type.name == "AnimationClip" and (tree["m_Compressed"] or tree["m_CompressedRotationCurves"]):
            raise ValueError("compressed building animation is unverified")
        elif obj.type.name == "TextAsset":
            masks.append(tree["m_Name"])
        nodes = schemas[obj.class_id]
        raw = write_typetree(tree, nodes, EndianBinaryWriter(endian="<")).bytes
        objects.append((obj.path_id, obj.class_id, obj.class_id, nodes, raw))
    if masks != [logical + ".bin"]:
        raise ValueError("logical name differs from original collision mask")
    externals = [copy.copy(ext) for ext in sf.externals]
    for ext in externals:
        ext.guid = swap_words(bytes(ext.guid), 4)
    data = serialize(objects, externals)
    header, _, _ = layout(template)
    output = pack_pc(template[:header], "CustomAssetBundle-" + sha(data)[:32], data)
    return output, verify_pair(source, output, models, template)


def write_json(path: Path, value) -> None:
    with path.open("x", encoding="utf-8", newline="\n") as stream:
        json.dump(value, stream, ensure_ascii=True, indent=2)
        stream.write("\n")


def build(source_dir: Path, pc_root: Path, out: Path) -> dict:
    source_dir, pc_root, out = source_dir.resolve(), pc_root.resolve(), out.resolve()
    for protected in (source_dir, pc_root):
        if out == protected or protected in out.parents or out in protected.parents:
            raise ValueError("output must be separate from all input directories")
    if out.exists():
        raise ValueError("create-only delivery requires a fresh output directory")
    groups = table_groups(pc_root)
    baseline = baseline_audit(pc_root, groups)
    template = min((pc_root / "bundles/building").glob("*.unity3d"), key=lambda p: p.stat().st_size)
    template_blob = template.read_bytes()
    # Validate every original input before creating output.
    originals = {n: (source_dir / filename(n)).read_bytes() for n in GROUPS}
    for blob in originals.values():
        load_sf(blob, 10)
    out.mkdir()
    (out / "bundles").mkdir()
    (out / "reports").mkdir()
    write_json(out / "baseline-report.json", baseline)
    rows, reports = [], {}
    for logical, count in GROUPS.items():
        blob, report = convert(originals[logical], template_blob, logical, groups[logical])
        name = filename(logical)
        (out / "bundles" / name).write_bytes(blob)
        write_json(out / "reports" / (logical + ".json"), report)
        reports[logical] = report
        rows.append({"logical": logical, "filename": name, "source": SOURCE,
                     "models": count, "bytes": len(blob), "source_sha256": sha(originals[logical]),
                     "output_sha256": sha(blob),
                     "report_sha256": sha((out / "reports" / (logical + ".json")).read_bytes())})
        direct = sum(m["container_hit"] for m in report["models"])
        print(f"{logical}: {direct}/{count} direct containers, {report['objects']} original objects verified", flush=True)
    coverage, gaps = coverage_report(baseline, reports, pc_root)
    manifest = {"schema": 1, "source": SOURCE, "native_client_acceptance": "pending_batch_regression",
                "baseline_report_sha256": sha((out / "baseline-report.json").read_bytes()),
                "template": {"filename": template.name, "sha256": sha(template_blob)},
                "table_sha256": {n: sha((pc_root / "tables" / n).read_bytes()) for n in ("building.json", "buildingModel.json")},
                "coverage": coverage, "table_container_gaps": gaps, "bundles": rows}
    write_json(out / "manifest.json", manifest)
    return manifest


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    for key in ("source-dir", "pc-root", "out"):
        p.add_argument("--" + key, type=Path, required=True)
    args = p.parse_args()
    result = build(args.source_dir, args.pc_root, args.out)
    print(json.dumps(result["coverage"], sort_keys=True))


if __name__ == "__main__":
    main()
