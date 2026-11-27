"""P0 binary regression oracles and transactional delivery gates.

Real archive checks are opt-in through ONI_P0_SCENES_DELIVERY only. No private
drive defaults, client startup, database or service access occurs here.
"""
from __future__ import annotations

import importlib.util
import contextlib
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import audit_p0_migrated_scenes as oracle
from tools import p0_migrated_scene_delivery as delivery
from tools import p0_scene_repair as repair
from tools import port_ps3_vs_setting as vs


def field(typ, name, level, size=-1, flags=0):
    return SimpleNamespace(m_Type=typ, m_Name=name, m_Level=level, m_ByteSize=size,
                           m_MetaFlag=flags, m_TypeFlags=0, m_Index=0, m_Version=1)


class RawObject:
    path_id = 123

    def __init__(self, raw, nodes, endian):
        self.raw, self.nodes = raw, nodes
        self.assets_file = SimpleNamespace(header=SimpleNamespace(endian=endian))

    def get_raw_data(self):
        return memoryview(self.raw)

    def get_typetree_nodes(self):
        return self.nodes


class IndependentOracleTests(unittest.TestCase):
    def test_rgba_is_four_channels_even_when_endian_integer_looks_equal(self):
        for label in ("ColorRGBA", "ColorRGBA32"):
            nodes = [field("ParticleSystem", "Base", 0), field(label, "key0", 1, 4), field("UInt32", "rgba", 2, 4)]
            source = RawObject(bytes([101, 0, 0, 137]), nodes, ">")
            good = RawObject(bytes([101, 0, 0, 137]), nodes, "<")
            bad = RawObject(bytes([137, 0, 0, 101]), nodes, "<")
            self.assertEqual(oracle.decode(source)[1], oracle.decode(good)[1])
            self.assertNotEqual(oracle.decode(source)[1], oracle.decode(bad)[1])
            # This was the old self-consistency trap: equal integers, wrong RGBA.
            self.assertEqual(oracle.decode(source)[0], oracle.decode(bad)[0])

    def test_array_colour_paths_and_float_colours_are_distinguished(self):
        nodes = [field("ParticleSystem", "Base", 0), field("vector", "gradients", 1),
                 field("Array", "Array", 2), field("int", "size", 3, 4),
                 field("ColorRGBA32", "data", 3, 4), field("UInt32", "rgba", 4, 4),
                 field("ColorRGBA", "floatColour", 1, 16)]
        nodes += [field("float", axis, 2, 4) for axis in "rgba"]
        raw = struct.pack(">i", 2) + bytes([255, 255, 255, 0, 101, 0, 0, 137]) + struct.pack(">4f", 1, 0.5, 0, 1)
        offsets = {}
        value, channels = oracle.decode(RawObject(raw, nodes, ">"), colour_offsets=offsets)
        self.assertEqual(channels, {"gradients/0": [255, 255, 255, 0], "gradients/1": [101, 0, 0, 137]})
        self.assertEqual(len(list(repair.packed_colour_paths(nodes, value))), 2)
        self.assertEqual(offsets, {"gradients/0": 4, "gradients/1": 8})

    def test_independent_decoder_refuses_unaccounted_bytes(self):
        obj = RawObject(b"\0" * 8, [field("UInt32", "rgba", 0, 4)], ">")
        with self.assertRaisesRegex(ValueError, "byte count"):
            oracle.decode(obj)

    def test_unknown_shader_cannot_fall_back(self):
        obj = SimpleNamespace(path_id=999)
        with patch.object(repair, "read_tree", return_value=({"m_Name": "Unknown PS3 shader"}, 0)):
            with self.assertRaisesRegex(ValueError, "no verified native PC shader"):
                repair.pc_shader(obj, {"Sprite Vertex Colored, Fast": {}})

    def test_rect_normalization_preserves_unrelated_xywh_structs(self):
        nodes = [field("MonoBehaviour", "Base", 0), field("Rect", "rect", 1, 16)]
        nodes += [field("float", axis, 2, 4) for axis in "xywh"]
        nodes += [field("Generic Mono", "custom", 1, 16)]
        nodes += [field("float", axis, 2, 4) for axis in "xywh"]
        value = dict(rect=dict(x=1, y=2, w=3, h=4), custom=dict(x=5, y=6, w=7, h=8))
        repair.pc_rect_values(value, nodes)
        self.assertEqual(value["rect"], dict(x=1, y=2, width=3, height=4))
        self.assertEqual(value["custom"], dict(x=5, y=6, w=7, h=8))

    @unittest.skipUnless(importlib.util.find_spec("UnityPy"), "optional UnityPy analysis dependency unavailable")
    def test_rect_members_and_nested_struct_types_become_native(self):
        nodes = [field("MonoBehaviour", "Base", 0), field("Rect", "moveRect_", 1, 16)]
        nodes += [field("float", axis, 2, 4) for axis in "xywh"]
        nodes += [field("Vector3", "data", 3, 12), field("Color", "tint", 1, 16), field("Vector2", "size", 1, 8)]
        result = repair.pc_managed_nodes(nodes)
        self.assertFalse(any(n.m_Type in oracle.FORBIDDEN for n in result))
        self.assertEqual([n.m_Name for n in result[2:6]], ["x", "y", "width", "height"])
        self.assertEqual([n.m_Type for n in result[-3:]], ["Vector3f", "ColorRGBA", "Vector2f"])
        self.assertEqual((result[1].m_MetaFlag, result[1].m_Version), (0x800, 2))
        for entry in result[-3:]:
            self.assertEqual((entry.m_MetaFlag, entry.m_Version), (0x200800, 1))
        self.assertEqual(nodes[1].m_Type, "Rect")  # input PS3 schema is never mutated

    def test_signature_oracle_rejects_correct_names_with_wrong_flags_or_version(self):
        for typ, flags, version in (("ColorRGBA", 0x200800, 1), ("Vector2f", 0x200800, 1),
                                    ("Vector3f", 0x200800, 1), ("Rectf", 0x800, 2)):
            with self.subTest(type=typ):
                entry = field(typ, "target", 1, 16, flags)
                entry.m_Version = version
                self.assertEqual(list(oracle.managed_signature_issues([entry], "test#1")), [])
                entry.m_MetaFlag = 0
                self.assertTrue(list(oracle.managed_signature_issues([entry], "test#1")))
                entry.m_MetaFlag, entry.m_Version = flags, version + 1
                self.assertTrue(list(oracle.managed_signature_issues([entry], "test#1")))

    def test_ps3_il_layout_reader_matches_nonzero_rect_and_vector(self):
        raw = b"\0" * 24 + struct.pack(">7f", -580, -250, 1120, 500, 128, -128, 0)
        obj = RawObject(raw, [], ">")
        value = oracle.ps3_fields(obj, "minoObj", {"minoObj": [("moveRect_", "unity:UnityEngine.Rect"), ("force_", "unity:UnityEngine.Vector3")]})
        self.assertEqual(value["moveRect_"]["width"], 1120)
        self.assertEqual(value["force_"], dict(x=128, y=-128, z=0))


