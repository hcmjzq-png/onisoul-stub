"""P1-B safety regressions; original assets are explicit environment-only opt-in."""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tools.build_p1b_quest_assets import native_shader, packed_colors
from tools.manage_p1b_quest_delivery import QUEST, SE, delivery, install, plan, rollback, sha, within


class SafetyTests(unittest.TestCase):
    def test_unknown_shader_and_rsx_are_rejected(self):
        with self.assertRaisesRegex(ValueError,"no exact PC shader"):
            native_shader({"m_Name":"Unknown post effect"},{"Sprite Vertex Colored, Fast":{}})
        with self.assertRaisesRegex(ValueError,"RSX"):
            native_shader({"m_Name":"Example"},{"Example":{"m_Name":"Example","m_Script":"sce_fp_rsx"}})
        native = {"Example":{"m_Name":"Example","m_Script":"PC only"}}
        result = native_shader({"m_Name":"Example"},native)
        self.assertEqual(result,native["Example"])
        self.assertIsNot(result,native["Example"])

    def test_packed_bytes_preserve_rgba_and_float_colors(self):
        value = {"packed":{"rgba":0x12345678},"float":{"r":.2,"g":.4,"b":.6,"a":.8}}
        expected_float = value["float"].copy()
        self.assertEqual(packed_colors(value),1)
        self.assertEqual(value["packed"]["rgba"].to_bytes(4,"little"),b"\x12\x34\x56\x78")
        self.assertEqual(value["float"],expected_float)

    def test_tool_imports_without_optional_unitypy(self):
        code = "import sys;sys.modules['UnityPy']=None;import tools.build_p1b_quest_assets;import tools.verify_p1b_quest_assets;import tools.manage_p1b_quest_delivery"
        subprocess.run([sys.executable,"-c",code],check=True,capture_output=True)

    def test_target_escape_rejected(self):
        with TemporaryDirectory() as d:
            for value in ("../escape",".",str(Path(d).resolve())):
                with self.assertRaises(ValueError):
                    within(Path(d),value)

    def fixture(self, directory: Path):
        root, stage = directory/"assets",directory/"delivery"
        for p in (root/"scene",root/"se",stage/"scene",stage/"se",stage/"title"):
            p.mkdir(parents=True,exist_ok=True)
        (root/"scene"/QUEST).write_bytes(b"before quest")
        (root/"se"/SE).write_bytes(b"original 196 SE")
        files = {"scene/"+QUEST:b"full quest", "se/"+SE:b"original 196 SE",
                 "title_L1_s.ogg":b"rescued Ogg", "title/title_L1_s.unity3d":b"rescued title"}
        for rel,blob in files.items():
            (stage/rel).write_bytes(blob)
        m = dict(schema="p1b-quest-full-v1",inputs={"baseline":{"sha256":sha(b"before quest")},
                 "pc_se":{"sha256":sha(b"original 196 SE")}},title={"mode":"existing_pc_title_preserved"},quest={},
                 files=[dict(file=k,bytes=len(v),sha256=sha(v)) for k,v in files.items()])
        (stage/"manifest.json").write_text(json.dumps(m))
        proof = dict(manifest_sha256=sha((stage/"manifest.json").read_bytes()),issues=[],
                     quest=dict(container_rows=152,particles=15,particle_channel_differences=0,
                                non_native_managed_tags=0,rsx_residuals=0))
        (stage/"independent-verification.json").write_text(json.dumps(proof))
        return root,stage

    def test_install_rollback_preserves_se_and_refuses_drift(self):
        with TemporaryDirectory() as d:
            directory = Path(d)
            root,stage = self.fixture(directory)
            changes = plan(stage,root,"scene/"+QUEST,"se/"+SE)
            self.assertEqual(len(changes),1)
            receipt = install(stage,root,changes,directory/"backup")
            self.assertEqual((root/"se"/SE).read_bytes(),b"original 196 SE")
            (root/"scene"/QUEST).write_bytes(b"changed after install")
            with self.assertRaisesRegex(ValueError,"fingerprint"):
                rollback(receipt,True)
            (root/"scene"/QUEST).write_bytes(b"full quest")
            rollback(receipt,True)
            self.assertEqual((root/"scene"/QUEST).read_bytes(),b"before quest")
            self.assertEqual((root/"se"/SE).read_bytes(),b"original 196 SE")

    def test_preimage_all_targets_before_writes_and_no_backup_overwrite(self):
        with TemporaryDirectory() as d:
            directory = Path(d)
            root,stage = self.fixture(directory)
            (root/"se"/SE).write_bytes(b"unrecognized SE")
            with self.assertRaisesRegex(ValueError,"SE preimage"):
                plan(stage,root,"scene/"+QUEST,"se/"+SE)
            self.assertEqual((root/"scene"/QUEST).read_bytes(),b"before quest")
            (root/"se"/SE).write_bytes(b"original 196 SE")
            changes = plan(stage,root,"scene/"+QUEST,"se/"+SE)
            (directory/"backup").mkdir()
            with self.assertRaisesRegex(ValueError,"new backup"):
                install(stage,root,changes,directory/"backup")
            (root/"scene"/QUEST).write_bytes(b"new quest preimage")
            with self.assertRaisesRegex(ValueError,"preimage changed"):
                install(stage,root,changes,directory/"backup2")
            self.assertFalse((directory/"backup2").exists())

    def test_partial_apply_failure_restores_prior_targets(self):
        from tools import manage_p1b_quest_delivery as manager
        with TemporaryDirectory() as d:
            directory = Path(d)
            root,stage = self.fixture(directory)
            (root/"presentation.json").write_bytes(b"before manifest")
            changes = [("scene/"+QUEST,b"before quest",b"after quest"),
                       ("presentation.json",b"before manifest",b"after manifest")]
            real_atomic = manager.atomic
            def fail_second(path,payload):
                if payload == b"after manifest":
                    raise OSError("disk full")
                real_atomic(path,payload)
            with patch.object(manager,"atomic",side_effect=fail_second),self.assertRaisesRegex(OSError,"disk full"):
                install(stage,root,changes,directory/"backup")
            self.assertEqual((root/"scene"/QUEST).read_bytes(),b"before quest")
            self.assertEqual((root/"presentation.json").read_bytes(),b"before manifest")

    def test_explicit_presentation_row_is_updated_and_rollback_restores_bytes(self):
        with TemporaryDirectory() as d:
            directory = Path(d)
            root,stage = self.fixture(directory)
            active = root/"patrol-first-two/presentation"
            (active/"scene").mkdir(parents=True)
            (active/"scene"/QUEST).write_bytes(b"before quest")
            row = dict(file="scene/"+QUEST,sha256=sha(b"before quest"),bytes=len(b"before quest"))
            before = json.dumps(dict(files=[row],quest_assets=row.copy())).encode()
            (active/"presentation-manifest.json").write_bytes(before)
            rel = "patrol-first-two/presentation/scene/"+QUEST
            manifest_rel = "patrol-first-two/presentation/presentation-manifest.json"
            with self.assertRaisesRegex(ValueError,"explicit manifest"):
                plan(stage,root,rel,"se/"+SE)
            changes = plan(stage,root,rel,"se/"+SE,manifest_rel)
            receipt = install(stage,root,changes,directory/"backup")
            actual = json.loads((active/"presentation-manifest.json").read_bytes())
            self.assertEqual(actual["files"][0]["sha256"],sha(b"full quest"))
            rollback(receipt,True)
            self.assertEqual((active/"presentation-manifest.json").read_bytes(),before)

    def test_corrupt_delivery_and_unbound_manifest_rejected(self):
        with TemporaryDirectory() as d:
            _,stage = self.fixture(Path(d))
            (stage/"title_L1_s.ogg").write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError,"delivery changed"):
                delivery(stage)
            (stage/"manifest.json").write_text("{}")
            with self.assertRaisesRegex(ValueError,"verification"):
                delivery(stage)


