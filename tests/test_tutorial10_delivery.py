"""Generated tutorial instructions drive real registry RPCs on in-memory saves."""
from copy import deepcopy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from app.business.story_completion_facts import episode_facts
from app.business.story_rewards import LEDGER
from tests.test_story_tutorial import PARAMS, TutorialHarness
from tools.build_tutorial10_delivery import (
    CONTENT, GROUP, NAME, compile_tutorial, script_groups, stage_delivery, validate_flow, verify_delivery,
)
from tools.build_tutorial_q0_assets import bundle_name, review_destination


class NativeFlow:
    """Bounded XML interpreter; only rendering/native coroutine effects are mocked.

    transitionBattle follows the real native stepCount==0 recovery request.
    processQuestResult maps to the actual production checkCompleteQuestEx RPC.
    It cannot establish Unity camera animation timing or audible sound.
    """
    def __init__(self, case, *, clicks=0, native_boss=True, points=True, auto=False):
        self.case, self.clicks, self.native_boss, self.points = case, clicks, native_boss, points
        self.auto = auto
        groups = script_groups(json.loads(CONTENT.read_bytes()))
        self.prefixes = {name for scripts in groups.values() for name in scripts}
        self.seq = list(ET.fromstring(groups[GROUP][NAME][0]).find(NAME))
        self.labels = {n.get("id"): i for i, n in enumerate(self.seq) if n.tag == "label"}
        self.variables, self.calls, self.dialogue, self.payments = {}, [], [], []
        self.handles, self.loaded = set(), set()
        self.last_event, self.native_steps, self.recovery = 0, 0, ""
        self.encounter = None

    def call(self, node):
        name = node.get("id")
        args = [self.eval(v) for v in node.find("value_list")] if node.find("value_list") is not None else []
        self.calls.append((name, args))
        case = self.case
        if name == "quest_start":
            before = case.saved()
            found = case.okay(case.call("getQuestEncount", {})).get("story")
            if found:
                self.encounter = found["encountId"]
            if found and found["step"] == 10 and self.native_boss:
                self.last_event = 7  # Native startQuest Boss short-circuit.
            else:
                self.recovery = case.okay(case.call("getQuestBossPunish", dict(PARAMS, step=(case.active_run() or {}).get("step", 0))))["script"]
            case.assertEqual(before, case.saved())
        elif name == "quest_getPunishScriptName":
            result, self.recovery = self.recovery, ""
            return result
        elif name == "quest_localCurrentStep":
            return (case.active_run() or {}).get("step", 0)
        elif name == "quest_getLastEventId":
            return self.last_event
        elif name == "quest_localCanStep":
            return int(self.points)
        elif name == "quest_QuestButtonWait":
            if self.clicks == 0 and not self.auto:
                return "input_wait"
            self.clicks = max(0, self.clicks - 1)
        elif name == "quest_localStopAuto":
            self.auto = False
        elif name == "loadObject" or name == "loadChara":
            handle = len(self.handles) + 1
            self.handles.add(handle)
            return handle
        elif name == "waitLoad":
            self.loaded |= self.handles
        elif name == "quest_getNextBGImageName":
            return "qbg_for_next_cell"
        elif name == "quest_stepNext":
            case.assertEqual(len(args), 2)
            case.assertNotEqual(args[0], args[1])
            case.assertTrue(all(h in self.loaded and h != 0 for h in args))
            case.now += 2
            result = case.okay(case.call("executeQuestEx", dict(PARAMS)))
            self.native_steps += 1
            self.last_event = result["eventInfo"]["eventType"]
            self.encounter = result["eventInfo"].get("encountInfo", {}).get("encountId")
        elif name == "playScript":
            case.assertIn(args[0], self.prefixes)
            self.dialogue.append(args[0])
        elif name == "quest_transitionBattle":
            if self.native_steps == 0:
                before = case.saved()
                recovered = case.okay(case.call("executeQuestEx", dict(PARAMS)))
                self.encounter = recovered["eventInfo"]["encountInfo"]["encountId"]
                self.last_event = recovered["eventInfo"]["eventType"]
                case.assertEqual(case.saved(), before)
            return "battle"
        elif name == "quest_processQuestResult":
            self.payments.append(case.okay(case.call("checkCompleteQuestEx", dict(PARAMS))))
        elif name == "quest_transitionQuestSelect":
            return "finished"
        return None

    def eval(self, node):
        if node.tag == "call":
            return self.call(node)
        if node.tag == "var":
            return self.variables[node.text]
        if node.tag == "integer":
            return int(node.text)
        if node.tag == "float":
            return float(node.text)
        if node.tag == "boolean":
            return node.text == "true"
        return node.text

    def run(self):
        pc = 0
        for _ in range(4000):
            node = self.seq[pc]
            if node.tag == "goto":
                pc = self.labels[node.findtext("id")]
                continue
            if node.tag == "if":
                condition = node[0]
                left, right = map(self.eval, condition)
                if {"eq": left == right, "ge": left >= right, "gt": left > right}[condition.tag]:
                    pc = self.labels[node.findtext("goto/id")]
                    continue
            elif node.tag == "assign":
                self.variables[node.get("id")] = self.eval(node[0])
            elif node.tag == "call":
                result = self.call(node)
                if result in ("battle", "finished", "input_wait"):
                    return result
            pc += 1
        self.case.fail("unbounded tutorial loop")