class VsPortPathTests(unittest.TestCase):
    def setUp(self):
        self.port = vs.VsSettingPort.__new__(vs.VsSettingPort)
        self.port.builtin, self.port.shaders = {48: ["PC Shader schema"]}, {}

    def test_shader_dispatch_uses_native_donor_without_parent_fallback(self):
        obj = SimpleNamespace(type=SimpleNamespace(name="Shader"), class_id=48, path_id=326)
        donor = {"m_Name": "Pyd grayScale", "m_Script": "native PC"}
        self.port.shaders[donor["m_Name"]] = donor
        with patch.object(repair, "read_tree", return_value=({"m_Name": donor["m_Name"]}, 0)), \
                patch.object(vs, "pc_shader", wraps=repair.pc_shader) as shader, \
                patch.object(vs.LotteryScenePort, "native_object") as parent:
            value, schema = self.port.native_object(obj, set())
        self.assertEqual(value, donor)
        self.assertIsNot(value, donor)
        self.assertEqual(schema, self.port.builtin[48])
        shader.assert_called_once_with(obj, self.port.shaders)
        parent.assert_not_called()

    def test_missing_shader_dispatch_fails_closed_even_with_fallback_available(self):
        obj = SimpleNamespace(type=SimpleNamespace(name="Shader"), class_id=48, path_id=999)
        self.port.shaders["Sprite Vertex Colored, Fast"] = {"m_Name": "fallback"}
        with patch.object(repair, "read_tree", return_value=({"m_Name": "missing"}, 0)), \
                patch.object(vs.LotteryScenePort, "native_object") as parent:
            with self.assertRaisesRegex(ValueError, "no verified native PC shader"):
                self.port.native_object(obj, set())
        parent.assert_not_called()

    def test_particle_dispatch_repairs_channels_and_selects_pc_or_source_schema(self):
        nodes = [field("ParticleSystem", "Base", 0), field("ColorRGBA", "key0", 1, 4), field("UInt32", "rgba", 2, 4)]
        obj = RawObject(bytes([255, 255, 255, 0]), nodes, ">")
        obj.type, obj.class_id = SimpleNamespace(name="ParticleSystem"), 198
        for native in (False, True):
            with self.subTest(native_schema=native):
                if native:
                    self.port.builtin[198] = ["PC Particle schema"]
                with patch.object(repair, "read_tree", side_effect=lambda item: ({"key0": {"rgba": 0xFFFFFF00}}, 0)), \
                        patch.object(vs, "repair_particle", wraps=repair.repair_particle) as particle:
                    value, schema = self.port.native_object(obj, set())
                self.assertEqual(value["key0"]["rgba"], 0x00FFFFFF)
                self.assertEqual(schema, self.port.builtin[198] if native else nodes)
                particle.assert_called_once_with(obj, obj)

    @unittest.skipUnless(importlib.util.find_spec("UnityPy"), "optional UnityPy analysis dependency unavailable")
    def test_managed_fallback_uses_pc_schema_and_rect_native_helpers(self):
        self.port.native, self.port.head = {}, [field("MonoBehaviour", "Base", 0)]
        self.port.to_layout = {"minoObj": [("moveRect_", "unity:UnityEngine.Rect"), ("force_", "unity:UnityEngine.Vector3")]}
        value = dict(moveRect_=dict(x=-580, y=-250, w=1120, h=500), force_=dict(x=128, y=-128, z=0))
        obj = SimpleNamespace(path_id=527)
        with patch.object(vs.LotteryScenePort, "managed", return_value=(deepcopy(value), [])), \
                patch.object(vs, "managed_schema", wraps=vs.managed_schema) as schema, \
                patch.object(vs, "pc_rect_values", wraps=repair.pc_rect_values) as rects, \
                patch.object(vs, "pc_managed_nodes", wraps=repair.pc_managed_nodes) as nodes:
            result, emitted = self.port.managed(obj, "minoObj")
        schema.assert_called_once_with(self.port.head, self.port.to_layout["minoObj"], self.port.to_layout, pc=True)
        rects.assert_called_once()
        nodes.assert_called_once()
        self.assertEqual(result["moveRect_"], dict(x=-580, y=-250, width=1120, height=500))
        self.assertEqual(result["force_"], value["force_"])
        self.assertEqual(list(oracle.managed_signature_issues(emitted, "minoObj")), [])
        self.assertEqual(emitted[1].m_Type, "Rectf")

    @unittest.skipUnless(importlib.util.find_spec("UnityPy"), "optional UnityPy analysis dependency unavailable")
    def test_async_managed_path_preserves_pc_defaults_and_native_signatures(self):
        self.port.head = [field("MonoBehaviour", "Base", 0)]
        self.port.from_layout = {"AsyncLoadSprite": []}
        self.port.to_layout = {"AsyncLoadSprite": [("color_", "unity:UnityEngine.Color"), ("size_", "unity:UnityEngine.Vector2")]}
        with patch.object(vs, "read_managed", return_value={}):
            result, emitted = self.port.managed(SimpleNamespace(path_id=658), "AsyncLoadSprite")
        self.assertEqual(result["color_"], dict(r=1, g=1, b=1, a=1))
        self.assertEqual(result["size_"], dict(x=0, y=0))
        self.assertEqual(list(oracle.managed_signature_issues(emitted, "AsyncLoadSprite")), [])


class DeliveryGateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.runtime, self.package = self.root / "target", self.root / "delivery"
        self.manifest = {"entries": []}
        for i, key in enumerate(repair.SOURCES):
            relative = f"assets/pc/bundles/scene/{key}.unity3d"
            old, new = b"old-" + bytes([i]), b"new-" + bytes([i])
            for path, raw in ((self.runtime / relative, old), (self.package / "previous" / key, old), (self.package / "new" / key, new)):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
            self.manifest["entries"].append(dict(target=relative, previous="previous/" + key,
                                                 candidate="new/" + key, before=delivery.fingerprint(self.package / "previous" / key),
                                                 after=delivery.fingerprint(self.package / "new" / key)))

    def test_install_and_rollback_are_exact_for_all_six_and_keep_backups(self):
        self.assertEqual(delivery.apply_verified(self.manifest, self.package, self.runtime), 6)
        self.assertEqual(delivery.apply_verified(self.manifest, self.package, self.runtime, rollback=True), 6)
        for e in self.manifest["entries"]:
            self.assertEqual(delivery.fingerprint(self.runtime / e["target"]), e["before"])
            self.assertEqual(delivery.fingerprint(self.package / e["previous"]), e["before"])

    def test_last_preimage_mismatch_prevents_every_write(self):
        (self.runtime / self.manifest["entries"][-1]["target"]).write_bytes(b"later user change")
        with self.assertRaisesRegex(ValueError, "preimage gate refused"):
            delivery.apply_verified(self.manifest, self.package, self.runtime)
        self.assertEqual(delivery.fingerprint(self.runtime / self.manifest["entries"][0]["target"]), self.manifest["entries"][0]["before"])

    def test_rollback_refuses_later_edits_before_any_write(self):
        delivery.apply_verified(self.manifest, self.package, self.runtime)
        (self.runtime / self.manifest["entries"][-1]["target"]).write_bytes(b"later user change")
        with self.assertRaisesRegex(ValueError, "postimage gate refused"):
            delivery.apply_verified(self.manifest, self.package, self.runtime, rollback=True)
        self.assertEqual(delivery.fingerprint(self.runtime / self.manifest["entries"][0]["target"]), self.manifest["entries"][0]["after"])

    def test_payload_tamper_prevents_every_write(self):
        (self.package / self.manifest["entries"][-1]["candidate"]).write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "payload changed"):
            delivery.apply_verified(self.manifest, self.package, self.runtime)
        self.assertEqual(delivery.fingerprint(self.runtime / self.manifest["entries"][0]["target"]), self.manifest["entries"][0]["before"])

    def test_write_failure_restores_already_replaced_targets(self):
        original, calls = delivery.replace_bytes, []

        def fail_second(target, raw):
            calls.append(target)
            if len(calls) == 2:
                raise OSError("injected replacement failure")
            original(target, raw)

        with patch.object(delivery, "replace_bytes", side_effect=fail_second):
            with self.assertRaisesRegex(OSError, "injected"):
                delivery.apply_verified(self.manifest, self.package, self.runtime)
        for e in self.manifest["entries"]:
            self.assertEqual(delivery.fingerprint(self.runtime / e["target"]), e["before"])

    def test_path_escape_is_rejected(self):
        self.manifest["entries"][0]["target"] = "../outside.unity3d"
        with self.assertRaisesRegex(ValueError, "unsafe delivery path"):
            delivery.apply_verified(self.manifest, self.package, self.runtime)

    def test_unmerged_source_gate_refuses_installation(self):
        with patch.object(delivery.subprocess, "run", return_value=SimpleNamespace(stdout=b"unmerged")):
            with self.assertRaisesRegex(ValueError, "not been merged"):
                delivery.merged_source_gate({"source_gate": {"tools/example.py": "0" * 64}}, self.root)

    def test_merge_gate_handles_windows_checkout_line_endings(self):
        expected = delivery.tool_digest(b"print('ok')\r\n")
        with patch.object(delivery.subprocess, "run", return_value=SimpleNamespace(stdout=b"print('ok')\n")):
            delivery.merged_source_gate({"source_gate": {"tools/example.py": expected}}, self.root)

    def test_overlap_is_rejected_in_both_directions_before_verification_or_writes(self):
        for package, runtime in ((self.package, self.package), (self.root, self.runtime), (self.package, self.root)):
            with self.subTest(package=package, runtime=runtime), \
                    patch.object(delivery, "verify") as verify, patch.object(delivery, "replace_bytes") as write:
                with self.assertRaisesRegex(ValueError, "must not overlap"):
                    delivery.apply_delivery(package, runtime, self.root)
                with self.assertRaisesRegex(ValueError, "must not overlap"):
                    delivery.apply_verified(self.manifest, package, runtime)
                verify.assert_not_called()
                write.assert_not_called()

    def test_missing_merged_tool_has_readable_cli_error_without_traceback(self):
        failure = delivery.subprocess.CalledProcessError(128, ["git", "show"], stderr=b"fatal: path does not exist")
        args = ["p0_migrated_scene_delivery.py", "--install", "--delivery", str(self.package),
                "--runtime-root", str(self.runtime), "--repo", str(self.root)]
        errors = io.StringIO()
        with patch.object(delivery.sys, "argv", args), \
                patch.object(delivery, "verify", return_value={"source_gate": {"tools/missing.py": "0" * 64}}), \
                patch.object(delivery.subprocess, "run", side_effect=failure), contextlib.redirect_stderr(errors):
            result = delivery.main()
        self.assertEqual(result, 1)
        self.assertIn("Cannot read merged P0 tool origin/main:tools/missing.py", errors.getvalue())
        self.assertIn("fetch origin and merge", errors.getvalue())
        self.assertNotIn("Traceback", errors.getvalue())


