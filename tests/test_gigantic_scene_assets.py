"""Dedicated offline gates; real PS3 inputs are opt-in, never a live install.

ONI_GIGANTIC_ASSET_SPEC points at a private JSON containing the explicit
arguments used for the scene build, plus media_dir and scene_dir. Tests never
launch the game, a server or a database and never write into the inputs.
"""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
HAS_UNITY = importlib.util.find_spec("UnityPy") is not None


class PageTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "Node needed for the DOM/bridge oracle")
    def test_renderer_fields_bridge_and_xss(self):
        subprocess.run(["node", str(ROOT / "tests/test_gigantic_result_page.js"),
                        str(ROOT / "assets/pc/web/client/giganticRaidBossResult/giganticRaidBossResult.html"),
                        str(ROOT / "tests/fixtures/gigantic-result-renderer.json")], check=True, capture_output=True, text=True)

    def test_page_has_no_external_dependencies(self):
        import re
        html = (ROOT / "assets/pc/web/client/giganticRaidBossResult/giganticRaidBossResult.html").read_text(encoding="utf8")
        self.assertNotRegex(html, r'<(?:script|link|img|iframe)\b[^>]*(?:src|href)\s*=')
        self.assertIn("default-src 'none'", html)
        self.assertNotRegex(html, r'\.(?:innerHTML|outerHTML)\s*=|\beval\s*\(')
        self.assertNotRegex(html, r'\b(?:fetch|XMLHttpRequest)\s*\(')


@unittest.skipUnless(HAS_UNITY, "optional offline UnityPy tooling")
class OfflineUnitTests(unittest.TestCase):
    def test_output_is_create_only_and_disjoint(self):
        from tools.port_ps3_gigantic_scene import isolated_output
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            src = root / "source"
            src.mkdir()
            for target in (src, src / "output", root):
                with self.assertRaises(ValueError):
                    isolated_output(target, [src])
            isolated_output(root / "new-output", [src])
        with self.assertRaises(ValueError):
            isolated_output(Path("D:/OniSoul-Local/new-gigantic-media"), [])

    def test_packed_color32_preserves_rgba_while_float_color_is_numeric(self):
        from tools.port_ps3_battle_scene import convert_color32
        def field(typ, name, level, size):
            return SimpleNamespace(m_Type=typ, m_Name=name, m_Level=level, m_ByteSize=size)
        nodes = [field("Test", "Base", 0, -1), field("ColorRGBA", "packed", 1, 4),
                 field("UInt32", "rgba", 2, 4), field("ColorRGBA", "floats", 1, 16)]
        nodes += [field("float", a, 2, 4) for a in "rgba"]
        value = dict(packed=dict(rgba=0x65000089), floats=dict(r=1., g=.5, b=0., a=1.))
        original = deepcopy(value)
        convert_color32(value, nodes)
        self.assertEqual(struct.pack("<I", value["packed"]["rgba"]), bytes([101, 0, 0, 137]))
        self.assertEqual(value["floats"], original["floats"])

    def test_pc_rect_signature_and_members(self):
        from tools.port_ps3_battle_scene import managed_schema
        from tools.p0_scene_repair import pc_managed_nodes, pc_rect_values
        from UnityPy.helpers.TypeTreeHelper import TypeTreeNode
        root = TypeTreeNode(m_Level=0, m_Type="MonoBehaviour", m_Name="Base", m_ByteSize=-1,
                            m_Index=0, m_TypeFlags=0, m_Version=1, m_MetaFlag=0)
        nodes = managed_schema([root], [("rect", "unity:UnityEngine.Rect")], {}, pc=True)
        value = {"rect": dict(x=1., y=2., w=3., h=4.)}
        pc_rect_values(value, nodes)
        native = pc_managed_nodes(nodes)
        self.assertEqual(value["rect"], dict(x=1., y=2., width=3., height=4.))
        self.assertEqual((native[1].m_Type, native[1].m_MetaFlag, native[1].m_Version), ("Rectf", 0x800, 2))
        self.assertEqual([n.m_Name for n in native[2:]], ["x", "y", "width", "height"])

    def test_request_hashes_match_the_four_exact_paths(self):
        import hashlib
        from tools.build_gigantic_scene_media import TARGETS, request_name
        self.assertEqual(len(TARGETS), 4)
        for (mode, boss), rel in TARGETS.items():
            self.assertEqual(hashlib.md5(request_name(mode, boss).encode("utf-16-le")).hexdigest(), Path(rel).stem)

    def test_verifier_rejects_changed_pc_donor_before_loading_it(self):
        from tools.port_ps3_gigantic_scene import verify
        from tools.port_ps3_quest_scene import sha
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "candidate"
            path.write_bytes(b"offline test")
            proof = dict(sha256=sha(path.read_bytes()), inputs=dict(pc_global=dict(sha256="0" * 64)))
            with self.assertRaisesRegex(ValueError, "PC donor checksum differs"):
                verify(path, proof, path, path, path, path)

    def test_ps3_only_result_scripts_cannot_enter_the_menu(self):
        from tools.port_ps3_gigantic_scene import GiganticScenePort
        converter = GiganticScenePort.__new__(GiganticScenePort)
        with self.assertRaisesRegex(ValueError, "2014 PC menu"):
            converter.managed(None, "GiganticRaidBossResultWindow")