class Tutorial10FlowTests(TutorialHarness):
    def test_generated_flow_completes_all_ten_cells_with_two_battles_and_dialogue(self):
        self.mission12()
        point = self.saved()["actionPoints"]["missionPoint"]["point"]
        first = NativeFlow(self, clicks=10)
        self.assertEqual(first.run(), "battle")
        self.assertEqual(self.active_run()["step"], 5)
        self.assertEqual(first.native_steps, 5)
        self.assertEqual(first.dialogue[0], "stq0_100010_00")
        self.assertEqual(first.dialogue[-1], "stq0_100010_05")
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        second = NativeFlow(self, clicks=5)
        self.assertEqual(second.run(), "battle")
        self.assertEqual(self.active_run()["step"], 10)
        self.assertEqual(second.native_steps, 5)
        self.assertIn("stq0_100010_05_s24_after_win", second.dialogue)
        self.assertIn("stq0_100010_07_s24_item_complete", second.dialogue)
        self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")
        result = NativeFlow(self)
        self.assertEqual(result.run(), "finished")
        self.assertTrue(result.payments[0]["reward"]["area"])
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], point - 10)
        self.assertEqual(self.active_run()["status"], "completed")
        names = [n for n, _ in result.calls]
        self.assertLess(names.index("quest_processQuestResult"), names.index("quest_playItemGainResult"))
        self.assertNotIn("quest_stepNext", names)

    def test_owner_pending10_claimed_mission12_resumes_exact_encounter_and_settles_once(self):
        self.mission12()
        self.advance(9)
        with patch("app.business.story_tutorial.randbelow", return_value=288139675 - 3000000):
            self.okay(self.execute())
        self.assertEqual((self.active_run()["step"], self.active_run()["status"], self.active_run()["encounterId"]),
                         (10, "pending_battle", 288139675))
        pending = self.saved()
        # Obtain a genuine task12 receipt in memory, then construct the reported
        # old-save inconsistency. No live save/DB is loaded, edited or reset.
        self.okay(self.battle())
        self.okay(self.call("checkCompleteQuestEx"))
        for target in ("finished", "closed"):
            self.okay(self.call("politic/mission/changeState", dict(missionIds=["po_mission_00012"], states=[target])))
        claimed = self.saved()
        for key in ("missions", "missionProgress", "missionRewards"):
            pending[key] = deepcopy(claimed[key])
        pending["actionPoints"]["missionPoint"]["point"] = 40
        self.states.save(pending, self.pid)
        self.mount()
        self.session, _ = self.service._issue_login("tutorial-qa")
        before = self.saved()
        history = deepcopy(self.active_run()["paidSteps"])
        for native_boss in (False, True):
            flow = NativeFlow(self, native_boss=native_boss)
            with patch("app.business.story_tutorial.randbelow", side_effect=AssertionError("encounter reroll")):
                self.assertEqual(flow.run(), "battle")
            self.assertEqual(flow.encounter, 288139675)
            self.assertEqual(flow.native_steps, 0)
            self.assertEqual(self.saved(), before)
        feed = self.okay(self.battle())
        self.assertEqual(feed["log"]["winner"], "attacker")
        self.assertEqual(self.battle(), feed)
        settlement = NativeFlow(self)
        self.assertEqual(settlement.run(), "finished")
        final = self.saved()
        self.assertEqual(final["actionPoints"]["missionPoint"]["point"], 40)
        self.assertEqual(len(self.active_run()["paidSteps"]), 10)
        self.assertEqual(self.active_run()["paidSteps"][:-1], history[:-1])
        self.assertEqual(self.active_run()["paidSteps"][-1]["operationId"], history[-1]["operationId"])
        self.assertEqual(final["missionRewards"], before["missionRewards"])
        self.assertEqual(final["missionProgress"], before["missionProgress"])
        self.assertEqual(final["missions"], before["missions"])
        added = set(final[LEDGER]) - set(before[LEDGER])
        self.assertEqual(added, {"tutorial:battle:288139675", "tutorial:q0:first"})
        self.assertEqual(final["resources"]["gold"]["amount"] - before["resources"]["gold"]["amount"],
                         sum(final[LEDGER][key]["goldDelta"] for key in added))
        self.assertEqual(len(episode_facts(final, 0, 1)), 1)
        self.assertIn("tutorial:q0:first", final[LEDGER])
        self.assertTrue(settlement.payments[0]["reward"]["area"])
        self.assertEqual(self.call("checkCompleteQuestEx")["reward"], dict(area={}, chapter={}, quest={}))
        self.assertEqual(self.call("politic/mission/changeState", dict(missionIds=["po_mission_00012"], states=["closed"]))["reward"], {})
        for key in ("items", "characters", "resources", "missionRewards", "missions", LEDGER):
            self.assertEqual(self.saved()[key], final[key])
        self.assertEqual(self.saved()["actionPoints"]["missionPoint"]["point"], 40)

    def test_reconnect_at_every_step_preserves_progress_and_continues(self):
        self.mission12()
        for step in range(1, 11):
            self.okay(self.execute())
            before = self.saved()
            self.mount()
            self.session, _ = self.service._issue_login("tutorial-qa")
            flow = NativeFlow(self)
            self.assertEqual(flow.run(), "battle" if step in (5, 10) else "input_wait")
            self.assertEqual(flow.native_steps, 0)
            self.assertEqual(self.saved(), before)
            if step in (5, 10):
                self.assertEqual(self.okay(self.battle())["log"]["winner"], "attacker")

    def test_shortage_blocks_on_new_input_without_advancing(self):
        self.mission12()
        before = self.saved()
        for mode in ("manual", "simple", "full"):
            flow = NativeFlow(self, clicks=1, points=False, auto=mode != "manual")
            self.assertEqual(flow.run(), "input_wait")
            self.assertEqual(self.saved(), before)
            names = [n for n, _ in flow.calls]
            self.assertEqual(names.count("quest_checkQuestActionPoint"), 1)
            self.assertEqual(names.count("quest_QuestButtonWait"), 2)
            self.assertNotIn("quest_stepNext", names)
            self.assertLess(names.index("quest_localStopAuto"), names.index("quest_checkQuestActionPoint"))
            self.assertFalse(flow.auto)


