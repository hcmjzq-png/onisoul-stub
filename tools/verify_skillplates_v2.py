"""Independent readback of v2 Unity containers, raw RGBA, margins and provenance.

Does not call the builder, renderer or their validation helpers. The manifest is
checked against actual decoded package bytes; checking only PNG previews is not
sufficient. Run this before installation and after any offline artifact copy.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.skillplate_calligraphy import (
    AI_PATH, AI_IMAGES, AI_SHA256, LEGACY_SHA256, EXPECTED_COLORS, classify,
)
from tools.skillplate_fonts import PRIMARY_FILE, PRIMARY_SHA256

MANIFEST = "skillplates-v2-manifest.json"


def digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def identity(images: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_]+", images):
        raise ValueError("invalid texture identity")
    return "bundles/skillplate/"+hashlib.md5(images.lower().encode("utf-16le")).hexdigest()+".unity3d"


def pixels_proof(image) -> dict:
    alpha = image.getchannel("A")
    width,height = image.size
    scale=width//256
    box=alpha.getbbox()
    if box is None:
        raise ValueError("empty lettering")
    x0,y0,x1,y1=box
    if x0<12*scale or x1>width-12*scale or y0<3*scale or y1>height-3*scale:
        raise ValueError("lettering clipped or inside transparent safety border")
    # Flowing brush tips and soft halos can move alpha-support bounds by up
    # to 2px although the 36px glyph layout is centered. Do not alter the
    # approved raster recipe to force symmetric ink weight.
    if abs((x0+x1)/2-width/2)>2*scale or abs((y0+y1)/2-height/2)>2*scale:
        raise ValueError("lettering is not centered")
    for rect in ((0,0,width,3*scale),(0,height-3*scale,width,height),
                 (0,0,12*scale,height),(width-12*scale,0,width,height)):
        if alpha.crop(rect).getbbox() is not None:
            raise ValueError("opaque border/panel remains")
    visible=sum(alpha.histogram()[1:])
    transparent=width*height-visible
    density=visible/((x1-x0)*(y1-y0))
    opaque_density=sum(alpha.histogram()[200:])/((x1-x0)*(y1-y0))
    # Latin names (e.g. the original table's TESTAMENT) have wider connected
    # strokes/halos than CJK; transparency alone must not misclassify them.
    # Dual soft glows overlap around long Latin names; judge opaque ink as
    # well as total alpha support, rather than treating that overlap as a box.
    if visible<width*height*.015 or transparent<width*height*.40 or density>.95 or opaque_density>.85:
        raise ValueError("empty or filled panel rather than transparent lettering")
    return dict(size=[width,height],alpha_bbox=list(box),visible_pixels=visible,
                transparent_pixels=transparent,transparent_fraction=round(transparent/(width*height),6),
                opaque_ink_density=round(opaque_density,6),
                border_alpha_max=0,pixel_sha256=digest(image.tobytes()))


def package_proof(blob: bytes, images: str) -> dict:
    import UnityPy
    from PIL import Image

    if not blob.startswith(b"UnityWeb\0"):
        raise ValueError("expected native UnityWeb PC container")
    objects=list(UnityPy.load(blob).objects)
    textures=[o for o in objects if o.type.name=="Texture2D"]
    containers=[o for o in objects if o.type.name=="AssetBundle"]
    if len(objects)!=3 or len(textures)!=2 or len(containers)!=1:
        raise ValueError("expected self-contained AssetBundle and two textures")
    sf=textures[0].assets_file
    if sf.header.endian!="<" or sf.header.version!=9 or int(sf.target_platform)!=7 or sf.version[:2]!=(3,5) or sf.externals:
        raise ValueError("not native little-endian Unity 3.5 PC")
    container=containers[0].read_typetree()
    entries=dict(container["m_Container"])
    if len(container["m_Container"])!=2 or set(entries)!={images.lower()+"_s",images.lower()+"_l"}:
        raise ValueError("incorrect container names")
    proof={}
    for obj in textures:
        tree=obj.read_typetree()
        name=tree["m_Name"]
        if name not in {images+"_S",images+"_L"} or name in proof:
            raise ValueError("incorrect texture names")
        size=(256,64) if name.endswith("_S") else (512,128)
        settings=tree["m_TextureSettings"]
        if (tree["m_Width"],tree["m_Height"])!=size or tree["m_TextureFormat"]!=4 or tree["m_MipMap"] is not False or settings["m_FilterMode"]!=0 or settings["m_WrapMode"]!=1:
            raise ValueError("RGBA32/size/mipmap/Point/Clamp specification differs")
        raw=bytes(tree["image data"])
        if len(raw)!=size[0]*size[1]*4 or tree["m_CompleteImageSize"]!=len(raw):
            raise ValueError("invalid raw RGBA byte size")
        # Independently prove Unity bottom-up storage, not just decoder output.
        raw_image=Image.frombytes("RGBA",size,raw).transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        decoded=obj.read().image.convert("RGBA")
        if raw_image.tobytes()!=decoded.tobytes():
            raise ValueError("Unity bottom-up RGBA differs from decoded pixels")
        entry=entries[name.lower()]
        ptr={"m_FileID":0,"m_PathID":obj.path_id}
        if entry["asset"]!=ptr or container["m_PreloadTable"][entry["preloadIndex"]:entry["preloadIndex"]+entry["preloadSize"]]!=[ptr]:
            raise ValueError("invalid container/preload texture pointer")
        proof[name]=pixels_proof(decoded)
    return proof


def verify(root: Path, write_report: bool = False, *, report: Path | None = None,
           asset_root: Path | None = None) -> dict:
    if write_report and report is None:
        raise ValueError("an explicit report path is required")
    assets = asset_root if asset_root is not None else root
    manifest=json.loads((root/MANIFEST).read_text("utf-8"))
    if manifest.get("schema_version")!=2 or manifest.get("art_revision")!=3 or manifest.get("scope")!="skillplates_only":
        raise ValueError("not a v2 skillplate-only delivery")
    if manifest.get("originals") != [] or manifest.get("original_skillplates") != 0:
        raise ValueError("all 501 skillplates must be honestly labelled compatibility art")
    if manifest["legacy_ai_placeholders"] != [dict(path=AI_PATH,sha256=AI_SHA256,source="legacy_ai_placeholder")]:
        raise ValueError("early AI placeholder provenance differs")
    legacy=manifest["legacy_placeholders"]
    if len(legacy)!=9 or {Path(r["path"]).stem:r["sha256"] for r in legacy}!=LEGACY_SHA256 or any(r["source"]!="legacy_local_test_placeholder" for r in legacy):
        raise ValueError("legacy provenance inventory differs")
    seen,gacha,cleaned=set(),0,set()
    sources,colors=Counter(),Counter()
    proofs={}
    for row in manifest["skillplates"]:
        path=row["path"]
        if path!=identity(row["images"]) or path in seen:
            raise ValueError("request path mismatch/duplicate")
        seen.add(path)
        if row["source"]!="compat_generated_calligraphy" or row["install"] is not True:
            raise ValueError("false generated provenance")
        preimages=row["preimages"]
        if not preimages or len(set(preimages))!=len(preimages) or not all(re.fullmatch(r"[a-f0-9]{64}",v) for v in preimages):
            raise ValueError("missing/invalid strict preimage")
        stem=Path(path).stem
        if stem in LEGACY_SHA256:
            if row["previous_source"]!="legacy_local_test_placeholder" or LEGACY_SHA256[stem] not in preimages:
                raise ValueError("legacy placeholder falsely labelled/pinned")
            cleaned.add(stem)
        if path==AI_PATH and (row["images"]!=AI_IMAGES or row["previous_source"]!="legacy_ai_placeholder" or preimages!=[AI_SHA256]):
            raise ValueError("c7d5b600 must be a pinned, installable early AI replacement")
        sources[row["previous_source"]]+=1
        if row["style"] != classify(row["style"]["fields"],row["name"]):
            raise ValueError("palette differs from approved objective field rule")
        colors[row["style"]["palette"]]+=1
        if row["grades"]:
            if not set(row["grades"])<={2,4,6}:
                raise ValueError("invalid gacha table grade")
            gacha+=1
        blob=(assets/path).read_bytes()
        if len(blob)!=row["bytes"] or digest(blob)!=row["sha256"]:
            raise ValueError("changed delivery bytes: "+path)
        try:
            proof=package_proof(blob,row["images"])
        except ValueError as exc:
            raise ValueError(row["images"]+": "+str(exc)) from exc
        for suffix in ("_S","_L"):
            rendering=row["rendering"][suffix]
            actual=proof[row["images"]+suffix]
            if rendering["text"]!=row["name"] or rendering["glyphs_verified"] is not True or rendering["supersampling"]!=4 or rendering["pixel_sha256"]!=actual["pixel_sha256"] or rendering["alpha_bbox"]!=actual["alpha_bbox"]:
                raise ValueError("rendered text differs from delivered pixels")
            if (rendering["font_file"]!=PRIMARY_FILE or rendering["palette"]!=row["style"]["palette"]
                    or rendering["core_height"]!=36 or rendering["stroke_pixels"]!=1.0
                    or rendering["glow_sigmas"]!=[1.15,2.65] or rendering["recipe"]!="owner-approved-brush-glow-2"):
                raise ValueError("font/size/glow differs from owner-approved formula")
        proofs[path]=proof
    actual={p.relative_to(assets).as_posix() for p in (assets/"bundles/skillplate").rglob("*") if p.is_file()}
    expected_sources=dict(compat_generated_pr150=491,legacy_local_test_placeholder=9,legacy_ai_placeholder=1)
    if actual!=seen or len(seen)!=501 or gacha!=494 or cleaned!=set(LEGACY_SHA256) or AI_PATH not in seen:
        raise ValueError("delivery not exactly 501 plates / 494 gacha / 9 local + 1 AI replaced")
    if dict(sources)!=expected_sources or manifest["preimage_source_counts"]!=expected_sources or dict(colors)!=EXPECTED_COLORS or manifest["palette_counts"]!=EXPECTED_COLORS:
        raise ValueError("501 preimage sources or 220/254/27 palettes differ")
    cov=manifest["font_coverage"]
    if (cov["skill_names"],cov["unique_characters"],cov["primary_covered"],cov["resolved"],cov["unresolved"],cov["whole_name_fallbacks"])!=(501,891,876,891,0,0) or manifest["font_source"]["sha256"]!=PRIMARY_SHA256:
        raise ValueError("approved font provenance/coverage differs")
    result=dict(total=501,generated=501,gacha=494,extra_legacy=6,legacy_cleaned=9,
                legacy_ai_replaced=1,original_preserved=0,textures=1002,palettes=dict(colors),findings=0)
    if report is not None:
        report.write_text(json.dumps(dict(result=result,packages=proofs),indent=2)+"\n","utf-8")
    return result


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("delivery",type=Path)
    parser.add_argument("--report",type=Path,help="explicit output report; otherwise strictly read-only")
    parser.add_argument("--asset-root",type=Path,help="read installed assets against this delivery manifest")
    args=parser.parse_args()
    print(json.dumps(verify(args.delivery,report=args.report,asset_root=args.asset_root)))
