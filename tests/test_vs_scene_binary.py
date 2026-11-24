"""Check the converted scene's actual Unity field types, not the converter text."""
import os
from pathlib import Path
import unittest

from tools.port_ps3_quest_scene import load


@unittest.skipUnless(os.environ.get("ONI_VS_SCENE_BUNDLE"), "requires the converted local VS scene")
class VsSceneBinaryTest(unittest.TestCase):
    def test_pc_panel_position_survives_unity_deserialization(self):
        scene = load(Path(os.environ["ONI_VS_SCENE_BUNDLE"]), 7).files["BuildPlayer-vsSetting"]
        panels = [obj for obj in scene.objects.values() if obj.type.name == "MonoBehaviour"
                  and "panelPosition_" in obj.read_typetree()]
        self.assertEqual(len(panels), 1)
        component = panels[0]
        field, = [node for node in component.get_typetree_nodes() if node.m_Name == "panelPosition_"]
        # Generic PS3 Vector3 can be read by UnityPy but the PC player silently
        # leaves this field zero. The PC Unity type tree must say Vector3f.
        self.assertEqual(field.m_Type, "Vector3f")
        self.assertTrue(field.m_MetaFlag & 0x800)
        self.assertEqual(component.read_typetree()["panelPosition_"], dict(x=-320.0, y=-160.0, z=-0.5))
        self.assertNotEqual(component.read_typetree()["countryPanel_"]["m_PathID"], 0)
        self.assertNotEqual(component.read_typetree()["decisiveBattlePanel_"]["m_PathID"], 0)
        def transform(component_ref):
            game_object = scene.objects[scene.objects[component_ref["m_PathID"]].read_typetree()["m_GameObject"]["m_PathID"]]
            ref, = [c["second"] for c in game_object.read_typetree()["m_Component"] if c["first"] == 4]
            return scene.objects[ref["m_PathID"]].read_typetree()
        country, = [obj.read_typetree() for obj in scene.objects.values() if obj.type.name == "MonoBehaviour"
                    and "myAverage_" in obj.read_typetree()]
        record = transform(country["myAverage_"])
        record_label = scene.objects[record["m_Father"]["m_PathID"]].read_typetree()
        points = transform(country["myPoint_"])
        points_label = scene.objects[points["m_Father"]["m_PathID"]].read_typetree()
        # Right edge of the wins value must leave space before the next label.
        self.assertGreaterEqual(points_label["m_LocalPosition"]["x"] -
                                (record_label["m_LocalPosition"]["x"] + record["m_LocalPosition"]["x"]), 24)
        status, = [obj.read_typetree() for obj in scene.objects.values() if obj.type.name == "MonoBehaviour"
                   and "gainPoint_" in obj.read_typetree() and "name_" in obj.read_typetree()]
        self.assertEqual(scene.objects[status["name_"]["m_PathID"]].read_typetree()["m_Text"], "暂无邻国对手")
        for field in ("gainPoint_", "point_"):
            self.assertEqual(scene.objects[status[field]["m_PathID"]].read_typetree()["text"], "")
        buttons = {}
        for obj in scene.objects.values():
            if obj.type.name != "MonoBehaviour":
                continue
            row = obj.read_typetree()
            if "methodToInvoke" in row:
                owner = scene.objects[row["m_GameObject"]["m_PathID"]].read_typetree()["m_Name"]
                buttons[owner] = row["methodToInvoke"]
        self.assertEqual(buttons["upper"], "viewTopPlayerRanking")  # PC weekly span=0.
        self.assertEqual(buttons["player"], "viewPlayerRanking")    # PC daily span=1.
