"""Portable unit checks; real media is opt-in using environment variables only."""
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import build_gacha_skillplates as plates
from tools import manage_gacha_delivery as manager
from tools import port_ps3_lottery_scene as lottery_port
from tools.verify_gacha_scene import native_managed_types, original_color_fields, verify_delivery
from tools.port_ps3_lottery_scene import (
    POST_PROCESS, particle_colors_to_pc, post_process_shader, shader_blocks, validate_post_process_shader,
)


class PostProcessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Only original Properties + portable subshaders; no binary/microcode fixture.
        cls.fixtures = json.loads((Path(__file__).parent / "fixtures/gacha_post_process.json").read_text("utf-8"))

    def test_all_four_original_fallbacks_keep_names_and_semantics(self):
        self.assertEqual({v["m_Name"] for v in self.fixtures}, POST_PROCESS)
        for original in self.fixtures:
            before = deepcopy(original)
            with self.subTest(shader=original["m_Name"]):
                value = post_process_shader(original)
                self.assertEqual(original, before)
                self.assertEqual(value["m_Name"], original["m_Name"])
                self.assertEqual(value["m_Script"].split("SubShader")[0], original["m_Script"].split("SubShader")[0])
                self.assertNotIn("Program", value["m_Script"])
                self.assertTrue(validate_post_process_shader(value)["semantics_verified"])

    def test_wrong_blend_alpha_pass_and_sampling_fail_closed(self):
        mutations = {"GlowCompose": ("Blend One One", "Blend SrcAlpha OneMinusSrcAlpha"),
            "MotionBlur": ("ColorMask A", "ColorMask RGB"),
            "GlowEffectDownsample": ("previous alpha + constant alpha", "previous alpha"),
            "GlowConeTap": ("texture * constant + previous", "texture")}
        for fixture in self.fixtures:
            value = post_process_shader(fixture)
            source, replacement = mutations[value["m_Name"]]
            value["m_Script"] = value["m_Script"].replace(source, replacement)
            with self.subTest(shader=value["m_Name"]), self.assertRaises(ValueError):
                validate_post_process_shader(value)

    def test_quoted_and_commented_braces_are_ignored(self):
        text = 'SubShader { Program "vp" { "{broken}" } /* } */ Pass {} } // {\n'
        self.assertEqual(shader_blocks(text, "SubShader"), [(0, text.index(" //"))])
        with self.assertRaises(ValueError):
            shader_blocks("SubShader { Pass { }", "SubShader")

    def test_reject_missing_fallback_or_remaining_console_code(self):
        value = deepcopy(self.fixtures[0])
        value["m_Script"] = value["m_Script"].replace("SubShader", "Other", 1)
        with self.assertRaises(ValueError):
            post_process_shader(value)
        value = deepcopy(self.fixtures[0])
        value["m_Script"] = value["m_Script"].replace("Blend One One", 'Program "fp" {} Blend One One')
        with self.assertRaises(ValueError):
            post_process_shader(value)

    def test_particle_packed_color_bytes_survive_endian_conversion(self):
        value = {"gradient": [{"rgba": 0x74_6A_E5_FF}, {"rgba": 0xFF_FF_FF_00}],
                 "seed": 0x746AE5FF, "color": {"r": .1, "g": .2, "b": .3, "a": .4}, "time": 65535}
        self.assertEqual(particle_colors_to_pc(value), 2)
        self.assertEqual(value["gradient"][0]["rgba"].to_bytes(4, "little"), bytes.fromhex("746ae5ff"))
        self.assertEqual(value["gradient"][1]["rgba"].to_bytes(4, "little"), bytes.fromhex("ffffff00"))
        self.assertEqual(value["seed"], 0x746AE5FF)
        self.assertEqual(value["color"], {"r": .1, "g": .2, "b": .3, "a": .4})
        self.assertEqual(value["time"], 65535)

    def test_every_synthesized_destination_schema_uses_pc_labels(self):
        for name in ("GlowEffect", "OnikujiResultPrizeObj", "OtherComponent"):
            converter = lottery_port.LotteryScenePort.__new__(lottery_port.LotteryScenePort)
            converter.head, converter.native = [], {}
            converter.from_layout = converter.to_layout = {name: []}
            source = [SimpleNamespace(m_Type="Color")]
            destination = [SimpleNamespace(m_Type="ColorRGBA", m_MetaFlag=0x200800),
                           SimpleNamespace(m_Type="Rect", m_MetaFlag=0x200800)]
            with self.subTest(name=name), patch.object(lottery_port, "managed_schema", side_effect=[source, destination]) as schema, patch.object(lottery_port, "read_managed", return_value={"color": "original"}), patch.object(lottery_port, "node", side_effect=lambda n, **changes: SimpleNamespace(**(vars(n) | changes))):
                value, output = converter.managed(None, name)
                self.assertEqual(value, {"color": "original"})
                self.assertIs(output[0], destination[0])
                self.assertEqual((output[1].m_Type, output[1].m_MetaFlag), ("Rectf", 0x200800))
                self.assertEqual(schema.call_args_list[0].kwargs, {})
                self.assertEqual(schema.call_args_list[1].kwargs, {"pc": True})


