"""Rebuild three logged missing reward bundles from existing original pixels.

Key: lossless screenshot. Black soul: explicitly derived purple-soul recolor.
Silver mine: native building atlas UV crop in the original blueprint frame.
Preserves each donor's PC v9 metadata, TypeTrees, variants and preload table.
"""
from __future__ import annotations

import argparse
import colorsys
import hashlib
import json
from pathlib import Path
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.port_building_bundle import read_tree
from tools.port_legacy_media import repack_serialized, pack_pc
from tools.repair_unityweb_lzma import layout
from tools.port_ps3_gigantic_scene import isolated_output
from tools.port_ps3_battle_scene import ptrs

TARGETS = {
    "item04_0200674": "f2c5f3797cab7db4d0c2d3828027fcee",
    "item07_0080001": "738565de306bfe182e5021374c211634",
    "item11_0001601": "11f0354b4bd5c7271806eb1d1010d699",
}


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def asset_hash(name: str) -> str:
    return hashlib.md5(name.encode("utf-16-le")).hexdigest()


def textures(path: Path) -> dict:
    import UnityPy
    return {o.read().m_Name: o.read().image.convert("RGBA")
            for o in UnityPy.load(path.read_bytes()).objects if o.type.name == "Texture2D"}


def extract_silver_mine(path: Path):
    """Derive the exact bitmap rectangle from the original 4-vertex mesh UVs."""
    import UnityPy
    objects = list(UnityPy.load(path.read_bytes()).objects)
    mesh, = [o for o in objects if o.type.name == "Mesh"
             and read_tree(o)[0]["m_Name"] == "building200_674_01_01_1_1"]
    tree = read_tree(mesh)[0]
    vertex = tree["m_VertexData"]
    if vertex["m_VertexCount"] != 4 or vertex["m_Streams[0]"]["stride"] != 48:
        raise ValueError("silver mine is not the verified native sprite mesh")
    values = list(struct.iter_unpack("<12f", bytes(vertex["m_DataSize"])))
    us, vs = [v[6] for v in values], [v[7] for v in values]
    sf = mesh.assets_file
    mesh_filter, = [o for o in sf.objects.values() if o.type.name == "MeshFilter"
                   and read_tree(o)[0]["m_Mesh"] == dict(m_FileID=0, m_PathID=mesh.path_id)]
    go = read_tree(mesh_filter)[0]["m_GameObject"]
    renderer, = [o for o in sf.objects.values() if o.type.name == "MeshRenderer"
                and read_tree(o)[0]["m_GameObject"] == go]
    mat, = read_tree(renderer)[0]["m_Materials"]
    if mat["m_FileID"]:
        raise ValueError("unexpected external silver mine material")
    material = read_tree(sf.objects[mat["m_PathID"]])[0]
    main, = [v for k,v in material["m_SavedProperties"]["m_TexEnvs"] if k["name"] == "_MainTex"]
    ref = main["m_Texture"]
    if ref["m_FileID"]:
        raise ValueError("unexpected external silver mine atlas")
    bitmap = sf.objects[ref["m_PathID"]].read().image.convert("RGBA")
    box = tuple(round(v) for v in (min(us)*bitmap.width, (1-max(vs))*bitmap.height,
                                  max(us)*bitmap.width, (1-min(vs))*bitmap.height))
    image = bitmap.crop(box)
    if image.getbbox() is None:
        raise ValueError("silver mine UV crop is empty")
    return image, dict(mesh=tree["m_Name"], mesh_path_id=mesh.path_id,
                       mesh_sha256=sha(mesh.get_raw_data()), atlas_size=list(bitmap.size), uv_crop=list(box),
                       source_pixel_sha256=sha(image.tobytes()))


def dark_soul(image, framed: bool = False):
    """Retain original alpha/shape/highlights; recolor only the purple soul."""
    image = image.copy()
    box = (28, 48, 94, 114) if framed else (0, 0, image.width, image.height)
    pixels = image.load()
    for y in range(box[1], min(box[3], image.height)):
        for x in range(box[0], min(box[2], image.width)):
            r,g,b,a = pixels[x,y]
            h,s,v = colorsys.rgb_to_hsv(r/255, g/255, b/255)
            if .64 <= h <= .96 and s > .18:
                value = .30*v + .42*(v**8)
                rgb = colorsys.hsv_to_rgb(.752, s*.40, value)
                pixels[x,y] = (*[round(c*255) for c in rgb],a)
    return image


