"""Synthetic typed-color/withdrawal tests; real packages are env-var-only."""
from copy import deepcopy
import json
import os
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import audit_battle_vfx as audit
from tools import battle_vfx_delivery as delivery
from tools.port_ps3_battle_scene import convert_color32, packed_colors


def node(level, typ, name, size=-1):
    return SimpleNamespace(m_Level=level, m_Type=typ, m_Name=name, m_ByteSize=size)


def packed(level, name, typ="ColorRGBA"):
    return [node(level, typ, name, 4), node(level + 1, "UInt32", "rgba", 4)]


class PackedColorTests(unittest.TestCase):
    def test_vertex_color_offset_with_and_without_normals(self):
        for mask, offset, stride in ((13, 12, 24), (15, 24, 36), (31, 24, 44)):
            raw = bytearray(stride * 2)
            raw[offset:offset + 4] = b"RGBA"
            raw[stride + offset:stride + offset + 4] = b"rgba"
            vertex = dict(m_CurrentChannels=mask, m_DataSize=raw, **{"m_Streams[0]": dict(stride=stride)})
            self.assertEqual(audit.mesh_color_bytes(vertex), b"RGBArgba")
        self.assertEqual(audit.mesh_color_bytes(dict(m_CurrentChannels=11)), b"")

    def test_alpha_fade_uses_physical_rgba_bytes(self):
        for number in (0xffffff00, 0xffffb700, 0xfff40081, 0x12345678, 0, 0xffffffff):
            with self.subTest(number=number):
                value = dict(rgba=number)
                self.assertEqual(convert_color32(value, packed(0, "Base")), int(number != int.from_bytes(number.to_bytes(4, "big"), "little")))
                self.assertEqual(struct.pack("<I", value["rgba"]), struct.pack(">I", number))

    def test_all_modules_are_type_driven_and_non_colors_survive(self):
        modules = ("InitialModule", "ColorModule", "ColorBySpeedModule", "futureModule")
        nodes = [node(0, "ParticleSystem", "Base")]
        value = {}
        for module in modules:
            nodes += [node(1, "Module", module), node(2, "MinMaxGradient", "startColor")]
            nodes += packed(3, "key0") + [node(3, "UInt32", "randomSeed", 4)]
            value[module] = dict(startColor=dict(key0=dict(rgba=0xffffff00), randomSeed=0x12345678))
        self.assertEqual(convert_color32(value, nodes), len(modules))
        for module in modules:
            self.assertEqual(value[module]["startColor"], dict(key0=dict(rgba=0x00ffffff), randomSeed=0x12345678))

    def test_float_color_and_untyped_rgba_are_untouched(self):
        nodes = [node(0, "Material", "Base"), node(1, "ColorRGBA", "floatColor", 16)]
        nodes += [node(2, "float", key, 4) for key in "rgba"]
        nodes += [node(1, "Unknown", "other"), node(2, "UInt32", "rgba", 4)]
        value = dict(floatColor=dict(r=1., g=.5, b=.2, a=0.), other=dict(rgba=0xffffff00))
        before = deepcopy(value)
        self.assertEqual(convert_color32(value, nodes), 0)
        self.assertEqual(value, before)

    def test_vector_mesh_color_and_map_value(self):
        nodes = [node(0, "Mesh", "Base"), node(1, "vector", "m_Colors"),
                 node(2, "Array", "Array"), node(3, "SInt32", "size", 4)] + packed(3, "data", "ColorRGBA32")
        value = dict(m_Colors=[dict(rgba=0xffffb700), dict(rgba=0xfff40081)])
        self.assertEqual(convert_color32(value, nodes), 2)
        self.assertEqual(value["m_Colors"], [dict(rgba=0x00b7ffff), dict(rgba=0x8100f4ff)])
        nodes = [node(0, "map", "Base"), node(1, "Array", "Array"), node(2, "SInt32", "size", 4),
                 node(2, "pair", "data"), node(3, "string", "first")] + packed(3, "second")
        value = [("color", dict(rgba=0xffffff00))]
        self.assertEqual(convert_color32(value, nodes), 1)
        self.assertEqual(value, [("color", dict(rgba=0x00ffffff))])

    def test_same_endian_and_roundtrip(self):
        value = dict(rgba=0x12345678)
        nodes = packed(0, "Base")
        self.assertEqual(convert_color32(value, nodes, ">", ">"), 0)
        convert_color32(value, nodes)
        convert_color32(value, nodes, "<", ">")
        self.assertEqual(value["rgba"], 0x12345678)

    def test_invalid_typed_layout_and_integer_fail_closed(self):
        for number in (-1, 2**32, True, 1.5):
            with self.subTest(number=number), self.assertRaises(ValueError):
                convert_color32(dict(rgba=number), packed(0, "Base"))
        with self.assertRaises(ValueError):
            convert_color32(dict(rgba=1), [node(0, "ColorRGBA32", "Base", 4)])
        with self.assertRaises(ValueError):
            convert_color32(dict(rgba=1), packed(0, "Base"), "invalid", "<")

    def test_audit_rejects_original_wrong_pc_channels(self):
        nodes = [node(0, "ParticleSystem", "Base"), node(1, "PPtr<GameObject>", "m_GameObject", 8),
                 node(2, "SInt32", "m_FileID", 4), node(2, "SInt32", "m_PathID", 4)] + packed(1, "color")
        original = dict(m_GameObject=dict(m_FileID=0, m_PathID=42), color=dict(rgba=0xffffff00))
        source_obj = SimpleNamespace(type=SimpleNamespace(name="ParticleSystem"), get_typetree_nodes=lambda: nodes)
        target_obj = SimpleNamespace(type=SimpleNamespace(name="ParticleSystem"), get_typetree_nodes=lambda: nodes)
        source = SimpleNamespace(objects={1: source_obj}, header=SimpleNamespace(endian=">"))
        target = SimpleNamespace(objects={1: target_obj}, header=SimpleNamespace(endian="<"))
        with patch.object(audit, "read_tree", return_value=(original, 0)), self.assertRaisesRegex(ValueError, "RGBA channel mismatch"):
            audit.audit_pair(source, target)
        actual = deepcopy(original)
        convert_color32(actual, nodes)
        with patch.object(audit, "read_tree", side_effect=[(original, 0), (actual, 0)]):
            result = audit.audit_pair(source, target)
        self.assertEqual(result["corrected_fields"], 1)


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.root, self.runtime = base / "delivery", base / "runtime"
        (self.runtime / "server/app").mkdir(parents=True)
        (self.runtime / "assets/pc").mkdir(parents=True)
        self.root.mkdir()
        self.bgms = {name: delivery.sha(name.encode()) for name in delivery.BGM}
        self.addCleanup(patch.stopall)
        patch.object(delivery, "BGM", self.bgms).start()
        rows = []
        for rel in sorted(delivery.TARGETS):
            logical = next((name for name in self.bgms if name in ("mm_14", "mm_15")
                            and rel.endswith(delivery.relative_asset("battle_bgm", name))), "vsBattleAssets")
            data = logical.encode()
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            old = None
            if logical == "vsBattleAssets":
                old = dict(bytes=3, sha256=delivery.sha(b"old"))
                for prefix in (self.runtime, self.root / "previous"):
                    path = prefix / rel
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(b"old")
            rows.append(dict(runtime_path=rel, logical=logical, provenance="repacked_original", bytes=len(data),
                             sha256=delivery.sha(data), previous=old, rollback="restore" if old else "delete"))
        (self.root / "vfx-audit.json").write_bytes(b"audit")
        self.manifest = dict(schema="battle-vfx-delivery-v1", files=rows,
                             audit_sha256=delivery.sha(b"audit"), merge_gate=[dict(path=p, sha256="pending") for p in delivery.GATE_FILES])
        self.save()

    def save(self):
        (self.root / delivery.MANIFEST).write_text(json.dumps(self.manifest), encoding="utf-8")

    def test_exact_three_files_install_and_rollback_absent_bgm(self):
        with patch.object(delivery, "require_merged") as gate:
            self.assertEqual(delivery.sync(self.root, self.runtime, Path(self.temp.name))["files"], 3)
            gate.assert_called_once()
        self.assertEqual((self.runtime / delivery.PREFABS).read_bytes(), b"vsBattleAssets")
        delivery.sync(self.root, self.runtime, Path(self.temp.name), rollback=True)
        self.assertEqual((self.runtime / delivery.PREFABS).read_bytes(), b"old")
        for rel in delivery.TARGETS - {delivery.PREFABS}:
            self.assertFalse((self.runtime / rel).exists())

    def test_unmerged_gate_and_drift_prevent_any_write(self):
        with patch.object(delivery, "require_merged", side_effect=ValueError("unmerged")), self.assertRaisesRegex(ValueError, "unmerged"):
            delivery.sync(self.root, self.runtime, Path(self.temp.name))
        (self.runtime / delivery.PREFABS).write_bytes(b"new user change")
        with patch.object(delivery, "require_merged"), self.assertRaisesRegex(ValueError, "target drift"):
            delivery.sync(self.root, self.runtime, Path(self.temp.name))
        for rel in delivery.TARGETS - {delivery.PREFABS}:
            self.assertFalse((self.runtime / rel).exists())

    def test_allowlist_tamper_and_corrupt_backup_rejected(self):
        self.manifest["files"][0]["runtime_path"] = "../escaped"
        self.save()
        with self.assertRaisesRegex(ValueError, "allowlist"):
            delivery.verify(self.root)

    def test_backup_corruption_rejected(self):
        (self.root / "previous" / delivery.PREFABS).write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "preimage"):
            delivery.verify(self.root)

    def test_merge_gate_source_digest_ignores_windows_line_endings(self):
        lf, crlf = self.root / "lf.py", self.root / "crlf.py"
        lf.write_bytes(b"first\nsecond\n")
        crlf.write_bytes(b"first\r\nsecond\r\n")
        self.assertEqual(delivery.source_fingerprint(lf), delivery.source_fingerprint(crlf))

    def test_failed_partial_write_restores_preimages(self):
        write = delivery.atomic_write
        calls = 0
        def fail_once(path, data):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("simulated disk write failure")
            write(path, data)
        with patch.object(delivery, "require_merged"), patch.object(delivery, "atomic_write", side_effect=fail_once):
            with self.assertRaises(OSError):
                delivery.sync(self.root, self.runtime, Path(self.temp.name))
        self.assertEqual((self.runtime / delivery.PREFABS).read_bytes(), b"old")
        for rel in delivery.TARGETS - {delivery.PREFABS}:
            self.assertFalse((self.runtime / rel).exists())


