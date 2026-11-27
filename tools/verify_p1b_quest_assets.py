"""Independent, read-only PS3/PC quest and title-SE audit.

Does not import the builder or its conversion/color/shader/schema functions.
Only the shared bounded TypeTree reader is reused. --verify also fingerprints
all explicit source inputs; structural validation is not PC runtime acceptance.
"""
from __future__ import annotations

import argparse
from array import array
from collections import Counter, deque
from ctypes import c_uint32
import hashlib
import io
import json
import math
from pathlib import Path
import struct
import subprocess
import sys
import wave

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

QUEST = "4313f662f5b84d1790d4e7f1836b45ad.unity3d"
SE = "8374ee1fba90f54f800a690c5dfa1976.unity3d"
BAD_LABELS = {"Color", "Vector2", "Vector3", "Rect"}
RSX = (b"sce_vp_rsx", b"sce_fp_rsx", b"!!rsx", b"sce_fp", b"sce_vp")


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tree(obj) -> dict:
    from UnityPy.helpers.TypeTreeHelper import read_value
    obj.reset()
    result = read_value(obj.get_typetree_nodes(), obj, c_uint32(0))
    tail = obj.get_raw_data()[obj.Position-obj.byte_start:]
    if tail and not (obj.type.name == "Mesh" and tail == b"\0"*8):
        raise ValueError(f"unconsumed object #{obj.path_id}: {len(tail)}")
    return result


def files(path: Path, platform: int) -> dict:
    import UnityPy
    bundle, = UnityPy.load(path.read_bytes()).files.values()
    result = {}
    for sf in bundle.files.values():
        if sf.target_platform != platform or sf.header.endian != (">" if platform == 10 else "<") or sf.header.version != 9:
            raise ValueError("platform/endian/version mismatch: " + sf.name)
        result[sf.name.casefold()] = sf
    return result


