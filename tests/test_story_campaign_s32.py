"""Offline all-400 geometry + state machine; opt-in read-only real-table preflight."""
from __future__ import annotations

from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.business.story_campaign_rules import (
    ChapterKey, PERMANENT_LEDGERS, advance_step, all_keys, archive_history, batch_id,
    can_complete, candidates, complete_run, is_unlocked, new_run, parse_layout,
    report_lookup, script_name, settle_battle, successor,
)
from tools.story_campaign_manifest_gen_s32 import (
    SPECIALS, SourceTables, build_manifest, expand_sections, manifest_layout,
)
from tools.story_campaign_template_gen import audit_raster, generate, required_visuals

ROOT = Path(__file__).resolve().parents[1]


def load_manifest() -> dict:
    return json.loads((ROOT/"config/story-campaign-manifest-s32.json").read_text(encoding="utf-8"))


def size(value: dict) -> int:
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())


def archive_simulation(repeats: int = 1) -> tuple[dict, int]:
    """15 sizeable feeds/chapter, permanent full reward receipts retained separately."""
    permanent = {k:{} for k in PERMANENT_LEDGERS}
    save = dict(schemaVersion=32, permanent=permanent, runs={}, battleReports={}, nextEncounterSequence=1)
    full_size, sequence = 0, 0
    for cycle in range(repeats):
        for key in all_keys():
            sequence += 1
            rid = f"run-{sequence}"
            permanent = save["permanent"]
            permanent["firstClear"].setdefault(str(key), {"receipt":f"first-{key.ordinal}","gold":500})
            permanent["collection"].setdefault(str(key), {"items":["A","B","C","D"],"receipt":f"collect-{key.ordinal}"})
            permanent["claims"].setdefault(str(key), {"receipt":f"claim-{key.ordinal}","settled":True})
            if key.chapter == 10:
                permanent["episodeRewards"].setdefault(f"{key.quest}_{key.episode}", {"receipt":f"ep-{key.ordinal}"})
            if key.chapter == 10 and key.episode == 5:
                permanent["questRewards"].setdefault(str(key.quest), {"receipt":f"quest-{key.quest}"})
            run = dict(runId=rid, sequence=sequence, key=str(key), status="completed", rewardsSettled=True,
                       paidSteps=list(range(1,16)), eventHistory=[dict(step=s, details="event"*20) for s in range(1,16)])
            save["runs"][rid] = run
            full_size += size(run)
            for step in range(1,16):
                enc = (sequence-1)*15 + step
                report = dict(runId=rid, sequence=enc, winner="attacker", clientFeed={"rounds":"battle-data-"*600})
                save["battleReports"][f"enc-{enc}"] = report
                full_size += size(report)
            save["nextEncounterSequence"] = sequence*15+1
            save = archive_history(save)
    return save, full_size + size(save["permanent"])


