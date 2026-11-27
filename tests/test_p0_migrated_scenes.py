"""P0 binary regression oracles and transactional delivery gates.

Real archive checks are opt-in through ONI_P0_SCENES_DELIVERY only. No private
drive defaults, client startup, database or service access occurs here.
"""
from __future__ import annotations

import importlib.util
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
        self.assertEqual(nodes[1].m_Type, "Rect")  # input PS3 schema is never mutated

    def test_ps3_il_layout_reader_matches_nonzero_rect_and_vector(self):
        raw = b"\0" * 24 + struct.pack(">7f", -580, -250, 1120, 500, 128, -128, 0)
        obj = RawObject(raw, [], ">")
        value = oracle.ps3_fields(obj, "minoObj", {"minoObj": [("moveRect_", "unity:UnityEngine.Rect"), ("force_", "unity:UnityEngine.Vector3")]})
        self.assertEqual(value["moveRect_"]["width"], 1120)
        self.assertEqual(value["force_"], dict(x=128, y=-128, z=0))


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
