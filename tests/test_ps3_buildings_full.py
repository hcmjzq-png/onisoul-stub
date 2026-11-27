"""Exact building-port evidence and reversible installation regression guards.

Real input tests are env-var-only and skip cleanly when inputs are absent.
Synthetic tests use temporary files and never inspect a game installation.
"""
from __future__ import annotations

import importlib.util
import json
import os
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from tools import manage_ps3_buildings_full as manager
from tools.port_ps3_buildings_full import build
from tools.verify_ps3_buildings_full import (
    GROUPS, SOURCE, check_mesh, filename, load_sf, sha,
    table_groups, texture_pixels, texture_size, verify_pair,
)

MEDIA = all(importlib.util.find_spec(n) is not None for n in ("UnityPy", "PIL"))


def mesh() -> dict:
    v = {"m_CurrentChannels": 43, "m_VertexCount": 2,
         "m_DataSize": struct.pack(">24f", *([1.0, -2.0, 3.0, 0.0, 1.0, 0.0, .25, .75, 1.0, 0.0, 0.0, -1.0] * 2))}
    for i in range(4):
        v[f"m_Streams[{i}]"] = {"channelMask": 43 if i == 0 else 0, "offset": 0,
                                "stride": 48 if i == 0 else 0, "align": 16}
    return {"m_VertexData": v, "m_MeshCompression": 0, "m_Skin": [], "m_BindPose": [],
            "m_CompressedMesh": {"m_Colors": {"m_NumItems": 0}},
            "m_IndexBuffer": struct.pack(">2H", 0, 1),
            "m_SubMeshes": [{"firstByte": 0, "indexCount": 2, "triangleCount": 0}]}


class MeshHardChecks(unittest.TestCase):
    def test_original_stream_alignment_is_metadata_not_an_extra_vertex(self):
        self.assertEqual(check_mesh(mesh(), ">"), {"vertices": 2, "indices": 2, "triangles": 0})

    def test_rejects_nan_indices_submesh_overrun_and_unknown_stream(self):
        for change in ("nan", "index", "submesh", "stride", "packed"):
            with self.subTest(change=change):
                value = mesh()
                if change == "nan":
                    value["m_VertexData"]["m_DataSize"] = struct.pack(">f", float("nan")) + value["m_VertexData"]["m_DataSize"][4:]
                elif change == "index":
                    value["m_IndexBuffer"] = struct.pack(">2H", 0, 2)
                elif change == "submesh":
                    value["m_SubMeshes"][0]["indexCount"] = 3
                elif change == "stride":
                    value["m_VertexData"]["m_Streams[0]"]["stride"] = 52
                else:
                    value["m_CompressedMesh"]["m_Colors"]["m_NumItems"] = 1
                with self.assertRaises(ValueError):
                    check_mesh(value, ">")


@unittest.skipUnless(MEDIA, "optional UnityPy/Pillow media environment unavailable")
class TextureHardChecks(unittest.TestCase):
    def tree(self, fmt, width, height, data):
        return {"m_Width": width, "m_Height": height, "m_TextureFormat": fmt,
                "m_MipMap": False, "m_CompleteImageSize": len(data), "image data": data}

    def test_rgb565_endian_golden_red_green_blue(self):
        src = self.tree(7, 3, 1, struct.pack(">3H", 0xf800, 0x07e0, 0x001f))
        pc = self.tree(7, 3, 1, struct.pack("<3H", 0xf800, 0x07e0, 0x001f))
        expected = bytes((255, 0, 0, 255, 0, 255, 0, 255, 0, 0, 255, 255))
        self.assertEqual(texture_pixels(src, ps3=True), expected)
        self.assertEqual(texture_pixels(pc), expected)
        self.assertNotEqual(texture_pixels(src), expected)

    def test_dxt1_dxt5_and_rgba32_golden_pixels(self):
        red = struct.pack("<HHI", 0xf800, 0, 0)
        for fmt, data in ((10, red), (12, b"\xff\0" + bytes(6) + red),
                          (4, bytes((255, 0, 0, 255)) * 16)):
            with self.subTest(fmt=fmt):
                t = self.tree(fmt, 4, 4, data)
                self.assertEqual(texture_pixels(t), bytes((255, 0, 0, 255)) * 16)
                self.assertEqual(texture_pixels(t, ps3=True), texture_pixels(t))

    def test_rejects_truncated_or_oversized_compressed_payload_and_mips(self):
        good = self.tree(12, 4, 4, b"\xff\0" + bytes(6) + struct.pack("<HHI", 0xf800, 0, 0))
        self.assertEqual(texture_size(good), 16)
        for data in (good["image data"][:-1], good["image data"] + b"\0"):
            broken = dict(good, **{"image data": data, "m_CompleteImageSize": len(data)})
            with self.assertRaisesRegex(ValueError, "length"):
                texture_pixels(broken)
        good["m_MipMap"] = True
        self.assertEqual(texture_size(good), 48)
        with self.assertRaises(ValueError):
            texture_pixels(good)