class ArchivedDeliveryTests(unittest.TestCase):
    def setUp(self):
        configured = os.environ.get("ONI_P0_SCENES_DELIVERY")
        if not configured:
            self.skipTest("ONI_P0_SCENES_DELIVERY not configured")
        if not importlib.util.find_spec("UnityPy"):
            self.skipTest("optional UnityPy analysis dependency unavailable")
        self.package = Path(configured)
        if not (self.package / "p0-scenes-manifest.json").is_file():
            self.skipTest("configured P0 delivery manifest unavailable")

    def test_all_six_packages_pass_independent_oracle(self):
        manifest = delivery.verify(self.package)
        self.assertEqual(len(manifest["entries"]), 6)

    def test_old_preimages_are_rejected_for_each_reported_defect(self):
        m = json.loads((self.package / "p0-scenes-manifest.json").read_bytes())
        layouts = json.loads((self.package / m["layouts"]).read_bytes())
        for e in m["entries"]:
            with self.subTest(bundle=e["logical"]):
                previous = self.package / e["previous"]
                report = oracle.audit_bundle(self.package / e["source"], previous, previous, layouts,
                                              [self.package / p for p in m["donors"]], self.package / m["shader_dependency"])
                self.assertTrue(report["issues"])
                if e["key"][:8] in ("3b824679", "b4fb0f45", "245bc99a"):
                    self.assertTrue(any("particle RGBA" in issue for issue in report["issues"]))
                if e["key"][:8] in ("2d9a23a1", "3b824679", "cff3aca0", "05b17454"):
                    self.assertTrue(any("PS3 managed label" in issue for issue in report["issues"]))
                if e["key"].startswith("2d9a23a1"):
                    self.assertTrue(any("shader silently substituted" in issue for issue in report["issues"]))


if __name__ == "__main__":
    unittest.main()
