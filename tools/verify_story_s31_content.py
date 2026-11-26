"""Validate the independent S3.1 content pack; never writes runtime files.

Offline: python tools/verify_story_s31_content.py
Read-only originals: python tools/verify_story_s31_content.py --assets <assets-root>
UnityPy/Pillow are optional and needed only for --assets texture decoding.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sys
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PHASES = ("opening", "journey", "pre_battle", "post_battle", "closing")
QUESTS = {f"story/1/{e}/{c}" for e in (3, 4, 5) for c in range(1, 11)}
SECTIONS = {f"{e}_{c}_{s}" for e in (3, 4, 5) for c in range(1, 11) for s in range(1, 16)}
COUNTRIES = {f"country{n:02}" for n in range(1, 48)}
PACK_FILES = tuple(f"config/story-patrol-{part}-s31.json" for part in ("dialogue", "visual", "icons"))
# Visually identified ITEM/COMPAT cards in the base item directory. A file's
# location is not proof that its pixels are original game art.
SYNTHETIC_HASHES = {
    "f5fcb1d727f25906ed7476ff492ff9ae24f5616414de04c1b276a10e90855054",
    "aec9168dc4dfe30df177c6a142b1fcafe02a85791cb95938a0e68337de61357c",
    "351899e9cf1ee8c6d2594c0066288972fcd22a319467dd66f5d59eed21e8f8b7",
}


class ContentError(ValueError):
    """A public, logical-id-only diagnostic, safe to include in audit output."""


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ContentError(message)


def unique_pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        require(key not in result, f"duplicate JSON key: {key}")
        result[key] = value
    return result


def load_pack(root: Path = ROOT) -> tuple[dict, dict, dict]:
    return tuple(json.loads((root / name).read_text(encoding="utf-8"),
                            object_pairs_hook=unique_pairs) for name in PACK_FILES)


def bundle_key(name: str) -> str:
    return hashlib.md5(name.encode("utf-16le")).hexdigest() + ".unity3d"


def relative_path(name: str) -> PurePosixPath:
    path = PurePosixPath(name)
    require(bool(name) and not path.is_absolute() and ".." not in path.parts
            and ":" not in name and "\\" not in name, "unsafe relative asset path")
    return path


def slots(row: dict) -> list[dict]:
    return [{"slot": n, "group": row[f"group{n}"],
             "ratio_min": row[f"ratio{n}min"], "ratio_max": row[f"ratio{n}max"],
             "item_id": row[f"itemId{n}"], "count_min": row[f"count{n}min"],
             "count_max": row[f"count{n}max"]}
            for n in range(1, 11) if row.get(f"itemId{n}")]


def validate_mapping(row: dict, kind: str, proofs: dict) -> None:
    requested, selected = row["requested_asset"], row["selected_asset"]
    require(re.fullmatch(r"[a-zA-Z0-9_]+", requested) is not None, "invalid requested asset")
    require(row["status"] in {"original_asset", "visual_fallback"}, f"invalid status: {requested}")
    require(row["original_path"] == f"bundles/{kind}/{bundle_key(requested)}",
            f"wrong original path: {requested}")
    require(row["asset_proof"] == f"{kind}/{selected}" and row["asset_proof"] in proofs,
            f"missing asset proof: {requested}")
    require(row["reversible"] is True and bool(row["reason"]), f"unexplained mapping: {requested}")
    require(row["source_status"] == "bundle", f"unproven asset name: {requested}")
    if row["status"] == "original_asset":
        require(selected == requested and row["visual_fallback"] is None
                and row["selection_status"] == "bundle", f"false original hit: {requested}")
    else:
        require(selected != requested and row["visual_fallback"] == selected
                and row["selection_status"] == "author_completed", f"invalid fallback: {requested}")


def validate_proofs(proofs: dict, used: set[str]) -> None:
    require(set(proofs) == used, "asset proofs must cover exactly selected images")
    for ident, proof in proofs.items():
        relative_path(proof["path"])
        require(proof["path"] == f"bundles/{proof['kind']}/{bundle_key(proof['logical_name'])}",
                f"non-original source path: {ident}")
        require(proof["source_status"] == "bundle" and proof["synthetic"] is False,
                f"synthetic source forbidden: {ident}")
        require(proof["sha256"] not in SYNTHETIC_HASHES, f"known synthetic pixels forbidden: {ident}")
        require(proof["texture_name"] in proof["container_names"]
                and proof["texture_name"] in proof["textures"], f"object not loadable: {ident}")
        require(re.fullmatch(r"[0-9a-f]{64}", proof["sha256"]) is not None, f"bad hash: {ident}")
        require(len(proof["size"]) == 2 and min(proof["size"]) > 0
                and proof["alpha_max"] == 255 and proof["rgb_max"] > 0,
                f"transparent/black/empty image: {ident}")
        for texture, pixels in proof["textures"].items():
            require(min(pixels["size"]) > 0 and pixels["alpha_max"] == 255 and pixels["rgb_max"] > 0,
                    f"transparent/black texture: {texture}")


def statistics(dialogue: dict, visual: dict, icons: dict) -> dict:
    backgrounds, monsters = visual["backgrounds"], visual["monster_portraits"]
    images = icons["icons"]
    return {
        "dialogue": {"chapters": len(dialogue["chapters"]), "sections": len(visual["sections"]),
                     "pages": sum(len(c["pages"]) for c in dialogue["chapters"].values()),
                     "phases_per_chapter": 5, "empty_pages": 0, "original_script_transcripts": 0},
        "visual": {"sections": len(visual["sections"]), "backgrounds": len(backgrounds),
                   "background_originals": sum(r["status"] == "original_asset" for r in backgrounds.values()),
                   "background_fallbacks": sum(r["status"] == "visual_fallback" for r in backgrounds.values()),
                   "monster_ids": len(monsters),
                   "monster_cch_assets": len({r["requested_asset"] for r in monsters.values()}),
                   "monster_originals": sum(r["status"] == "original_asset" for r in monsters.values()),
                   "monster_fallbacks": sum(r["status"] == "visual_fallback" for r in monsters.values()),
                   "monster_event_references": sum(len(r["encounters"]) for r in monsters.values()),
                   "dialogue_portraits": len(visual["dialogue_portraits"]),
                   "transparent_selected": 0, "black_selected": 0},
        "icons": {"chapters": len(icons["chapter_rewards"]), "reward_tables": len(icons["rewards"]),
                  "reward_slots": sum(len(r["slots"]) for r in icons["rewards"].values()),
                  "country_pools": len(icons["country_pools"]),
                  "country_entries": sum(len(r["countries"]) for r in icons["country_pools"].values()),
                  "expanded_items": len(icons["items"]), "unique_icons": len(images),
                  "original_icons": sum(r["status"] == "original_asset" for r in images.values()),
                  "fallback_icons": sum(r["status"] == "visual_fallback" for r in images.values()),
                  "fallback_sources": len({r["selected_asset"] for r in images.values()
                                           if r["status"] == "visual_fallback"}), "unresolved": 0},
    }


def validate_content(dialogue: dict, visual: dict, icons: dict) -> dict:
    for doc in (dialogue, visual, icons):
        require(doc["schema_version"] == 1 and doc["runtime_integrated"] is False
                and doc["client_verified"] is False, "content-only scope must be explicit")
        require(not re.search(r"[A-Za-z]:[/\\]|/Users/|/home/", json.dumps(doc, ensure_ascii=False)),
                "local absolute path in public content")
    require(dialogue["source_status"] == "author_completed", "authored script must be labelled")
    native_format = dialogue["native_stringtable"]
    require((native_format["root"], native_format["locale"], native_format["page_terminator"], native_format["status"]) ==
            ("message", "JP", "@", "bundle"), "native stringtable format differs")
    relative_path(native_format["evidence"]["path"])
    require(set(dialogue["chapters"]) == QUESTS, "chapter coverage must be 30 standard story keys")
    require(set(visual["sections"]) == SECTIONS, "section coverage must be exactly 450")
    require(set(icons["chapter_rewards"]) == QUESTS, "chapter reward coverage must be 30")
    require(set(dialogue["episodes"]) == {"3", "4", "5"}, "episode coverage")

    bg_refs: dict[str, set] = defaultdict(set)
    encounters: dict[str, list] = defaultdict(list)
    event_rewards: dict[str, set] = defaultdict(set)
    for sid, row in visual["sections"].items():
        e, c, s = map(int, sid.split("_"))
        require((row["chapterNo"], row["areaNo"], row["sectionNo"], row["id"]) == (e, c, s, sid),
                f"section identity: {sid}")
        require(row["cost"] == (1 if s == 1 else ""), f"inherited cost differs: {sid}")
        require(row["stepCount"] == (-1 if s == 15 else 1), f"section count sentinel: {sid}")
        if s < 15:
            require(row["nextId"] == f"{e}_{c}_{s+1}", f"broken section link: {sid}")
        bg_refs[row["bgImage"]].add(sid)
        boss_events = 0
        for slot, event in row["events"].items():
            require(slot in {str(n) for n in range(1, 11)} and len(event) == 7
                    and isinstance(event[0], int) and event[0] > 0
                    and event[1] in {1, 2, 3, 4, 6, 7}, f"unsupported source event: {sid}/{slot}")
            if event[1] in (6, 7):
                encounters[event[3]].append({"section_id": sid, "event_slot": int(slot), "type": event[1]})
            if event[1] == 7:
                boss_events += 1
                require(s == 15 and event[0] == 100, f"boss location/weight: {sid}")
            for value in event[3:]:
                if isinstance(value, str) and value.startswith("quest_1_0001_"):
                    event_rewards[f"story/1/{e}/{c}"].add(value)
        require(boss_events == int(s == 15), f"unique terminal boss: {sid}")
        if s == 15:
            require(len(row["events"]) == 1, f"terminal boss has other candidates: {sid}")
    require(set(visual["backgrounds"]) == set(bg_refs), "background coverage")
    require(set(visual["monster_portraits"]) == set(encounters) and len(encounters) == 48,
            "all 18 normal + 30 boss IDs required")
    require(sum(k.startswith("q_mons_") for k in encounters) == 18, "normal monster ID coverage")
    for name, row in visual["backgrounds"].items():
        require(row["requested_asset"] == name and set(row["section_ids"]) == bg_refs[name]
                and len(row["section_ids"]) == len(bg_refs[name]), f"background references: {name}")
        validate_mapping(row, "qbg", visual["asset_proofs"])
    for mid, row in visual["monster_portraits"].items():
        require(row["encounters"] == encounters[mid], f"monster occurrences: {mid}")
        require(row["monster"]["maxHp"] > 0 and row["name_cn"].strip()
                and row["requested_asset"] == row["monster"]["images"] + "_01_3_01",
                f"monster source metadata: {mid}")
        validate_mapping(row, "cch", visual["asset_proofs"])
    for row in visual["dialogue_portraits"].values():
        validate_mapping(row, "cch", visual["asset_proofs"])

    page_ids, bodies = set(), set()
    for quest, chapter in dialogue["chapters"].items():
        _, _, e, c = quest.split("/")
        prefix = f"{e}_{c}_"
        require(chapter["quest_key"] == quest and (chapter["episode"], chapter["chapter"]) == (int(e), int(c)),
                f"dialogue chapter identity: {quest}")
        require(chapter["source_status"] == chapter["title_source_status"] == "author_completed"
                and chapter["original_area_title"] is None, f"false original script/title: {quest}")
        require(chapter["title_cn"].strip() and chapter["atmosphere_cn"].strip(), f"empty chapter prose: {quest}")
        require(chapter["source_section_ids"] == [prefix + str(s) for s in range(1, 16)]
                and chapter["section_count"] == 15 and chapter["cost"] == 1, f"chapter structure: {quest}")
        last = visual["sections"][prefix + "15"]
        boss = next(v[3] for v in last["events"].values() if v[1] == 7)
        monster = visual["monster_portraits"][boss]
        require((chapter["boss_id"], chapter["boss_name_cn"], chapter["boss_hp"]) ==
                (boss, monster["name_cn"], monster["monster"]["maxHp"]), f"boss name/HP: {quest}")
        normals = {mid for mid, refs in encounters.items() if any(r["type"] == 6
                   and r["section_id"].startswith(prefix) for r in refs)}
        require(set(chapter["encounter_monster_ids"]) == normals, f"journey monsters: {quest}")
        phase_order = [p["phase"] for p in chapter["pages"]]
        require(set(phase_order) == set(PHASES)
                and phase_order == sorted(phase_order, key=PHASES.index), f"five dialogue phases: {quest}")
        native = {}
        for page in chapter["pages"]:
            pid, body = page["id"], page["text_cn"]
            require(pid not in page_ids and re.fullmatch(r"s31_[a-z0-9_]+", pid) is not None,
                    f"duplicate/invalid native message ID: {pid}")
            require(body.strip() == body and len(body) >= 10 and body not in bodies
                    and not any(t in body for t in ("剧情生成中", "待补", "TODO", "\ufffd", "@"))
                    and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", body), f"empty/repeated/invalid page: {pid}")
            require(page["source_status"] == "author_completed" and page["speaker"].strip(), f"page provenance: {pid}")
            expected = 1 if page["phase"] == "opening" else 8 if page["phase"] == "journey" else 15
            require(page["section"] == expected and page["background_ref"] ==
                    visual["sections"][prefix+str(expected)]["bgImage"], f"page background/anchor: {pid}")
            role = page["portrait_role"]
            require(role is None or role == "native_avatar" or role in visual["dialogue_portraits"],
                    f"unmapped speaker portrait: {pid}")
            native[pid] = {"JP": body + "@"}
            page_ids.add(pid)
            bodies.add(body)
        require(chapter["stringtable"] == {"message": native}, f"native stringtable mismatch: {quest}")

    expected_rewards = set()
    target_items = set()
    for quest, row in icons["chapter_rewards"].items():
        e, c = quest.split("/")[2:]
        require(row["source_section_id"] == f"{e}_{c}_1" and row["source_status"] == "bundle",
                f"chapter reward source: {quest}")
        require(set(row["event_reward_ids"]) == event_rewards[quest], f"event reward closure: {quest}")
        expected_rewards.update(row["event_reward_ids"])
        expected_rewards.update(row[k] for k in ("first_clear", "repeat_clear", "collection_complete"))
        require(len(row["collection_targets"]) == 4, f"four collection targets: {quest}")
        target_items.update(row["collection_targets"])
    milestones = icons["milestones"]
    require(milestones["episode_rewards"] == {str(e): f"reward03_02_0001_{e:02}" for e in (3, 4, 5)},
            "episode reward IDs")
    arc = milestones["arc_reward"]
    require(arc["reward_id"] == "reward03_01_0001" and arc["chapter_count"] == 50
            and arc["requires_all_chapters"] == [f"story/1/{e}/{c}" for e in range(1, 6) for c in range(1, 11)]
            and arc["next_index_id"] == "2_1" and arc["next_arc_title"] == "京都美妃篇",
            "arc milestone must require all 50 chapters and unlock 2_1")
    expected_rewards.update(milestones["episode_rewards"].values())
    expected_rewards.add(arc["reward_id"])
    require(set(icons["rewards"]) == expected_rewards, "all first/repeat/collection/event/milestone rewards required")
    for rid, row in icons["rewards"].items():
        require(row["source_status"] == "bundle" and bool(row["slots"]), f"reward source/slots: {rid}")
        used_slots = set()
        for entry in row["slots"]:
            require(entry["slot"] not in used_slots and entry["slot"] in range(1, 11), f"reward slot identity: {rid}")
            used_slots.add(entry["slot"])
            require(isinstance(entry["group"], str) and entry["group"]
                    and 0 <= entry["ratio_min"] <= entry["ratio_max"]
                    and 0 < entry["count_min"] <= entry["count_max"], f"reward ranges: {rid}")
            target_items.add(entry["item_id"])
    pool_refs = {k for k in target_items if k.startswith("country_")}
    require(set(icons["country_pools"]) == pool_refs, "country pool closure")
    for key, pool in icons["country_pools"].items():
        require(pool["source_status"] == "bundle" and set(pool["countries"]) == COUNTRIES
                and pool["source_key"] == "_".join(key.split("_")[:2])
                and pool["mode"] == key.rsplit("_", 1)[1] in {"random", "self"}, f"47-country expansion: {key}")
        target_items.update(pool["countries"].values())
    target_items -= pool_refs
    require(set(icons["items"]) == target_items, "expanded item closure")
    icon_items: dict[str, set] = defaultdict(set)
    for iid, item in icons["items"].items():
        require(item["item_id"] == iid and item["source_status"] == "bundle"
                and item["name_cn"].strip() and not item["name_cn"].startswith("ITEM_MSG_"), f"item name/provenance: {iid}")
        icon_items[item["icon_name"]].add(iid)
    require(set(icons["icons"]) == set(icon_items), "reward icon coverage")
    fallback_ids = set()
    for name, row in icons["icons"].items():
        validate_mapping(row, "item", icons["asset_proofs"])
        source_proof = icons["asset_proofs"][row["asset_proof"]]
        source_objects = set(source_proof["container_names"]) & set(source_proof["textures"])
        require(bool(row["object_aliases"]) and set(row["object_aliases"].values()) <= source_objects,
                f"icon object alias missing from source: {name}")
        require(row["requested_asset"] == name and set(row["item_ids"]) == icon_items[name]
                and len(row["item_ids"]) == len(icon_items[name]), f"icon item references: {name}")
        if row["status"] == "visual_fallback":
            require(set(row["object_aliases"]) == {name + "_" + s for s in
                    [f"{n:02}" for n in range(1, 11)] + ["91"]}, f"icon native suffix coverage: {name}")
            fid = row["fallback_item_id"]
            require(fid in icons["fallback_items"], f"missing fallback item: {name}")
            source = icons["fallback_items"][fid]
            require(source["icon_name"] == row["selected_asset"] and source["source_status"] == "bundle",
                    f"fallback identity: {name}")
            for iid in row["item_ids"]:
                target = icons["items"][iid]
                require(source["category"] == target["category"], f"fallback category differs: {name}")
                if "祭品" in target["name_cn"]:
                    require("祭品" in source["name_cn"], f"offering needs offering source: {name}")
                if name.startswith("item07_004"):
                    require(source["icon_name"].startswith("item07_004")
                            and (int(name[-2:])-1)//5 == (int(source["icon_name"][-2:])-1)//5,
                            f"stone attribute differs: {name}")
            fallback_ids.add(fid)
        else:
            require(row["fallback_item_id"] is None, f"original has fallback item: {name}")
            require(all(k == v for k, v in row["object_aliases"].items()), f"original object alias changed: {name}")
    require(set(icons["fallback_items"]) == fallback_ids, "unused/missing fallback item metadata")
    require({r["sha256"] for r in icons["excluded_synthetic_sources"].values()} == SYNTHETIC_HASHES,
            "synthetic exclusion evidence missing")
    visual_rows = list(visual["backgrounds"].values()) + list(visual["monster_portraits"].values()) + list(visual["dialogue_portraits"].values())
    validate_proofs(visual["asset_proofs"], {r["asset_proof"] for r in visual_rows})
    validate_proofs(icons["asset_proofs"], {r["asset_proof"] for r in icons["icons"].values()})
    for doc in (visual, icons):
        for proof in doc["source_tables"].values():
            relative_path(proof["path"])
            require(proof["source_status"] == "bundle" and re.fullmatch(r"[0-9a-f]{64}", proof["sha256"]) is not None,
                    "invalid source table evidence")
    result = statistics(dialogue, visual, icons)
    for label, doc in (("dialogue", dialogue), ("visual", visual), ("icons", icons)):
        require(doc["summary"] == result[label], f"stale summary: {label}")
    return result


class AssetReader:
    """Read exact declared files/TextAssets, with no extraction or writes."""

    def __init__(self, root: Path) -> None:
        try:
            import UnityPy
        except ImportError as exc:
            raise ContentError("--assets needs the optional UnityPy/Pillow analysis environment") from exc
        self.root = root.resolve()
        self.unity = UnityPy
        self.containers: dict[str, Any] = {}
        self.tables: dict[str, dict] = {}

    def bytes(self, name: str) -> bytes:
        rel = relative_path(name)
        target = (self.root / rel).resolve()
        require(target.is_relative_to(self.root), f"asset escapes supplied root: {rel}")
        require(target.is_file(), f"missing asset: {rel}")
        return target.read_bytes()

    def bundle(self, name: str) -> Any:
        if name not in self.containers:
            self.containers[name] = self.unity.load(self.bytes(name))
        return self.containers[name]

    def table(self, name: str, proof: dict) -> dict:
        blob = self.bytes(proof["path"])
        if proof["text_asset"]:
            require(proof["text_asset"] == name + ".json", f"wrong table TextAsset: {name}")
            assets = [o.read() for o in self.bundle(proof["path"]).objects if o.type.name == "TextAsset"]
            matches = [o for o in assets if o.m_Name == proof["text_asset"]]
            require(len(matches) == 1, f"missing/ambiguous TextAsset: {name}")
            blob = bytes(matches[0].m_Script)
        require(hashlib.sha256(blob).hexdigest() == proof["sha256"], f"source table hash differs: {name}")
        # Original MiniJSON message tables can contain malformed descriptions.
        # Audit only individually valid name records when strict parsing fails;
        # every referenced record is still required and compared below.
        try:
            parsed = json.loads(blob)
        except ValueError:
            require(name.endswith("Message"), f"malformed source data table: {name}")
            rows = {}
            for match in re.finditer(r'"([^"\n]+)"\s*:\s*(\{[^{}]*\})', blob.decode("utf-8-sig")):
                try:
                    rows[match[1]] = json.loads(re.sub(r",\s*}$", "}", match[2]))
                except ValueError:
                    continue
            parsed = {"message": rows}
        self.tables[name] = parsed.get(name, parsed.get("message"))
        require(isinstance(self.tables[name], dict), f"source table root: {name}")
        return self.tables[name]

    def verify_image(self, ident: str, proof: dict) -> None:
        blob = self.bytes(proof["path"])
        require(hashlib.sha256(blob).hexdigest() == proof["sha256"], f"image hash differs: {ident}")
        env = self.bundle(proof["path"])
        require(list(env.container) == proof["container_names"], f"bundle objects differ: {ident}")
        textures = [o.read() for o in env.objects if o.type.name == "Texture2D"]
        require(len(textures) == len(proof["textures"]), f"texture count changed: {ident}")
        for texture in textures:
            require(texture.m_Name in proof["textures"], f"unrecorded texture: {ident}")
            image = texture.image.convert("RGBA")
            observed = {"size": list(image.size), "alpha_max": image.getchannel("A").getextrema()[1],
                        "rgb_max": max(v[1] for v in image.convert("RGB").getextrema())}
            require(observed == proof["textures"][texture.m_Name]
                    and observed["alpha_max"] == 255 and observed["rgb_max"] > 0, f"empty/changed pixels: {ident}")


def audit_assets(root: Path, dialogue: dict, visual: dict, icons: dict) -> dict:
    validate_content(dialogue, visual, icons)
    reader = AssetReader(root)
    native_proof = dialogue["native_stringtable"]["evidence"]
    original_messages = reader.table("stq0_main_01_stringtable", native_proof)
    require(len(original_messages) == native_proof["original_pages"]
            and sum(isinstance(v.get("JP"), str) and v["JP"].endswith("@")
                    for v in original_messages.values()) == native_proof["original_terminated_pages"],
            "native stringtable terminator evidence differs")
    evidence = dict(visual["source_tables"])
    for name, proof in icons["source_tables"].items():
        require(name not in evidence or evidence[name] == proof, f"source proof disagreement: {name}")
        evidence[name] = proof
    for name, proof in evidence.items():
        reader.table(name, proof)
    tables = reader.tables
    q = tables["quest_1_0001"]
    require({k for k, r in q.items() if r["chapterNo"] in (3, 4, 5)} == SECTIONS,
            "real section scope differs")
    for sid, snapshot in visual["sections"].items():
        expected = {k: q[sid][k] for k in snapshot if k != "events"}
        expected["events"] = {str(n): q[sid][f"event{n}"] for n in range(1, 11) if len(q[sid][f"event{n}"]) > 1}
        require(snapshot == expected, f"real section differs: {sid}")
    for e, snapshot in dialogue["episodes"].items():
        require(snapshot["index_row"] == tables["quest_1_index"][f"1_{e}"]
                and snapshot["title_from_table"] == tables["quest_1_indexMessage"][f"QUEST_1_MSG_1_{e}_NAME"]["tw"]
                and snapshot["description_from_table"] == tables["quest_1_indexMessage"][f"QUEST_1_MSG_1_{e}_DESC"]["tw"],
                f"real episode differs: {e}")
    for mid, row in visual["monster_portraits"].items():
        require(row["monster"] == tables["monster_story_1"][mid]
                and row["name_cn"] == tables["monsterMessage"][row["monster"]["name"]]["tw"], f"real monster differs: {mid}")
    for row in visual["dialogue_portraits"].values():
        require(row["requested_asset"] == tables["questCharacter"][row["table_key"]]["image1"], "real dialogue portrait differs")
    for quest, row in icons["chapter_rewards"].items():
        source = q[row["source_section_id"]]
        require([row[k] for k in ("first_clear", "repeat_clear", "collection_complete")] ==
                [source[k] for k in ("firstClearReward", "clearReward", "itemComplete")]
                and row["collection_targets"] == [source[f"item{n}"] for n in range(1, 5)], f"real chapter rewards differ: {quest}")
    for rid, row in icons["rewards"].items():
        require(row["slots"] == slots(tables[row["source_table"]][rid]), f"real reward slots differ: {rid}")
    for key, row in icons["country_pools"].items():
        source = tables["reward99_country"][row["source_key"]]
        require(row["countries"] == {k: v for k, v in source.items() if k.startswith("country")}, f"real country pool differs: {key}")
    for iid, row in (icons["items"] | icons["fallback_items"]).items():
        source = tables[row["source_table"]][iid]
        names = tables[row["name_source"]["table"]]
        require(row["name_source"]["key"] in names, f"missing original item name: {iid}")
        require((row["category"], row["icon_name"], row["parameter_id"], row["name_cn"], row["name_source"]["key"]) ==
                (source["category"], source["iconName"], source["parameterId"],
                 names[source["nameId"]]["tw"], source["nameId"]), f"real item differs: {iid}")
    all_proofs = visual["asset_proofs"] | icons["asset_proofs"]
    for ident, proof in all_proofs.items():
        reader.verify_image(ident, proof)
    mappings = list(visual["backgrounds"].values()) + list(visual["monster_portraits"].values()) + list(visual["dialogue_portraits"].values()) + list(icons["icons"].values())
    for row in mappings:
        exists = (reader.root / relative_path(row["original_path"])).is_file()
        require(exists == (row["status"] == "original_asset"), f"original hit classification changed: {row['requested_asset']}")
    return {"source_tables_checked": len(evidence), "native_stringtables_checked": 1,
            "real_bundles_decoded": len(all_proofs),
            "texture_images_decoded": sum(len(p["textures"]) for p in all_proofs.values()),
            "original_and_fallback_mappings_checked": len(mappings), "writes": 0}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--assets", type=Path, help="read-only original assets root; never printed")
    args = parser.parse_args(argv)
    try:
        pack = load_pack()
        result = validate_content(*pack)
        if args.assets:
            result["assets_audit"] = audit_assets(args.assets, *pack)
        print(json.dumps({"issues": 0, **result}, ensure_ascii=False))
    except (ContentError, KeyError, ValueError, TypeError, OSError, IndexError) as exc:
        message = str(exc) if isinstance(exc, ContentError) else f"invalid content or unreadable input ({type(exc).__name__})"
        print(json.dumps({"issues": 1, "error": message}, ensure_ascii=False))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
