"""Derive legacy PC character bundles from the character's own textures."""
from __future__ import annotations

import hashlib
from dataclasses import dataclass

from PIL import Image

from app.assets.card_bundle import exports, read_bundle, rgba_tree, texture_image
from app.assets.card_grades import replace_grade
from app.assets.legacy_pc import pack, rebuild_v9_objects, repack_serialized

CARD_SIZES = {"_1_01": (128, 128), "_1_02": (128, 256), "_1_03": (256, 256), "_3_01": (1024, 1024)}
BUST = "_3_01"


@dataclass
class Source:
    header: bytes
    raw: bytes
    serialized: object
    objects: dict
    index_obj: object
    index: dict
    textures: dict

    @classmethod
    def read(cls, blob: bytes) -> Source:
        header, _, raw, serialized, objects, index_obj = read_bundle(blob, allow_raw=True)
        index = index_obj.read_typetree()
        if (serialized.externals or index["m_MainAsset"]["asset"] != {"m_FileID": 0, "m_PathID": 0}
                or any(obj.type.name != "Texture2D" for obj in objects.values() if obj is not index_obj)):
            raise ValueError("expected a self-contained PC texture bundle")
        return cls(header, raw, serialized, objects, index_obj, index, exports(objects, index))

    def texture(self, name: str, suffix: str) -> tuple:
        obj = self.textures[name + suffix]
        image = texture_image(obj)
        if image.size != CARD_SIZES[suffix] or not image.getchannel("A").getbbox():
            raise ValueError(f"unexpected dimensions or empty texture: {name + suffix}")
        return obj, image


def _write(source: Source, textures: dict, *, avatar: Image.Image | None = None) -> bytes:
    """Emit only the requested exports and keep the donor's legacy type trees."""
    index = source.index.copy()
    index["m_Container"] = []
    index["m_PreloadTable"] = []
    updates = {}
    additions = {}
    for name, (obj, image) in sorted(textures.items()):
        tree = obj.read_typetree()
        path_id = obj.path_id
        if image is avatar and avatar is not None:
            path_id = max(source.objects) + 1
            additions[path_id] = obj.path_id
        if image is not None:
            tree = rgba_tree(tree, image, name)
        else:
            tree["m_Name"] = name
        updates[path_id] = obj.save_typetree(tree)
        ptr = {"m_FileID": 0, "m_PathID": path_id}
        binding = {"preloadIndex": len(index["m_PreloadTable"]), "preloadSize": 1, "asset": ptr}
        index["m_Container"].append((name, binding))
        index["m_PreloadTable"].append(ptr)

    updates[source.index_obj.path_id] = source.index_obj.save_typetree(index)
    kept = set(updates) - set(additions)
    if additions or kept != source.objects.keys():
        node = rebuild_v9_objects(source.raw, source.serialized, source.objects, updates,
                                  additions=additions, keep=kept)
    else:
        node = repack_serialized(source.raw, source.serialized, updates)
    archive = "CustomAssetBundle-" + hashlib.md5(node).hexdigest()
    output = pack(source.header, archive, node, "lzma")
    checked = Source.read(output)
    if checked.index["m_Container"] != index["m_Container"] or set(checked.objects) != set(updates):
        raise ValueError("derived PC bundle lookup or object table differs on readback")
    if any(checked.objects[pid].get_raw_data() != data for pid, data in updates.items()):
        raise ValueError("derived PC bundle object bytes differ on readback")
    for name, (obj, image) in textures.items():
        actual = checked.textures[name].read_typetree()
        if actual["m_Name"] != name:
            raise ValueError(f"derived texture name differs: {name}")
        if image is None and actual["image data"] != obj.read_typetree()["image data"]:
            raise ValueError(f"unmodified texture payload differs: {name}")
    return output


def derive_card(blob: bytes, logical: str, grade: int, base: bytes | None = None) -> bytes:
    source = Source.read(blob)
    target = f"{logical[:-2]}{grade:02d}"
    bust, _ = source.texture(logical, BUST)
    small, small_image = source.texture(logical, "_1_02")
    preview, preview_image = source.texture(logical, "_1_03")
    textures = {
        target + BUST: (bust, None),
        target + "_1_02": (small, replace_grade(small_image, grade, True)),
        target + "_1_03": (preview, replace_grade(preview_image, grade, False)),
    }
    avatar = None
    try:
        original, _ = source.texture(logical, "_1_01")
        textures[target + "_1_01"] = (original, None)
    except (KeyError, ValueError):
        # Some v3 G1 releases have only the two cards and the bust export.
        if base is not None:
            try:
                _, avatar = Source.read(base).texture(logical, "_1_01")
            except (KeyError, ValueError):
                pass
        if avatar is None:
            avatar = Image.new("RGBA", CARD_SIZES["_1_01"])
            portrait = preview_image.crop((48, 12, 174, 180)).resize((75, 100), Image.Resampling.LANCZOS)
            if not portrait.getchannel("A").getbbox():
                raise ValueError("G1 avatar crop is empty")
            avatar.paste(portrait)
        textures[target + "_1_01"] = (preview, avatar)
    return _write(source, textures, avatar=avatar)


def derive_portrait(source: Source, logical: str, target: str) -> bytes:
    bust, _ = source.texture(logical, BUST)
    return _write(source, {target + BUST: (bust, None)})