def synthetic_delivery(root: Path) -> tuple[Path, str]:
    delivery = root / "delivery"
    delivery.mkdir()
    (delivery / "bundles").mkdir()
    (delivery / "reports").mkdir()
    baseline = b"{}\n"
    (delivery / "baseline-report.json").write_bytes(baseline)
    rows = []
    for logical, count in GROUPS.items():
        name, blob, report = filename(logical), b"UnityWeb\0" + logical.encode(), b"{}\n"
        (delivery / "bundles" / name).write_bytes(blob)
        (delivery / "reports" / (logical + ".json")).write_bytes(report)
        rows.append({"logical": logical, "filename": name, "models": count, "source": SOURCE,
                     "bytes": len(blob), "source_sha256": "0" * 64, "output_sha256": sha(blob),
                     "report_sha256": sha(report)})
    coverage = {"groups": 289, "expected_groups": 289, "table_models": 2696,
                "direct_container_models": 2302, "new_table_models": 1021,
                "new_direct_container_models": 1015, "new_unreferenced_source_gaps": 6,
                "table_container_gaps": 394, "rsx": 0, "non_native_managed": 0,
                "unflipped_packed_colors": 0, "client_verified": False}
    manifest = {"schema": 1, "source": SOURCE, "coverage": coverage, "bundles": rows,
                "baseline_report_sha256": sha(baseline), "table_container_gaps": [{} for _ in range(394)]}
    (delivery / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return delivery, sha((delivery / "manifest.json").read_bytes())


class DeliverySafety(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.delivery, self.digest = synthetic_delivery(self.root)
        self.target = self.root / "building"
        self.target.mkdir()
        self.journal = self.root / "install.json"

    def test_install_and_idempotent_rollback_preserve_unrelated_files(self):
        original = self.target / "original.unity3d"
        original.write_bytes(b"original")
        self.assertEqual(manager.install(self.delivery, self.target, self.journal, self.digest)["installed"], 6)
        self.assertEqual(manager.rollback(self.journal)["removed"], 6)
        self.assertEqual(manager.rollback(self.journal)["removed"], 0)
        self.assertEqual(original.read_bytes(), b"original")
        self.assertEqual(list(self.target.iterdir()), [original])

    def test_existing_same_content_is_never_adopted_or_overwritten(self):
        name = filename(next(iter(GROUPS)))
        existing = self.target / name
        existing.write_bytes((self.delivery / "bundles" / name).read_bytes())
        with self.assertRaisesRegex(ValueError, "add-only"):
            manager.install(self.delivery, self.target, self.journal, self.digest)
        self.assertFalse(self.journal.exists())

    def test_payload_proof_and_manifest_tampering_are_rejected_before_writes(self):
        manifest = self.delivery / "manifest.json"
        original = manifest.read_bytes()
        manifest.write_bytes(original + b" ")
        with self.assertRaisesRegex(ValueError, "manifest SHA256"):
            manager.install(self.delivery, self.target, self.journal, self.digest)
        manifest.write_bytes(original)
        report = self.delivery / "reports" / (next(iter(GROUPS)) + ".json")
        report.write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "report fingerprint"):
            manager.install(self.delivery, self.target, self.journal, self.digest)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_manifest_cannot_falsely_claim_2696_direct_containers(self):
        p = self.delivery / "manifest.json"
        m = json.loads(p.read_bytes())
        m["coverage"]["direct_container_models"] = 2696
        p.write_text(json.dumps(m), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "coverage"):
            manager.load_delivery(self.delivery, sha(p.read_bytes()))

    def test_unsafe_bundle_name_is_rejected_even_with_new_manifest_hash(self):
        p = self.delivery / "manifest.json"
        m = json.loads(p.read_bytes())
        m["bundles"][0]["filename"] = "../escape.unity3d"
        p.write_text(json.dumps(m), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "unsafe"):
            manager.load_delivery(self.delivery, sha(p.read_bytes()))

    def test_rollback_rejects_modified_bytes_before_removing_any_file(self):
        manager.install(self.delivery, self.target, self.journal, self.digest)
        name = filename(list(GROUPS)[-1])
        (self.target / name).write_bytes(b"later user modification")
        with self.assertRaisesRegex(ValueError, "changed"):
            manager.rollback(self.journal)
        self.assertEqual(len(list(self.target.iterdir())), 6)

    def test_rollback_rejects_same_bytes_with_different_ownership(self):
        manager.install(self.delivery, self.target, self.journal, self.digest)
        p = self.target / filename(next(iter(GROUPS)))
        data = p.read_bytes()
        p.unlink()
        p.write_bytes(data)
        with self.assertRaisesRegex(ValueError, "ownership"):
            manager.rollback(self.journal)
        self.assertEqual(len(list(self.target.iterdir())), 6)

    def test_failed_link_rolls_back_only_owned_additions(self):
        real_link = os.link
        calls = []
        def competing_link(source, target):
            calls.append(target)
            if len(calls) == 3:
                Path(target).write_bytes(b"concurrent owner")
            real_link(source, target)
        with patch.object(manager.os, "link", side_effect=competing_link):
            with self.assertRaises(FileExistsError):
                manager.install(self.delivery, self.target, self.journal, self.digest)
        self.assertEqual([p.read_bytes() for p in self.target.iterdir()], [b"concurrent owner"])
        self.assertEqual(json.loads(self.journal.read_bytes())["state"], "install_failed_rolled_back")

    def test_prepared_journal_recovers_link_before_final_state_write(self):
        manager.install(self.delivery, self.target, self.journal, self.digest)
        j = json.loads(self.journal.read_bytes())
        j["state"] = "prepared"
        self.journal.write_text(json.dumps(j), encoding="utf-8")
        for row in j["files"][1:]:
            (self.target / row["name"]).unlink()
        self.assertEqual(manager.rollback(self.journal)["removed"], 1)

    def test_create_only_builder_refuses_source_or_existing_output(self):
        with self.assertRaisesRegex(ValueError, "separate"):
            build(self.delivery, self.target, self.delivery / "child")
        existing = self.root / "already-created"
        existing.mkdir()
        with self.assertRaisesRegex(ValueError, "fresh"):
            build(self.delivery, self.target, existing)


@unittest.skipUnless(MEDIA, "optional UnityPy/Pillow media environment unavailable")
class RealBuildingEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.paths = {}
        for variable in ("ONISOUL_P1A_PC_ROOT", "ONISOUL_P1A_PS3_BUILDINGS", "ONISOUL_P1A_DELIVERY"):
            value = os.environ.get(variable)
            if not value or not Path(value).is_dir():
                raise unittest.SkipTest(variable + " not configured as an existing directory")
            cls.paths[variable] = Path(value)

    def test_exact_reviewed_delivery_fingerprints_and_all_394_gaps(self):
        root = self.paths["ONISOUL_P1A_DELIVERY"]
        p = root / "manifest.json"
        m, blobs = manager.load_delivery(root, sha(p.read_bytes()))
        self.assertEqual(len(blobs), 6)
        self.assertEqual(m["coverage"]["new_direct_container_models"], 1015)
        self.assertEqual(m["coverage"]["direct_container_models"], 2302)
        gaps = m["table_container_gaps"]
        self.assertEqual(len({(g["logical"], g["model"]) for g in gaps}), 394)
        new = [g for g in gaps if g["source"] == SOURCE]
        self.assertEqual(len(new), 6)
        self.assertFalse(any(g["referenced_by_building_waitImages"] for g in new))
        self.assertTrue(all(sha((self.paths["ONISOUL_P1A_PS3_BUILDINGS"] / row["filename"]).read_bytes())
                            == row["source_sha256"] for row in m["bundles"]))

    def test_independent_mesh_tamper_guard_and_unrecognized_platform(self):
        from tools.port_building_bundle import read_tree
        from tools.port_legacy_media import pack_pc, unpack_pc
        pc_root = self.paths["ONISOUL_P1A_PC_ROOT"]
        delivery = self.paths["ONISOUL_P1A_DELIVERY"]
        manifest = json.loads((delivery / "manifest.json").read_bytes())
        template = (pc_root / "bundles/building" / manifest["template"]["filename"]).read_bytes()
        logical = "building00061"
        source = (self.paths["ONISOUL_P1A_PS3_BUILDINGS"] / filename(logical)).read_bytes()
        output = (delivery / "bundles" / filename(logical)).read_bytes()
        sf = load_sf(output, 7)
        obj = next(o for o in sf.objects.values() if o.type.name == "Mesh")
        header, name, node = unpack_pc(output)
        raw = bytearray(node)
        # Alter a finite position float in the actual vertex buffer.
        vertices = bytes(read_tree(obj)[0]["m_VertexData"]["m_DataSize"])
        start = obj.byte_start + bytes(obj.get_raw_data()).index(vertices)
        struct.pack_into("<f", raw, start, struct.unpack_from("<f", raw, start)[0] + 1.0)
        altered = pack_pc(header, name, bytes(raw))
        with self.assertRaisesRegex(ValueError, "vertex components"):
            verify_pair(source, altered, table_groups(pc_root)[logical], template)
        with self.assertRaisesRegex(ValueError, "platform"):
            load_sf(output, 10)


if __name__ == "__main__":
    unittest.main()
