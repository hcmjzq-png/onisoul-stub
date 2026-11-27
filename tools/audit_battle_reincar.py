"""Independent read-only scan of the PR #152 portrait-halo compatibility patch.

No patcher, converter, serializer or production target-discovery code is imported.
"""
from __future__ import annotations

import argparse
from ctypes import c_uint32
import hashlib
import json
from pathlib import Path
import struct

BASELINE = "adab556ceb55cc01e8206ba77c9addfc0b7724771b0ce7ca30eed53a295ef2e2"
VFX_PROOF = "47a0f116d45e601fd646d18da5397de1bdc915e173f2afa273ee9e0c6ca02f69"
TARGETS = {10293: ("L", "Particleshock"), 10353: ("L", "Particlebackupperline"),
           10412: ("L", "Particlewave"), 10456: ("L", "Particlefire"),
           10497: ("L", "Particleupperline"), 10521: ("L", "Particlebackmist"),
           10544: ("R", "Particleshock"), 10522: ("R", "Particlebackupperline"),
           10498: ("R", "Particlewave"), 10457: ("R", "Particlefire"),
           10413: ("R", "Particleupperline"), 10354: ("R", "Particlebackmist")}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read(obj):
    from UnityPy.helpers.TypeTreeHelper import read_value
    obj.reset()
    value = read_value(obj.get_typetree_nodes(), obj, c_uint32(0))
    if obj.Position - obj.byte_start != obj.byte_size:
        raise ValueError(f"unconsumed object data: {obj.path_id}")
    return value


def signature(obj):
    return [[getattr(n, k) for k in ("m_Level", "m_Type", "m_Name", "m_ByteSize", "m_Index",
                                    "m_TypeFlags", "m_Version", "m_MetaFlag")]
            for n in obj.get_typetree_nodes()]


def references(value, path=()):
    if isinstance(value, dict):
        if set(value) == {"m_FileID", "m_PathID"}:
            yield path, value["m_FileID"], value["m_PathID"]
        else:
            for key, child in value.items():
                yield from references(child, path + (key,))
    elif isinstance(value, (list, tuple)):
        for i, child in enumerate(value):
            yield from references(child, path + (i,))


