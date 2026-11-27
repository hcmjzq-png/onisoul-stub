"""Dedicated visual regression gates. Real paths are opt-in and read-only."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

HAS_TOOLS=all(importlib.util.find_spec(name) for name in ("UnityPy","PIL"))


@unittest.skipUnless(HAS_TOOLS,"optional offline UnityPy and Pillow required")
class AtlasTests(unittest.TestCase):
    def atlas(self):
        from PIL import Image,ImageDraw
        from tools.gigantic_visual_art import menu_atlas
        plate=Image.new("RGBA",(1280,128))
        ImageDraw.Draw(plate).rectangle((400,10,880,110),fill="white")
        return menu_atlas(Image.new("RGBA",(1280,720),(20,40,60,255)),plate)

    def test_exact_atlas_regions_and_ezgui_screen_alignment(self):
        from tools.gigantic_visual_art import verify_atlas,PLATE_BOX
        atlas=self.atlas()
        proof=verify_atlas(atlas)
        self.assertEqual(proof["size"],[2048,1024])
        self.assertEqual(atlas.crop(PLATE_BOX).size,(1280,128))
        # GO79 center(+384,-152), texture2048x1024 -> screen top-left(0,0).
        self.assertEqual((640+384-2048/2,360+152-1024/2),(0,0))
        # GO27 world Y269 -> pixel Y91; 128px plate occupies y27..155.
        self.assertEqual(360-269-128/2,27)

    def test_transparent_bleed_and_opaque_background_regressions(self):
        from tools.gigantic_visual_art import verify_atlas
        for point,color in (((0,720),(0,0,0,1)),((1280,0),(7,0,0,0)),
                            ((0,856),(1,0,0,0)),((100,100),(1,2,3,254)),
                            ((2,730),(1,0,0,0))):
            with self.subTest(point=point):
                atlas=self.atlas()
                atlas.putpixel(point,color)
                with self.assertRaises(ValueError):verify_atlas(atlas)

    def test_single_storage_flip_has_asymmetric_corner_oracle(self):
        from PIL import Image
        from tools.build_gigantic_scene_media import MediaBuilder
        builder=MediaBuilder.__new__(MediaBuilder)
        builder.template=lambda kind:{}
        image=Image.new("RGBA",(2,2))
        image.putdata([(255,0,0,255),(0,255,0,255),(0,0,255,255),(255,255,0,255)])
        texture=builder.texture("corners",image)
        self.assertEqual(texture["image data"],bytes([0,0,255,255,255,255,0,255,255,0,0,255,0,255,0,255]))
        self.assertEqual(texture["m_TextureFormat"],4)
        self.assertFalse(texture["m_MipMap"])

    def test_actual_table_spelling_is_preserved(self):
        from tools.gigantic_visual_art import names_from_table
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"monsterMessage.json"
            table={f"MONSTER_MSG_NAME_2_{i:05}_01":{"tw":name} for i,name in ((1,"大玄武教经"),(2,"大菩仁"))}
            path.write_text(json.dumps({"message":table}),encoding="utf8")
            self.assertEqual(names_from_table(path),{1:"大玄武教经",2:"大菩仁"})

    def test_painting_composition_keeps_alpha_and_does_not_modify_source(self):
        from PIL import Image
        from tools.gigantic_visual_art import compose_background
        source=Image.new("RGBA",(160,90),(150,60,20,255))
        before=source.tobytes()
        for boss in (1,2):
            result=compose_background(source,boss)
            self.assertEqual(result.size,(1280,720))
            self.assertEqual(result.getchannel("A").getextrema(),(255,255))
        self.assertEqual(source.tobytes(),before)

    def test_owner_traditional_title_does_not_change_source_table(self):
        from tools.gigantic_visual_art import names_from_table,display_names_from_table
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"monsterMessage.json"
            path.write_text(json.dumps({"message":{f"MONSTER_MSG_NAME_2_{i:05}_01":{"tw":name}
                for i,name in ((1,"大玄武教经"),(2,"大菩仁"))}}),encoding="utf8")
            original=path.read_bytes()
            self.assertEqual(names_from_table(path)[1],"大玄武教经")
            self.assertEqual(display_names_from_table(path)[1],"大玄武教經")
            self.assertEqual(path.read_bytes(),original)

    def test_white_matting_removes_fringe_and_closed_white_gap(self):
        from PIL import Image,ImageDraw
        from tools.gigantic_visual_art import extract_subject
        source=Image.new("RGB",(64,64),"white")
        draw=ImageDraw.Draw(source)
        draw.rectangle((10,10,54,54),fill=(255,128,128))
        draw.rectangle((25,25,35,35),fill="white")
        original=source.tobytes()
        subject=extract_subject(source,2)
        self.assertEqual(subject.getpixel((0,0)),(0,0,0,0))
        self.assertEqual(subject.getpixel((30,30)),(0,0,0,0))
        r,g,b,a=subject.getpixel((15,15))
        self.assertEqual((r,g,b),(255,0,0))
        self.assertAlmostEqual(a,127,delta=1)
        self.assertEqual(source.tobytes(),original)

    def test_black_matting_preserves_dim_source_on_black(self):
        from PIL import Image
        from tools.gigantic_visual_art import extract_subject
        source=Image.new("RGB",(3,1))
        source.putdata([(0,0,0),(4,2,1),(190,40,20)])
        subject=extract_subject(source,1)
        black=Image.new("RGBA",source.size,(0,0,0,255))
        black.alpha_composite(subject)
        self.assertEqual(subject.getpixel((0,0)),(0,0,0,0))
        for before,after in zip(source.tobytes(),black.convert("RGB").tobytes()):
            self.assertAlmostEqual(before,after,delta=1)

    def test_clean_preview_has_no_ui_frames_or_simulated_labels(self):
        from tools.gigantic_visual_art import menu_preview,BACKGROUND_BOX
        atlas=self.atlas()
        result=menu_preview(atlas)
        background=atlas.crop(BACKGROUND_BOX)
        self.assertEqual(result.size,(1280,720))
        for box in ((0,0,1280,27),(0,155,1280,720),(0,27,380,155),(900,27,1280,155)):
            self.assertEqual(result.crop(box).tobytes(),background.crop(box).tobytes())

    def test_crimson_mist_is_reproducible_and_has_black_outer_edges(self):
        from tools.gigantic_visual_art import blood_mist
        image=blood_mist("menu",1)
        self.assertEqual(image.tobytes(),blood_mist("menu",1).tobytes())
        for point in ((0,0),(1279,0),(0,719),(1279,719)):
            self.assertEqual(image.getpixel(point),(0,0,0,255))
        red,green,blue,alpha=image.getpixel((650,350))
        self.assertGreater(red,green)
        self.assertGreater(red,blue)
        self.assertLess(red,100)
        self.assertEqual(alpha,255)


@unittest.skipUnless(HAS_TOOLS,"optional offline tooling required")
class BattleNameplateTests(unittest.TestCase):
    def test_nameplate_is_centered_in_fixed_slot_with_zero_portrait_pixels(self):
        from PIL import Image, ImageDraw
        from tools.build_gigantic_compat_media import battle_nameplate
        from tools.verify_gigantic_visual_upgrade import verify_battle_nameplate
        for width in (474, 323):
            with self.subTest(width=width):
                source=Image.new("RGBA",(1280,128))
                ImageDraw.Draw(source).rectangle((100,3,100+width-1,120),fill="white")
                plate=battle_nameplate(source)
                left=(512-width)//2
                self.assertEqual(plate.getchannel("A").getbbox(),(left,5,left+width,123))
                proof=verify_battle_nameplate(plate)
                self.assertEqual(proof["outside_alpha_max"],0)
                for box in ((0,128,1024,1024),(512,0,1024,1024),(0,302,1024,1022)):
                    self.assertEqual(plate.crop(box).getchannel("A").getextrema()[1],0)
                    self.assertFalse(any(plate.crop(box).tobytes()))
                self.assertEqual(plate.crop(plate.getbbox()).tobytes(),source.crop(source.getbbox()).tobytes())

    def test_pixel_gate_rejects_old_centered_empty_and_out_of_slot_pixels(self):
        from PIL import Image
        from tools.verify_gigantic_visual_upgrade import verify_battle_nameplate
        with self.assertRaises(ValueError):
            verify_battle_nameplate(Image.new("RGBA",(1024,1024)))
        for point in ((512,0),(0,128),(275,453),(0,302),(1023,1021),(1023,1023)):
            for color in ((255,255,255,1),(1,2,3,0)):
                with self.subTest(point=point,color=color):
                    plate=Image.new("RGBA",(1024,1024))
                    plate.putpixel((20,20),(255,255,255,255))
                    plate.putpixel(point,color)
                    with self.assertRaises(ValueError):verify_battle_nameplate(plate)

    def test_builder_rejects_empty_or_oversized_lettering_instead_of_clipping(self):
        from PIL import Image
        from tools.build_gigantic_compat_media import battle_nameplate
        for size,color in (((1280,128),(0,0,0,0)),((513,118),"white"),((474,129),"white")):
            with self.subTest(size=size,color=color),self.assertRaises(ValueError):
                battle_nameplate(Image.new("RGBA",size,color))


@unittest.skipUnless(HAS_TOOLS,"optional offline tooling required")
class ReferenceTests(unittest.TestCase):
    def test_root_closure_includes_builtin_but_texture_exports_are_isolated(self):
        from tools.build_gigantic_compat_media import export_preloads
        p=lambda fid,pid:dict(m_FileID=fid,m_PathID=pid)
        trees={2:{"transform":p(0,3),"material":p(0,7)},3:{"owner":p(0,2)},
               7:{"shader":p(1,7),"texture":p(0,8)},8:{},10:{},11:{}}
        exported={"eff_test":2,"MONSTER_MSG":10,"result":11}
        preload,container=export_preloads(trees,exported,{(1,7)})
        slices={name:preload[r["preloadIndex"]:r["preloadIndex"]+r["preloadSize"]]for name,r in container}
        self.assertEqual(slices["monster_msg"],[p(0,10)])
        self.assertEqual(slices["result"],[p(0,11)])
        self.assertEqual(set((r["m_FileID"],r["m_PathID"])for r in slices["eff_test"]),
                         {(0,2),(0,3),(0,7),(0,8),(1,7)})
        for allowed in (set(),{(1,30)}):
            with self.assertRaisesRegex(ValueError,"external PPtr"):export_preloads(trees,exported,allowed)
        del trees[8]
        with self.assertRaisesRegex(ValueError,"local PPtr"):export_preloads(trees,exported,{(1,7)})

    def test_native_uv_rejects_horizontal_mirror_and_wrong_facing_transform(self):
        from tools.build_gigantic_compat_media import plane_uv_oracle
        vertices=[(640,0,-360,0,-1,0,0,0),(-640,0,-360,0,-1,0,1,0),
                  (640,0,360,0,-1,0,0,1),(-640,0,360,0,-1,0,1,1)]
        mesh={"m_VertexData":{"m_VertexCount":4,"m_Streams[0]":{"stride":32},
                              "m_DataSize":b"".join(struct.pack("<8f",*v)for v in vertices)}}
        transform=dict(m_LocalPosition=dict(x=0.,y=0.,z=-1000.),m_LocalScale=dict(x=1.,y=1.,z=1.),
                       m_LocalRotation=dict(x=-.7071068,y=0.,z=0.,w=.7071068))
        self.assertFalse(plane_uv_oracle(mesh,transform)["horizontal_flip"])
        mirrored=deepcopy(mesh)
        mirrored["m_VertexData"]["m_DataSize"]=b"".join(struct.pack("<8f",*v[:6],1-v[6],v[7])for v in vertices)
        with self.assertRaisesRegex(ValueError,"UV bytes"):plane_uv_oracle(mirrored,transform)
        transform["m_LocalRotation"]["x"]=.7071068
        with self.assertRaisesRegex(ValueError,"transform"):plane_uv_oracle(mesh,transform)

    def test_chain_user_has_enabled_material_and_native_font(self):
        from tools.port_ps3_gigantic_scene import verify_chain_user
        p=lambda pid:dict(m_FileID=3,m_PathID=pid)
        trees={63:{"m_Name":"lastChainUser","m_Component":[{"second":{"m_PathID":64}},{"second":{"m_PathID":65}}]},
               64:{"m_Font":p(10102)},65:{"m_Enabled":True,"m_Materials":[p(10100)]}}
        sf=SimpleNamespace(objects={pid:SimpleNamespace(type=SimpleNamespace(name=kind),path_id=pid)
            for pid,kind in ((63,"GameObject"),(64,"TextMesh"),(65,"MeshRenderer"))},
            externals=[None,None,SimpleNamespace(path="library/unity default resources")])
        builtin={pid:SimpleNamespace(type=SimpleNamespace(name=kind))for pid,kind in ((10102,"Font"),(10100,"Material"))}
        with patch("tools.port_ps3_gigantic_scene.read_tree",side_effect=lambda obj:(trees[obj.path_id],None)):
            self.assertTrue(verify_chain_user(sf,builtin)["enabled"])
            for field,value in (("m_Enabled",False),("m_Materials",[])):
                original=trees[65][field]
                trees[65][field]=value
                with self.assertRaises(ValueError):verify_chain_user(sf,builtin)
                trees[65][field]=original
            trees[64]["m_Font"]=dict(m_FileID=0,m_PathID=0)
            with self.assertRaises(ValueError):verify_chain_user(sf,builtin)


@unittest.skipUnless(HAS_TOOLS,"optional offline tooling required")
class ItemTests(unittest.TestCase):
    def test_logged_hashes_and_object_suffixes_are_separate(self):
        from tools.build_gigantic_reward_icons import TARGETS,asset_hash
        for logical,digest in TARGETS.items():self.assertEqual(asset_hash(logical),digest)
        self.assertEqual(asset_hash("item07_0080001_01"),"72a60d730ef8c97ff104557c4dcd57ea")
        self.assertNotEqual(asset_hash("item07_0080001_01"),TARGETS["item07_0080001"])

    def test_soul_recolor_preserves_original_alpha_and_gold_frame(self):
        from PIL import Image
        from tools.build_gigantic_reward_icons import dark_soul
        original=Image.new("RGBA",(128,256),(220,170,30,190))
        original.putpixel((60,70),(180,30,240,255))
        result=dark_soul(original,True)
        self.assertEqual(result.getchannel("A").tobytes(),original.getchannel("A").tobytes())
        self.assertEqual(result.getpixel((0,0)),original.getpixel((0,0)))
        self.assertLess(max(result.getpixel((60,70))[:3]),max(original.getpixel((60,70))[:3]))

    def test_missing_log_evidence_cannot_be_silently_accepted(self):
        from tools.build_gigantic_reward_icons import log_evidence,TARGETS
        with tempfile.TemporaryDirectory() as temp:
            path=Path(temp)/"player.log"
            path.write_text("\n".join("ERROR: retry Failed downloading http://example.invalid/assets/item/"+h+".unity3d"for h in TARGETS.values()),encoding="utf8")
            self.assertEqual(set(log_evidence([path])),set(TARGETS))
            path.write_text("empty",encoding="utf8")
            with self.assertRaisesRegex(ValueError,"all three"):log_evidence([path])


@unittest.skipUnless(HAS_TOOLS and os.environ.get("ONI_GIGANTIC_VISUAL_SPEC"),"explicit private real-input spec required")
class RealInputTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec=json.loads(Path(os.environ["ONI_GIGANTIC_VISUAL_SPEC"]).read_bytes())

    def test_full_independent_readback_report(self):
        report=json.loads(Path(self.spec["audit_report"]).read_bytes())
        self.assertEqual(report["scene"]["objects"],373)
        self.assertTrue(report["scene"]["last_chain_user"]["enabled"])
        self.assertEqual(len(report["icons"]),3)
        for row in report["media"]["media_dir"].values():
            self.assertEqual(row["dangling_pptrs"],0)
            self.assertEqual(row["local_shaders"],0)

    def test_official_sources_right_weighted_battle_and_explicit_font(self):
        from tools.skillplate_fonts import covers
        report=json.loads((Path(self.spec["media_dir"])/"manifest.json").read_bytes())
        self.assertEqual(report["schema"],"gigantic-native-media-v3")
        self.assertEqual(report["font"]["family"][0],"FZWeiBei-S03")
        self.assertEqual(report["source_table_names"]["1"],"大玄武教经")
        self.assertTrue(covers(self.spec["title_font"],"經"))
        for row in report["bundles"].values():
            self.assertEqual(row["origin"],"capcom_original_render_owner_supplied")
            self.assertEqual(row["painting"]["name"],Path(self.spec[f"painting_{row['boss']:03}"]).name)
            self.assertFalse(row["composition"]["blurred_picture_extension"])
            self.assertEqual(row["lettering"]["text"],"大玄武教經" if row["boss"]==1 else "大菩仁")
            self.assertTrue(88 <= row["lettering"]["core_height"] <= 104)
            if row["mode"]=="battle":
                self.assertGreater(row["composition"]["face_landmark"][0],640)
                self.assertLess(row["composition"]["face_landmark"][0],1230)
            elif row["boss"]==2:
                self.assertLessEqual(row["composition"]["subject_bounds"][2],964)

    def test_key_screenshot_is_pixel_exact_and_item_typetrees_are_native(self):
        from PIL import Image
        import UnityPy
        from tools.build_gigantic_reward_icons import TARGETS,asset_hash
        spec={k:Path(v)for k,v in self.spec.items()}
        source=Image.open(spec["key_png"]).convert("RGBA")
        path=spec["icons_dir"]/(TARGETS["item07_0080001"]+".unity3d")
        env=UnityPy.load(path.read_bytes())
        got=env.container["item07_0080001_01"].read().image.convert("RGBA")
        self.assertEqual(got.tobytes(),source.tobytes())
        proof=json.loads((spec["icons_dir"]/"manifest.json").read_bytes())
        for logical,record in proof["bundles"].items():
            donor=spec["bundles"]/"item"/(asset_hash(record["template_name"])+".unity3d")
            before={o.path_id:o for o in UnityPy.load(donor.read_bytes()).objects}
            after={o.path_id:o for o in UnityPy.load((spec["icons_dir"]/(TARGETS[logical]+".unity3d")).read_bytes()).objects}
            for pid,obj in before.items():
                a,b=obj.get_typetree_nodes(),after[pid].get_typetree_nodes()
                fields=lambda ns:[(n.m_Type,n.m_Name,n.m_Level,n.m_ByteSize,n.m_MetaFlag,n.m_Version)for n in ns]
                self.assertEqual(fields(a),fields(b))

    def test_fallback_preserves_nameplate_and_result_texture_bytes(self):
        native=json.loads((Path(self.spec["media_dir"])/"manifest.json").read_bytes())["bundles"]
        empty=json.loads((Path(self.spec["empty_dir"])/"manifest.json").read_bytes())["bundles"]
        for rel,record in empty.items():
            rows=lambda p:{r["path_id"]:r["sha256"]for r in p["objects"]}
            a,b=rows(native[rel]),rows(record)
            self.assertEqual([a[10],a[11]],[b[10],b[11]])

    def test_both_modes_decode_nameplates_only_in_fixed_name_slot(self):
        from tools.port_ps3_quest_scene import load
        from tools.verify_gigantic_visual_upgrade import verify_battle_nameplate
        for directory in ("media_dir","empty_dir"):
            root=Path(self.spec[directory])
            manifest=json.loads((root/"manifest.json").read_bytes())
            for rel,record in manifest["bundles"].items():
                if record["mode"]!="battle":continue
                with self.subTest(directory=directory,boss=record["boss"]):
                    sf,=load(root/rel,7).files.values()
                    image=sf.objects[10].read().image.convert("RGBA")
                    proof=verify_battle_nameplate(image)
                    self.assertTrue(proof["outside_rgba_zero"])
                    self.assertIsNotNone(image.crop((0,0,512,128)).getchannel("A").getbbox())
                    for box in ((0,128,1024,1024),(512,0,1024,1024),(0,302,1024,1022)):
                        self.assertEqual(image.crop(box).getchannel("A").getextrema()[1],0)
                        self.assertFalse(any(image.crop(box).tobytes()))

    def test_readback_rejects_rehashed_unsafe_battle_packages(self):
        from tools.build_gigantic_compat_media import verify_media
        from tools.port_ps3_quest_scene import load,pack,serialize,sha
        from tools.port_ps3_lottery_scene import encode
        from tools.port_building_bundle import read_tree
        directory=Path(self.spec["media_dir"])
        rel="giganticBack/341c53b47ac6e0eceb33fb8ccb1c1d2d.unity3d"
        template=directory/rel
        original=json.loads((directory/"manifest.json").read_bytes())["bundles"][rel]
        sf,=load(template,7).files.values()
        def corrupt_material(trees):trees[5]["m_Materials"]=[]
        def corrupt_shader(trees):trees[7]["m_Shader"]["m_PathID"]=30
        def corrupt_preloads(trees):
            for _,entry in trees[1]["m_Container"]:entry.update(preloadIndex=0,preloadSize=len(trees[1]["m_PreloadTable"]))
        def corrupt_mesh(trees):
            data=bytearray(trees[6]["m_VertexData"]["m_DataSize"])
            for index in range(4):
                value,=struct.unpack_from("<f",data,index*32+24)
                struct.pack_into("<f",data,index*32+24,1-value)
            trees[6]["m_VertexData"]["m_DataSize"]=bytes(data)
        for corrupt in (corrupt_material,corrupt_shader,corrupt_preloads,corrupt_mesh):
            with self.subTest(corruption=corrupt.__name__), tempfile.TemporaryDirectory() as temp:
                trees={pid:read_tree(o)[0]for pid,o in sf.objects.items()}
                corrupt(trees)
                rows=[(pid,o.class_id,o.class_id,o.get_typetree_nodes(),encode(trees[pid],o.get_typetree_nodes()))for pid,o in sf.objects.items()]
                serialized=serialize(rows,sf.externals)
                blob=pack({"CustomAssetBundle-"+hashlib.md5(serialized).hexdigest():serialized},template.read_bytes())
                proof=deepcopy(original)
                proof["sha256"]=sha(blob)
                proof["objects"]=[dict(path_id=pid,sha256=sha(raw))for pid,_,_,_,raw in rows]
                proof["mesh_sha256"]=next(r["sha256"]for r in proof["objects"]if r["path_id"]==6)
                path=Path(temp)/template.name
                path.write_bytes(blob)
                with self.assertRaises(ValueError):verify_media(path,proof,Path(self.spec["pc_builtins"]))


if __name__=="__main__":unittest.main()
