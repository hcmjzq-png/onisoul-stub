"""Surgical v9 updates using the existing legacy container/metadata serializers."""
from __future__ import annotations

import hashlib
import struct
from PIL import Image
from tools.legacy_pc_container import header_info, pack, unpack
from tools.port_legacy_media import repack_serialized
from tools.optimize_pc_media import clone, schema_signature, tree_equal
from tools.card_facelift.specs import SIZES

NATIVE_PROFILE = dict(m_TextureFormat=12, m_MipMap=False, m_IsReadable=False, m_ReadAllowed=True,
                      m_ImageCount=1, m_TextureDimension=2,
                      m_TextureSettings=dict(m_FilterMode=0, m_Aniso=1, m_MipBias=0.0, m_WrapMode=1),
                      m_LightmapFormat=0, m_ColorSpace=1)


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def request_file(logical: str) -> str:
    return hashlib.md5(logical.encode("utf-16le")).hexdigest()+".unity3d"


def read_bundle(blob: bytes) -> tuple:
    import UnityPy
    header, archive, raw = unpack(blob)
    info = header_info(blob)
    rows = list(UnityPy.load(blob).objects)
    if not rows or len({id(o.assets_file) for o in rows}) != 1:
        raise ValueError("exactly one serialized file required")
    sf = rows[0].assets_file
    if (info["signature"], info["engine_version"], sf.header.version, sf.header.endian, int(sf.target_platform)) != (
            "UnityWeb", "3.5.6f4", 9, "<", 7) or str(sf.unity_version) != info["engine_version"]:
        raise ValueError("expected native UnityWeb3 / 3.5.6f4 / v9 / platform7")
    if any(not o.serialized_type.nodes for o in rows) or len({o.path_id for o in rows}) != len(rows):
        raise ValueError("missing type tree or duplicate PathID")
    indexes = [o for o in rows if o.type.name == "AssetBundle"]
    if len(indexes) != 1:
        raise ValueError("one AssetBundle index required")
    return header, archive, raw, sf, {o.path_id: o for o in rows}, indexes[0]


def exports(objects: dict, index: dict) -> dict:
    """Validate native texture exports, their preload slices and target PathIDs."""
    result = {}
    preload = index["m_PreloadTable"]
    for ptr in preload:
        if ptr["m_FileID"] != 0 or ptr["m_PathID"] not in objects:
            raise ValueError("unresolved preload PPtr")
    for name, value in index["m_Container"]:
        ptr = value["asset"]
        start, size = value["preloadIndex"], value["preloadSize"]
        if (name in result or name != name.lower() or ptr["m_FileID"] != 0
                or ptr["m_PathID"] not in objects or start < 0 or size <= 0
                or start+size > len(preload) or ptr not in preload[start:start+size]):
            raise ValueError("invalid Container/preload binding")
        obj = objects[ptr["m_PathID"]]
        if obj.type.name != "Texture2D":
            raise ValueError("card export is not a Texture2D")
        result[name] = obj
    return result


def texture_image(obj) -> Image.Image:
    return obj.read().image.convert("RGBA")


def texture_profile(tree: dict) -> dict:
    return {key: clone(tree[key]) for key in NATIVE_PROFILE}


def rgba_tree(original: dict, image: Image.Image, name: str) -> dict:
    """RGBA32 is the PM-approved small-card exception to native DXT5."""
    tree = clone(original)
    pixels = image.convert("RGBA").transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
    tree.update(clone(NATIVE_PROFILE))
    tree.update(m_Name=name, m_Width=image.width, m_Height=image.height,
                m_TextureFormat=4, m_CompleteImageSize=len(pixels))
    tree["image data"] = pixels
    return tree


def append_v9_objects(raw: bytes, sf, original: dict, replacements: dict[int, bytes], additions: list[int]) -> bytes:
    """Extend only the native 20-byte v9 object table; keep type trees verbatim.

    UnityPy 1.10.18's recursive type-tree writer cannot save this old v9 schema.
    Reuse the repository's offset-patching approach rather than regenerating it.
    """
    if sf.big_id_enabled or sf.header.version != 9 or sf.header.endian != "<":
        raise ValueError("only native v9 32-bit PathID tables are supported")
    rows = sorted(original.values(), key=lambda obj: obj.byte_start_offset[0])
    positions = [obj.byte_start_offset[0]-obj.byte_base_offset-4 for obj in rows]
    count_pos = positions[0]-4
    if positions != list(range(count_pos+4, count_pos+4+20*len(rows), 20)):
        raise ValueError("unexpected v9 object table stride")
    if struct.unpack_from("<I", raw, count_pos)[0] != len(rows):
        raise ValueError("v9 object table count mismatch")
    metadata_end = 20+struct.unpack_from(">I", raw)[0]
    table_end = positions[-1]+20
    if not 20 <= count_pos < table_end <= metadata_end <= sf.header.data_offset:
        raise ValueError("invalid v9 metadata bounds")
    records = [(o.path_id, raw[pos:pos+20]) for o, pos in zip(rows, positions)]
    donor = next(record for pid, record in records if original[pid].type.name == "Texture2D")
    records.extend((pid, donor) for pid in additions)
    metadata = bytearray(raw[20:count_pos]+struct.pack("<I", len(records)))
    data = bytearray()
    for pid, record in records:
        data.extend(bytes(-len(data) % 8))
        payload = replacements.get(pid)
        if payload is None:
            obj = original[pid]
            payload = raw[obj.byte_start:obj.byte_start+obj.byte_size]
        record = bytearray(record)
        struct.pack_into("<iII", record, 0, pid, len(data), len(payload))
        metadata.extend(record)
        data.extend(payload)
    metadata.extend(raw[table_end:metadata_end])
    offset = (20+len(metadata)+15) & ~15
    header = bytearray(raw[:20])
    struct.pack_into(">4I", header, 0, len(metadata), offset+len(data), 9, offset)
    return (bytes(header)+bytes(metadata)).ljust(offset, b"\0")+bytes(data)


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
    node = (append_v9_objects(raw, sf, original_objects, modified, added) if added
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
