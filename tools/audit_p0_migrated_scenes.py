"""Independent read-only P0 oracle: raw channels, PC type names, native shaders.

Does not import the repair/conversion modules or use their schema builders.
Particle RGBA is compared as four on-disk bytes, not an integer roundtrip.
Target PS3 fields are decoded directly from separately extracted IL layouts.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import struct

FORBIDDEN = {"Color", "Vector2", "Vector3", "Rect"}
TARGETS = {
    "2d9a23a1": [("BuildPlayer-vsSetting", 658, "AsyncLoadSprite", ("color_", "size_"))],
    "3b824679": [(None, 587, "vsSetting_SiegeBattleField", ("attackerColor_", "defencerColor_")),
                 (None, 527, "minoObj", ("moveRect_", "force_"))],
    "cff3aca0": [("BuildPlayer-raidBoss", 386, "RaidBossMonsterInfo", ("hpRootPos_",))],
    "05b17454": [("BuildPlayer-onikuji", 113, "onikujiWork", ("enableLot_g", "disableLot_g"))],
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def open_bundle(path, platform):
    import UnityPy
    bundle, = UnityPy.load(path.read_bytes()).files.values()
    for sf in bundle.files.values():
        if sf.target_platform != platform or sf.header.version != 9 or sf.header.endian != (">" if platform == 10 else "<"):
            raise ValueError(f"unexpected platform/byte order: {path.name}/{sf.name}")
    return bundle


def decode(obj, *, colour_offsets=None):
    """Standalone schema interpreter recording packed-colour byte offsets."""
    nodes = obj.get_typetree_nodes()
    if not nodes:
        raise ValueError(f"missing type tree: {obj.path_id}")
    raw, endian, offset, channels = bytes(obj.get_raw_data()), obj.assets_file.header.endian, 0, {}
    kids = [[] for _ in nodes]
    stack = []
    for i, entry in enumerate(nodes):
        while stack and nodes[stack[-1]].m_Level >= entry.m_Level:
            stack.pop()
        if stack:
            kids[stack[-1]].append(i)
        stack.append(i)
    primitives = {"bool": "?", "char": "B", "UInt8": "B", "SInt8": "b", "SInt16": "h",
                  "UInt16": "H", "int": "i", "SInt32": "i", "UInt32": "I", "float": "f",
                  "SInt64": "q", "UInt64": "Q", "double": "d"}

    def scalar(fmt):
        nonlocal offset
        result, = struct.unpack_from(endian + fmt, raw, offset)
        offset += struct.calcsize(fmt)
        return result

    def read(index, path):
        nonlocal offset
        entry, children = nodes[index], kids[index]
        if (entry.m_Type in ("ColorRGBA32", "ColorRGBA") and entry.m_ByteSize == 4
                and len(children) == 1 and nodes[children[0]].m_Type == "UInt32"
                and nodes[children[0]].m_Name == "rgba"):
            field_path = "/".join(map(str, path))
            channels[field_path] = list(raw[offset:offset + 4])
            if colour_offsets is not None:
                colour_offsets[field_path] = offset
        if entry.m_Type == "string":
            length = scalar("i")
            if length < 0 or offset + length > len(raw):
                raise ValueError("invalid string length")
            value = raw[offset:offset + length].decode("utf8", errors="surrogateescape")
            offset = (offset + length + 3) & ~3
        elif entry.m_Type == "Array":
            length = scalar("i")
            if length < 0 or length > len(raw):
                raise ValueError("invalid array length")
            value = [read(children[1], path + (i,)) for i in range(length)]
        elif len(children) == 1 and nodes[children[0]].m_Type == "Array":
            value = read(children[0], path)
        elif children:
            value = {nodes[child].m_Name: read(child, path + (nodes[child].m_Name,)) for child in children}
        elif entry.m_Type in primitives:
            value = scalar(primitives[entry.m_Type])
        elif entry.m_ByteSize == 0:
            value = None
        else:
            raise ValueError(f"unsupported independent leaf {entry.m_Type}/{entry.m_Name}")
        if entry.m_MetaFlag & 0x4000:
            offset = (offset + 3) & ~3
        return value

    value = read(0, ())
    if offset != len(raw):
        raise ValueError(f"independent decode byte count {obj.path_id}: {offset}/{len(raw)}")
    return value, channels


def ps3_fields(obj, name, layouts):
    """IL-layout reader independent of every production TypeTree generator."""
    raw, offset = obj.get_raw_data(), 20
    count, = struct.unpack_from(">i", raw, offset)
    if count < 0:
        raise ValueError("invalid source managed name")
    offset = (offset + 4 + count + 3) & ~3
    fields = {}
    for key, kind in layouts[name]:
        if kind.startswith("ptr:"):
            fields[key] = struct.unpack_from(">ii", raw, offset)
            offset += 8
        elif kind.startswith("unity:"):
            axes = {"Color": "rgba", "Vector2": "xy", "Vector3": "xyz", "Rect": ("x", "y", "width", "height")}[kind.rsplit(".", 1)[-1]]
            vals = struct.unpack_from(">" + "f" * len(axes), raw, offset)
            offset += 4 * len(axes)
            fields[key] = dict(zip(axes, vals))
        elif kind in ("int", "float", "bool"):
            fmt = {"int": "i", "float": "f", "bool": "?"}[kind]
            fields[key], = struct.unpack_from(">" + fmt, raw, offset)
            offset = (offset + struct.calcsize(fmt) + 3) & ~3
        else:
            raise ValueError(f"unsupported IL-layout source field {name}.{key}:{kind}")
    if offset != len(raw):
        raise ValueError(f"source IL layout byte count {name}: {offset}/{len(raw)}")
    return fields


def schema_signature(obj):
    return [(n.m_Type, n.m_Name, n.m_Level, n.m_ByteSize, n.m_TypeFlags, n.m_MetaFlag, n.m_Version)
            for n in obj.get_typetree_nodes()]


def managed_signature_issues(nodes, ident):
    """Independent PC signature oracle; never import the converter's table."""
    expected = {"ColorRGBA": (0x200800, 1), "Vector2f": (0x200800, 1),
                "Vector3f": (0x200800, 1), "Rectf": (0x800, 2)}
    for entry in nodes:
        actual = entry.m_MetaFlag, entry.m_Version
        if entry.m_Type in expected and actual != expected[entry.m_Type]:
            yield (f"non-native managed signature {ident}/{entry.m_Name}:{entry.m_Type} "
                   f"flags={entry.m_MetaFlag:#x}, version={entry.m_Version}; "
                   f"expected flags={expected[entry.m_Type][0]:#x}, version={expected[entry.m_Type][1]}")