@unittest.skipUnless(os.environ.get("ONI_P1B_DELIVERY") and os.environ.get("ONI_P1B_FFMPEG")
                     and importlib.util.find_spec("UnityPy") and importlib.util.find_spec("PIL"),
                     "explicit ONI_P1B_DELIVERY/ONI_P1B_FFMPEG and optional UnityPy/Pillow required")
class OriginalAssetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.stage = Path(os.environ["ONI_P1B_DELIVERY"])
        cls.ffmpeg = Path(os.environ["ONI_P1B_FFMPEG"])
        if not (cls.stage/"manifest.json").is_file() or not cls.ffmpeg.is_file():
            raise unittest.SkipTest("explicit offline inputs unavailable")
        cls.manifest = json.loads((cls.stage/"manifest.json").read_bytes())

    def test_real_delivery_fingerprints_and_independent_report(self):
        delivery(self.stage)
        report = json.loads((self.stage/"independent-verification.json").read_bytes())
        q,t = report["quest"],report["title"]
        self.assertEqual((q["container_rows"],q["main_objects"],q["textures_equal"]),(152,798,23))
        self.assertEqual((q["particles"],q["packed_rgba_fields"],q["particle_channel_differences"]),(15,810,0))
        self.assertEqual((q["mono_behaviours"],q["non_native_managed_tags"],q["rsx_residuals"]),(82,0,0))
        self.assertTrue(q["transition"]["baseline_raw_bytes_equal"])
        self.assertEqual(t["source_audio_bytes"],61824)
        self.assertEqual(t["original_clips_preserved"],196)
        self.assertTrue(t["existing_pc_title_preserved"])

    def mutated_quest(self, directory: Path, change):
        # Mutation uses the generic serialized-file writer, not the P1-B port.
        from tools.port_ps3_quest_scene import pack,serialize
        from tools.verify_p1b_quest_assets import files,tree
        from UnityPy.helpers.TypeTreeHelper import write_typetree
        from UnityPy.streams import EndianBinaryWriter
        original = (self.stage/"scene"/QUEST).read_bytes()
        items = files(self.stage/"scene"/QUEST,7)
        main, = [f for f in items.values() if any(o.type.name == "AssetBundle" for o in f.objects.values())]
        replacements = change(main,tree)
        out = {}
        for sf in items.values():
            objects = []
            for obj in sf.objects.values():
                nodes,raw = obj.get_typetree_nodes(),obj.get_raw_data()
                if sf is main and obj.path_id in replacements:
                    val,nodes = replacements[obj.path_id]
                    raw = write_typetree(val,nodes,EndianBinaryWriter(endian="<")).bytes
                objects.append((obj.path_id,obj.type_id,obj.class_id,nodes,raw))
            out[sf.name] = serialize(objects,sf.externals)
        (directory/"scene").mkdir()
        (directory/"scene"/QUEST).write_bytes(pack(out,original))

    def test_independent_scan_catches_particle_channel_regression(self):
        from tools.verify_p1b_quest_assets import quest_audit
        def change(main,tree):
            obj = main.objects[687]
            value = tree(obj)
            value["InitialModule"]["startColor"]["maxGradient"]["key0"]["rgba"] ^= 0xff
            return {687:(value,obj.get_typetree_nodes())}
        with TemporaryDirectory() as d:
            path = Path(d)
            self.mutated_quest(path,change)
            with self.assertRaisesRegex(ValueError,"RGBA channel differences"):
                quest_audit(path,self.manifest["inputs"])

    def test_independent_scan_catches_non_native_managed_tag(self):
        from tools.port_ps3_quest_scene import node
        from tools.verify_p1b_quest_assets import quest_audit
        def change(main,tree):
            obj = next(o for o in main.objects.values() if o.type.name == "MonoBehaviour"
                       and any(n.m_Type == "ColorRGBA" for n in o.get_typetree_nodes()))
            ns = [node(n,m_Type="Color") if n.m_Type == "ColorRGBA" else n for n in obj.get_typetree_nodes()]
            return {obj.path_id:(tree(obj),ns)}
        with TemporaryDirectory() as d:
            path = Path(d)
            self.mutated_quest(path,change)
            with self.assertRaisesRegex(ValueError,"non-native PC managed tags"):
                quest_audit(path,self.manifest["inputs"])

    def test_independent_scan_catches_rsx_and_missing_container(self):
        from tools.verify_p1b_quest_assets import quest_audit
        def rsx(main,tree):
            obj = next(o for o in main.objects.values() if o.type.name == "MonoBehaviour")
            value = tree(obj)
            value["m_Name"] = "sce_fp_rsx injected"
            return {obj.path_id:(value,obj.get_typetree_nodes())}
        def missing(main,tree):
            obj = main.objects[1]
            value = tree(obj)
            value["m_Container"].pop()
            return {1:(value,obj.get_typetree_nodes())}
        for change,error in ((rsx,"RSX residual"),(missing,"152 ordered container")):
            with self.subTest(error=error),TemporaryDirectory() as d:
                path = Path(d)
                self.mutated_quest(path,change)
                with self.assertRaisesRegex(ValueError,error):
                    quest_audit(path,self.manifest["inputs"])

    def test_ogg_crc_rejects_corruption(self):
        from tools.verify_p1b_quest_assets import ogg_granule
        blob = bytearray((self.stage/"title_L1_s.ogg").read_bytes())
        self.assertEqual(ogg_granule(bytes(blob)),91008)
        blob[-1] ^= 1
        with self.assertRaisesRegex(ValueError,"CRC"):
            ogg_granule(bytes(blob))

    def test_genuinely_missing_title_is_append_only(self):
        from argparse import Namespace
        from tools.build_p1b_quest_assets import title_se
        from tools.port_ps3_quest_scene import pack,serialize
        from tools.verify_p1b_quest_assets import files,tree,se_audit
        from UnityPy.helpers.TypeTreeHelper import write_typetree
        from UnityPy.streams import EndianBinaryWriter
        pc_path = Path(self.manifest["inputs"]["pc_se"]["path"])
        sf, = files(pc_path,7).values()
        ab = next(o for o in sf.objects.values() if o.type.name == "AssetBundle")
        val = tree(ab)
        entry, = [e for n,e in val["m_Container"] if n == "title_l1_s"]
        removed,preload = entry["asset"]["m_PathID"],entry["preloadIndex"]
        val["m_Container"] = [(n,e) for n,e in val["m_Container"] if n != "title_l1_s"]
        del val["m_PreloadTable"][preload]
        for _,entry in val["m_Container"]:
            if entry["preloadIndex"] > preload:
                entry["preloadIndex"] -= 1
        data = write_typetree(val,ab.get_typetree_nodes(),EndianBinaryWriter(endian="<")).bytes
        reduced = serialize([(o.path_id,o.type_id,o.class_id,o.get_typetree_nodes(),
                              data if o is ab else o.get_raw_data()) for o in sf.objects.values() if o.path_id != removed],sf.externals)
        with TemporaryDirectory() as d:
            root = Path(d)
            source = root/"missing-title.unity3d"
            source.write_bytes(pack({sf.name:reduced},pc_path.read_bytes()))
            args = Namespace(pc_se=source,ps3_scene=Path(self.manifest["inputs"]["ps3_title"]["path"]).parent,
                             ffmpeg=self.ffmpeg)
            # Reuse the already verified original transcode, and independently
            # decode/compare its PCM after exercising the append-only branch.
            ogg = (self.stage/"title_L1_s.ogg").read_bytes()
            with patch("tools.port_legacy_media.transcode",return_value=(ogg,{})):
                candidate,proof,_,standalone = title_se(args)
            self.assertEqual(proof["mode"],"append_missing_title")
            for folder in ("se","title"):
                (root/folder).mkdir()
            (root/"se"/SE).write_bytes(candidate)
            (root/"title/title_L1_s.unity3d").write_bytes(standalone)
            (root/"title_L1_s.ogg").write_bytes(ogg)
            inputs = deepcopy(self.manifest["inputs"])
            inputs["pc_se"]["path"] = str(source)
            report = se_audit(root,inputs,self.ffmpeg)
            self.assertEqual(report["appended_clips"],1)
            self.assertEqual(report["original_clips_preserved"],195)


if __name__ == "__main__":
    unittest.main()
