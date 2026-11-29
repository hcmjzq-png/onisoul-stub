"""Surgical v9 updates using the existing legacy container/metadata serializers."""
from __future__ import annotations

import hashlib
from PIL import Image
from app.assets.card_bundle import NATIVE_PROFILE, exports, read_bundle, rgba_tree, texture_image
from app.assets.legacy_pc import header_info, pack, rebuild_v9_objects, repack_serialized, request_file
from tools.optimize_pc_media import clone, schema_signature, tree_equal
from tools.card_facelift.specs import SIZES

def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def texture_profile(tree: dict) -> dict:
    return {key: clone(tree[key]) for key in NATIVE_PROFILE}


def replace_cards(blob: bytes, logical: str, images: dict[str, Image.Image]) -> tuple[bytes, dict]:
    if not images or not set(images) <= {"_1_02", "_1_03"}:
        raise ValueError("only card textures may be changed")
    header, archive, raw, sf, objects, index_obj = read_bundle(blob)
    original_objects = dict(objects)
    baseline = {pid: (o.get_raw_data(), schema_signature(o), o.type.name) for pid, o in objects.items()}
    index = clone(index_obj.read_typetree())
    original_index = clone(index)
    mapped = exports(objects, index)
    donor = next(o for o in objects.values() if o.type.name == "Texture2D")
    modified, added = {}, []
    for suffix, image in images.items():
        name = logical+suffix
        if image.size != SIZES[suffix]:
            raise ValueError("wrong card canvas dimensions")
        obj = mapped.get(name)
        if obj is None:
            pid = max(objects)+1
            # ObjectReader.__getattr__ delegates to its reader; copy.copy's
            # __setstate__ probe recurses before that attribute is initialized.
            obj = object.__new__(type(donor))
            obj.__dict__.update(donor.__dict__)
            obj.path_id = pid
            obj.assets_file = sf
            objects[pid] = sf.objects[pid] = obj
            added.append(pid)
            ptr = dict(m_FileID=0, m_PathID=pid)
            index["m_Container"].append((name, dict(preloadIndex=len(index["m_PreloadTable"]), preloadSize=1, asset=ptr)))
            index["m_PreloadTable"].append(ptr)
        tree = rgba_tree(obj.read_typetree(), image, name)
        modified[obj.path_id] = obj.save_typetree(tree)
    if not tree_equal(index, original_index):
        index["m_Container"].sort(key=lambda pair: pair[0])
        modified[index_obj.path_id] = index_obj.save_typetree(index)
    node = (rebuild_v9_objects(raw, sf, original_objects, modified,
                               additions={pid: donor.path_id for pid in added}) if added
            else repack_serialized(raw, sf, modified))
    candidate = pack(header, archive, node, "lzma")
    _, actual_archive, _, checked_sf, checked, checked_index = read_bundle(candidate)
    if archive != actual_archive or set(checked) != set(objects):
        raise ValueError("archive or object table changed unexpectedly")
    untouched = []
    for pid, (data, schema, kind) in baseline.items():
        if checked[pid].type.name != kind or schema_signature(checked[pid]) != schema:
            raise ValueError("existing class/type tree changed")
        if pid not in modified:
            if checked[pid].get_raw_data() != data:
                raise ValueError("untouched object bytes changed")
            untouched.append(pid)
    actual = exports(checked, checked_index.read_typetree())
    for suffix, expected in images.items():
        obj = actual[logical+suffix]
        if obj.read_typetree()["m_Name"] != logical+suffix or texture_image(obj).tobytes() != expected.tobytes():
            raise ValueError("card name/orientation/RGBA pixels differ on readback")
        if texture_profile(obj.read_typetree()) != NATIVE_PROFILE | {"m_TextureFormat": 4}:
            raise ValueError("native sampling settings changed")
    for key in ("signature", "format", "player_version", "engine_version"):
        if header_info(blob)[key] != header_info(candidate)[key]:
            raise ValueError("legacy container version changed")
    if checked_sf.header.version != sf.header.version:
        raise ValueError("serialized version changed")
    return candidate, dict(added_path_ids=added, modified_path_ids=sorted(modified),
                           untouched_byte_identical_path_ids=untouched, archive=archive)


def inspect_bundle(blob: bytes, logical: str, required: tuple = ("_1_02", "_1_03", "_3_01")) -> dict:
    _, archive, _, sf, objects, index = read_bundle(blob)
    mapped = exports(objects, index.read_typetree())
    textures = {}
    for suffix in required:
        name = logical+suffix
        if name not in mapped:
            raise ValueError("missing client Load export: "+name)
        obj = mapped[name]
        image = texture_image(obj)
        if image.size != SIZES[suffix]:
            raise ValueError("export dimensions differ: "+name)
        tree = obj.read_typetree()
        textures[suffix] = dict(path_id=obj.path_id, name=tree["m_Name"], size=list(image.size),
                                rgba_sha256=sha(image.tobytes()), raw_sha256=sha(obj.get_raw_data()),
                                profile=texture_profile(tree))
    return dict(header=header_info(blob), archive=archive, serialized_version=sf.header.version,
                container=sorted(mapped), textures=textures,
                objects={str(pid): dict(kind=o.type.name, raw_sha256=sha(o.get_raw_data())) for pid, o in objects.items()})