def audit_bundle(source: Path, before: Path, after: Path, layouts: dict, donors: list[Path], shader_dependency: Path):
    ps, old, pc = open_bundle(source, 10), open_bundle(before, 7), open_bundle(after, 7)
    report = dict(source_sha256=sha(source.read_bytes()), before_sha256=sha(before.read_bytes()),
                  after_sha256=sha(after.read_bytes()), objects=0, particles=[], managed=0, shaders=[],
                  targets=[], changed_raw_objects=[], changed_schema_objects=[], object_proofs=[], issues=[])
    issues = report["issues"]
    if set(old.files) != set(pc.files):
        raise ValueError("serialized file inventory changed")
    for name, sf in pc.files.items():
        baseline = old.files[name]
        if set(sf.objects) != set(baseline.objects) or [e.path for e in sf.externals] != [e.path for e in baseline.externals]:
            raise ValueError(f"PC graph/external inventory changed: {name}")
        original = ps.files.get(name)
        for pid, obj in sf.objects.items():
            report["objects"] += 1
            prev, ident = baseline.objects[pid], f"{name}#{pid}"
            report["object_proofs"].append(dict(object=ident, kind=obj.type.name,
                                                before_raw_sha256=sha(prev.get_raw_data()), after_raw_sha256=sha(obj.get_raw_data()),
                                                before_schema_sha256=sha(json.dumps(schema_signature(prev)).encode()),
                                                after_schema_sha256=sha(json.dumps(schema_signature(obj)).encode())))
            if (obj.type_id, obj.class_id) != (prev.type_id, prev.class_id):
                issues.append(f"changed object type {ident}")
            changed = obj.get_raw_data() != prev.get_raw_data()
            if changed:
                report["changed_raw_objects"].append(ident)
                if obj.type.name not in ("ParticleSystem", "Shader"):
                    issues.append(f"unrelated object bytes changed {ident}")
            if schema_signature(obj) != schema_signature(prev):
                report["changed_schema_objects"].append(ident)
                if obj.type.name != "MonoBehaviour":
                    issues.append(f"unrelated schema changed {ident}")
            if obj.type.name == "MonoBehaviour":
                report["managed"] += 1
                nodes = obj.get_typetree_nodes()
                if not nodes:
                    issues.append(f"missing managed schema {ident}")
                issues.extend(managed_signature_issues(nodes, ident))
                for i, entry in enumerate(nodes):
                    if entry.m_Type in FORBIDDEN:
                        issues.append(f"PS3 managed label {ident}/{entry.m_Name}:{entry.m_Type}")
                    if entry.m_Type == "Rectf":
                        names = [n.m_Name for n in nodes[i + 1:i + 5]]
                        if names != ["x", "y", "width", "height"]:
                            issues.append(f"non-native Rectf members {ident}: {names}")
            elif obj.type.name == "ParticleSystem":
                if original is None or pid not in original.objects:
                    issues.append(f"missing PS3 particle {ident}")
                    continue
                _, expected = decode(original.objects[pid])
                actual_offsets, previous_offsets = {}, {}
                _, actual = decode(obj, colour_offsets=actual_offsets)
                if expected != actual:
                    issues.append(f"particle RGBA channels differ {ident}")
                _, previous = decode(prev, colour_offsets=previous_offsets)
                expected_raw = bytearray(prev.get_raw_data())
                if actual_offsets != previous_offsets:
                    issues.append(f"particle field offsets changed {ident}")
                for path, rgba in expected.items():
                    at = previous_offsets[path]
                    expected_raw[at:at + 4] = bytes(rgba)
                if bytes(obj.get_raw_data()) != expected_raw:
                    issues.append(f"particle payload outside RGBA differs {ident}")
                fields = [{"path": path, "source_rgba": rgba, "pc_rgba": actual.get(path),
                           "before_rgba": previous.get(path)} for path, rgba in expected.items()]
                report["particles"].append(dict(object=ident, fields=fields,
                                                corrected=sum(previous.get(p) != v for p, v in expected.items())))
            elif obj.type.name == "Shader":
                value, _ = decode(obj)
                if any(s in value["m_Script"] for s in ("sce_vp_rsx", "sce_fp_rsx")):
                    issues.append(f"RSX shader remains {ident}")
                report["shaders"].append(dict(object=ident, name=value["m_Name"], script_sha256=sha(value["m_Script"].encode())))
    # Every original particle must be represented, including palindromic colours.
    expected_particles = {f"{name}#{o.path_id}" for name, f in ps.files.items() for o in f.objects.values() if o.type.name == "ParticleSystem"}
    if expected_particles != {p["object"] for p in report["particles"]}:
        issues.append("original particle inventory differs")
    for file_name, pid, script, fields in TARGETS.get(source.stem[:8], []):
        sf = pc.files[file_name] if file_name else next(iter(pc.files.values()))
        original = ps.files[sf.name].objects[pid]
        target = sf.objects[pid]
        values, _ = decode(target)
        source_values = ps3_fields(original, script, layouts)
        # Confirm the script/owner identities separately from the path ID table.
        game = sf.objects[values["m_GameObject"]["m_PathID"]]
        owner = decode(game)[0]["m_Name"]
        script_ref = values["m_Script"]
        script_files = {n.casefold(): f for n, f in pc.files.items()}
        if script_ref["m_FileID"]:
            for path in donors:
                script_files.update({n.casefold(): f for n, f in open_bundle(path, 7).files.items()})
        script_sf = sf if not script_ref["m_FileID"] else script_files[sf.externals[script_ref["m_FileID"] - 1].path.casefold()]
        if decode(script_sf.objects[script_ref["m_PathID"]])[0]["m_ClassName"] != script:
            issues.append(f"target script identity differs {sf.name}#{pid}")
        for field in fields:
            expected = source_values.get(field)
            evidence = "PS3 bundle + independently extracted IL layout"
            if script == "AsyncLoadSprite":
                if source_values:
                    issues.append("AsyncLoadSprite source layout unexpectedly nonempty")
                expected = {"color_": dict(r=1.0, g=1.0, b=1.0, a=1.0), "size_": dict(x=0.0, y=0.0)}[field]
                evidence = "existing PC compatibility default; absent in PS3 serialized layout"
            if values[field] != expected:
                issues.append(f"target value differs {sf.name}#{pid}/{field}")
            target_node = next(n for n in target.get_typetree_nodes() if n.m_Level == 1 and n.m_Name == field)
            label = target_node.m_Type
            required = {"moveRect_": "Rectf", "force_": "Vector3f", "hpRootPos_": "Vector3f", "size_": "Vector2f"}.get(field, "ColorRGBA")
            if label != required:
                issues.append(f"target type differs {sf.name}#{pid}/{field}: {label}")
            report["targets"].append(dict(object=f"{sf.name}#{pid}", owner=owner, script=script,
                                          field=field, type=label, meta_flag=target_node.m_MetaFlag,
                                          version=target_node.m_Version, value=values[field], evidence=evidence))
    if source.stem.startswith("2d9a23a1"):
        originals = open_bundle(shader_dependency, 10)
        original_sf, = originals.files.values()
        donor_shaders = {}
        for path in donors:
            for sf in open_bundle(path, 7).files.values():
                for obj in sf.objects.values():
                    if obj.type.name == "Shader":
                        val, _ = decode(obj)
                        donor_shaders.setdefault(val["m_Name"], val)
        # Locate the embedded shader file by its complete shader PID inventory.
        candidates = [sf for sf in pc.files.values() if {o.path_id for o in sf.objects.values() if o.type.name == "Shader"} == {326, 327, 328, 329, 330}]
        if len(candidates) != 1:
            issues.append("VS shader file identity differs")
        else:
            sf = candidates[0]
            for pid in (326, 327, 328, 329, 330):
                original, _ = decode(original_sf.objects[pid])
                actual, _ = decode(sf.objects[pid])
                name = original["m_Name"]
                if actual["m_Name"] != name:
                    issues.append(f"shader silently substituted #{pid}: {name!r}")
                if pid != 327:
                    if actual != donor_shaders[name]:
                        issues.append(f"native PC shader differs #{pid}")
                else:
                    # Independent semantic oracle for the audited fixed-function pass.
                    text = actual["m_Script"]
                    prefix = original["m_Script"].replace("\r\n", "\n").split('Program "vp" {')[0]
                    expected = prefix + '  SetTexture [_MainTex] { ConstantColor [_Color] combine texture * constant }\n }\n}\n}\n'
                    if text != expected or {k: v for k, v in actual.items() if k != "m_Script"} != {k: v for k, v in original.items() if k != "m_Script"}:
                        issues.append("Transparent Constant PC pass differs")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "before", "after", "layouts", "shader-dependency", "report"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--donor", type=Path, action="append", required=True)
    args = parser.parse_args()
    report = audit_bundle(args.source, args.before, args.after, json.loads(args.layouts.read_bytes()), args.donor, args.shader_dependency)
    args.report.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf8")
    print(json.dumps({k: report[k] for k in ("objects", "managed", "issues")}))
    return int(bool(report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