class Tutorial10DeliveryTests(unittest.TestCase):
    def test_xml_has_real_transition_handles_boss_recovery_and_settlement(self):
        content = json.loads(CONTENT.read_bytes())
        groups = script_groups(content)
        xml, _ = compile_tutorial(content)
        validate_flow(xml, groups)
        calls = list(ET.fromstring(xml).iter("call"))
        step = next(c for c in calls if c.get("id") == "quest_stepNext")
        self.assertEqual([(a.tag, a.text) for a in step.find("value_list")], [("var", "exploreBG"), ("var", "nextBG")])
        self.assertEqual(bundle_name(GROUP), "5aa91c62ae09b6c926259b021a2e71e7.unity3d")
        self.assertEqual(sum(len(entries) for entries in groups.values()), 18)
        self.assertEqual(sum(len(messages) for scripts in groups.values() for _, messages in scripts.values()), 55)

    def test_output_cannot_overlap_runtime_or_art_and_requires_new_directory(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for out in (root / "runtime", root / "runtime/other", root / "art/review", root):
                with self.assertRaisesRegex(ValueError, "overlap"):
                    review_destination(root / "runtime/assets/pc", root / "art", out)
            with self.assertRaisesRegex(ValueError, "explicit catalogue"):
                stage_delivery(root / "assets", root / "art", root / "review", "../r25")
            (root / "existing").mkdir()
            with self.assertRaisesRegex(ValueError, "new directory"):
                review_destination(root / "runtime/assets/pc", root / "art", root / "existing")

    def test_library_priority_over_stale_patrol_and_base_bundles(self):
        from app.transport.local_library_assets import LibraryOverlay
        from app.transport.static import StaticFiles

        relative = "stq/" + bundle_name(GROUP)
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            for directory, contents in ((root / "r25", b"fixed ten-cell script"),
                                        (root / "patrol-first-two", b"stale five-cell preview"),
                                        (root / "bundles", b"base script")):
                path = directory / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(contents)
            (root / "patrol-first-two/active.json").write_text("{}", encoding="utf-8")
            overlay = LibraryOverlay(root / "r25", frozenset({relative}), 0, 0)
            with patch("app.environment.identity", return_value={"environment": "local-test"}):
                files = StaticFiles(web_dir=root / "web", bundle_dir=root / "bundles", cache_dir=root / "cache",
                                    library_overlay=overlay, local_patrol_assets=True)
                for route in ("assets", "assets2"):
                    found = files.resolve(f"/client/pc/jp/{route}/{relative}")
                    self.assertEqual(found.path.read_bytes(), b"fixed ten-cell script")
                    self.assertEqual(found.path, (root / "r25" / relative).resolve())

    def test_validation_rejects_legacy_zero_handles_and_missing_boss_dispatch(self):
        groups = script_groups(json.loads(CONTENT.read_bytes()))
        xml = groups[GROUP][NAME][0]
        root = ET.fromstring(xml)
        values = root.find(".//call[@id='quest_stepNext']/value_list")
        for node in values:
            node.tag, node.text = "integer", "0"
        with self.assertRaisesRegex(ValueError, "background handles"):
            validate_flow(ET.tostring(root, encoding="unicode"), groups)
        root = ET.fromstring(xml)
        seq = root.find(NAME)
        for node in list(seq):
            if node.tag == "if" and node.findtext("eq/integer") == "7":
                seq.remove(node)
        with self.assertRaisesRegex(ValueError, "encounter branch"):
            validate_flow(ET.tostring(root, encoding="unicode"), groups)

    def test_optional_real_delivery_readback_and_tamper_rejection(self):
        setting = os.environ.get("ONISOUL_TUTORIAL10_REVIEW")
        if not setting:
            self.skipTest("set ONISOUL_TUTORIAL10_REVIEW to an offline delivery directory")
        try:
            import UnityPy  # noqa: F401
        except ImportError:
            self.skipTest("optional UnityPy required for real bundle readback")
        directory = Path(setting)
        if not (directory / "manifest.json").is_file():
            self.skipTest("configured offline delivery is unavailable")
        result = verify_delivery(directory)
        self.assertEqual((result["files"], result["url_checks"], result["issues"]), (11, 22, []))
        # Corruption checks operate only on a tiny disposable metadata fixture.
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            manifest = json.loads((directory / "manifest.json").read_bytes())
            manifest["files"].pop()
            (root / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "incomplete"):
                verify_delivery(root)


if __name__ == "__main__":
    unittest.main()
