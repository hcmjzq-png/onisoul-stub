"""Independent offline readback report for scene, atlases, native planes and items."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.build_gigantic_compat_media import TARGETS, verify_media
from tools.build_gigantic_reward_icons import TARGETS as ITEMS, verify_icon
from tools.gigantic_visual_art import display_names_from_table,menu_preview
from tools.port_building_bundle import read_tree
from tools.port_ps3_gigantic_scene import KEY, isolated_output, verify
from tools.port_ps3_quest_scene import load, sha


def verify_battle_nameplate(image) -> dict:
    """Read decoded pixels: fixed name slot visible, animated portrait empty."""
    if image.mode != "RGBA" or image.size != (1024, 1024):
        raise ValueError("battle nameplate must be 1024x1024 RGBA")
    alpha = image.getchannel("A")
    box = alpha.getbbox()
    if box is None or not (0 <= box[0] < box[2] <= 512 and 0 <= box[1] < box[3] <= 128):
        raise ValueError("battle nameplate must occupy only the fixed 512x128 slot")
    for region in ((0, 128, 1024, 1024), (512, 0, 1024, 1024), (0, 302, 1024, 1022)):
        pixels = image.crop(region)
        if pixels.getchannel("A").getextrema()[1] != 0 or any(pixels.tobytes()):
            raise ValueError("battle nameplate unused/portrait region must be transparent RGBA zero")
    return dict(size=list(image.size), slot=[0, 0, 512, 128], bounds=list(box),
                outside_alpha_max=0, outside_rgba_zero=True)


def audit(spec: dict) -> dict:
    s={k:Path(v) for k,v in spec.items()}
    scene_proof=json.loads((s["scene_dir"]/"manifest.json").read_bytes())
    scene=verify(s["scene_dir"]/(KEY+".unity3d"),scene_proof,s["pc_global"],s["pc_app"],
                 s["pc_builtins"],s["ps3_scene_dir"]/(KEY+".unity3d"),s["pc_default_resources"])
    donor,=load(s["pc_template"],7).files.values()
    native_transform=read_tree(donor.objects[4684])[0]
    media={}
    names=display_names_from_table(s["monster_message"])
    for directory in ("media_dir","empty_dir"):
        proof=json.loads((s[directory]/"manifest.json").read_bytes())
        if proof["schema"]!="gigantic-native-media-v3" or proof["font"]["sha256"]!=sha(s["title_font"].read_bytes()):
            raise ValueError("official-art revision or selected title font differs")
        expected=set(TARGETS.values()) if directory=="media_dir" else {v for (mode,_),v in TARGETS.items() if mode=="battle"}
        if set(proof["bundles"])!=expected:
            raise ValueError("audit media delivery inventory differs")
        checks={}
        for rel,record in proof["bundles"].items():
            if record["lettering"]["text"]!=names[record["boss"]]:
                raise ValueError("nameplate spelling differs from actual monsterMessage")
            if record["origin"]!="capcom_original_render_owner_supplied" or record["composition"]["blurred_picture_extension"]:
                raise ValueError("official render must not use a blurred-picture extension")
            if record["backdrop_mode"]!=("native_plane" if directory=="media_dir" else "empty_root"):
                raise ValueError("audit native/fallback mode differs")
            path=s[directory]/rel
            checks[rel]=verify_media(path,record,s["pc_builtins"])
            if record["mode"]=="battle":
                sf,=load(path,7).files.values()
                checks[rel]["nameplate"]=verify_battle_nameplate(sf.objects[10].read().image.convert("RGBA"))
            if record["mode"]=="battle" and record["backdrop_mode"]=="native_plane":
                sf,=load(path,7).files.values()
                if sf.objects[6].get_raw_data()!=donor.objects[70].get_raw_data():
                    raise ValueError("Plane001 bytes differ from actual vsBattleAssets donor")
                transform=read_tree(sf.objects[3])[0]
                for key in ("m_LocalPosition","m_LocalRotation","m_LocalScale"):
                    if transform[key]!=native_transform[key]:
                        raise ValueError("Plane001 transform differs from actual donor")
                checks[rel]["native_mesh_transform_donor_exact"]=True
            if directory=="media_dir":
                from PIL import Image
                sf,=load(path,7).files.values()
                preview=s[directory]/f"clean-{record['mode']}-{record['boss']:03}.png"
                actual=Image.open(preview).convert("RGBA")
                expected=(menu_preview(sf.objects[2].read().image.convert("RGBA")) if record["mode"]=="menu"
                          else sf.objects[8].read().image.convert("RGBA"))
                if actual.size!=(1280,720) or actual.tobytes()!=expected.tobytes():
                    raise ValueError("clean preview contains extra overlays or differs from bundle pixels")
                checks[rel]["clean_preview_pixel_exact"]=True
                checks[rel]["source_sha256"]=record["painting"]["sha256"]
            source=s[f"painting_{record['boss']:03}"]
            if sha(source.read_bytes())!=record["painting"]["sha256"]:
                raise ValueError("approved painting input changed")
        media[directory]=checks
    icons_proof=json.loads((s["icons_dir"]/"manifest.json").read_bytes())
    icons={logical:verify_icon(s["icons_dir"]/(digest+".unity3d"),icons_proof["bundles"][logical])
           for logical,digest in ITEMS.items()}
    return dict(schema="gigantic-visual-upgrade-audit-v1",scene=scene,media=media,icons=icons,
                runtime_modified=False,client_verified=False,
                remaining="owner single-variable native_plane enter/exit vsBattle acceptance after merge")


def main() -> None:
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec",type=Path,required=True,help="private explicit read-only inputs/delivery paths JSON")
    parser.add_argument("--out",type=Path,required=True)
    args=parser.parse_args()
    spec=json.loads(args.spec.read_bytes())
    isolated_output(args.out,[args.spec,*[Path(p) for k,p in spec.items() if k != "audit_report"]])
    result=audit(spec)
    with args.out.open("x",encoding="utf8") as output:
        output.write(json.dumps(result,ensure_ascii=False,indent=2)+"\n")
    print(json.dumps(dict(scene_objects=result["scene"]["objects"],media_bundles=sum(len(v) for v in result["media"].values()),item_bundles=3,
                         local_battle_shaders=0,dangling_pptrs=0,client_verified=False)))


if __name__=="__main__":
    main()
