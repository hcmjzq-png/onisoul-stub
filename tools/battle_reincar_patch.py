"""Disable only the twelve PS3 portrait halo emitters in the pinned PC bundle."""
from __future__ import annotations

import copy
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.port_ps3_quest_scene import pack, sha
from tools.port_building_bundle import read_tree

KEY = "56f270161dfd00d357c585cd7c9f4407"
BASE_SHA256 = "adab556ceb55cc01e8206ba77c9addfc0b7724771b0ce7ca30eed53a295ef2e2"
CHILDREN = {"Particleshock", "Particlebackupperline", "Particlewave", "Particlefire",
            "Particleupperline", "Particlebackmist"}
ROOTS = {2724: "btl_Chara_L_001/chara_L_001_A/Reincar_eff_L",
         2299: "btl_Chara_R_001/chara_R_001_A/Reincar_eff_R"}


def portrait_particles(sf):
    """Require both original portrait paths and all six direct child systems."""
    names, parents, transforms = {}, {}, {}
    for pid, obj in sf.objects.items():
        if obj.type.name == "GameObject":
            names[pid] = read_tree(obj)[0]["m_Name"]
        elif obj.type.name == "Transform":
            value = read_tree(obj)[0]
            transforms[pid] = value["m_GameObject"]["m_PathID"]
            parents[pid] = value["m_Father"]["m_PathID"]

    def path(tid, seen=frozenset()):
        if tid in seen:
            raise ValueError("cyclic portrait hierarchy")
        return ((path(parents[tid], seen | {tid}) + "/") if parents[tid] else "") + names[transforms[tid]]

    paths = {gid: path(tid) for tid, gid in transforms.items()}
    if any(paths.get(gid) != expected for gid, expected in ROOTS.items()):
        raise ValueError("original portrait halo roots differ")
    expected = {root + "/" + child for root in ROOTS.values() for child in CHILDREN}
    result = {}
    for pid, obj in sf.objects.items():
        if obj.type.name == "ParticleSystem":
            hierarchy = paths[read_tree(obj)[0]["m_GameObject"]["m_PathID"]]
            if hierarchy in expected:
                result[pid] = hierarchy
    if len(result) != 12 or set(result.values()) != expected:
        raise ValueError("expected exactly twelve portrait halo child systems")
    return result


def disable_emitter(value):
    # m_IsActive is deliberately untouched: SetActiveRecursively(true) overrides it.
    value["playOnAwake"] = False
    value["EmissionModule"]["enabled"] = False


def repair(data):
    """Patch only 24 boolean bytes; retain serialized metadata, padding and IDs."""
    if sha(data) != BASE_SHA256:
        raise ValueError("PR #152 preimage SHA256 required")
    from UnityPy.helpers.TypeTreeHelper import write_typetree
    from UnityPy.streams import EndianBinaryWriter
    import UnityPy

    bundle, = UnityPy.load(data).files.values()
    sf, = bundle.files.values()
    if sf.target_platform != 7 or sf.header.endian != "<" or sf.header.version != 9:
        raise ValueError("expected original PC version-9 serialized file")
    targets = portrait_particles(sf)
    serialized = bytearray(sf.reader.bytes)
    for pid in targets:
        obj = sf.objects[pid]
        before = obj.get_raw_data()
        value = copy.deepcopy(read_tree(obj)[0])
        if (value["playOnAwake"], value["looping"], value["EmissionModule"]["enabled"]) != (True, True, True):
            raise ValueError(f"unexpected portrait emitter state: {pid}")
        disable_emitter(value)
        after = write_typetree(value, obj.get_typetree_nodes(), EndianBinaryWriter(endian="<")).bytes
        changes = [i for i, (a, b) in enumerate(zip(before, after)) if a != b]
        if len(before) != len(after) or len(changes) != 2 or any((before[i], after[i]) != (1, 0) for i in changes):
            raise ValueError(f"patch changed more than two boolean bytes: {pid}")
        serialized[obj.byte_start:obj.byte_start + obj.byte_size] = after
    return pack({sf.name: bytes(serialized)}, data)
