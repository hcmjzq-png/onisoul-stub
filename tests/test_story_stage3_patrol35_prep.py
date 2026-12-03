"""Content-only gates; real-table checks opt in through ONISOUL_REAL_TABLE_DIR.

No game, database, service, GUI, network, or runtime asset writes are needed.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import unittest


ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "config/story-patrol-ch3-5-dialogue.json"
REFERENCE = ROOT / "config/story-patrol-dialogue-s23.json"
EXPECTED = [f"story/1/{e}/{a}" for e in (3, 4, 5) for a in range(1, 11)]
TEXT_SOURCES = {"translated_from_original", "author_completed"}


def unique_pairs(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key: " + key)
        result[key] = value
    return result


def read_pack() -> dict:
    return json.loads(PACK.read_text(encoding="utf-8"), object_pairs_hook=unique_pairs)


def require(ok: bool, detail: str) -> None:
    if not ok:
        raise ValueError(detail)


def reward_slots(row: dict) -> list[dict]:
    return [{"slot": n, "group": row[f"group{n}"],
             "ratio_min": row[f"ratio{n}min"], "ratio_max": row[f"ratio{n}max"],
             "item_id": row[f"itemId{n}"], "count_min": row[f"count{n}min"],
             "count_max": row[f"count{n}max"]}
            for n in range(1, 11) if row.get(f"itemId{n}")]


def validate(pack: dict) -> None:
    require(pack["runtime_integrated"] is False, "content-only scope")
    require(pack["source_status"] in TEXT_SOURCES, "pack provenance")
    chapters, audit = pack["chapters"], pack["audit"]
    require([c["id"] for c in chapters] == EXPECTED and pack["chapter_count"] == 30,
            "chapter coverage or duplicate ID")
    require(pack["page_count"] == sum(len(c["pages"]) for c in chapters), "page count")
    require(set(audit["sections"]) == {f"{e}_{a}_{s}" for e in (3, 4, 5)
            for a in range(1, 11) for s in range(1, 16)}, "section coverage")
    require(set(audit["chapters"]) == set(EXPECTED), "chapter facts coverage")
    page_ids, bodies, referenced_rewards, original_scripts = set(), set(), set(), set()
    for chapter in chapters:
        cid = chapter["id"]
        fact = audit["chapters"][cid]
        require(cid == f"story/1/{chapter['episode']}/{chapter['chapter']}", "chapter identity")
        require(chapter["source"] == chapter["source_status"] in TEXT_SOURCES, "chapter provenance")
        require(chapter["provenance"]["original_area_title"] is None
                and chapter["provenance"]["title_source_status"] == "author_completed", "invented original title")
        require(chapter["provenance"]["original_text_available"] is False
                and chapter["source_status"] == "author_completed", "unsupported original transcript")
        require(chapter["provenance"]["original_script_names"] == fact["original_script_names"], "original script references")
        original_scripts.update(fact["original_script_names"])
        rows = [audit["sections"][sid] for sid in fact["source_section_ids"]]
        require(len(rows) == 15 and [r["sectionNo"] for r in rows] == list(range(1, 16)), "section ordering")
        require([r["stepCount"] for r in rows] == [1] * 14 + [-1], "terminal sentinel")
        require(fact["step_count"] == 15 and rows[0]["cost"] == fact["cost_per_step"] == 1
                and all(r["cost"] == "" for r in rows[1:]) and fact["total_cost"] == 15, "cost inheritance")
        events = [(r["id"], r[f"event{n}"]) for r in rows for n in range(1, 11)
                  if len(r[f"event{n}"]) > 1]
        boss = [(sid, e[3]) for sid, e in events if e[1] == 7]
        require(boss == [(rows[-1]["id"], chapter["boss_table_key"])]
                and fact["boss_id"] == chapter["boss_table_key"], "boss identity or location")
        mids = sorted({e[3] for _, e in events if e[1] in (6, 7)})
        require(mids == fact["monster_ids"] == fact["missing_enemy_attack_defence"], "enemy stats coverage")
        require(all(audit["monsters"][m]["attack"] is None
                    and audit["monsters"][m]["defence"] is None for m in mids), "fabricated enemy stats")
        require(fact["special_events"]["demon_pool"]["table_candidates"] == sum(e[1] == 4 for _, e in events)
                and fact["special_events"]["chest"]["table_candidates"] == 0
                and fact["special_events"]["obstacle"]["table_candidates"] == 0
                and {e[1] for _, e in events} <= {1, 2, 3, 4, 6, 7}, "special event classification")
        rewards = fact["rewards"]
        require([rewards[k] for k in ("firstClearReward", "clearReward", "itemComplete")]
                == [rows[0][k] for k in ("firstClearReward", "clearReward", "itemComplete")], "chapter rewards")
        require(rewards["collection_targets"] == [rows[0][f"item{n}"] for n in range(1, 5)], "four collection slots")
        event_rewards = sorted({v for _, e in events for v in e[3:]
                                if isinstance(v, str) and v.startswith("quest_1_0001_")})
        require(event_rewards == rewards["event_reward_ids"], "event reward closure")
        referenced_rewards.update(event_rewards)
        referenced_rewards.update(rewards[k] for k in ("firstClearReward", "clearReward", "itemComplete", "episode_first_clear"))
        require(fact["missing_backgrounds"] == [n for n in fact["backgrounds"]
                if audit["assets"]["qbg/" + n]["status"] != "available"], "background missing list")
        require(fact["missing_portraits"] == [n for n in sorted({audit["monsters"][m]["row"]["images"] + "_01_3_01" for m in mids})
                if audit["assets"]["cch/" + n]["status"] != "available"], "portrait missing list")
        pages = chapter["pages"]
        require({p["phase"] for p in pages} == {"opening", "progression", "before_battle", "battle", "after_battle", "ending"}, "dialogue phases")
        require(sum(p["render_mode"] == "battle_annotation" for p in pages) == 1, "single battle annotation")
        for index, page in enumerate(pages):
            pid, text = page["id"], page["text_cn"]
            require(pid not in page_ids, "duplicate page ID")
            page_ids.add(pid)
            require(isinstance(text, str) and bool(text.strip()) and bool(re.search(r"[\u3400-\u9fff]", text)), "empty or non-Chinese dialogue")
            require(not any(ord(c) < 32 or 127 <= ord(c) < 160 or 0xD800 <= ord(c) <= 0xDFFF for c in text)
                    and not any(c in text for c in ("@", "\ufffd", "锟斤拷", "剧情生成中")), "illegal dialogue control or corruption")
            if page["render_mode"] == "message":
                require(text not in bodies, "duplicate spoken dialogue")
                bodies.add(text)
            require(page["source"] == page["source_status"] in TEXT_SOURCES
                    and bool(page["source_note"]) and bool(page["provenance"]), "page provenance")
            require(page["source_status"] == "author_completed"
                    and page["provenance"]["original_text_available"] is False, "unsupported translated dialogue")
            speaker = pack["speakers"].get(page["speaker_id"])
            require(speaker is not None and speaker["display_name"] == page["display_name"]
                    and page["show_name"] is (page["speaker_id"] != "narrator"), "speaker mapping")
            require(page["background"] in fact["backgrounds"], "background outside chapter")
            require(page["next"] == (pages[index + 1]["id"] if index + 1 < len(pages) else None), "page continuation")
        require(not chapter["choice_points"], "unwitnessed choices")
    require(set(audit["original_scripts"]) == original_scripts and not any(audit["original_scripts"].values()), "script scan drift")
    referenced_rewards.add(audit["milestones"]["arc_reward"]["reward_id"])
    require(set(audit["rewards"]) == referenced_rewards, "reward pool coverage")
    require(len(audit["milestones"]["arc_reward"]["requires_all_chapters"]) == 50, "arc reward requires fifty chapters")
    for pool in audit["country_pools"].values():
        require(set(pool["countries"]) == {f"country{n:02}" for n in range(1, 48)}, "country reward coverage")
    foot = audit["footsteps"]
    require(foot["terrain_count"] == 4 and foot["variant_count"] == 12
            and set(foot["mapping"]) == {"1", "2", "3", "4"}, "footstep terrain mapping")
    clips = {r["fileName"] for rows in foot["mapping"].values() for r in rows}
    require(len(clips) == 12 and any(set(o["clips"]) == clips and all(
        c["container_present"] and c["payload_bytes"] > 0 for c in o["clips"].values())
        for o in foot["observations"]), "footstep payload evidence")


class Patrol35OfflineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.pack = read_pack()

    def test_thirty_chapters_rewards_provenance_and_media_closure(self) -> None:
        validate(self.pack)

    def test_merged_s23_field_names_and_types_are_preserved(self) -> None:
        reference = json.loads(REFERENCE.read_text(encoding="utf-8"))
        self.assertEqual(self.pack["schema"], reference["schema"])
        for key, value in reference.items():
            self.assertIn(key, self.pack)
            self.assertIsInstance(self.pack[key], type(value))
        for chapter in self.pack["chapters"]:
            for key, value in reference["chapters"][0].items():
                self.assertIn(key, chapter)
                self.assertIsInstance(chapter[key], type(value))
            for page in chapter["pages"]:
                for key, value in reference["chapters"][0]["pages"][0].items():
                    self.assertIn(key, page)
                    if key == "next":
                        self.assertTrue(page[key] is None or isinstance(page[key], str))
                    else:
                        self.assertIsInstance(page[key], type(value))
        for sid, row in self.pack["speakers"].items():
            self.assertEqual(set(row), set(reference["speakers"][sid]))
            for key in ("display_name", "source_name", "portrait"):
                self.assertEqual(row[key], reference["speakers"][sid][key])

    def test_missing_requested_reference_is_disclosed_without_fabricated_schema(self) -> None:
        provenance = self.pack["provenance"]
        self.assertEqual(provenance["requested_reference_status"], "absent_at_baseline")
        # The archived digest used CRLF. Reconstruct those bytes on either checkout.
        reference_bytes = REFERENCE.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
        self.assertEqual(provenance["schema_reference_sha256"], hashlib.sha256(reference_bytes).hexdigest())
        # If a later main introduces the requested file, compare it explicitly.
        named = ROOT / provenance["requested_reference"]
        if named.is_file():
            new = json.loads(named.read_text(encoding="utf-8"))
            self.assertEqual(set(new["chapters"][0]), set(reference["chapters"][0]))

    def rejected(self, change, reason: str) -> None:
        pack = deepcopy(self.pack)
        change(pack)
        with self.assertRaisesRegex(ValueError, reason):
            validate(pack)

    def test_missing_or_duplicate_chapter_is_rejected(self) -> None:
        self.rejected(lambda p: p["chapters"].pop(), "chapter coverage")
        self.rejected(lambda p: p["chapters"].__setitem__(1, p["chapters"][0]), "chapter coverage")

    def test_duplicate_json_keys_are_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            json.loads('{"chapters":{"story/1/3/1":{},"story/1/3/1":{}}}', object_pairs_hook=unique_pairs)

    def test_empty_control_corrupt_and_repeated_dialogue_are_rejected(self) -> None:
        for value in (" ", "正文\x00", "正文@", "正文\ufffd", "正文\x85", "剧情生成中"):
            with self.subTest(value=repr(value)):
                self.rejected(lambda p: p["chapters"][0]["pages"][0].__setitem__("text_cn", value), "dialogue")
        self.rejected(lambda p: p["chapters"][0]["pages"][1].__setitem__("text_cn", p["chapters"][0]["pages"][0]["text_cn"]), "duplicate spoken")

    def test_falsely_claiming_original_translation_is_rejected(self) -> None:
        self.rejected(lambda p: p["chapters"][0].update(source="translated_from_original", source_status="translated_from_original"), "unsupported original")
        self.rejected(lambda p: p["chapters"][0]["pages"][0].update(source="translated_from_original", source_status="translated_from_original"), "unsupported translated")

    def test_phase_speaker_and_continuation_damage_are_rejected(self) -> None:
        self.rejected(lambda p: p["chapters"][0]["pages"][0].__setitem__("phase", "unread"), "dialogue phases")
        self.rejected(lambda p: p["chapters"][0]["pages"][0].__setitem__("speaker_id", "unread"), "speaker mapping")
        self.rejected(lambda p: p["chapters"][0]["pages"][0].__setitem__("next", "another_chapter"), "continuation")

    def test_enemy_stats_and_special_events_cannot_be_invented(self) -> None:
        self.rejected(lambda p: p["audit"]["monsters"]["q_boss_0001_21"].__setitem__("attack", 100), "fabricated enemy")
        self.rejected(lambda p: p["audit"]["chapters"][EXPECTED[0]]["special_events"]["chest"].__setitem__("table_candidates", 1), "special event")

    def test_collection_slot_event_reward_and_arc_qualification_cannot_be_dropped(self) -> None:
        self.rejected(lambda p: p["audit"]["chapters"][EXPECTED[0]]["rewards"]["collection_targets"].pop(), "four collection")
        self.rejected(lambda p: p["audit"]["chapters"][EXPECTED[0]]["rewards"]["event_reward_ids"].pop(), "event reward closure")
        self.rejected(lambda p: p["audit"]["milestones"]["arc_reward"]["requires_all_chapters"].pop(), "fifty chapters")

    def test_footsteps_require_all_twelve_nonempty_objects(self) -> None:
        def break_clip(pack: dict) -> None:
            for observation in pack["audit"]["footsteps"]["observations"]:
                observation["clips"]["footstep_01"]["payload_bytes"] = 0
        self.rejected(break_clip, "footstep payload")

    def test_native_builder_consumes_the_page_shape_without_runtime_assets(self) -> None:
        from tools.build_patrol_story import compile_chapter
        import xml.etree.ElementTree as ET
        for source in self.pack["chapters"]:
            chapter = dict(source, _speakers=self.pack["speakers"], _branches=[], _visual_names={})
            available = {p["background"] for p in source["pages"]} | {"cch1_90077_01_3_01"}
            _, xml, messages, _, missing = compile_chapter(chapter, {}, available, source["pages"][0]["background"], 15)
            ET.fromstring(xml)
            self.assertFalse(missing)
            expected = Counter(p["text_cn"] + "@" for p in source["pages"] if p["render_mode"] == "message")
            self.assertEqual(Counter(row["JP"] for row in messages.values()), expected)


class Patrol35RealTableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        configured = os.environ.get("ONISOUL_REAL_TABLE_DIR")
        if not configured:
            raise unittest.SkipTest("set ONISOUL_REAL_TABLE_DIR to opt into read-only original tables")
        directory = Path(configured).resolve()
        if not directory.is_dir():
            raise AssertionError("configured real-table directory does not exist")
        cls.pack, cls.tables = read_pack(), {}
        for name, proof in cls.pack["audit"]["table_sources"].items():
            if proof["text_asset"]:
                from tools.verify_story_s31_content import AssetReader
                cls.tables[name] = AssetReader(directory.parent).table(name, proof)
                continue
            raw = (directory / Path(proof["path"]).name).read_bytes()
            if hashlib.sha256(raw).hexdigest() != proof["sha256"]:
                raise AssertionError("original table bytes differ: " + name)
            try:
                parsed = json.loads(raw)
            except ValueError:
                text = raw.decode("utf-8-sig")
                try:
                    parsed = json.loads(re.sub(r",\s*([}\]])", r"\1", text))
                except ValueError:
                    if not name.endswith("Message"):
                        raise
                    records = {}
                    for match in re.finditer(r'"([^"\n]+)"\s*:\s*(\{[^{}]*\})', text):
                        try:
                            records[match[1]] = json.loads(re.sub(r",\s*}$", "}", match[2]))
                        except ValueError:
                            continue  # Unreferenced malformed original descriptions.
                    parsed = {"message": records}
            cls.tables[name] = parsed.get(name, parsed.get("message"))

    def test_all_450_original_section_rows_and_thirty_bosses_match(self) -> None:
        original = {k: r for k, r in self.tables["quest_1_0001"].items() if r["chapterNo"] in (3, 4, 5)}
        self.assertEqual(self.pack["audit"]["sections"], original)

    def test_original_episode_titles_enemy_names_and_hp_match(self) -> None:
        for table in ("quest_1_indexMessage", "monsterMessage"):
            for key, row in self.pack["audit"]["text_hints"][table].items():
                self.assertEqual(row, self.tables[table][key])
        for ep, row in self.pack["audit"]["episodes"].items():
            self.assertEqual(row["index_row"], self.tables["quest_1_index"][f"1_{ep}"])
            self.assertEqual(row["title_from_table"], self.tables["quest_1_indexMessage"][f"QUEST_1_MSG_1_{ep}_NAME"]["tw"])
            self.assertEqual(row["description_from_table"], self.tables["quest_1_indexMessage"][f"QUEST_1_MSG_1_{ep}_DESC"]["tw"])
        for mid, row in self.pack["audit"]["monsters"].items():
            self.assertEqual(row["row"], self.tables["monster_story_1"][mid])
            self.assertEqual(row["name_cn"], self.tables["monsterMessage"][row["row"]["name"]]["tw"])

    def test_every_reward_slot_quantity_group_probability_and_country_matches(self) -> None:
        for rid, row in self.pack["audit"]["rewards"].items():
            self.assertEqual(row["slots"], reward_slots(self.tables[row["source_table"]][rid]))
        for row in self.pack["audit"]["country_pools"].values():
            self.assertEqual(row["countries"], {k: v for k, v in self.tables["reward99_country"][row["source_key"]].items() if k.startswith("country")})

    def test_music_footstep_cast_and_voice_group_rows_match(self) -> None:
        audit = self.pack["audit"]
        for key, row in audit["music"].items():
            self.assertEqual(row, self.tables["music"][key])
        for rows in audit["footsteps"]["mapping"].values():
            for row in rows:
                self.assertEqual(row, self.tables["soundEffect"][row["id"]])
        cast = audit["quest_character"]
        self.assertEqual(cast["row"], self.tables["questCharacter"][cast["table_key"]])
        self.assertEqual(cast["voice_row"], self.tables["questCharacterVoice"][str(cast["row"]["voiceId"])])
        for key, row in audit["voice_groups"].items():
            self.assertEqual(row, self.tables["characterVoice"][key])

    def test_optional_media_observations_still_match_read_only_sources(self) -> None:
        pc = os.environ.get("ONISOUL_REAL_ASSET_DIR")
        source = os.environ.get("ONISOUL_REAL_SOURCE_DIR")
        if not pc or not source:
            self.skipTest("set ONISOUL_REAL_ASSET_DIR and ONISOUL_REAL_SOURCE_DIR to check media evidence")
        roots = {"pc_bundles": Path(pc) / "bundles", "source_archive": Path(source)}
        observations = [o for row in self.pack["audit"]["assets"].values() for o in row["observations"]]
        observations += self.pack["audit"]["footsteps"]["observations"]
        seen = set()
        for row in observations:
            key = (row["root"], row["path"])
            if key in seen:
                continue
            seen.add(key)
            relative = Path(row["path"])
            self.assertFalse(relative.is_absolute())
            self.assertNotIn("..", relative.parts)
            blob = (roots[row["root"]] / relative).read_bytes()
            self.assertEqual(hashlib.sha256(blob).hexdigest(), row["sha256"], row["path"])


if __name__ == "__main__":
    unittest.main()