def framed_icon(frame, icon):
    """Preserve every gold frame pixel; replace only its 64px picture inset."""
    from PIL import Image
    if frame.size != (128,256):
        raise ValueError("expected original 128x256 item _91 frame")
    result = frame.copy()
    # Clear the previous item using the original empty parchment above it.
    inset = frame.crop((30,48,94,70)).resize((64,64),Image.Resampling.BICUBIC)
    inset.alpha_composite(icon.resize((64,64), Image.Resampling.LANCZOS))
    result.paste(inset,(30,48))
    return result


def pack_icons(template: Path, template_name: str, logical: str, images: dict) -> tuple[bytes, dict]:
    import UnityPy
    from PIL import Image
    raw = template.read_bytes()
    objects = list(UnityPy.load(raw).objects)
    index, = [o for o in objects if o.type.name == "AssetBundle"]
    header = raw[:layout(raw)[0]]
    serialized = index.assets_file.reader.bytes
    if any(o.type.name not in {"AssetBundle","Texture2D"} for o in objects):
        raise ValueError("native item template contains unexpected objects")
    changes, names, expected = {}, {}, {}
    for obj in objects:
        if obj.type.name != "Texture2D":
            continue
        tree = read_tree(obj)[0]
        old = tree["m_Name"]
        if not old.startswith(template_name + "_"):
            raise ValueError("native item template prefix differs")
        suffix = old[len(template_name):]
        name = logical + suffix
        image = images[suffix].convert("RGBA")
        pixels = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
        tree.update(m_Name=name, m_Width=image.width, m_Height=image.height, m_TextureFormat=4,
                    m_MipMap=False, m_CompleteImageSize=len(pixels), **{"image data":pixels})
        changes[obj.path_id] = obj.save_typetree(tree)
        names[old] = name
        expected[name] = dict(path_id=obj.path_id, size=list(image.size), pixel_sha256=sha(image.tobytes()))
    tree = read_tree(index)[0]
    if {n for n,_ in tree["m_Container"]} != set(names):
        raise ValueError("native item exports differ from texture names")
    tree["m_Container"] = [(names[n],row) for n,row in tree["m_Container"]]
    changes[index.path_id] = index.save_typetree(tree)
    node = repack_serialized(serialized,index.assets_file,changes)
    data = pack_pc(header,"CustomAssetBundle-"+hashlib.md5(node).hexdigest(),node)
    return data, dict(logical_name=logical, request_hash=asset_hash(logical), sha256=sha(data),
                      template_name=template_name, template_sha256=sha(raw), textures=expected,
                      native_metadata_preserved=True, engine_verified=False)


def verify_icon(path: Path, proof: dict) -> dict:
    import UnityPy
    if sha(path.read_bytes()) != proof["sha256"] or path.stem != TARGETS[proof["logical_name"]] or path.stem != asset_hash(proof["logical_name"]):
        raise ValueError("item request hash or bundle checksum differs")
    objects = list(UnityPy.load(path.read_bytes()).objects)
    index, = [o for o in objects if o.type.name == "AssetBundle"]
    sf = index.assets_file
    if (sf.header.version != 9 or sf.header.endian != "<" or int(sf.target_platform) != 7
            or any(o.type.name not in {"AssetBundle","Texture2D"} for o in objects)):
        raise ValueError("item is not a native PC v9 texture-only package")
    result = {}
    for obj in objects:
        tree = read_tree(obj)[0]
        for ref in ptrs(tree):
            if ref["m_FileID"] or ref["m_PathID"] and ref["m_PathID"] not in sf.objects:
                raise ValueError("item has dangling PPtr")
        if obj.type.name != "Texture2D":
            continue
        image = obj.read().image.convert("RGBA")
        if (tree["m_TextureFormat"] != 4 or tree["m_MipMap"]
                or tree["m_CompleteImageSize"] != image.width*image.height*4
                or len(tree["image data"]) != image.width*image.height*4 or image.getbbox() is None):
            raise ValueError("item texture is not nonempty lossless RGBA32")
        result[tree["m_Name"]] = dict(path_id=obj.path_id,size=list(image.size),pixel_sha256=sha(image.tobytes()))
    if result != proof["textures"]:
        raise ValueError("item pixels/names/flip differ")
    bundle = read_tree(index)[0]
    if {n:row["asset"]["m_PathID"] for n,row in bundle["m_Container"]} != {n:r["path_id"] for n,r in result.items()}:
        raise ValueError("item container names differ")
    for _,row in bundle["m_Container"]:
        refs=bundle["m_PreloadTable"][row["preloadIndex"]:row["preloadIndex"]+row["preloadSize"]]
        if row["asset"] not in refs:
            raise ValueError("item preload does not include its export")
    return dict(textures=len(result),request_hash=path.stem,exports=sorted(result),pixel_exact=True,dangling_pptrs=0)


