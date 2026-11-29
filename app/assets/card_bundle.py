"""Shared PC card bundle layout and texture helpers."""
from __future__ import annotations

from PIL import Image

from app.assets.legacy_pc import header_info, unpack

NATIVE_PROFILE = dict(m_TextureFormat=12, m_MipMap=False, m_IsReadable=False, m_ReadAllowed=True,
                      m_ImageCount=1, m_TextureDimension=2,
                      m_TextureSettings=dict(m_FilterMode=0, m_Aniso=1, m_MipBias=0.0, m_WrapMode=1),
                      m_LightmapFormat=0, m_ColorSpace=1)


def read_bundle(blob: bytes, *, allow_raw: bool = False) -> tuple:
    import UnityPy
    header, archive, raw = unpack(blob)
    info = header_info(blob)
    rows = list(UnityPy.load(raw).objects)
    if not rows or len({id(o.assets_file) for o in rows}) != 1:
        raise ValueError("exactly one serialized file required")
    sf = rows[0].assets_file
    signatures = {"UnityWeb", "UnityRaw"} if allow_raw else {"UnityWeb"}
    if (info["signature"] not in signatures or info["engine_version"] != "3.5.6f4"
            or (sf.header.version, sf.header.endian, int(sf.target_platform)) != (9, "<", 7)
            or str(sf.unity_version) != info["engine_version"]):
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


def rgba_tree(original: dict, image: Image.Image, name: str) -> dict:
    """RGBA32 is the PM-approved small-card exception to native DXT5."""
    tree = original.copy()
    pixels = image.convert("RGBA").transpose(Image.Transpose.FLIP_TOP_BOTTOM).tobytes()
    tree.update(NATIVE_PROFILE, m_TextureSettings=NATIVE_PROFILE["m_TextureSettings"].copy())
    tree.update(m_Name=name, m_Width=image.width, m_Height=image.height,
                m_TextureFormat=4, m_CompleteImageSize=len(pixels))
    tree["image data"] = pixels
    return tree
