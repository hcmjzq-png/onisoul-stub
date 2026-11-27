"""Calligraphy, immutable-original and transaction tests; real media is opt-in.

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
from tools.verify_skillplates_v2 import MANIFEST, digest, pixels_proof


@contextmanager
def temporary():
    parent=os.environ.get("ONI_SKILLPLATES_V2_TEST_OUTPUT")
    if parent:
        Path(parent).mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=parent) as directory:
        yield Path(directory)


class PolicyTests(unittest.TestCase):
    def test_unique_original_is_pinned_and_not_legacy(self):
        self.assertEqual(legacy_builder.request_hash(art.ORIGINAL_IMAGES),art.ORIGINAL_HASH)
        self.assertEqual(art.ORIGINAL_SHA256,"3c58c319c228ef200cccf68918841772ade2f8be2311c0196961ccb1d1d04f5c")
        self.assertEqual(len(art.LEGACY_SHA256),9)
        self.assertNotIn(art.ORIGINAL_HASH,art.LEGACY_SHA256)

    def test_protected_path_and_identity_rejected_even_case_changed(self):
        for path,images in ((art.ORIGINAL_PATH,""),(art.ORIGINAL_PATH.upper(),""),("",art.ORIGINAL_IMAGES.upper())):
            with self.subTest(path=path,images=images),self.assertRaisesRegex(ValueError,"protected original"):
                art.protect_original(path,images)
        for fn in (manager.target_path,legacy_manager.target_path):
            with self.assertRaisesRegex(ValueError,"protected original"):
                fn(Path.cwd(),art.ORIGINAL_PATH)

    def test_both_low_level_publishers_refuse_original_before_any_write(self):
        with temporary() as root:
            original=root/art.ORIGINAL_PATH
            for fn,args in ((manager.publish,()),(legacy_manager.publish,(True,))):
                with self.assertRaisesRegex(ValueError,"protected original"):
                    fn(original,b"must not write",*args)
            self.assertFalse((root/"bundles").exists())

    def test_native_rebuilder_rejects_protected_texture_identity(self):
        # The gate runs before trying to read even this deliberately bad template.
        with self.assertRaisesRegex(ValueError,"protected original"):
            legacy_builder.build_plate(b"invalid template",art.ORIGINAL_IMAGES,{})

    def test_v1_false_original_provenance_generation_is_retired(self):
        with self.assertRaisesRegex(ValueError,"v1 generation retired"):
            legacy_builder.build(Path(),Path(),Path(),Path(),Path(),[])

    def test_classification_records_objective_fields_without_inventing_unique(self):
        cases=[("太刀攻击【极】",dict(rarity=1,multiple=True),"gold"),
               ("车盾【参】",dict(rarity=1,multiple=True),"gold"),
               ("姬将决河",dict(rarity=3,multiple=True),"rose"),
               ("武魂梦想",dict(rarity=1,multiple=False),"rose"),
               ("紫草",dict(rarity=100,multiple=False),"rose")]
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
            for name in ("SIMKAI.TTF","stxingka.ttf","override.ttf"):
                (root/name).touch()
            fonts=art.font_chain([root/"override.ttf"],[root])
            self.assertEqual([p.name for p in fonts],["override.ttf","stxingka.ttf","SIMKAI.TTF"])
            with self.assertRaises(ValueError):
                art.font_chain([], [root/"missing"])


class RenderingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.fonts=art.font_chain()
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
        with self.assertRaisesRegex(ValueError,"lacks full original name"):
            art.render("\u0378",(256,64),self.fonts)

    def test_missing_punctuation_falls_back_per_glyph_without_changing_chinese_font(self):
        _,proof=art.render("封棋｢怀｣",(256,64),self.fonts)
        self.assertEqual(proof["font_file"],self.fonts[0].name)
        for entry in proof["font_fallbacks"]:
            self.assertTrue(set(entry["characters"])<={"｢","｣"})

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
        with temporary() as root,patch.object(manager,"original_guard"),patch.object(manager,"verify"):
            delivery,target,receipt,rows=self.fixture(root)
            self.assertEqual(manager.install(delivery,target,receipt),dict(status="installed",files=2))
            self.assertTrue(all(digest((target/r["path"]).read_bytes())==r["sha256"] for r in rows))
            self.assertEqual(manager.rollback(receipt),dict(status="rolled_back",files=2))
            self.assertTrue(all(digest((target/r["path"]).read_bytes()) in r["preimages"] for r in rows))
            self.assertEqual(manager.rollback(receipt)["files"],0)

    def test_one_wrong_preimage_refuses_all_writes_and_receipt_creation(self):
        with temporary() as root,patch.object(manager,"original_guard"),patch.object(manager,"verify") as verify:
            delivery,target,receipt,rows=self.fixture(root)
            (target/rows[-1]["path"]).write_bytes(b"unexpected")
            with self.assertRaisesRegex(ValueError,"strict preimage refusal"):
                manager.install(delivery,target,receipt)
            verify.assert_not_called()
            self.assertEqual((target/rows[0]["path"]).read_bytes(),b"old-0")
            self.assertFalse(receipt.parent.exists())

    def test_later_target_or_backup_change_refuses_entire_rollback(self):
        with temporary() as root,patch.object(manager,"original_guard"),patch.object(manager,"verify"):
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
        with temporary() as root,patch.object(manager,"original_guard"),patch.object(manager,"verify"):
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

    def test_forged_install_and_rollback_cannot_touch_original(self):
        with temporary() as root,patch.object(manager,"original_guard"):
            delivery,target,receipt,rows=self.fixture(root)
            original=target/art.ORIGINAL_PATH
            original.parent.mkdir(parents=True,exist_ok=True)
            original.write_bytes(b"immutable fixture")
            rows[0].update(path=art.ORIGINAL_PATH,images=art.ORIGINAL_IMAGES)
            (delivery/MANIFEST).write_text(json.dumps(dict(skillplates=rows)),"utf-8")
            with self.assertRaisesRegex(ValueError,"protected original"):
                manager.install(delivery,target,receipt)
            receipt.parent.mkdir()
            state=dict(schema_version=2,target=str(target),status="installed",original_sha256=art.ORIGINAL_SHA256,
                       files=[dict(path=art.ORIGINAL_PATH,backup="backup-000.unity3d",installed=False)])
            receipt.write_text(json.dumps(state),"utf-8")
            with self.assertRaisesRegex(ValueError,"protected original"):
                manager.rollback(receipt)
            self.assertEqual(original.read_bytes(),b"immutable fixture")


class RealOfflineSmokeTests(unittest.TestCase):
    def test_all_500_installed_rolled_back_and_protected_without_running_a_client(self):
        keys=("DELIVERY","PREVIOUS","EXISTING","TEST_OUTPUT")
        values=[os.environ.get("ONI_SKILLPLATES_V2_"+key) for key in keys]
        if not all(values): self.skipTest("set explicit ONI_SKILLPLATES_V2_* offline inputs/output")
        delivery,previous,existing,output=map(Path,values)
        manifest=json.loads((delivery/MANIFEST).read_text("utf-8"))
        with temporary() as root:
            target,receipt=root/"asset-fixture",root/"receipt/receipt.json"
            for row in manifest["skillplates"]:
                path=target/row["path"]
                path.parent.mkdir(parents=True,exist_ok=True)
                source=existing/path.name if Path(row["path"]).stem in art.LEGACY_SHA256 else previous/row["path"]
                shutil.copyfile(source,path)
            shutil.copyfile(existing/(art.ORIGINAL_HASH+".unity3d"),target/art.ORIGINAL_PATH)
            def snapshot():
                return {p.relative_to(target).as_posix():digest(p.read_bytes()) for p in target.rglob("*.unity3d")}
            before=snapshot()
            result=manager.install(delivery,target,receipt)
            self.assertEqual(result["files"],500)
            after=snapshot()
            self.assertEqual(after[art.ORIGINAL_PATH],art.ORIGINAL_SHA256)
            self.assertEqual(len(after),501)
            self.assertTrue(all(after[r["path"]]==r["sha256"] for r in manifest["skillplates"]))
            restored=manager.rollback(receipt)
            self.assertEqual(restored["files"],500)
            self.assertEqual(snapshot(),before)
            # Fail closed before verification/publishing, preserving the corrupt
            # preimage itself and all 500 unrelated files exactly as found.
            changed=target/manifest["skillplates"][-1]["path"]
            changed.write_bytes(b"unexpected preimage")
            wrong=snapshot()
            refusal=root/"refused/receipt.json"
            with self.assertRaisesRegex(ValueError,"strict preimage refusal"):
                manager.install(delivery,target,refusal)
            self.assertEqual(snapshot(),wrong)
            self.assertFalse(refusal.parent.exists())
            # Tampered manifest tries to write the genuine package.
            forged=root/"forged"
            forged.mkdir()
            (forged/MANIFEST).write_text(json.dumps(dict(skillplates=[dict(path=art.ORIGINAL_PATH,images=art.ORIGINAL_IMAGES)])),"utf-8")
            with self.assertRaisesRegex(ValueError,"protected original"):
                manager.install(forged,target,root/"protected/receipt.json")
            self.assertEqual(snapshot(),wrong)
            proof=dict(install=result,rollback=restored,preimage_refusal=True,original_guard=True,
                       before_files=len(before),restored_exactly=True,protected_sha256=after[art.ORIGINAL_PATH],
                       fixture_only=True,runtime_touched=False)
            (output/"installation-smoke.json").write_text(json.dumps(proof,indent=2)+"\n","utf-8")


if __name__=="__main__":
    unittest.main()
