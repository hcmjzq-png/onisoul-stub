"""Independently audit the six offline PS3 building ports and original PC baseline.

All locations are explicit arguments. No game, database or network is started.
Structural/pixel verification is deliberately separate from client acceptance.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.port_building_bundle import read_tree

GROUPS = {"building00004": 528, "building00005": 437, "building00232": 34,
          "building00000": 8, "building00061": 7, "building00282": 7}
SOURCE = "repacked_original_ps3"
CLASSES = {1, 4, 21, 23, 28, 33, 43, 49, 64, 74, 111, 142}
BUILTIN = "library/unity default resources"
BAD_MANAGED = {"Color", "Vector2", "Vector3", "Rect"}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def filename(logical: str) -> str:
    return hashlib.md5(logical.encode("utf-16le")).hexdigest() + ".unity3d"


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(",", ":")).encode()


def load_sf(blob: bytes, platform: int):
    import UnityPy
    bundle, = UnityPy.load(blob).files.values()
    sf, = bundle.files.values()
    if (sf.header.version != 9 or sf.version[:2] != (3, 5)
            or sf.header.endian != (">" if platform == 10 else "<")
            or int(sf.target_platform) != platform or sf.script_types
            or sf.reader.Length != sf.header.file_size or not sf.objects):
        raise ValueError("expected bounded Unity 3.5 v9 single-file platform " + str(platform))
    return sf


def pointers(value):
    if isinstance(value, dict):
        if set(value) == {"m_FileID", "m_PathID"}:
            yield value["m_FileID"], value["m_PathID"]
        else:
            for child in value.values():
                yield from pointers(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from pointers(child)


def table_groups(pc_root: Path) -> dict[str, list[str]]:
    models = json.loads((pc_root / "tables/buildingModel.json").read_bytes())["buildingModel"]
    result = defaultdict(list)
    for key, row in models.items():
        if key != row["id"]:
            raise ValueError("buildingModel key differs from id")
        result[row["fileGroup"]].append(key)
    if len(models) != 2696 or len(result) != 289:
        raise ValueError("expected original 2696-model / 289-group table")
    if any(len(result.get(k, [])) != n for k, n in GROUPS.items()):
        raise ValueError("six missing groups differ from the original table")
    return {k: sorted(v) for k, v in sorted(result.items())}


def texture_size(tree: dict) -> int:
    w, h, fmt = tree["m_Width"], tree["m_Height"], tree["m_TextureFormat"]
    if w <= 0 or h <= 0 or fmt not in (4, 7, 10, 12):
        raise ValueError("unverified building texture dimensions/format")
    total = 0
    while True:
        total += ((w + 3) // 4 * ((h + 3) // 4) * (8 if fmt == 10 else 16)
                  if fmt in (10, 12) else w * h * (4 if fmt == 4 else 2))
        if not tree["m_MipMap"] or (w == h == 1):
            return total
        w, h = max(1, w // 2), max(1, h // 2)


def texture_pixels(tree: dict, *, ps3: bool = False) -> bytes:
    """Decode with Pillow; RGB565 is a big-endian word only on the source side."""
    from PIL import Image
    raw, fmt = bytes(tree["image data"]), tree["m_TextureFormat"]
    if len(raw) != texture_size(tree) or tree["m_CompleteImageSize"] != len(raw):
        raise ValueError("texture payload/mip length mismatch")
    if ps3 and fmt == 7:
        raw = b"".join(struct.pack("<H", x) for x, in struct.iter_unpack(">H", raw))
    size = (tree["m_Width"], tree["m_Height"])
    if fmt in (10, 12):
        image = Image.frombytes("RGBA", size, raw, "bcn", 1 if fmt == 10 else 3)
    elif fmt == 4:
        image = Image.frombytes("RGBA", size, raw, "raw", "RGBA")
    else:
        image = Image.frombytes("RGB", size, raw, "raw", "BGR;16").convert("RGBA")
    image.load()
    return image.tobytes()


def check_mesh(tree: dict, endian: str) -> dict:
    v = tree["m_VertexData"]
    count, raw, idx = v["m_VertexCount"], bytes(v["m_DataSize"]), bytes(tree["m_IndexBuffer"])
    if (tree["m_MeshCompression"] or tree["m_Skin"] or tree["m_BindPose"]
            or any(x["m_NumItems"] for x in tree["m_CompressedMesh"].values())
            or v["m_CurrentChannels"] != 43 or count <= 0 or len(raw) != count * 48
            or len(idx) % 2
            or any(v["m_Streams[0]"][k] != n for k, n in {"channelMask": 43, "offset": 0, "stride": 48}.items())
            or any(any(v[f"m_Streams[{i}]"][k] for k in ("channelMask", "offset", "stride"))
                   for i in range(1, 4))):
        raise ValueError("unverified building mesh layout")
    indices = [x for x, in struct.iter_unpack(endian + "H", idx)]
    if not indices or max(indices) >= count or any(not math.isfinite(x) for x, in struct.iter_unpack(endian + "f", raw)):
        raise ValueError("invalid mesh indices/float values")
    for sub in tree["m_SubMeshes"]:
        start, size = sub["firstByte"], sub["indexCount"] * 2
        if start % 2 or start + size > len(idx):
            raise ValueError("submesh index range exceeds buffer")
    return {"vertices": count, "indices": len(indices),
            "triangles": sum(x["triangleCount"] for x in tree["m_SubMeshes"])}


def schema_signature(nodes) -> list:
    return [[n.m_Level, n.m_Type, n.m_Name, n.m_ByteSize, n.m_TypeFlags, n.m_Version, n.m_MetaFlag]
            for n in nodes]


def audit_bundle(blob: bytes, models: list[str], *, full: bool = True) -> tuple[dict, object, dict]:
    sf = load_sf(blob, 7)
    if any(token in sf.reader.bytes for token in (b"sce_vp_rsx", b"sce_fp_rsx")):
        raise ValueError("PS3 RSX bytecode remains")
    trees, raw_hashes, textures, meshes = {}, {}, [], {}
    color_fields = 0
    schemas = {}
    for pid, obj in sf.objects.items():
        if obj.class_id not in CLASSES:
            raise ValueError(f"unverified building class {obj.type.name} #{pid}")
        nodes = obj.get_typetree_nodes()
        labels = {n.m_Type for n in nodes}
        if obj.type.name == "MonoBehaviour" and labels & BAD_MANAGED:
            raise ValueError("non-native managed TypeTree")
        color_fields += sum(n.m_Type == "ColorRGBA32" for n in nodes)
        if color_fields:
            raise ValueError("unexpected packed color in static building package")
        schemas.setdefault(obj.type.name, schema_signature(nodes))
        tree, tail = read_tree(obj)
        if tail:
            raise ValueError(f"PC trailing bytes #{pid}")
        trees[pid], raw_hashes[pid] = tree, sha(obj.get_raw_data())
        if obj.type.name == "Mesh" and full:
            meshes[pid] = check_mesh(tree, "<")
        elif obj.type.name == "Texture2D" and full:
            pixels = texture_pixels(tree)
            if sha(obj.read().image.convert("RGBA").tobytes()) != sha(
                    b"".join(pixels[y:y + tree["m_Width"] * 4] for y in
                             range(len(pixels) - tree["m_Width"] * 4, -1, -tree["m_Width"] * 4))):
                raise ValueError("independent texture decoder differs from UnityPy")
            textures.append({"path_id": pid, "format": tree["m_TextureFormat"],
                             "size": [tree["m_Width"], tree["m_Height"]], "pixel_sha256": sha(pixels)})
    if len(sf.externals) != 1 or sf.externals[0].path != BUILTIN:
        raise ValueError("unverified building external dependencies")
    for pid, tree in trees.items():
        for fid, target in pointers(tree):
            if not target:
                continue
            if (fid == 0 and target not in trees) or (fid != 0 and (fid != 1 or target not in (30, 34))):
                raise ValueError(f"unresolved reference #{pid} -> {fid}:{target}")
    index, = [trees[p] for p, o in sf.objects.items() if o.type.name == "AssetBundle"]
    if index["m_ScriptCompatibility"]:
        raise ValueError("managed script compatibility in static building")
    containers = defaultdict(list)
    for key, entry in index["m_Container"]:
        start, size = entry["preloadIndex"], entry["preloadSize"]
        if start < 0 or size < 0 or start + size > len(index["m_PreloadTable"]):
            raise ValueError("container preload range mismatch")
        fid, pid = entry["asset"]["m_FileID"], entry["asset"]["m_PathID"]
        if fid or pid not in trees:
            raise ValueError("non-local container entry")
        if sf.objects[pid].type.name == "GameObject":
            containers[key].append(pid)
    records = []
    for model in models:
        roots = containers.get(model.casefold(), [])
        named = sorted(p for p, o in sf.objects.items() if o.type.name == "GameObject"
                       and trees[p]["m_Name"].casefold() == model.casefold())
        if not roots:
            records.append({"model": model, "container_hit": False,
                            "matching_gameobject_path_ids": named})
            continue
        if len(roots) != 1 or roots[0] not in named:
            raise ValueError("ambiguous/misnamed model container: " + model)
        seen, pending = set(), [roots[0]]
        while pending:
            pid = pending.pop()
            if pid in seen:
                continue
            seen.add(pid)
            pending.extend(p for f, p in pointers(trees[pid]) if f == 0 and p and p not in seen)
        mesh_ids = sorted(p for p in seen if sf.objects[p].type.name == "Mesh")
        records.append({"model": model, "root_path_id": roots[0], "container_hit": True, "mesh_path_ids": mesh_ids,
                        "graph_objects": len(seen), "graph_sha256": sha(canonical([[p, raw_hashes[p]] for p in sorted(seen)]))})
    return {"models": records, "objects": len(sf.objects), "classes": dict(Counter(o.type.name for o in sf.objects.values())),
            "textures": textures, "mesh_count": len(meshes), "rsx": 0, "non_native_managed": 0,
            "packed_colors": 0, "schema_sha256": sha(canonical(schemas))}, sf, trees


def verify_pair(source: bytes, output: bytes, models: list[str], template: bytes) -> dict:
    """Compare every object with PS3 truth without calling the converter."""
    before, native = load_sf(source, 10), load_sf(template, 7)
    report, after, trees = audit_bundle(output, models)
    if {p: o.class_id for p, o in before.objects.items()} != {p: o.class_id for p, o in after.objects.items()}:
        raise ValueError("source object identities/classes changed")
    native_schemas = {o.class_id: schema_signature(o.get_typetree_nodes()) for o in native.objects.values()}
    if [(x.path, x.type) for x in before.externals] != [(x.path, x.type) for x in after.externals]:
        raise ValueError("external paths/types changed")
    for a, b in zip(before.externals, after.externals):
        expected_guid = b"".join(bytes(a.guid)[i:i + 4][::-1] for i in range(0, 16, 4))
        if bytes(b.guid) != expected_guid:
            raise ValueError("external GUID endian conversion differs")
    for pid, obj in before.objects.items():
        if schema_signature(after.objects[pid].get_typetree_nodes()) != native_schemas[obj.class_id]:
            raise ValueError(f"PC native schema differs #{pid}")
        src, _ = read_tree(obj)
        dst = trees[pid]
        if obj.type.name == "Mesh":
            check_mesh(src, ">")
            # Compare semantic numbers independently, including all vertex components.
            if list(struct.iter_unpack(">H", bytes(src["m_IndexBuffer"]))) != list(struct.iter_unpack("<H", bytes(dst["m_IndexBuffer"]))):
                raise ValueError(f"mesh indices changed #{pid}")
            src["m_IndexBuffer"] = dst["m_IndexBuffer"]
            a, b = src["m_VertexData"], dst["m_VertexData"]
            if list(struct.iter_unpack(">f", bytes(a["m_DataSize"]))) != list(struct.iter_unpack("<f", bytes(b["m_DataSize"]))):
                raise ValueError(f"mesh vertex components changed #{pid}")
            a["m_DataSize"] = b["m_DataSize"]
        elif obj.type.name == "Texture2D":
            if texture_pixels(src, ps3=True) != texture_pixels(dst):
                raise ValueError(f"original texture pixels changed #{pid}")
            raw = bytes(src["image data"])
            expected = (b"".join(raw[i:i + 2][::-1] for i in range(0, len(raw), 2))
                        if src["m_TextureFormat"] == 7 else raw)
            if bytes(dst["image data"]) != expected:
                raise ValueError(f"original compressed/pixel bytes changed #{pid}")
            src["image data"] = dst["image data"]
        if src != dst:
            raise ValueError(f"original object fields changed #{pid} {obj.type.name}")
    report.update(source=SOURCE, source_sha256=sha(source), output_sha256=sha(output),
                  platform=7, endian="little", unity_version=str(after.unity_version),
                  every_source_object_compared=True)
    return report


def baseline_audit(pc_root: Path, groups: dict[str, list[str]]) -> dict:
    records = []
    formats, schemas = Counter(), Counter()
    for logical, models in groups.items():
        category = "product" if logical.startswith("product") else "building"
        path = pc_root / "bundles" / category / filename(logical)
        if logical in GROUPS:
            if path.exists():
                raise ValueError("requested missing group is already present in baseline")
            continue
        blob = path.read_bytes()
        report, sf, trees = audit_bundle(blob, models, full=False)
        formats.update(str(t["m_TextureFormat"]) for p, t in trees.items() if sf.objects[p].type.name == "Texture2D")
        schemas[report["schema_sha256"]] += 1
        records.append({"logical": logical, "relative": f"{category}/{path.name}",
                        "sha256": sha(blob), "models": report["models"], "schema_sha256": report["schema_sha256"]})
    if len(records) != 283 or sum(len(r["models"]) for r in records) != 1675:
        raise ValueError("baseline differs from 283 groups / 1675 models")
    return {"groups": 283, "model_count": 1675, "texture_formats": dict(formats),
            "schema_variants": dict(schemas), "bundles": records}


def coverage_report(baseline: dict, new: dict[str, dict], pc_root: Path) -> tuple[dict, list]:
    buildings = json.loads((pc_root / "tables/building.json").read_bytes())["building"]
    waits = {m.casefold() for row in buildings.values() for m in row.get("waitImages", [])}
    gaps = []
    for logical, models, origin in [(r["logical"], r["models"], "existing_pc_baseline") for r in baseline["bundles"]] + [
            (logical, report["models"], SOURCE) for logical, report in new.items()]:
        for model in models:
            if not model["container_hit"]:
                gaps.append({"logical": logical, "model": model["model"], "source": origin,
                             "matching_gameobject_path_ids": model["matching_gameobject_path_ids"],
                             "referenced_by_building_waitImages": model["model"].casefold() in waits})
    old_missing = sum(g["source"] == "existing_pc_baseline" for g in gaps)
    new_gaps = [g for g in gaps if g["source"] == SOURCE]
    if old_missing != 388 or len(new_gaps) != 6 or any(g["referenced_by_building_waitImages"] for g in new_gaps):
        raise ValueError("source/baseline gaps differ from the adjudicated original evidence")
    summary = {"groups": 289, "expected_groups": 289, "table_models": 2696,
               "direct_container_models": 2696 - len(gaps), "existing_groups": 283,
               "existing_table_models": 1675, "existing_direct_container_models": 1675 - old_missing,
               "new_groups": 6, "new_table_models": 1021, "new_direct_container_models": 1021 - len(new_gaps),
               "new_unreferenced_source_gaps": len(new_gaps), "table_container_gaps": len(gaps),
               "rsx": 0, "non_native_managed": 0, "unflipped_packed_colors": 0,
               "source": SOURCE, "client_verified": False}
    return summary, sorted(gaps, key=lambda g: (g["logical"], g["model"]))


def verify_delivery(delivery: Path, pc_root: Path, source_dir: Path) -> dict:
    manifest = json.loads((delivery / "manifest.json").read_bytes())
    groups = table_groups(pc_root)
    if manifest["schema"] != 1 or manifest["source"] != SOURCE:
        raise ValueError("unverified delivery schema/provenance")
    for name, checksum in manifest["table_sha256"].items():
        if name not in ("building.json", "buildingModel.json") or sha((pc_root / "tables" / name).read_bytes()) != checksum:
            raise ValueError("original table fingerprint differs")
    baseline = baseline_audit(pc_root, groups)
    baseline_bytes = (delivery / "baseline-report.json").read_bytes()
    if baseline != json.loads(baseline_bytes) or sha(baseline_bytes) != manifest["baseline_report_sha256"]:
        raise ValueError("baseline report differs from independently read packages")
    template = pc_root / "bundles/building" / manifest["template"]["filename"]
    if sha(template.read_bytes()) != manifest["template"]["sha256"]:
        raise ValueError("PC template fingerprint differs")
    rows = manifest["bundles"]
    if len(rows) != 6 or {r["logical"] for r in rows} != set(GROUPS):
        raise ValueError("exactly six distinct groups required")
    reports = {}
    for row in rows:
        logical, name = row["logical"], filename(row["logical"])
        if row["filename"] != name or row["source"] != SOURCE:
            raise ValueError("unsafe bundle filename/provenance")
        src, dst = (source_dir / name).read_bytes(), (delivery / "bundles" / name).read_bytes()
        report = verify_pair(src, dst, groups[logical], template.read_bytes())
        report_bytes = (delivery / "reports" / (logical + ".json")).read_bytes()
        saved = json.loads(report_bytes)
        if (report != saved or sha(report_bytes) != row["report_sha256"] or sha(dst) != row["output_sha256"]
                or sha(src) != row["source_sha256"] or len(dst) != row["bytes"]):
            raise ValueError("source/output/report fingerprint mismatch: " + logical)
        reports[logical] = report
    summary, gaps = coverage_report(baseline, reports, pc_root)
    if manifest["coverage"] != summary or manifest["table_container_gaps"] != gaps:
        raise ValueError("coverage summary differs")
    return summary


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify", type=Path, required=True, metavar="DELIVERY")
    p.add_argument("--pc-root", type=Path, required=True)
    p.add_argument("--source-dir", type=Path, required=True)
    args = p.parse_args()
    print(json.dumps(verify_delivery(args.verify, args.pc_root, args.source_dir), sort_keys=True))


if __name__ == "__main__":
    main()
