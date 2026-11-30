"""Check the packaged Turf War entrypoints and actual Unity scene bindings."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.build_item25_client import ASSEMBLY, compare, unpack
from tools.oni_il import AssemblyModel


@unittest.skipUnless(os.environ.get("ONI_TURF_FIELD_PROOF"), "requires local Turf War build artifacts")
class TurfWarFieldBinaryTest(unittest.TestCase):
    def test_only_turf_war_enters_the_private_scene(self):
        root = Path(os.environ["ONI_TURF_FIELD_PROOF"])
        before = (root / "app-before.unity3d").read_bytes()
        after = (root / "client/app.unity3d").read_bytes()
        self.assertEqual(len(compare(before, after)["preserved_entries"]), 24)
        with TemporaryDirectory() as folder:
            path = Path(folder) / ASSEMBLY
            path.write_bytes(unpack(after)[1][ASSEMBLY])
            model = AssemblyModel(path)
            methods = {(owner, str(row.Name)): rid for rid, owner, row in model.iter_method_rows()}

            def body(owner, name):
                return model.body_for_rid(methods[(owner, name)]).body.instructions

            def strings(instructions):
                return {model.instruction_string(i) for i in instructions if i.opcode.name == "ldstr"}

            self.assertIn("turfWarBrief", strings(body("PoliticButton", "goTurfWarBrief")))
            entry = body("TurfWarDetailCenter", "onPushDecide")
            self.assertEqual(strings(entry) & {"vsSetting", "turfWarFieldLocal"}, {"turfWarFieldLocal"})
            self.assertIn("set_IsDecisiveBattle", {t.name for i in entry if (t := model.instruction_target(i))})
            for method in ("goBattle", "goBattleMission"):
                self.assertIn("vsSetting", strings(body("PoliticButton", method)))
            finish = body("BattleSkipBtn", "onFinishBattle")
            index, = [i for i, x in enumerate(finish) if model.instruction_string(x) == "turfWarFieldLocal"]
            guard = finish[index - 1]
            ordinary = finish[index + 2]
            self.assertEqual(guard.opcode.name, "bne.un")
            self.assertEqual(guard.operand, ordinary.offset)
            self.assertEqual(finish[index - 2].operand, 2)  # BattleCategory.Category.Tenkawakeme
            self.assertEqual(model.instruction_string(ordinary), "vsSetting")
            names = {t.name for i in body("decisiveBattleSituation", "setup") if (t := model.instruction_target(i))}
            self.assertIn("getName", names)
            self.assertNotIn("getAssetName", names)

    def test_new_scene_has_its_own_files_and_original_rendering_and_script_bindings(self):
        from tools.build_turf_war_field import FIELD, MAIN, filename
        from tools.port_ps3_battle_scene import ptrs
        from tools.port_ps3_quest_scene import load

        root = Path(os.environ["ONI_TURF_FIELD_PROOF"])
        normal = load(root / "vsSetting.unity3d", 7).files
        ordinary_prefabs = load(root / "vsSettingAssets.unity3d", 7).files
        field = load(root / "scene" / filename(FIELD), 7).files
        field_prefabs = load(root / "scene" / filename(FIELD + "Assets"), 7).files
        names = {name.casefold() for name in (*field, *field_prefabs)}
        self.assertEqual(len(names), len(field) + len(field_prefabs))
        self.assertFalse(names & {name.casefold() for name in (*normal, *ordinary_prefabs)})
        destination = field["BuildPlayer-" + FIELD]
        self.assertEqual(destination.objects[571].read_typetree()["assetFileName_"], [f"assets/scene/{FIELD}Assets.unity3d"])
        controller = destination.objects[637].read_typetree()
        for key, active in (("countryPanel_", 0), ("decisiveBattlePanel_", 1)):
            self.assertEqual(destination.objects[controller[key]["m_PathID"]].read_typetree()["m_IsActive"], active)
        # Preserve the streamed camera, input mask collider and original scene controller.
        for pid in (347, controller["maskObj_"]["m_PathID"], 637, 598):
            self.assertEqual(normal[MAIN].objects[pid].get_raw_data(), destination.objects[pid].get_raw_data())
        files = {name.casefold(): sf for name, sf in (field | field_prefabs).items()}
        for sf in files.values():
            for obj in sf.objects.values():
                for ref in ptrs(obj.read_typetree()):
                    file_id, path_id = ref["m_FileID"], ref["m_PathID"]
                    if not path_id:
                        continue
                    target = files.get(sf.externals[file_id - 1].path.casefold()) if file_id else sf
                    if target is not None:
                        self.assertIn(path_id, target.objects, (sf.name, obj.path_id, file_id, path_id))
