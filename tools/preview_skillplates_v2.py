"""Render an offline art-review sheet on the actual onikuji ribbon atlas crop.

The background is resolved through GameObject -> renderer/filter -> material,
mesh UVs and Texture2D. It is NOT a recreated rectangle or a guessed texture.
Only input reads and explicit preview-directory writes are performed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.verify_skillplates_v2 import MANIFEST, digest
from tools.skillplate_calligraphy import ORIGINAL_HASH
from tools.skillplate_calligraphy import font_chain, render, classify
from tools.build_gacha_skillplates import table

SAMPLES=("太刀攻击【极】","盾【壹】","姬将决河","清风渡海","武魂梦想","无鹿席卷","女杰","车盾【参】","紫草")


def texture(path: Path, suffix: str = "_S"):
    import UnityPy
    textures=[o.read() for o in UnityPy.load(path.read_bytes()).objects if o.type.name=="Texture2D"]
    return next(t.image.convert("RGBA") for t in textures if t.m_Name.endswith(suffix))


def extract_ribbon(scene_path: Path):
    import UnityPy

    objects={o.path_id:o for o in UnityPy.load(scene_path.read_bytes()).objects}
    game=next(o for o in objects.values() if o.type.name=="GameObject" and o.read_typetree()["m_Name"]=="BushoParam_Skill_Back_01")
    components={r["first"]:r["second"]["m_PathID"] for r in game.read_typetree()["m_Component"]}
    renderer=objects[components[23]].read_typetree()
    filter_tree=objects[components[33]].read_typetree()
    material=objects[renderer["m_Materials"][0]["m_PathID"]]
    mat=material.read_typetree()
    env=next(v for k,v in mat["m_SavedProperties"]["m_TexEnvs"] if k["name"]=="_MainTex")
    if env["m_Texture"]["m_FileID"]!=0 or env["m_Scale"]!={"x":1.,"y":1.} or env["m_Offset"]!={"x":0.,"y":0.}:
        raise ValueError("unsupported external/transformed ribbon atlas")
    texobj=objects[env["m_Texture"]["m_PathID"]]
    tex=texobj.read()
    atlas=tex.image.convert("RGBA")
    meshobj=objects[filter_tree["m_Mesh"]["m_PathID"]]
    vertex=meshobj.read_typetree()["m_VertexData"]
    stream=vertex["m_Streams[0]"]
    if vertex["m_VertexCount"]!=4 or vertex["m_CurrentChannels"]!=11 or stream["stride"]!=32:
        raise ValueError("ribbon mesh is not the audited four-vertex P/N/UV layout")
    raw=bytes(vertex["m_DataSize"])
    uv=[struct.unpack_from("<2f",raw,stream["offset"]+i*stream["stride"]+24) for i in range(4)]
    u0,u1=min(u for u,v in uv),max(u for u,v in uv)
    v0,v1=min(v for u,v in uv),max(v for u,v in uv)
    crop=[round(u0*atlas.width),round((1-v1)*atlas.height),round(u1*atlas.width),round((1-v0)*atlas.height)]
    ribbon=atlas.crop(crop)
    if ribbon.size!=(256,64):
        raise ValueError("actual ribbon atlas region is not 256x64")
    proof=dict(scene_sha256=digest(scene_path.read_bytes()),game_object=game.path_id,
        mesh=meshobj.path_id,material=material.path_id,texture=texobj.path_id,texture_name=tex.m_Name,
        atlas_size=list(atlas.size),mesh_uv=uv,crop=crop,pixel_sha256=digest(ribbon.tobytes()))
    return ribbon,proof


def checker(size: tuple[int,int]):
    from PIL import Image,ImageDraw
    image=Image.new("RGBA",size,"#aaa6a3")
    draw=ImageDraw.Draw(image)
    for y in range(0,size[1],8):
        for x in range(0,size[0],8):
            if (x//8+y//8)%2:
                draw.rectangle((x,y,x+7,y+7),fill="#d5d1cd")
    return image


def preview(delivery: Path, previous: Path, existing: Path, scene: Path, out: Path, label_font: Path, tables: Path,
            override_fonts: list[Path] | None = None) -> dict:
    from PIL import Image,ImageDraw,ImageFont

    manifest=json.loads((delivery/MANIFEST).read_text("utf-8"))
    old=json.loads((previous/"gacha-fix-manifest.json").read_text("utf-8"))
    by_name={r["name"]:r for r in manifest["skillplates"]}
    skills,messages=table(tables,"skill"),table(tables,"skillMessage")
    all_names={messages.get(v["name"],{}).get("tw"):(k,v) for k,v in skills.items()}
    lettering_fonts=font_chain(override_fonts)
    old_names={r["name"]:r for r in old["skillplates"]}
    ribbon,proof=extract_ribbon(scene)
    for readonly in (existing,previous,tables,scene.parent,delivery):
        if out.resolve().is_relative_to(readonly.resolve()):
            raise ValueError("preview output must stay outside read-only inputs and delivery")
    out.mkdir(parents=True,exist_ok=True)
    ribbon.save(out/"BushoParam_Skill_Back_01.png")
    (out/"ribbon-extraction.json").write_text(json.dumps(proof,indent=2)+"\n","utf-8")
    width,height=2260,2780
    sheet=Image.new("RGBA",(width,height),"#14161f")
    draw=ImageDraw.Draw(sheet)
    fonts={n:ImageFont.truetype(str(label_font),n) for n in (20,24,28,40)}
    draw.text((48,28),"鬼武者魂 · 技能名牌 v2 / 全透明书法字",font=fonts[40],fill="#f6dfaf")
    chosen=(ImageFont.truetype(str(lettering_fonts[0]),64).getname()[0] if override_fonts else
            manifest["skillplates"][0]["rendering"]["_S"]["font_family"][0])
    draw.text((48,88),f"实际字体：{chosen}  |  4× 超采样  |  原生尺寸 + 2× 像素细节  |  离线审稿，未安装",font=fonts[24],fill="#b7bdc9")
    columns=((285,"原生 _S 256×64"),(590,"_S 放大 2× / 原生双金线缎带"),(1140,"_S 放大 2× / 棋盘格透明检查"),(1690,"独立渲染 _L 512×128"))
    for x,title in columns:
        draw.text((x,140),title,font=fonts[20],fill="#9ca9bd")
    y=188

    def section(title: str):
        nonlocal y
        draw.text((48,y),title,font=fonts[28],fill="#f6dfaf")
        y+=54

    def row(title: str, small, large=None, note: str=""):
        nonlocal y
        draw.text((48,y+12),title,font=fonts[24],fill="#edf0f4")
        if note:
            draw.text((48,y+52),note,font=fonts[20],fill="#9ca9bd")
        background=Image.new("RGBA",(256,64),"#262938")
        background=Image.alpha_composite(background,ribbon)
        combined=Image.alpha_composite(background,small)
        sheet.alpha_composite(combined,(285,y+32))
        sheet.alpha_composite(combined.resize((512,128),Image.Resampling.NEAREST),(590,y))
        transparent=Image.alpha_composite(checker((256,64)),small)
        sheet.alpha_composite(transparent.resize((512,128),Image.Resampling.NEAREST),(1140,y))
        if large is not None:
            base=Image.new("RGBA",(512,128),"#262938")
            base=Image.alpha_composite(base,ribbon.resize((512,128),Image.Resampling.NEAREST))
            sheet.alpha_composite(Image.alpha_composite(base,large),(1690,y))
        y+=156

    section("01 / 2014 Capcom 真原包 · 唯一只读保留")
    original=existing/(ORIGINAL_HASH+".unity3d")
    row("连盾【壹】",texture(original),texture(original,"_L"),"c7d5b600 · 原像素")
    section("02 / 旧兼容图反例 · 黑盒遮挡底板 / 本地测试青蓝框")
    for name in ("清风渡海","武魂梦想","无鹿席卷"):
        row(name,texture(previous/old_names[name]["path"]),note="PR #150 旧黑盒")
    old_girl=existing/Path(old_names["女杰"]["path"]).name
    row("女杰",texture(old_girl),note="旧「本地测试」框")
    section("03 / 新版兼容书法 · 金色阶位 / 粉白特殊技能 · 所有底板来自真实图集")
    samples=[]
    for name in SAMPLES:
        if name in by_name and not override_fonts:
            entry=by_name[name]
            small,large=texture(delivery/entry["path"]),texture(delivery/entry["path"],"_L")
        else:
            ident,skill=all_names[name]
            entry=dict(id=ident,name=name,images=skill["images"],style=classify(skill,name),rendering={},preview_only=True)
            small,entry["rendering"]["_S"]=render(name,(256,64),lettering_fonts,entry["style"]["palette"])
            large,entry["rendering"]["_L"]=render(name,(512,128),lettering_fonts,entry["style"]["palette"])
        row(name,small,large,"玫瑰粉白" if entry["style"]["palette"]=="rose" else "金黄暖橙")
        small.save(out/(entry["images"]+"_S.png"))
        large.save(out/(entry["images"]+"_L.png"))
        samples.append(dict(name=name,images=entry["images"],style=entry["style"],rendering=entry["rendering"],preview_only=entry.get("preview_only",False)))
    draw.text((48,y+4),"透明字图不含底框；棋盘格与缎带只用于此审稿拼图。配色/字体为兼容美术，未宣称复原原画；原 PC 画面待主人审稿与后续批次回归。",font=fonts[20],fill="#9ca9bd")
    path=out/"preview-comparison.png"
    sheet.crop((0,0,width,y+58)).convert("RGB").save(path)
    result=dict(preview=path.name,size=[width,y+58],font=chosen,samples=samples,ribbon=proof)
    (out/"preview-details.json").write_text(json.dumps(result,ensure_ascii=False,indent=2)+"\n","utf-8")
    return dict(preview=str(path),font=chosen,size=[width,y+58])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ("delivery","previous","existing","scene","out","label-font","tables"):
        parser.add_argument("--"+key,type=Path,required=True)
    parser.add_argument("--font",type=Path,action="append",help="quick rerender of all nine review samples using an installed font; does not change delivery")
    args=parser.parse_args()
    print(json.dumps(preview(args.delivery,args.previous,args.existing,args.scene,args.out,args.label_font,args.tables,args.font),ensure_ascii=False))