@unittest.skipUnless(HAS_UNITY and os.environ.get("ONI_GIGANTIC_ASSET_SPEC"), "explicit read-only original/delivery paths required")
class OriginalAssetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = json.loads(Path(os.environ["ONI_GIGANTIC_ASSET_SPEC"]).read_bytes())

    def test_scene_original_channels_typetrees_scripts_and_all_pptrs(self):
        from tools.port_ps3_gigantic_scene import KEY, verify
        s = self.spec
        directory = Path(s["scene_dir"])
        proof = json.loads((directory / "manifest.json").read_bytes())
        result = verify(directory / (KEY + ".unity3d"), proof, Path(s["pc_global"]), Path(s["pc_app"]),
                        Path(s["pc_builtins"]), Path(s["ps3_scene_dir"]) / (KEY + ".unity3d"))
        self.assertEqual(result["objects"], 373)
        self.assertEqual(result["source_comparison"]["meshes"], 47)
        self.assertGreater(result["source_comparison"]["rgba_byte_comparisons"], 0)
        self.assertEqual(result["menu_counts"]["MonoBehaviour"], 78)

    def test_all_four_visible_packages_exports_nameplates_and_pixels(self):
        from tools.build_gigantic_scene_media import TARGETS, request_name, verify_media
        from tools.port_ps3_quest_scene import load
        from tools.port_building_bundle import read_tree
        directory = Path(self.spec["media_dir"])
        proof = json.loads((directory / "manifest.json").read_bytes())
        self.assertEqual(proof["audio"], dict(mm_16="audio_fallback", mm_17="audio_fallback"))
        self.assertEqual(set(proof["bundles"]), set(TARGETS.values()))
        for (mode, boss), rel in TARGETS.items():
            record = proof["bundles"][rel]
            self.assertEqual(record["origin"], "compat_generated")
            verify_media(directory / rel, record)
            sf, = load(directory / rel, 7).files.values()
            exports = {n: sf.objects[e["asset"]["m_PathID"]] for n, e in read_tree(sf.objects[1])[0]["m_Container"]}
            if mode == "menu":
                texture = exports[(request_name(mode, boss) + "_01").lower()]
                self.assertEqual(texture.type.name, "Texture2D")
                self.assertEqual(texture.read().image.size, (1280, 720))
            else:
                self.assertEqual(exports[request_name(mode, boss).lower()].type.name, "GameObject")
                self.assertEqual(exports[f"monster_msg_name_2_{boss:05}_01"].read().image.size, (1024, 1024))

    def test_independent_source_oracle_rejects_channel_corruption(self):
        from tools.port_ps3_gigantic_scene import KEY, compare_source
        from tools.port_ps3_quest_scene import load
        from tools.port_building_bundle import read_tree
        files = load(Path(self.spec["scene_dir"]) / (KEY + ".unity3d"), 7).files
        mesh = next(o for sf in files.values() for o in sf.objects.values()
                    if o.type.name == "Mesh" and read_tree(o)[0]["m_VertexData"]["m_VertexCount"])
        tree = read_tree(mesh)[0]
        data = bytearray(tree["m_VertexData"]["m_DataSize"])
        data[24] ^= 0x80  # Keep the proof independent from integer roundtrip.
        tree["m_VertexData"]["m_DataSize"] = bytes(data)
        # Override only the destination tree; UnityPy 1.10's set_raw_data
        # does not change its reader until reserialization and reload.
        with patch("tools.port_ps3_gigantic_scene.read_tree", side_effect=lambda o: (tree, 0) if o is mesh else read_tree(o)):
            with self.assertRaisesRegex(ValueError, "Color32"):
                compare_source(Path(self.spec["ps3_scene_dir"]) / (KEY + ".unity3d"), files)


if __name__ == "__main__":
    unittest.main()
