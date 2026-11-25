"""Build an empty giant-background prefab accepted by the original loader.

No artwork restoration: preserve template objects but detach the root children.
The original battle actors, skill process and settlement remain untouched.
"""
import argparse
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from tools.port_legacy_media import unpack_pc, repack_serialized, pack_pc


def build(source: Path, expected: str) -> tuple[bytes, dict]:
    import UnityPy
    raw=source.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=expected:
        raise ValueError("giant background template checksum differs")
    env=UnityPy.load(raw)
    objects={o.path_id:o for o in env.objects}
    bundle=next(o for o in env.objects if o.type.name=="AssetBundle")
    index=bundle.read_typetree()
    entry=next(entry for _,entry in index["m_Container"]
               if entry["asset"]["m_FileID"]==0 and objects[entry["asset"]["m_PathID"]].type.name=="GameObject")
    root=objects[entry["asset"]["m_PathID"]]
    tree=root.read_typetree()
    transform,= [c for c in tree["m_Component"] if c["first"]==4]
    tree.update(m_Name="eff_GiganticRaidBoss_001_01",m_Component=[transform],m_IsActive=True)
    node=objects[transform["second"]["m_PathID"]]
    transform_tree=node.read_typetree()
    transform_tree["m_Children"]=[]
    index["m_Container"]=[("eff_giganticraidboss_001_01",entry)]
    header,_,serialized=unpack_pc(raw)
    patches={root.path_id:root.save_typetree(tree),node.path_id:node.save_typetree(transform_tree),
             bundle.path_id:bundle.save_typetree(index)}
    changed=repack_serialized(serialized,root.assets_file,patches)
    result=pack_pc(header,"CustomAssetBundle-"+hashlib.md5(changed).hexdigest(),changed)
    check=UnityPy.load(result)
    checked={o.path_id:o for o in check.objects}
    assert checked[root.path_id].read_typetree()==tree
    assert checked[node.path_id].read_typetree()["m_Children"]==[]
    return result,dict(compatibility_only=True,restored_original=False,art="empty backdrop; native battle actors unchanged",
        source_sha256=expected,sha256=hashlib.sha256(result).hexdigest(),name=tree["m_Name"])


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",type=Path,required=True)
    parser.add_argument("--source-sha256",required=True)
    parser.add_argument("--output",type=Path,required=True)
    args=parser.parse_args()
    blob,proof=build(args.source,args.source_sha256)
    with args.output.open("xb")as f:f.write(blob)
    args.output.with_suffix(".manifest.json").write_text(json.dumps(proof,indent=2)+"\n",encoding="utf8")
    print("Verified empty COMPAT giant background; original art remains missing")
