"""Approved 501 brush/glow plates, read-only verification and transactions.

The optional full smoke fixture contains only 501 tiny asset files, not a
client, service, database or second running environment. Set ONI_SKILLPLATES_V2_*
to explicit offline paths; all fixture writes stay in TEST_OUTPUT.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from tools import build_gacha_skillplates as legacy_builder
from tools import manage_gacha_delivery as legacy_manager
from tools import manage_skillplates_v2 as manager
from tools import skillplate_calligraphy as art
from tools.verify_skillplates_v2 import MANIFEST, digest, pixels_proof, verify
from tools.skillplate_fonts import PRIMARY_FILE, PRIMARY_SHA256, coverage


@contextmanager
def temporary():
    parent=os.environ.get("ONI_SKILLPLATES_V2_TEST_OUTPUT")
    if parent:
        Path(parent).mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as directory:
        yield Path(directory)


class PolicyTests(unittest.TestCase):
    def test_c7_is_audited_ai_preimage_not_an_original(self):
        self.assertEqual(legacy_builder.request_hash(art.AI_IMAGES),art.AI_HASH)
        self.assertEqual(art.AI_SHA256,"3c58c319c228ef200cccf68918841772ade2f8be2311c0196961ccb1d1d04f5c")
        self.assertEqual(len(art.LEGACY_SHA256),9)
        self.assertNotIn(art.AI_HASH,art.LEGACY_SHA256)

    def test_c7_is_a_normal_mutable_plate_in_both_installers(self):
        for fn in (manager.target_path,legacy_manager.target_path):
            self.assertEqual(fn(Path.cwd(),art.AI_PATH),Path.cwd()/art.AI_PATH)

    def test_both_low_level_publishers_can_replace_ai_preimage(self):
        with temporary() as root:
            original=root/art.AI_PATH
            original.parent.mkdir(parents=True)
            original.write_bytes(b"old AI")
            for fn,args in ((manager.publish,()),(legacy_manager.publish,(True,))):
                fn(original,b"new compatibility art",*args)
                self.assertEqual(original.read_bytes(),b"new compatibility art")

    def test_verify_cannot_enable_implicit_report_writes(self):
        with self.assertRaisesRegex(ValueError,"explicit report path"):
            verify(Path("not-read"),write_report=True)

    def test_old_false_original_manifest_is_refused(self):
        with temporary() as root:
            (root/MANIFEST).write_text(json.dumps(dict(schema_version=2,art_revision=3,
                scope="skillplates_only",originals=[{"source":"original_preserved"}],original_skillplates=1)),"utf-8")
            with self.assertRaisesRegex(ValueError,"honestly labelled compatibility"):
                verify(root)

    def test_v1_false_original_provenance_generation_is_retired(self):
        with self.assertRaisesRegex(ValueError,"v1 generation retired"):
            legacy_builder.build(Path(),Path(),Path(),Path(),Path(),[])

    def test_classification_records_objective_fields_without_inventing_unique(self):
        cases=[("太刀攻击【极】",dict(rarity=1,category="attack",timing="round"),"gold"),
               ("黑枪坚阵",dict(rarity=2,category="attack",timing="battle"),"gold"),
               ("姬将决河",dict(rarity=3,category="etc",timing="round"),"rose"),
               ("尼御台【极】",dict(rarity=3,category="defense",timing="battle"),"rose"),
               ("清风渡海",dict(rarity=2,category="situation",timing="battle"),"rose"),
               ("其余常规技",dict(rarity=1,category="attack",timing="battle"),"ice")]
        for name,row,palette in cases:
            result=art.classify(row,name)
            self.assertEqual(result["palette"],palette)
            self.assertEqual(result["fields"],row)
            self.assertNotIn("isUnique",result["fields"])
            self.assertIn("not original",result["rule_source"])

    def test_paths_cannot_target_scenes_traversal_or_other_media(self):
        for relative in ("../escape","C:/escape", "bundles/scene/"+"a"*32+".unity3d",
                         "bundles/skillplate/../escape","bundles\\skillplate\\escape"):
            with self.assertRaises(ValueError):
                manager.target_path(Path.cwd(),relative)

    def test_font_chain_resolves_installed_names_case_insensitively_and_explicit_first(self):
        with temporary() as root:
            for name in (PRIMARY_FILE,"SIMKAI.TTF","方正魏碑_GBK.ttf"):
                (root/name).touch()
            fonts=art.font_chain(root,directories=[root])
            self.assertEqual([p.name for p in fonts],[PRIMARY_FILE,"方正魏碑_GBK.ttf","SIMKAI.TTF"])
            with self.assertRaises(ValueError):
                art.font_chain(root/"missing",directories=[])


class RenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            directory=os.environ.get("ONI_SKILLPLATES_V2_FONT_DIR")
            if not directory:raise ValueError("external approved font dir required")
            cls.fonts=art.font_chain(Path(directory))
            import PIL
        except (ImportError,ValueError):
            raise unittest.SkipTest("installed CJK font and optional Pillow required")

    def test_short_long_tiered_and_latin_names_are_centered_on_transparency(self):
        for name in ("女杰","紫草","太刀攻击【极】","车盾【参】","奋励不退乃武者【壹】","TESTAMENT"):
            for size in ((256,64),(512,128)):
                with self.subTest(name=name,size=size):
                    image,proof=art.render(name,size,self.fonts,"rose" if name=="女杰" else "gold")
                    actual=pixels_proof(image)
                    self.assertEqual(proof["pixel_sha256"],actual["pixel_sha256"])
                    self.assertEqual(actual["border_alpha_max"],0)
                    self.assertEqual(proof["supersampling"],4)
                    self.assertLessEqual(proof["core_height"],40)

    def test_unknown_glyph_fails_instead_of_tofu(self):
        with self.assertRaisesRegex(ValueError,"lacks original glyph"):
            art.render("\u0378",(256,64),self.fonts)

    def test_missing_punctuation_falls_back_per_glyph_without_changing_chinese_font(self):
        _,proof=art.render("封棋｢怀｣",(256,64),self.fonts)
        self.assertEqual(proof["font_file"],self.fonts[0].name)
        for entry in proof["font_fallbacks"]:
            self.assertTrue(set(entry["characters"])<={"｢","｣"})

    def test_approved_preview_six_samples_match_pixel_for_pixel(self):
        raw=os.environ.get("ONI_SKILLPLATES_V2_APPROVED_SAMPLES")
        if not raw:self.skipTest("approved offline preview not supplied")
        from PIL import Image
        samples=(("鬼焰剑舞","ice"),("狮吼乃响","ice"),("黑枪坚阵","gold"),
                 ("太刀攻击【极】","gold"),("姬将决河","rose"),("尼御台【极】","rose"))
        for index,(name,color) in enumerate(samples,1):
            image,proof=art.render(name,(256,64),self.fonts,color)
            approved=Image.open(Path(raw)/f"2-{index}.png").convert("RGBA")
            self.assertEqual(image.tobytes(),approved.tobytes(),name)

    def test_raster_and_cmap_both_cover_all_891_characters_with_per_glyph_fallback(self):
        raw=os.environ.get("ONI_SKILLPLATES_V2_DELIVERY")
        if not raw:self.skipTest("real offline delivery not supplied")
        rows=json.loads((Path(raw)/MANIFEST).read_text("utf-8"))["skillplates"]
        proof=coverage([r["name"] for r in rows],self.fonts)
        self.assertEqual((proof["skill_names"],proof["unique_characters"],proof["primary_covered"]),(501,891,876))
        self.assertEqual((proof["resolved"],proof["unresolved"],proof["whole_name_fallbacks"]),(891,0,0))
        self.assertEqual(digest(self.fonts[0].read_bytes()),PRIMARY_SHA256)
        for char,font in proof["fallback_assignments"].items():
            if font=="NotoSerifSC-VF.ttf":self.assertIn(char,"‧｢｣")

    def test_border_panel_blank_and_off_center_pixels_are_rejected(self):
        from PIL import Image,ImageDraw
        for kind in ("blank","panel","border","offcenter"):
            image=Image.new("RGBA",(256,64))
            draw=ImageDraw.Draw(image)
            if kind=="panel": draw.rectangle((20,8,235,55),fill="#111111")
            if kind=="border": draw.rectangle((0,0,255,63),outline="white")
            if kind=="offcenter": draw.text((20,10),"A",font=art.face(str(self.fonts[0]),40),fill="white")
            with self.subTest(kind=kind),self.assertRaises(ValueError):
                pixels_proof(image)

    def test_fast_dilation_matches_large_maxfilter_with_padding(self):
        from PIL import Image,ImageDraw,ImageFilter
        image=Image.new("L",(100,80))
        ImageDraw.Draw(image).polygon(((30,30),(61,25),(45,54)),fill=193)
        for radius in (1,4,8,16):
            self.assertEqual(art.dilate(image,radius).tobytes(),image.filter(ImageFilter.MaxFilter(2*radius+1)).tobytes())


class TransactionTests(unittest.TestCase):
    def fixture(self,root):
        delivery,target,receipt=root/"delivery",root/"target",root/"receipt/receipt.json"
        delivery.mkdir()
        rows=[]
        for n in range(2):
            path="bundles/skillplate/"+str(n)*32+".unity3d"
            old,new=f"old-{n}".encode(),f"new-{n}".encode()
            for directory,blob in ((target,old),(delivery,new)):
                (directory/path).parent.mkdir(parents=True,exist_ok=True)
                (directory/path).write_bytes(blob)
            rows.append(dict(path=path,images=f"skill_{n}",sha256=digest(new),preimages=[digest(old)]))
        (delivery/MANIFEST).write_text(json.dumps(dict(skillplates=rows)),"utf-8")
        return delivery,target,receipt,rows

    def test_roundtrip_restores_exact_bytes_and_rollback_is_idempotent(self):
        with temporary() as root,patch.object(manager,"verify"):
            delivery,target,receipt,rows=self.fixture(root)
            self.assertEqual(manager.install(delivery,target,receipt),dict(status="installed",files=2))
            self.assertTrue(all(digest((target/r["path"]).read_bytes())==r["sha256"] for r in rows))
            self.assertEqual(manager.rollback(receipt),dict(status="rolled_back",files=2))
            self.assertTrue(all(digest((target/r["path"]).read_bytes()) in r["preimages"] for r in rows))
            self.assertEqual(manager.rollback(receipt)["files"],0)

    def test_one_wrong_preimage_refuses_all_writes_and_receipt_creation(self):
        with temporary() as root,patch.object(manager,"verify") as verify:
            delivery,target,receipt,rows=self.fixture(root)
            (target/rows[-1]["path"]).write_bytes(b"unexpected")
            with self.assertRaisesRegex(ValueError,"strict preimage refusal"):
                manager.install(delivery,target,receipt)
            verify.assert_not_called()
            self.assertEqual((target/rows[0]["path"]).read_bytes(),b"old-0")
            self.assertFalse(receipt.parent.exists())

    def test_later_target_or_backup_change_refuses_entire_rollback(self):
        with temporary() as root,patch.object(manager,"verify"):
            delivery,target,receipt,rows=self.fixture(root)
            manager.install(delivery,target,receipt)
            for location in (target/rows[-1]["path"],receipt.parent/"backup-001.unity3d"):
                before=location.read_bytes()
                location.write_bytes(b"later change")
                with self.assertRaises(ValueError): manager.rollback(receipt)
                self.assertEqual((target/rows[0]["path"]).read_bytes(),b"new-0")
                location.write_bytes(before)
            manager.rollback(receipt)

    def test_publication_failure_automatically_restores_prior_files(self):
        with temporary() as root,patch.object(manager,"verify"):
            delivery,target,receipt,rows=self.fixture(root)
            real_publish=manager.publish
            calls=0
            def fail_once(path,blob):
                nonlocal calls
                calls+=1
                if calls==2: raise OSError("simulated failure")
                real_publish(path,blob)
            with patch.object(manager,"publish",side_effect=fail_once):
                with self.assertRaisesRegex(OSError,"simulated failure"):
                    manager.install(delivery,target,receipt)
            self.assertTrue(all(digest((target/r["path"]).read_bytes()) in r["preimages"] for r in rows))
            self.assertEqual(json.loads(receipt.read_text("utf-8"))["status"],"rolled_back")

    def test_unsafe_forged_receipt_cannot_escape_skillplate_scope(self):
        with temporary() as root:
            delivery,target,receipt,rows=self.fixture(root)
            receipt.parent.mkdir()
            state=dict(schema_version=3,target=str(target),status="installed",
                       files=[dict(path="../escape",backup="backup-000.unity3d",installed=False)])
            receipt.write_text(json.dumps(state),"utf-8")
            with self.assertRaisesRegex(ValueError,"canonical skillplate"):
                manager.rollback(receipt)
            self.assertEqual((target/rows[0]["path"]).read_bytes(),b"old-0")


class RealOfflineSmokeTests(unittest.TestCase):
    def test_all_501_install_verify_readonly_rollback_and_bad_ai_preimage_refusal(self):
        keys=("DELIVERY","PREVIOUS","EXISTING","TEST_OUTPUT")
        values=[os.environ.get("ONI_SKILLPLATES_V2_"+key) for key in keys]
        if not all(values): self.skipTest("set explicit ONI_SKILLPLATES_V2_* offline inputs/output")
        delivery,previous,existing,output=map(Path,values)
        manifest=json.loads((delivery/MANIFEST).read_text("utf-8"))
        self.assertEqual(manifest["palette_counts"],dict(rose=220,gold=254,ice=27))
        self.assertEqual(manifest["preimage_source_counts"],dict(compat_generated_pr150=491,
            legacy_local_test_placeholder=9,legacy_ai_placeholder=1))
        self.assertEqual(manifest["originals"],[])
        self.assertEqual({r["source"] for r in manifest["skillplates"]},{"compat_generated_calligraphy"})
        with temporary() as root:
            target,receipt=root/"asset-fixture",root/"receipt/receipt.json"
            for row in manifest["skillplates"]:
                path=target/row["path"]
                path.parent.mkdir(parents=True,exist_ok=True)
                source=existing/path.name if row["previous_source"]!="compat_generated_pr150" else previous/row["path"]
                shutil.copyfile(source,path)
            def snapshot():
                return {p.relative_to(target).as_posix():digest(p.read_bytes()) for p in target.rglob("*.unity3d")}
            before=snapshot()
            result=manager.install(delivery,target,receipt)
            self.assertEqual(result["files"],501)
            after=snapshot()
            self.assertNotEqual(after[art.AI_PATH],art.AI_SHA256)
            self.assertEqual(len(after),501)
            self.assertTrue(all(after[r["path"]]==r["sha256"] for r in manifest["skillplates"]))
            def delivery_snapshot():
                return {p.relative_to(delivery).as_posix():(digest(p.read_bytes()),p.stat().st_mtime_ns)
                        for p in delivery.rglob("*") if p.is_file()}
            readonly_before=delivery_snapshot()
            checked=verify(delivery,asset_root=target)
            self.assertEqual(checked["total"],501)
            self.assertEqual(delivery_snapshot(),readonly_before)
            restored=manager.rollback(receipt)
            self.assertEqual(restored["files"],501)
            self.assertEqual(snapshot(),before)
            # Fail closed before verification/publishing, preserving the corrupt
            # preimage itself and all 500 unrelated files exactly as found.
            changed=target/art.AI_PATH
            changed.write_bytes(b"unexpected preimage")
            wrong=snapshot()
            refusal=root/"refused/receipt.json"
            with self.assertRaisesRegex(ValueError,"strict preimage refusal"):
                manager.install(delivery,target,refusal)
            self.assertEqual(snapshot(),wrong)
            self.assertFalse(refusal.parent.exists())
            proof=dict(install=result,verify_installed=checked,rollback=restored,preimage_refusal=True,
                       default_verify_readonly=True,delivery_sha_and_mtime_unchanged=True,c7_replaced=True,
                       before_files=len(before),restored_exactly=True,c7_preimage_sha256=before[art.AI_PATH],
                       fixture_only=True,runtime_touched=False)
            (output/"installation-smoke.json").write_text(json.dumps(proof,indent=2)+"\n","utf-8")


if __name__=="__main__":
    unittest.main()