def references(value: object):
    if isinstance(value, dict):
        if set(value) == {"m_FileID", "m_PathID"}:
            yield value
        else:
            for child in value.values():
                yield from references(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            yield from references(child)


def colors(value: object, path: str = "") -> dict[str, int]:
    result = {}
    if isinstance(value, dict):
        if set(value) == {"rgba"}:
            result[path] = value["rgba"]
        else:
            for k,v in value.items():
                result.update(colors(v, path+"/"+k))
    elif isinstance(value, (tuple, list)):
        for i,v in enumerate(value):
            result.update(colors(v, path+"/"+str(i)))
    return result


def asset_index(sf) -> dict:
    obj, = [o for o in sf.objects.values() if o.type.name == "AssetBundle"]
    return tree(obj)


def resolved(owner, ref: dict, owners: dict):
    fid, pid = ref["m_FileID"], ref["m_PathID"]
    if not pid:
        return None
    name = owner.externals[fid-1].path.casefold() if fid else owner.name.casefold()
    if name in ("library/unity default resources", "unity default resources"):
        return "builtin", pid
    if name not in owners or pid not in owners[name].objects:
        raise ValueError(f"unresolved reference {name} #{pid} from {owner.name}")
    obj = owners[name].objects[pid]
    val = tree(obj) if obj.type.name != "MonoBehaviour" else {}
    # External scripts are equivalent by class identity, never by fragile IDs.
    if obj.type.name == "MonoScript":
        return (obj.type.name, val["m_AssemblyName"], val["m_Namespace"], val["m_ClassName"])
    return obj.type.name, val.get("m_Name", ""), pid if not fid else "external"


def transition(main, baseline, original) -> dict:
    entry, = [e for n,e in asset_index(main)["m_Container"] if n == "eff1_100006_01"]
    old_entry, = [e for n,e in asset_index(baseline)["m_Container"] if n == "eff1_100006_01"]
    if entry["asset"] != old_entry["asset"] or entry["asset"] != {"m_FileID": 0, "m_PathID": 143}:
        raise ValueError("#139 transition root changed")
    current_index, old_index = asset_index(main), asset_index(baseline)
    block = current_index["m_PreloadTable"][entry["preloadIndex"]:entry["preloadIndex"]+entry["preloadSize"]]
    old_block = old_index["m_PreloadTable"][old_entry["preloadIndex"]:old_entry["preloadIndex"]+old_entry["preloadSize"]]
    if block != old_block:
        raise ValueError("#139 transition preload changed")
    # Follow all local edges as well as the source preload. Compare real object
    # bytes to the pinned, independently built #139 artifact, not a new build.
    ids = {p["m_PathID"] for p in old_block if not p["m_FileID"] and p["m_PathID"]}
    pending = deque(ids | {143})
    visited = set()
    while pending:
        pid = pending.popleft()
        if pid in visited:
            continue
        visited.add(pid)
        before, after = baseline.objects[pid], main.objects[pid]
        if before.class_id != after.class_id or before.get_raw_data() != after.get_raw_data():
            raise ValueError(f"#139 transition object changed: {pid} {before.type.name}")
        for ref in references(tree(after)):
            if not ref["m_FileID"] and ref["m_PathID"]:
                pending.append(ref["m_PathID"])
    names = {tree(main.objects[p]).get("m_Name") for p in visited if main.objects[p].type.name == "GameObject"}
    if not {"f_bg01", "f_bg02"} <= names:
        raise ValueError("transition backgrounds missing")
    clip = tree(main.objects[75])
    source_clip = tree(original.objects[75])
    if clip != source_clip:
        raise ValueError("original transition animation curves changed")
    scale = clip["m_ScaleCurves"]
    paths = {c["path"] for c in scale}
    if not any("f_bg01" in p for p in paths) or not any("f_bg02" in p for p in paths):
        raise ValueError("transition background scale curves missing")
    nonzero = sum(any(abs(v) > 0 for v in k["value"].values()) for c in scale for k in c["curve"]["m_Curve"])
    moving = sum(len({tuple(k["value"].values()) for k in c["curve"]["m_Curve"]}) > 1 for c in scale)
    if not nonzero or not moving:
        raise ValueError("transition has zero/static scale curves")
    return dict(root_path_id=143, clip_path_id=75, preserved_objects=len(visited),
                backgrounds=["f_bg01", "f_bg02"], nonzero_scale_keys=nonzero, changing_scale_curves=moving,
                original_curves_equal=True, baseline_raw_bytes_equal=True)


def quest_audit(output: Path, inputs: dict) -> dict:
    original, = files(Path(inputs["ps3_quest"]["path"]), 10).values()
    rebuilt = files(output / "scene" / QUEST, 7)
    main, = [f for f in rebuilt.values() if any(o.type.name == "AssetBundle" for o in f.objects.values())]
    baseline, = files(Path(inputs["baseline"]["path"]), 7).values()
    if set(original.objects) != set(main.objects) or len(main.objects) != 798:
        raise ValueError("798 original object identities not preserved")
    if any(main.objects[p].class_id != o.class_id for p,o in original.objects.items()):
        raise ValueError("object class changed")
    ps3_dir = Path(inputs["ps3_quest"]["path"]).parent
    sources = {original.name.casefold(): original}
    for key in ("7536912f38fca927a22a16bdbefcdc07", "fb01ce789263f841e681f582cb313dff",
                "cf0be0e7a5a33ecb2dad5c7ee625bb1f", "801689503012efa6d492ec49dfca6918"):
        sources.update(files(ps3_dir / (key+".unity3d"), 10))
    targets = dict(rebuilt)
    targets.update(files(Path(inputs["pc_global"]["path"]), 7))
    before, after = asset_index(original), asset_index(main)
    if len(before["m_Container"]) != 152 or len(after["m_Container"]) != 152:
        raise ValueError("152 ordered container rows required")
    if len(before["m_PreloadTable"]) != len(after["m_PreloadTable"]):
        raise ValueError("preload table truncated")
    for (name, ent), (name_after, ent_after) in zip(before["m_Container"], after["m_Container"]):
        if name != name_after or (ent["preloadIndex"],ent["preloadSize"]) != (ent_after["preloadIndex"],ent_after["preloadSize"]):
            raise ValueError("container row/preload changed: " + name)
        if resolved(original, ent["asset"], sources) != resolved(main, ent_after["asset"], targets):
            raise ValueError("container target changed: " + name)
    for a,b in zip(before["m_PreloadTable"],after["m_PreloadTable"]):
        if resolved(original,a,sources) != resolved(main,b,targets):
            raise ValueError("preload target changed")
    particle_rows, rgba_fields, differences = [], 0, 0
    for pid,obj in original.objects.items():
        if obj.type.name != "ParticleSystem":
            continue
        a,b = colors(tree(obj)), colors(tree(main.objects[pid]))
        if set(a) != set(b) or not a:
            raise ValueError("particle color fields missing")
        # Compare actual four byte lanes: source is big-endian; PC little.
        count = sum(sum(x != y for x,y in zip(a[p].to_bytes(4,"big"), b[p].to_bytes(4,"little"))) for p in a)
        differences += count
        rgba_fields += len(a)
        particle_rows.append(dict(path_id=pid, packed_fields=len(a), channel_differences=count))
    if len(particle_rows) != 15 or differences:
        raise ValueError(f"particle RGBA channel differences: {differences}")
    managed, shaders, textures, ref_count = 0, [], 0, 0
    for sf in rebuilt.values():
        if list(sf.objects) != sorted(sf.objects):
            raise ValueError("PC path ID order is not sorted")
        for token in RSX:
            if token in bytes(sf.reader.bytes).lower():
                raise ValueError("RSX residual in serialized file: " + sf.name)
        for obj in sf.objects.values():
            nodes = obj.get_typetree_nodes()
            val = tree(obj)
            if obj.type.name == "MonoBehaviour":
                managed += 1
                bad = [(n.m_Name,n.m_Type) for n in nodes if n.m_Type in BAD_LABELS]
                if bad:
                    raise ValueError(f"non-native PC managed tags #{obj.path_id}: {bad}")
            if obj.type.name == "Shader":
                shaders.append(val["m_Name"])
            for ref in references(val):
                resolved(sf,ref,targets)
                ref_count += bool(ref["m_PathID"])
    # Exact source pixel comparison of all 23 original textures.
    for pid,obj in original.objects.items():
        if obj.type.name == "Texture2D":
            a,b = obj.read().image.convert("RGBA"), main.objects[pid].read().image.convert("RGBA")
            if a.size != b.size or a.tobytes() != b.tobytes():
                raise ValueError(f"texture pixels differ #{pid}")
            textures += 1
    trans = transition(main,baseline,original)
    return dict(container_rows=152, unique_container_names=len({n for n,_ in before["m_Container"]}),
                main_objects=798, textures_equal=textures, particles=len(particle_rows),
                packed_rgba_fields=rgba_fields, particle_channel_differences=differences,
                particle_details=particle_rows, mono_behaviours=managed, non_native_managed_tags=0,
                rsx_residuals=0, embedded_shaders=shaders, checked_references=ref_count,
                embedded_files=len(rebuilt), transition=trans)


def decode(ffmpeg: Path, payload: bytes) -> tuple[bytes,int,int]:
    run = subprocess.run([str(ffmpeg), "-hide_banner", "-loglevel", "error", "-nostdin", "-i", "pipe:0",
                          "-map", "0:a:0", "-c:a", "pcm_s16le", "-f", "wav", "pipe:1"],
                         input=payload, capture_output=True, timeout=60, check=True)
    with wave.open(io.BytesIO(run.stdout)) as audio:
        if audio.getsampwidth() != 2:
            raise ValueError("expected signed PCM16")
        return audio.readframes(audio.getnframes()),audio.getframerate(),audio.getnchannels()


def ogg_granule(data: bytes) -> int:
    pos, serial, seq, eos, granule = 0, None, 0, False, 0
    while pos < len(data):
        if data[pos:pos+5] != b"OggS\0" or len(data)-pos < 27 or eos:
            raise ValueError("invalid Ogg stream")
        number, page_seq = struct.unpack_from("<II",data,pos+14)
        if serial is not None and number != serial or page_seq != seq:
            raise ValueError("Ogg serial/sequence mismatch")
        serial, seq = number, seq+1
        size = data[pos+26]
        end = pos+27+size
        if end > len(data):
            raise ValueError("truncated Ogg header")
        end += sum(data[pos+27:end])
        if end > len(data):
            raise ValueError("truncated Ogg payload")
        page = bytearray(data[pos:end])
        stored = struct.unpack_from("<I",page,22)[0]
        page[22:26] = bytes(4)
        crc = 0
        for b in page:
            crc ^= b << 24
            for _ in range(8):
                crc = ((crc << 1) ^ (0x04c11db7 if crc & 0x80000000 else 0)) & 0xffffffff
        if crc != stored:
            raise ValueError("Ogg CRC mismatch")
        current = struct.unpack_from("<q",data,pos+6)[0]
        if current >= 0:
            if current < granule:
                raise ValueError("Ogg samples moved backwards")
            granule = current
        if seq == 1 and (not data[pos+5] & 2 or data[pos+27+size:pos+34+size] != b"\x01vorbis"):
            raise ValueError("Vorbis identification header missing")
        eos = bool(data[pos+5] & 4)
        pos = end
    if not eos or granule <= 0:
        raise ValueError("incomplete Ogg")
    return granule


def se_audit(output: Path, inputs: dict, ffmpeg: Path) -> dict:
    before, = files(Path(inputs["pc_se"]["path"]),7).values()
    after, = files(output / "se" / SE,7).values()
    ab, = [o for o in before.objects.values() if o.type.name == "AssetBundle"]
    for pid,obj in before.objects.items():
        if pid != ab.path_id and (pid not in after.objects or obj.get_raw_data() != after.objects[pid].get_raw_data()):
            raise ValueError(f"original SE object overwritten #{pid}")
    a,b = asset_index(before),asset_index(after)
    for k in a:
        if k not in ("m_PreloadTable", "m_Container") and a[k] != b[k]:
            raise ValueError("SE index metadata changed: "+k)
    exists = any(n.casefold() == "title_l1_s" for n,_ in a["m_Container"])
    if exists:
        if (output / "se" / SE).read_bytes() != Path(inputs["pc_se"]["path"]).read_bytes():
            raise ValueError("existing title must preserve the whole SE archive")
        appended = 0
    else:
        if b["m_Container"][:-1] != a["m_Container"] or b["m_PreloadTable"][:-1] != a["m_PreloadTable"]:
            raise ValueError("original SE index/preload changed")
        added = set(after.objects)-set(before.objects)
        if len(added) != 1 or len(after.objects) != len(before.objects)+1:
            raise ValueError("SE must append exactly one object")
        appended = 1
        if b["m_Container"][-1][0] != "title_l1_s" or b["m_Container"][-1][1]["asset"]["m_PathID"] != next(iter(added)):
            raise ValueError("title lookup missing")
    standalone, = files(output / "title/title_L1_s.unity3d",7).values()
    obj, = [o for o in standalone.objects.values() if o.type.name == "AudioClip"]
    clip = tree(obj)
    if obj.type.name != "AudioClip" or clip["m_Name"] != "title_L1_s" or (clip["m_Format"],clip["m_Type"]) != (2,14):
        raise ValueError("invalid PC title AudioClip")
    single_index = asset_index(standalone)
    if len(standalone.objects) != 2 or len(single_index["m_Container"]) != 1 or single_index["m_Container"][0][0] != "title_l1_s":
        raise ValueError("standalone title lookup invalid")
    payload = bytes(clip["m_AudioData"])
    if payload != (output / "title_L1_s.ogg").read_bytes():
        raise ValueError("standalone Ogg differs")
    count = ogg_granule(payload)
    source, = [o for f in files(Path(inputs["ps3_title"]["path"]),10).values()
               for o in f.objects.values() if o.type.name == "AudioClip"]
    if tree(source)["m_Name"] != "title_L1_s":
        raise ValueError("wrong original title clip")
    old,rate,channels = decode(ffmpeg,bytes(tree(source)["m_AudioData"]))
    new,r,c = decode(ffmpeg,payload)
    if (rate,channels) != (r,c) or len(old) != count*channels*2 or len(new) < len(old) or len(new)-len(old) > 2048*channels*2:
        raise ValueError("PCM rate/channels/sample count changed")
    x,y = array("h",old),array("h",new[:len(old)])
    if sys.byteorder != "little":
        x.byteswap(); y.byteswap()
    energy = sum(v*v for v in x)
    error = sum((a-b)**2 for a,b in zip(x,y))
    snr = 10*math.log10(energy/max(1,error)) if energy else 0
    if snr < 24:
        raise ValueError("silent or damaged title PCM")
    clips = sum(o.type.name == "AudioClip" for o in before.objects.values())
    return dict(original_clips_preserved=clips, original_objects_byte_equal=len(before.objects)-1,
                appended_clips=appended, existing_pc_title_preserved=exists,
                rescued_standalone_clips=1, ogg_crc_valid=True, sample_rate=rate, channels=channels,
                samples=count, source_pcm_sha256=digest(old), decoded_snr_db=round(snr,3),
                source_audio_bytes=len(tree(source)["m_AudioData"]))


def verify(output: Path, ffmpeg: Path) -> dict:
    data = json.loads((output / "manifest.json").read_bytes())
    if data["schema"] != "p1b-quest-full-v1":
        raise ValueError("unsupported manifest")
    expected = {"scene/"+QUEST, "se/"+SE, "title_L1_s.ogg", "title/title_L1_s.unity3d"}
    if {r["file"] for r in data["files"]} != expected or len(data["files"]) != 4:
        raise ValueError("exact delivery inventory required")
    for row in data["files"]:
        path = output / row["file"]
        if path.stat().st_size != row["bytes"] or digest(path.read_bytes()) != row["sha256"]:
            raise ValueError("delivery fingerprint mismatch: "+row["file"])
    for name,row in data["inputs"].items():
        path = Path(row["path"])
        if any(p.name.casefold() == "onisoul-local" for p in (path.resolve(),*path.resolve().parents)):
            raise ValueError("runtime input forbidden")
        if path.stat().st_size != row["bytes"] or digest(path.read_bytes()) != row["sha256"]:
            raise ValueError("source fingerprint mismatch: "+name)
    return dict(manifest_sha256=digest((output / "manifest.json").read_bytes()),
                quest=quest_audit(output,data["inputs"]), title=se_audit(output,data["inputs"],ffmpeg),
                runtime_verified=False, issues=[])


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--verify", type=Path, required=True)
    p.add_argument("--ffmpeg", type=Path, required=True)
    a = p.parse_args()
    print(json.dumps(verify(a.verify,a.ffmpeg),indent=2))


if __name__ == "__main__":
    main()