class RealBattlePackagesTests(unittest.TestCase):
    def test_full_ps3_pc_channels_materials_curves_meshes_textures_and_renderers(self):
        keys = ("ONISOUL_BATTLE_PS3_ROOT", "ONISOUL_BATTLE_PC_PREFABS", "ONISOUL_BATTLE_PC_SCENE", "ONISOUL_BATTLE_PC_GLOBAL",
                "ONISOUL_BATTLE_PS3_BUILTINS", "ONISOUL_BATTLE_PC_BUILTINS")
        missing = [key for key in keys if not os.environ.get(key)]
        if missing:
            self.skipTest("set explicit real-package variables: " + ", ".join(missing))
        paths = [Path(os.environ[key]) for key in keys]
        if not all(path.exists() for path in paths):
            self.skipTest("configured real-package input is unavailable")
        result = audit.audit(*paths)
        self.assertEqual(result["issues"], [])
        self.assertEqual(result["builtin_alpha"]["issues"], [])
        self.assertEqual(len(result["particle_renderers"]), 360)
        prefab = next(v for v in result["bundles"].values() if v["corrected_fields"])
        self.assertEqual(prefab["affected_objects"], {"ParticleSystem": 327})
        self.assertEqual(prefab["corrected_fields"], 770)
        self.assertEqual(prefab["packed_fields"], 19440)
        particles = [row for row in prefab["objects"] if row["kind"] == "ParticleSystem"]
        for fragment in ("eff_VS_Start_0001", *(f"eff_Round_Name_00{i}" for i in range(1, 6)),
                         "Reincar_eff_L", "Reincar_eff_R", "Particlebackmist", "Particleshock",
                         "eff_Card_Down_001", "eff_Card_Nutral_001", "eff_Card_UP_001"):
            rows = [row for row in particles if fragment in row["hierarchy"]]
            self.assertTrue(rows, fragment)
            self.assertTrue(any(row["corrected"] for row in rows), fragment)

    def test_real_delivery_exact_pins_and_preimages(self):
        value = os.environ.get("ONISOUL_BATTLE_DELIVERY_DIR")
        if not value or not Path(value).is_dir():
            self.skipTest("set ONISOUL_BATTLE_DELIVERY_DIR to an available offline delivery")
        result = delivery.verify(Path(value))
        self.assertEqual(len(result["files"]), 3)
        self.assertFalse(result["installed"])


if __name__ == "__main__":
    unittest.main()