class ManagedTypeTreeTests(unittest.TestCase):
    def setUp(self):
        self.nodes = [SimpleNamespace(m_Type="ColorRGBA", m_Name="color", m_ByteSize=16,
                                     m_MetaFlag=0x200800, m_TypeFlags=0, m_Version=1)]
        self.scene = {("scene", pid): SimpleNamespace(type=SimpleNamespace(name="MonoBehaviour"),
                        get_typetree_nodes=lambda: self.nodes) for pid in range(247)}

    def test_independent_scan_checks_all_objects_and_pc_color_flags(self):
        proof = native_managed_types(self.scene)
        self.assertEqual(proof["mono_behaviours"], 247)
        self.assertEqual(proof["non_native_labels"], 0)
        self.assertEqual(proof["native_labels"], {"ColorRGBA": 247})
        for label in ("Color", "Vector2", "Vector3", "Rect"):
            self.nodes[0].m_Type = label
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, "non-native PC managed label"):
                native_managed_types(self.scene)
        self.nodes[0].m_Type = "ColorRGBA"
        self.nodes[0].m_MetaFlag = 0
        with self.assertRaisesRegex(ValueError, "flags/layout differ"):
            native_managed_types(self.scene)
        self.scene.pop(("scene", 246))
        with self.assertRaisesRegex(ValueError, "all 247"):
            native_managed_types(self.scene)

    def test_both_colors_match_original_raw_float32_and_reject_zeroed_values(self):
        before, after = {}, {}
        for pid, script, name, field, offset, rgba in (
                (3911, 490, "GlowEffect", "glowTint", 36, (.09, .09, .09, 0.0)),
                (4007, 502, "OnikujiResultPrizeObj", "rareColor_", 56, (1.0, .560784, .207843, 1.0))):
            raw = bytearray(80)
            struct.pack_into(">ii", raw, 12, 0, script)
            struct.pack_into(">4f", raw, offset, *rgba)
            source = struct.unpack_from(">4f", raw, offset)
            before["scene", pid] = SimpleNamespace(type=SimpleNamespace(name="MonoBehaviour"),
                                                   get_raw_data=lambda raw=raw: bytes(raw))
            before["scene", script] = SimpleNamespace(tree={"m_ClassName": name})
            tree = {field: dict(zip("rgba", source))}
            after["scene", pid] = SimpleNamespace(read_typetree=lambda tree=tree: tree)
        with patch("tools.verify_gacha_scene.read_tree", side_effect=lambda obj: (obj.tree, 0)):
            proof = original_color_fields(before, after)
            self.assertEqual({row["path_id"] for row in proof}, {3911, 4007})
            for row in proof:
                self.assertEqual(row["source_rgba"], row["pc_rgba"])
                color = after["scene", row["path_id"]].read_typetree()[row["field"]]
                original = color.copy()
                color.update(dict.fromkeys("rgba", 0.0))
                with self.subTest(field=row["field"]), self.assertRaisesRegex(ValueError, "differs from original PS3"):
                    original_color_fields(before, after)
                color.update(original)


