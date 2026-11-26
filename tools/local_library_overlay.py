"""Build a client-only catalogue overlay from verified screenshot rows."""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

ASSET_NAMES = ("item01.json", "character.json", "item01message.json")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def record_tables(env):
    from app.minijson import parse_json_document

    output = []
    for name in ASSET_NAMES:
        asset = env.container[name].read()
        document = parse_json_document(bytes(asset.m_Script))
        if len(document) != 1:
            raise ValueError(f"{name}: expected one table")
        output.append(document)
    return output


def edit_rows(items: dict, characters: dict, messages: dict, records: list[dict]) -> dict:
    item_ids_by_number: dict[int, list[str]] = {}
    for item_id, item in items.items():
        character = characters.get(item.get("parameterId"))
        if character is not None and item.get("value") == 0:
            item_ids_by_number.setdefault(character["characterNum"], []).append(item_id)

    blank = "ITEM_MSG_01_LOCAL_LIBRARY_BLANK"
    pending = "ITEM_MSG_01_LOCAL_LIBRARY_PENDING"
    desc = "ITEM_MSG_01_LOCAL_LIBRARY_DESC"
    for key, label in ((blank, " "), (pending, "待補"), (desc, "本機資料館補錄。詳細資料待補。")):
        if key in messages:
            raise ValueError(f"reserved message already exists: {key}")
        messages[key] = {"tw": label, "jp": label}
    inserted, restored, preexisting_item_links = [], [], []
    numbers = set()
    for record in records:
        number = record["number"]
        title = record["name"]
        sex = record["sex"]
        attribute = record["attribute"]
        if type(number) is not int or not 1 <= number <= 99999 or number in numbers:
            raise ValueError("invalid or repeated card number")
        if not isinstance(title, str) or not title.strip() or sex not in {"female", "male"}:
            raise ValueError(f"{number}: missing title or sex")
        if attribute not in {"human", "evil", "oni"}:
            raise ValueError(f"{number}: unsupported attribute")
        numbers.add(number)
        matches = item_ids_by_number.get(number, [])
        if matches:
            if len(matches) != 1:
                raise ValueError(f"{number}: ambiguous character number")
            item_id, = matches
            item = items[item_id]
            character_id = item["parameterId"]
            if item["enable"] or item["category"] != "character":
                raise ValueError(f"{number}: expected a hidden character")
            character = characters[character_id]
            restored.append(number)
        else:
            item_id = f"item01_{number:05d}01"
            character_id = f"chara1_{number:05d}_01"
            if character_id in characters:
                raise ValueError(f"{number}: inferred key already reserved")
            item = items.get(item_id, {})
            if item:
                if (item.get("enable") is not False or item.get("value") != 0
                        or item.get("category") != "character" or item.get("parameterId") != character_id):
                    raise ValueError(f"{number}: inferred item key collides with another record")
                preexisting_item_links.append(number)
            character = {}
            inserted.append(number)
        name_key = f"ITEM_MSG_01_{number:05d}01_LOCAL_LIBRARY_NAME"
        if name_key in messages:
            raise ValueError(f"{number}: name key already reserved")
        messages[name_key] = {"tw": title, "jp": title}
        items[item_id] = {
            **item, "enable": True, "value": 0, "category": "character",
            "isCirculate": False, "isGift": False, "isAuction": False,
            "parameterId": character_id, "iconName": "", "nameId": name_key,
            "descId": desc, "yomiId": blank,
        }
        # The catalogue sorts these numerically, even for a read-only entry.
        # Zero values and the pending label are display scaffolding, not base stats.
        characters[character_id] = {
            **character,
            "id": character_id, "characterNum": number, "sex": sex, "attribute": attribute,
            "sortNo": character.get("sortNo", 65000 + number),
            "yomiSortNo": character.get("yomiSortNo", 65000 + number),
            "characterCode": character.get("characterCode", 59999),
            "images": character.get("images", f"chara1_{number:05d}"),
            "atk": 0, "def": 0, "int": 0, "voice": "", "artists": "",
            "troopClass": "", "dominusName": blank, "bornCountry": blank, "expansion": pending,
        }
    return {"inserted": inserted, "restored": restored, "preexisting_item_links": preexisting_item_links}


def enable_existing_rows(items: dict, characters: dict, messages: dict, records: list[dict]) -> dict:
    matched = {}
    slots = set()
    numbers = set()
    for record in records:
        key = record["key"]
        item = items.get(key, {})
        character = characters.get(item.get("parameterId"), {})
        coordinate = (record["sex"], record["page"], record["slot"])
        if key in matched or coordinate in slots or record["number"] in numbers:
            raise ValueError(f"{key}: repeated item, card number or screenshot slot")
        if (item.get("enable") is not False or item.get("category") != "character" or item.get("value") != 0
                or (character.get("characterNum"), character.get("sex")) != (record["number"], record["sex"])
                or record["name"] not in messages.get(item.get("nameId"), {}).values()):
            raise ValueError(f"{key}: no matching disabled character row")
        matched[key] = item
        slots.add(coordinate)
        numbers.add(record["number"])
    for item in matched.values():
        item["enable"] = True
    return {"enabled": [record["number"] for record in records]}