def scan(baseline, candidate, original_audit):
    import UnityPy
    old_bytes, new_bytes, audit_bytes = baseline.read_bytes(), candidate.read_bytes(), original_audit.read_bytes()
    if digest(old_bytes) != BASELINE or digest(audit_bytes) != VFX_PROOF:
        raise ValueError("pinned PR #152 bundle and independent color audit required")
    proof = json.loads(audit_bytes)
    if proof["pc_prefabs_sha256"] != BASELINE or proof["issues"] or proof["builtin_alpha"]["issues"]:
        raise ValueError("invalid original color proof")
    bundles = []
    for data in (old_bytes, new_bytes):
        bundle, = UnityPy.load(data).files.values()
        bundles.append(bundle)
    old, new = [next(iter(b.files.values())) for b in bundles]
    if (len(bundles[0].files), len(bundles[1].files)) != (1, 1) or old.name != new.name:
        raise ValueError("bundle file graph differs")
    if set(old.objects) != set(new.objects) or len(new.objects) != 12551:
        raise ValueError("object ID set differs")
    if new.target_platform != 7 or new.header.endian != "<" or new.header.version != 9:
        raise ValueError("invalid PC platform/layout")
    values, parents, transform_go = {}, {}, {}
    rows, changed, particles, managed, rsx, legacy = [], [], [], [], [], []
    masked = bytearray(new.reader.bytes)
    for pid, obj in new.objects.items():
        other = old.objects[pid]
        raw, before = bytes(obj.get_raw_data()), bytes(other.get_raw_data())
        if obj.class_id != other.class_id or signature(obj) != signature(other):
            raise ValueError(f"class/type-tree signature differs: {pid}")
        if obj.byte_start != other.byte_start or obj.byte_size != other.byte_size:
            raise ValueError(f"object layout differs: {pid}")
        if b"rsx" in raw.lower():
            rsx.append(pid)
        if raw != before:
            changed.append(pid)
        if pid not in TARGETS and raw != before:
            raise ValueError(f"non-target raw object changed: {pid}")
        value = read(obj)
        values[pid] = value
        if obj.type.name == "Transform":
            transform_go[pid] = value["m_GameObject"]["m_PathID"]
            parents[pid] = value["m_Father"]["m_PathID"]
        if obj.type.name == "ParticleSystem":
            particles.append(pid)
        if obj.type.name == "MonoBehaviour":
            managed.append(pid)
            legacy.extend((pid, n.m_Name, n.m_Type) for n in obj.get_typetree_nodes()
                          if n.m_Type in {"Vector2", "Vector3", "Color", "Rect"})
        rows.append(dict(path_id=pid, kind=obj.type.name, before_sha256=digest(before),
                         after_sha256=digest(raw), unchanged=raw == before))
    if rsx or legacy or len(managed) != 1608 or len(particles) != 360 or set(changed) != set(TARGETS):
        raise ValueError(f"invalid inventory/RSX/managed/changed set: {len(managed)}, {len(particles)}, {rsx}, {legacy}")

    def hierarchy(tid):
        chain, seen = [], set()
        while tid:
            if tid in seen:
                raise ValueError("cyclic transform hierarchy")
            seen.add(tid)
            chain.append(values[transform_go[tid]]["m_Name"])
            tid = parents[tid]
        return "/".join(reversed(chain))

    paths = {gid: hierarchy(tid) for tid, gid in transform_go.items()}
    target_rows = []
    for pid, (side, child) in TARGETS.items():
        value, before = values[pid], read(old.objects[pid])
        path = paths[value["m_GameObject"]["m_PathID"]]
        expected = f"btl_Chara_{side}_001/chara_{side}_001_A/Reincar_eff_{side}/{child}"
        if path != expected or pid not in particles:
            raise ValueError(f"unexpected target hierarchy: {pid} {path}")
        if value["playOnAwake"] is not False or value["EmissionModule"]["enabled"] is not False:
            raise ValueError(f"emitter still enabled: {pid}")
        if not before["playOnAwake"] or not before["EmissionModule"]["enabled"] or value["looping"] is not True:
            raise ValueError(f"unexpected source/looping state: {pid}")
        restored = dict(value, playOnAwake=True, EmissionModule=dict(value["EmissionModule"], enabled=True))
        if restored != before:
            raise ValueError(f"non-switch particle fields differ: {pid}")
        obj, src = new.objects[pid], old.objects[pid]
        differences = [i for i, (a, b) in enumerate(zip(src.get_raw_data(), obj.get_raw_data())) if a != b]
        if len(differences) != 2 or any((src.get_raw_data()[i], obj.get_raw_data()[i]) != (1, 0) for i in differences):
            raise ValueError(f"unexpected target byte changes: {pid}")
        masked[obj.byte_start:obj.byte_start + obj.byte_size] = src.get_raw_data()
        target_rows.append(dict(path_id=pid, hierarchy=path, playOnAwake=False,
                                emission_enabled=False, looping=True, changed_byte_offsets=differences))
    if bytes(masked) != bytes(old.reader.bytes):
        raise ValueError("serialized metadata or bytes outside the 24 boolean bytes differ")
    # Recheck each original asymmetric Color32 correction from its pinned independent proof.
    source_rows = next(v["objects"] for v in proof["bundles"].values() if v["affected_objects"])
    colors, corrected_objects = 0, set()
    for row in source_rows:
        for correction in row["corrected"]:
            value = values[row["path_id"]]
            for key in correction["path"]:
                value = value[key]
            if list(struct.pack("<I", value)) != correction["rgba"]:
                raise ValueError(f"unfixed ColorRGBA32: {row['path_id']} {correction['path']}")
            colors += 1
            corrected_objects.add(row["path_id"])
    if colors != 770 or len(corrected_objects) != 327:
        raise ValueError("original 327-object color correction coverage differs")
    effect = values[11779]
    if [v["x"] for v in effect["eff_pos"]] != [0., 350., 0., -350., 0., 0., 0., 0., 0., 0.]:
        raise ValueError("pid 11779 Vector3f positions differ")
    # A separate, inactive root prefab is only reachable via its own graph and
    # AssetBundle inventory. Inventory membership alone does not instantiate it.
    standalone_gos = {gid for gid, path in paths.items() if path == "eff_Reincar_0001" or path.startswith("eff_Reincar_0001/")}
    standalone = standalone_gos | {pid for pid, value in values.items()
                                  if value.get("m_GameObject", {}).get("m_PathID") in standalone_gos}
    incoming, unexpected = [], []
    dangling = []
    for pid, value in values.items():
        for field, fid, target in references(value):
            if not fid and target and target not in new.objects:
                dangling.append((pid, list(field), target))
            if not fid and target in standalone and pid not in standalone:
                row = dict(path_id=pid, kind=new.objects[pid].type.name, field=list(field), target=target)
                incoming.append(row)
                if row["kind"] != "AssetBundle":
                    unexpected.append(row)
    if values[2399]["m_Name"] != "eff_Reincar_0001" or values[2399]["m_IsActive"] != 0 or unexpected or dangling:
        raise ValueError(f"standalone effect may be referenced/dangling: {unexpected}, {dangling}")
    return dict(schema="battle-reincar-audit-v1", baseline_sha256=BASELINE, candidate_sha256=digest(new_bytes),
                original_audit_sha256=VFX_PROOF, issues=[], objects=len(rows), unchanged_objects=len(rows)-12,
                particle_systems=360, unchanged_particle_systems=348, targets=target_rows,
                changed_serialized_bytes=24, metadata_and_other_bytes_identical=True,
                managed_native_signatures_unchanged=1608, pid_11779_x=[v["x"] for v in effect["eff_pos"]],
                rsx_count=0, forbidden_managed_labels=0, uncorrected_color32=0,
                preserved_color32_objects=327, preserved_color32_corrections=770,
                dangling_local_references=0, standalone_effect=dict(root=2399, objects=sorted(standalone),
                    external_incoming=incoming, normal_battle_incoming=[], unchanged=True), object_evidence=rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("baseline", "candidate", "original-audit", "output"):
        parser.add_argument("--" + key, type=Path, required=True)
    a = parser.parse_args()
    result = scan(a.baseline, a.candidate, a.original_audit)
    a.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k not in {"object_evidence", "standalone_effect", "targets"}}))


if __name__ == "__main__":
    main()