class SkillPlanningTests(unittest.TestCase):
    def test_client_utf16le_hash_including_lowercase(self):
        self.assertEqual(plates.request_hash("skill1_03617_01"), "10e2aa6ab0bd46d18699e6ef3c7a7679")
        self.assertEqual(plates.request_hash("SKILL1_03617_01"), plates.request_hash("skill1_03617_01"))
        self.assertEqual(plates.request_hash("技能"), hashlib.md5("技能".encode("utf-16le")).hexdigest())

    def test_candidate_union_uses_original_images_and_localized_names(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = {"skill": {"id": dict(images="Skill_01", name="name")},
                "skillMessage": {"name": {"tw": "奋励不退乃武者【壹】"}},
                **{f"skillRefreshG{g}": {"row": {"id": "id", "rate": 1}} for g in (2, 4, 6)}}
            for name, rows in data.items():
                (root / (name+".json")).write_text(json.dumps({"message" if name == "skillMessage" else name: rows}), "utf-8")
            rows = plates.candidates(root)
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["grades"], [2, 4, 6])
            self.assertEqual(rows[0]["images"], "Skill_01")
            self.assertEqual(rows[0]["name"], "奋励不退乃武者【壹】")

    def test_404_evidence_deduplicates_hashes_without_counting_success(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "capture.jsonl"
            path = "/assets/skillplate/"+"a"*32+".unity3d"
            log.write_text("\n".join(json.dumps(dict(path=path, status=s)) for s in (404, 404, 200)), "utf-8")
            self.assertEqual(plates.failed_requests([log]), dict(failed_request_hashes=["a"*32], failed_request_count=2))


class SkillStructureTests(unittest.TestCase):
    def setUp(self):
        try:
            from PIL import Image, ImageDraw
            import UnityPy
        except ImportError:
            self.skipTest("optional media requirements unavailable")
        self.objects = []
        sf = SimpleNamespace(header=SimpleNamespace(endian="<"), target_platform=7, externals=[], version=(3, 5, 7))
        self.container = dict(m_PreloadTable=[], m_Container=[])
        for index, (suffix, size) in enumerate((("_S", (256, 64)), ("_L", (512, 128))), 2):
            image = Image.new("RGBA", size)
            ImageDraw.Draw(image).rectangle((10, 10, size[0]-10, size[1]-10), fill="gold")
            item = SimpleNamespace(m_Name="skill"+suffix, image=image)
            self.objects.append(SimpleNamespace(type=SimpleNamespace(name="Texture2D"), assets_file=sf,
                                               path_id=index, read=lambda item=item: item))
            ptr = dict(m_FileID=0, m_PathID=index)
            self.container["m_PreloadTable"].append(ptr)
            self.container["m_Container"].append(("skill"+suffix.lower(),
                dict(preloadIndex=index-2, preloadSize=1, asset=ptr)))
        self.objects.append(SimpleNamespace(type=SimpleNamespace(name="AssetBundle"), read_typetree=lambda: self.container))
        self.loader = patch.object(UnityPy, "load", return_value=SimpleNamespace(objects=self.objects))
        self.loader.start()
        self.addCleanup(self.loader.stop)

    def test_native_names_and_preload_structure(self):
        result = plates.validate_plate(b"fixture", "skill")
        self.assertEqual(set(result["objects"]), {"skill_S", "skill_L"})

    def test_wrong_case_object_or_pointer_or_blank_pixels_rejected(self):
        original = deepcopy(self.container)
        self.container["m_Container"][0][1]["asset"] = dict(m_FileID=0, m_PathID=999)
        with self.assertRaises(ValueError):
            plates.validate_plate(b"fixture", "skill")
        self.container.update(original)
        self.objects[0].read().m_Name = "skill_s"
        with self.assertRaises(ValueError):
            plates.validate_plate(b"fixture", "skill")
        self.objects[0].read().m_Name = "skill_S"
        self.objects[0].read().image.paste((0, 0, 0, 0), (0, 0, 256, 64))
        with self.assertRaises(ValueError):
            plates.validate_plate(b"fixture", "skill")


class InstallationTests(unittest.TestCase):
    def test_existing_new_plate_is_never_overwritten(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            delivery, target, receipt = root/"delivery", root/"target", root/"receipt/receipt.json"
            plate, scene = "bundles/skillplate/new.unity3d", "bundles/scene/scene.unity3d"
            delivery.mkdir()
            for relative, data in ((plate, b"already present"), (scene, b"previous")):
                path = target/relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            manifest = dict(skillplates=[dict(path=plate, install=True, sha256=plates.sha(b"replacement"))],
                scene=dict(path=scene, install=True, sha256=plates.sha(b"new scene"), previous_sha256=plates.sha(b"previous")))
            (delivery/plates.MANIFEST).write_text(json.dumps(manifest), "utf-8")
            with patch.object(manager, "validate_delivery"), patch.object(manager, "verify_delivery"), patch.object(manager, "publish") as publish:
                with self.assertRaisesRegex(ValueError, "refusing to overwrite existing plate"):
                    manager.install(delivery, target, receipt)
                publish.assert_not_called()
            self.assertEqual((target/plate).read_bytes(), b"already present")
            self.assertEqual((target/scene).read_bytes(), b"previous")
            self.assertFalse(receipt.parent.exists())

    def test_missing_scene_has_a_clear_error_before_any_install_write(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            delivery, target, receipt = root/"delivery", root/"target", root/"receipt/receipt.json"
            delivery.mkdir()
            for manifest in ({"skillplates": []}, {"skillplates": [], "scene": None}):
                (delivery/plates.MANIFEST).write_text(json.dumps(manifest), "utf-8")
                with self.subTest(manifest=manifest):
                    with self.assertRaisesRegex(ValueError, "scene delivery is missing"):
                        manager.install(delivery, target, receipt)
                    with self.assertRaisesRegex(ValueError, "scene delivery is missing"):
                        verify_delivery(delivery)
            manifest["scene"] = {"path": "bundles/scene/4e70b111df605cff46bdd3d6f775c150.unity3d"}
            (delivery/plates.MANIFEST).write_text(json.dumps(manifest), "utf-8")
            with self.assertRaisesRegex(ValueError, "scene bundle is missing"):
                verify_delivery(delivery)
            self.assertFalse(target.exists())
            self.assertFalse(receipt.parent.exists())

    def test_guarded_install_roundtrip_and_changed_file_refusal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            delivery, target, receipt = root/"delivery", root/"target", root/"receipt/receipt.json"
            plate, scene = "bundles/skillplate/new.unity3d", "bundles/scene/scene.unity3d"
            for relative, data in ((plate, b"new plate"), (scene, b"new scene")):
                path = delivery/relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            (target/scene).parent.mkdir(parents=True)
            (target/scene).write_bytes(b"previous")
            manifest = dict(skillplates=[dict(path=plate, install=True, sha256=plates.sha(b"new plate"))],
                scene=dict(path=scene, install=True, sha256=plates.sha(b"new scene"), previous_sha256=plates.sha(b"previous")))
            (delivery/plates.MANIFEST).write_text(json.dumps(manifest), "utf-8")
            with patch.object(manager, "validate_delivery"), patch.object(manager, "verify_delivery"):
                self.assertEqual(manager.install(delivery, target, receipt)["files"], 2)
            (target/plate).write_bytes(b"subsequent edit")
            with self.assertRaises(ValueError):
                manager.rollback(receipt)
            self.assertEqual((target/scene).read_bytes(), b"new scene")
            (target/plate).write_bytes(b"new plate")
            self.assertEqual(manager.rollback(receipt)["files"], 2)
            self.assertFalse((target/plate).exists())
            self.assertEqual((target/scene).read_bytes(), b"previous")
            self.assertEqual(manager.rollback(receipt)["files"], 0)

    def test_path_escape_rejected(self):
        for name in ("../escape", "bundles/../../escape", "C:/escape", "bundles\\escape"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                manager.target_path(Path.cwd(), name)


class RealOfflineDeliveryTests(unittest.TestCase):
    def setUp(self):
        raw = os.environ.get("ONI_GACHA_DELIVERY_DIR")
        if not raw or not (Path(raw) / plates.MANIFEST).is_file():
            self.skipTest("set ONI_GACHA_DELIVERY_DIR to an audited offline delivery")
        try:
            import UnityPy
            import PIL
        except ImportError:
            self.skipTest("optional media requirements unavailable")
        self.root = Path(raw)

    def test_all_494_packages_hashes_objects_pixels_and_36_failed_requests(self):
        result = plates.validate_delivery(self.root)
        self.assertEqual(result, dict(total=494, generated=491, original_preserved=3, failed_requests_covered=36, findings=0))

    def test_all_scene_post_process_and_87_original_texture_proofs(self):
        from tools.verify_gacha_scene import verify_delivery
        result = verify_delivery(self.root)
        self.assertEqual(result["textures"], 87)
        self.assertEqual(result["shaders"], 4)
        self.assertEqual(result["mono_behaviours"], 247)
        self.assertEqual(result["non_native_labels"], 0)
        self.assertEqual(result["original_colors"], 2)
        self.assertEqual(result["findings"], 0)


if __name__ == "__main__":
    unittest.main()