class CampaignS32Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = load_manifest()
        cls.chapters = {c["key"]:c for c in cls.manifest["chapters"]}
        cls.fixtures = json.loads((ROOT/"tests/fixtures/story_campaign_s32_cases.json").read_text(encoding="utf-8"))["cases"]

    def layout(self, key: str) -> dict:
        return manifest_layout(self.manifest, self.chapters[key])

    def walk(self, layout: dict, *, prefer_enemy: bool = False, stop: int = 15) -> dict:
        run = new_run(layout, "test-run")
        for step in range(1, stop+1):
            row = layout["sections"][layout["stepSections"][step-1]-1]
            choices = candidates(row)
            slot = next((s for s,e in choices if prefer_enemy and e[1]==6), choices[0][0])
            before = deepcopy(run)
            run = advance_step(layout, run, slot)
            self.assertEqual(before["step"], step-1)
            if run["pending"]:
                self.assertFalse(can_complete(layout,run))
                run = settle_battle(layout,run,run["pending"]["encounterId"],"attacker")
        return run

    def test_all_400_layouts_and_independent_terminal_fixture(self):
        modes = {}
        steps, sections = 0, 0
        for key, chapter in self.chapters.items():
            with self.subTest(key=key):
                layout = self.layout(key)
                steps += layout["steps"]
                sections += len(layout["sections"])
                self.assertEqual(layout["steps"], 15)
                self.assertEqual(layout["stepSections"], list(range(1,16)))
                self.assertEqual(layout["costs"], chapter["costs"])
                self.assertEqual(layout["terminalMode"], chapter["terminalMode"])
                self.assertEqual(layout["bossSteps"], chapter["bossSteps"])
                self.assertEqual(layout["sections"][-1]["stepCount"], -1)
                if layout["terminalMode"] != "terminal_boss":
                    modes[key] = (layout["terminalMode"],layout["bossSteps"])
        self.assertEqual((len(self.chapters),steps,sections),(400,6000,6000))
        self.assertEqual(modes,SPECIALS)
        for fixture in self.fixtures:
            layout = self.layout(fixture["key"])
            self.assertEqual(layout["terminalMode"],fixture["terminalMode"])
            self.assertEqual(layout["bossSteps"],fixture["bossSteps"])
            monsters = [e[3] for r in layout["sections"] for _,e in candidates(r) if e[1]==7]
            self.assertEqual(monsters,[fixture["bossMonsterId"]] if fixture["bossMonsterId"] else [])

    def test_full_campaign_victory_completion_and_sequential_unlock(self):
        completed = set()
        for key in all_keys():
            self.assertTrue(is_unlocked(key,completed))
            after = successor(key)
            if after:
                self.assertFalse(is_unlocked(after,completed))
            layout = self.layout(str(key))
            run = self.walk(layout,prefer_enemy=True)
            self.assertTrue(can_complete(layout,run))
            run = complete_run(layout,run)
            self.assertEqual(run["status"],"completed")
            self.assertEqual(run["wonBossSteps"],layout["bossSteps"])
            self.assertEqual(complete_run(layout,run),run)
            completed.add(str(key))
        self.assertEqual(len(completed),400)
        self.assertIsNone(successor(ChapterKey(8,5,10)))
        for q in range(1,8):
            self.assertEqual(successor(ChapterKey(q,5,10)),ChapterKey(q+1,1,1))
        self.assertEqual(self.manifest["episodes"][-1]["nextId"],"9_1")
        self.assertIsNone(self.manifest["episodes"][-1]["enabledNextId"])
        self.assertFalse(is_unlocked(ChapterKey(2,1,1),{str(ChapterKey(1,5,10))}))

    def test_four_exceptions_every_enemy_and_boss_loss_blocks_completion(self):
        for key in SPECIALS:
            layout = self.layout(key)
            for step,row in enumerate(layout["sections"],1):
                for slot,event in candidates(row):
                    if event[1] not in {6,7}:
                        continue
                    with self.subTest(key=key,step=step,slot=slot):
                        before = self.walk(layout,stop=step-1)
                        pending = advance_step(layout,before,slot)
                        with self.assertRaises(ValueError):
                            advance_step(layout,pending,slot)
                        with self.assertRaises(ValueError):
                            settle_battle(layout,pending,"other-run","attacker")
                        lost = settle_battle(layout,pending,pending["pending"]["encounterId"],"defender")
                        self.assertEqual(lost["status"],"defeated")
                        self.assertFalse(can_complete(layout,lost))
                        with self.assertRaises(ValueError):
                            complete_run(layout,lost)
                        with self.assertRaises(ValueError):
                            advance_step(layout,lost,slot)
                        won = settle_battle(layout,pending,pending["pending"]["encounterId"],"attacker")
                        self.assertEqual(can_complete(layout,won),step==15)
                        self.assertEqual(won["status"],"won_unclaimed" if step==15 else "in_progress")
            for stop in range(15):
                self.assertFalse(can_complete(layout,self.walk(layout,stop=stop)))
            self.assertTrue(can_complete(layout,self.walk(layout)))

    def test_regular_terminal_boss_loss_and_snapshot_validation(self):
        layout = self.layout("story/1/1/1")
        run = self.walk(layout,stop=14)
        pending = advance_step(layout,run,1)
        self.assertFalse(can_complete(layout,pending))
        lost = settle_battle(layout,pending,pending["pending"]["encounterId"],"defender")
        self.assertFalse(can_complete(layout,lost))
        for mutate in (lambda r:r.update(layoutDigest="changed"), lambda r:r.update(paidMask=0),
                       lambda r:r.update(resolvedMask=0), lambda r:r.update(wonBossSteps=[15])):
            bad = deepcopy(run); mutate(bad)
            with self.assertRaises(ValueError):
                can_complete(layout,bad)
        with self.assertRaises(ValueError):
            advance_step(layout,run,15)

    def test_layout_rejects_broken_cost_count_chain_and_boss_mixture(self):
        chapter = self.chapters["story/3/4/10"]
        rows = expand_sections(self.manifest,chapter)
        indexes = {"3_4":dict(enable=True,clientEnable=True,areaCount=10,areaStep10=15)}
        for field,value in (("cost",""),("stepCount",0),("nextId","none")):
            bad = deepcopy(rows); bad["4_10_1"][field] = value
            with self.assertRaises(ValueError):
                parse_layout(indexes,bad,ChapterKey(3,4,10))
        bad = deepcopy(rows); bad["4_10_10"]["event2"]=[10,4,"none","none","none","none","none"]
        with self.assertRaises(ValueError):
            parse_layout(indexes,bad,ChapterKey(3,4,10))

    def test_key_range_batch_and_script_dispatch_no_collisions(self):
        names = set()
        for key in all_keys():
            self.assertEqual(ChapterKey.parse(str(key)),key)
            self.assertTrue(is_unlocked(key,map(str,all_keys()),batch_id(key)))
            self.assertFalse(is_unlocked(key,map(str,all_keys()),batch_id(key)-1))
            for suffix in ("01","pending","explore","completed"):
                names.add(script_name(key,suffix))
        self.assertEqual(len(names),1600)
        self.assertEqual([b["chapterCount"] for b in self.manifest["batches"]],[20,30,50,50,100,100,50])
        for invalid in ("story/9/1/1","story/0/1/1","story/1/6/1","story/1/1/11","story/01/1/1"):
            with self.assertRaises(ValueError):
                ChapterKey.parse(invalid)
        with self.assertRaises(ValueError):
            ChapterKey(True,1,1)

    def test_missing_descriptions_reward_and_script_disagreements_are_honest(self):
        descriptions = self.manifest["missingDescriptions"]
        self.assertEqual(set(descriptions),{f"QUEST_1_MSG_{q}_{c}_DESC" for q in range(6,9) for c in range(1,6)})
        self.assertTrue(all(d["source_status"]=="author_completed" and d["original_missing"] for d in descriptions.values()))
        counts = self.manifest["counts"]
        self.assertEqual((counts["rewardReferences"],counts["uniqueRewardIds"]),(46514,1800))
        self.assertEqual(counts["aggregateRewardPayloadsPending"],48)
        self.assertNotIn("9",counts["positiveEventCounts"])
        self.assertNotIn("10",counts["positiveEventCounts"])
        self.assertTrue(self.manifest["sourceDisagreements"]["rewardNamedSlotsContainingScripts"])

    def test_templates_reproducible_all_chapters_no_placeholders_real_visual_proof(self):
        stored = json.loads((ROOT/"config/story-campaign-templates-s32.json").read_text(encoding="utf-8"))
        inventory = {v["replacement"]:v["proof"] for v in stored["visuals"].values()}
        generated = generate(self.manifest,inventory)
        self.assertEqual(generated,stored)
        self.assertEqual(generated["summary"]["chapters"],400)
        self.assertEqual(generated["summary"]["pages"],2000)
        self.assertEqual(generated["summary"]["transparentPlaceholders"],0)
        self.assertNotIn("剧情生成中",json.dumps(generated,ensure_ascii=False))
        self.assertEqual(set(generated["visuals"]),required_visuals(self.manifest))
        for visual in generated["visuals"].values():
            self.assertGreater(visual["proof"]["visiblePixels"],0)
            self.assertGreater(visual["proof"]["alphaExtrema"][1],0)
            self.assertNotIn(":",visual["proof"]["sourceFile"])
        override = {"story/8/5/10":dict(pages=[dict(id="a",stage="before",speaker="玩家",text="前方就是归途。"),
            dict(id="z",stage="after",speaker="玩家",text="同伴都已平安归来。")])}
        edited = generate(self.manifest,inventory,override)
        self.assertEqual(edited["chapters"][-1]["source_status"],"author_completed")
        self.assertEqual(edited["chapters"][:-1],stored["chapters"][:-1])
        override["story/8/5/10"]["pages"][0]["text"]="剧情生成中"
        with self.assertRaises(ValueError):
            generate(self.manifest,inventory,override)

    def test_raster_gate_rejects_transparent_and_flat_art(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Pillow optional offline media dependency unavailable")
        with TemporaryDirectory() as temp:
            image = Image.new("RGBA",(32,32),(0,0,0,0))
            path = Path(temp)/"image.png"; image.save(path)
            with self.assertRaises(ValueError):
                audit_raster(path,"qbg-test")
            image.paste((40,40,40,255),(0,0,32,32)); image.save(path)
            with self.assertRaises(ValueError):
                audit_raster(path,"qbg-test")
            image.putpixel((10,10),(220,40,60,255)); image.save(path)
            self.assertEqual(audit_raster(path,"qbg-test")["visiblePixels"],1024)

    def test_archive_400_chapters_size_and_all_permanent_ledgers_survive(self):
        saved, original_bytes = archive_simulation()
        self.assertEqual(len(saved["permanent"]["firstClear"]),400)
        self.assertEqual(len(saved["permanent"]["collection"]),400)
        self.assertEqual(len(saved["permanent"]["episodeRewards"]),40)
        self.assertEqual(len(saved["permanent"]["questRewards"]),8)
        self.assertEqual(len(saved["permanent"]["claims"]),400)
        self.assertEqual(len(saved["runs"]),2)
        self.assertLessEqual(len(saved["battleReports"]),38)
        self.assertEqual(sum(s["runs"] for s in saved["runSummaries"].values()),398)
        self.assertGreater(original_bytes,30_000_000)
        self.assertLess(size(saved),600_000)
        permanent = deepcopy(saved["permanent"])
        self.assertEqual(archive_history(saved)["permanent"],permanent)
        self.assertEqual(archive_history(saved),saved)
        repeated, _ = archive_simulation(2)
        self.assertEqual(repeated["permanent"],permanent)
        self.assertLess(size(repeated)-size(saved),10_000)
        self.assertEqual(report_lookup(saved,"enc-1",1),dict(status="archived",replayable=False))
        self.assertEqual(report_lookup(saved,"enc-6000",6000)["winner"],"attacker")

    def test_archive_pins_pending_and_unclaimed_never_migrates_legacy(self):
        save = dict(schemaVersion=32,permanent={k:{"sentinel":{"receipt":"keep"}} for k in PERMANENT_LEDGERS},
                    runs={},battleReports={},unknown={"keep":[1,2,3]})
        for i,status in enumerate(("in_progress","pending_battle","won_unclaimed","defeated","completed"),1):
            save["runs"][str(i)] = dict(sequence=i,key="story/3/4/10",status=status,rewardsSettled=True)
            save["battleReports"][str(i)] = dict(sequence=i,runId=str(i),winner="attacker",clientFeed={"a":i})
        original=deepcopy(save)
        compact=archive_history(save,keep_runs=0,keep_reports=0)
        self.assertEqual(save,original)
        self.assertEqual(set(compact["runs"]),{"1","2","3"})
        self.assertEqual(set(compact["battleReports"]),{"1","2","3"})
        self.assertEqual(compact["permanent"],save["permanent"])
        self.assertEqual(compact["unknown"],save["unknown"])
        # Retained active report beats retirement high-water mark.
        self.assertEqual(report_lookup(compact,"1",1)["clientFeed"],{"a":1})
        save["runs"]["5"]["rewardsSettled"]=False
        with self.assertRaises(ValueError):
            archive_history(save)
        with self.assertRaises(ValueError):
            archive_history(dict(schemaVersion=2))

    @unittest.skipUnless(os.environ.get("ONI_CAMPAIGN_S32_TABLES"),"set ONI_CAMPAIGN_S32_TABLES for read-only real-table preflight")
    def test_real_tables_exact_manifest_reproduction(self):
        fresh = build_manifest(SourceTables(Path(os.environ["ONI_CAMPAIGN_S32_TABLES"])))
        self.assertEqual(fresh,self.manifest)


if __name__ == "__main__":
    unittest.main()