def build(source: Path, records_path: Path, output: Path, *, enable_existing: bool = False) -> dict:
    import UnityPy
    from tools.port_legacy_media import pack_pc, repack_serialized, unpack_pc

    baseline = source.read_bytes()
    env = UnityPy.load(baseline)
    data = record_tables(env)
    baseline_tables = tuple(next(iter(doc.values())) for doc in data)
    before = sum(row["enable"] and row["value"] == 0 for row in baseline_tables[0].values())
    records = read_json(records_path)
    if not isinstance(records, list) or not records:
        raise ValueError("missing screenshot records")
    editor = enable_existing_rows if enable_existing else edit_rows
    edit_proof = editor(*baseline_tables, records)
    asset_names = ASSET_NAMES[:1] if enable_existing else ASSET_NAMES
    encoded = {
        name: json.dumps(item, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        for name, item in zip(asset_names, data)
    }
    replacements = {}
    for name, payload in encoded.items():
        obj = env.container[name].get_obj()
        if int(obj.platform) != 7 or obj.type.name != "TextAsset":
            raise ValueError(f"{name}: expected a PC TextAsset")
        tree = obj.read_typetree()
        tree["m_Script"] = payload.decode("utf-8")
        replacements[obj.path_id] = obj.save_typetree(tree)
    header, _, source_node = unpack_pc(baseline)
    body = repack_serialized(source_node, obj.assets_file, replacements)
    upgraded = pack_pc(header, "CustomAssetBundle-" + hashlib.md5(body).hexdigest(), body)
    new = UnityPy.load(upgraded)
    if env.container.keys() != new.container.keys():
        raise ValueError("container bindings differ")
    for name, ref in env.container.items():
        expected = encoded.get(name)
        if expected is None:
            expected = bytes(ref.read().m_Script)
        if bytes(new.container[name].read().m_Script) != expected:
            raise ValueError(f"{name}: published bytes differ")
    if record_tables(new) != data:
        raise ValueError("published records differ from the candidate tables")
    items, characters = baseline_tables[:2]
    counts = Counter(characters[row["parameterId"]]["sex"] for row in items.values()
                     if row["enable"] and row["value"] == 0)
    after = sum(counts.values())
    if after != before + len(records):
        raise ValueError("catalogue count differs from confirmed additions")
    output.mkdir(parents=True, exist_ok=True)
    package = output / source.name
    with package.open("xb") as stream:
        stream.write(upgraded)
    result = {
        "source_sha256": sha256(baseline), "bundle_sha256": sha256(upgraded),
        "relative": f"scene/{source.name}", "before": before, "after": after,
        "sex": dict(counts), "checked_text_asset_count": len(new.container),
        **edit_proof,
    }
    with (output / "candidate.json").open("x", encoding="utf-8") as stream:
        stream.write(json.dumps(result, indent=2) + "\n")
    return result


def serve(runtime: Path, release: str, *, init_schema: bool = False) -> int:
    from app.transport.local_library_assets import LibraryOverlay
    from app.main import main
    # Import this checkout's main, never the possibly stale runtime/server.
    asset_root = runtime.resolve() / "assets" / "pc"
    overlay = LibraryOverlay.load(asset_root, release)
    arguments = ["--host", "127.0.0.1", "--port", "18081"]
    if init_schema:
        arguments.append("--init-schema")
    return main(arguments, library_overlay=overlay,
                local_patrol_assets=(asset_root / "patrol-first-two" / "active.json").is_file())


def main() -> int:
    cli = argparse.ArgumentParser(description=__doc__)
    actions = cli.add_subparsers(dest="action", required=True)
    builder = actions.add_parser("build")
    builder.add_argument("--source", type=Path, required=True)
    builder.add_argument("--records", type=Path, required=True)
    builder.add_argument("--output", type=Path, required=True)
    builder.add_argument("--enable-existing", action="store_true", help="change only existing item visibility")
    serving = actions.add_parser("serve-local")
    serving.add_argument("--runtime", type=Path, required=True)
    serving.add_argument("--release", required=True)
    serving.add_argument("--init-schema", action="store_true")
    args = cli.parse_args()
    if args.action == "serve-local":
        return serve(args.runtime, args.release, init_schema=args.init_schema)
    print(json.dumps(build(args.source, args.records, args.output, enable_existing=args.enable_existing)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