def log_evidence(logs: list[Path]) -> dict:
    evidence={}
    for path in logs:
        for line_no,line in enumerate(path.read_text("utf8",errors="replace").splitlines(),1):
            for logical, digest in TARGETS.items():
                if f"/assets/item/{digest}.unity3d" in line and "Failed downloading" in line:
                    evidence.setdefault(logical,dict(file=path.name,line=line_no,request=f"assets/item/{digest}.unity3d"))
    if set(evidence) != set(TARGETS):
        raise ValueError("supplied logs do not prove all three missing item URLs")
    return evidence


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="command",required=True)
    build=sub.add_parser("build")
    for name in ("bundles","tables","key-png","out"):
        build.add_argument("--"+name,type=Path,required=True)
    build.add_argument("--failed-log",type=Path,action="append",required=True)
    check=sub.add_parser("verify")
    check.add_argument("--directory",type=Path,required=True)
    args=parser.parse_args()
    if args.command=="verify":
        report=json.loads((args.directory/"manifest.json").read_bytes())
        for logical,proof in report["bundles"].items():
            verify_icon(args.directory/(TARGETS[logical]+".unity3d"),proof)
    else:
        isolated_output(args.out,[args.bundles,args.tables,args.key_png,*args.failed_log])
        evidence=log_evidence(args.failed_log)
        for logical in TARGETS:
            table=json.loads((args.tables/(logical[:6]+".json")).read_bytes())[logical[:6]]
            if table[logical]["iconName"] != logical:
                raise ValueError("table iconName differs from logged logical request")
        from PIL import Image
        with Image.open(args.key_png) as raw:
            key=raw.convert("RGBA")
        if args.key_png.stem!="item07_0080001_01" or key.size!=(64,64):
            raise ValueError("exact original 64x64 key screenshot required")
        mine,mine_proof=extract_silver_mine(args.bundles/"building"/(asset_hash("building00001")+".unity3d"))
        args.out.mkdir(parents=True)
        report=dict(schema="gigantic-reward-icons-v1",runtime_modified=False,bundles={},log_evidence=evidence,
                    key_source_sha256=sha(args.key_png.read_bytes()),silver_mine=mine_proof,
                    sources={"key":"original_screenshot_lossless","soul":"compat_recolor_original_purple_soul",
                             "mine":"original_building_UV_crop_in_original_blueprint_frame"})
        for logical,donor in (("item04_0200674","item04_0200002"),("item07_0080001","item07_0010001"),
                              ("item11_0001601","item11_0001101")):
            template=args.bundles/"item"/(asset_hash(donor)+".unity3d")
            originals=textures(template)
            images={}
            for name,image in originals.items():
                suffix=name[len(donor):]
                if logical.startswith("item11"):
                    images[suffix]=dark_soul(image,suffix=="_91")
                elif suffix=="_91":
                    images[suffix]=framed_icon(image,key if logical.startswith("item07") else mine)
                else:
                    images[suffix]=(key.copy() if logical.startswith("item07") else mine.resize(image.size,Image.Resampling.LANCZOS))
            blob,proof=pack_icons(template,donor,logical,images)
            target=args.out/(TARGETS[logical]+".unity3d")
            target.write_bytes(blob)
            proof["verification"]=verify_icon(target,proof)
            report["bundles"][logical]=proof
            images["_01"].save(args.out/(logical+".png"))
            images["_91"].save(args.out/(logical+"_91.png"))
        (args.out/"manifest.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n",encoding="utf8")
    print(json.dumps({n:p["verification"] for n,p in report["bundles"].items()},ensure_ascii=False))


if __name__=="__main__":
    main()
