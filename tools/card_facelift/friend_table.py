"""Restore the PC image keys for the approved PC character families."""
from __future__ import annotations

import json
from pathlib import Path

import UnityPy

from app.assets import legacy_pc
from app.minijson import parse_json_document
from tools.card_facelift.bundles import sha

CHARACTERS = "character.json"
TABLE_FILE = legacy_pc.request_file("tableAssets")
TABLE_RELATIVE = "scene/" + TABLE_FILE
DUMMY = "chara1_99999"


def character_document(blob: bytes) -> dict:
    return parse_json_document(bytes(UnityPy.load(blob).container[CHARACTERS].read().m_Script))


def active_table(assets: Path, release: str) -> Path:
    root = assets / release
    active = json.loads((root / "active.json").read_bytes())
    if TABLE_RELATIVE not in active["bundles"]:
        raise ValueError("current release does not publish tableAssets")
    return root / TABLE_RELATIVE


def restore_images(document: dict, rows: list[dict], available_g1: set[str]) -> dict[str, str]:
    cards = document["character"]
    edits = {}
    for row in rows:
        key = row["card"]
        character = cards[key]
        original = key[:-3]
        if (character["id"] != key or str(character["characterNum"]) != str(row["number"])
                or character["attribute"] != row["faction"]):
            raise ValueError(f"published character identity differs: {key}")
        if character["images"] == original:
            continue
        if character["images"] != DUMMY or key not in available_g1:
            raise ValueError(f"cannot restore character image key without its verified G1: {key}")
        edits[key] = original
    for key, original in edits.items():
        cards[key]["images"] = original
    return edits


def rebuild_table(source: bytes, rows: list[dict], available_g1: set[str]) -> tuple[bytes, dict[str, str]]:
    document = character_document(source)
    edits = restore_images(document, rows, available_g1)
    if not edits:
        return source, edits
    env = UnityPy.load(source)
    original = env.container[CHARACTERS].get_obj()
    tree = original.read_typetree()
    tree["m_Script"] = json.dumps(document, ensure_ascii=False, separators=(",", ":"))
    header, _, node = legacy_pc.unpack(source)
    rebuilt = legacy_pc.repack_serialized(node, original.assets_file,
                                          {original.path_id: original.save_typetree(tree)})
    result = legacy_pc.pack_pc(header, "CustomAssetBundle-" + sha(rebuilt)[:32], rebuilt)
    after = UnityPy.load(result)
    obj = after.container[CHARACTERS].get_obj()
    old, new = original.assets_file.objects, obj.assets_file.objects
    if (after.container.keys() != env.container.keys() or old.keys() != new.keys()
            or bytes(obj.read().m_Script) != tree["m_Script"].encode("utf-8")
            or any(old[key].get_raw_data() != new[key].get_raw_data()
                   for key in old if key != original.path_id)):
        raise ValueError("an unrelated tableAssets object changed")
    return result, edits
