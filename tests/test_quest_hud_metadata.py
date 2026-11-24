import importlib.util
import os
from pathlib import Path
import unittest

from tools.port_ps3_quest_prefabs import toggle_button_schema
from tools.repair_quest_hud import repair


@unittest.skipUnless(importlib.util.find_spec("UnityPy"), "requires optional media dependencies")
class QuestHudMetadataTest(unittest.TestCase):
    def native_nodes(self):
        from UnityPy.helpers.TypeTreeHelper import TypeTreeNode
        fields = ((1, "vector", "layers", -1), (2, "Array", "Array", -1),
                  (3, "SInt32", "size", 4), (3, "PPtr<$SpriteRoot>", "data", 8),
                  (4, "SInt32", "m_FileID", 4), (4, "SInt32", "m_PathID", 4))
        return [TypeTreeNode(m_Level=level, m_Type=kind, m_Name=name, m_ByteSize=size,
                             m_Index=index, m_TypeFlags=0, m_Version=1, m_MetaFlag=2048)
                for index, (level, kind, name, size) in enumerate(fields)]

    def test_toggle_uses_pc_pointer_vector_without_mutating_template(self):
        nodes = self.native_nodes()
        result = toggle_button_schema(nodes)
        self.assertEqual((result[0].m_Type, result[0].m_Name), ("vector", "buttons_"))
        self.assertEqual((result[3].m_Type, result[3].m_Name), ("PPtr<$UIButton>", "data"))
        self.assertEqual((nodes[0].m_Name, nodes[3].m_Type), ("layers", "PPtr<$SpriteRoot>"))
        self.assertEqual([n.m_Level for n in result], [1, 2, 3, 3, 4, 4])

    def test_rejects_struct_array_and_incompatible_pointer_layout(self):
        for index, attribute, value in ((0, "m_Type", "EZCameraSettings"),
                                        (3, "m_Type", "Generic Mono"), (4, "m_Name", "wrong")):
            with self.subTest(index=index):
                nodes = self.native_nodes()
                setattr(nodes[index], attribute, value)
                with self.assertRaises(ValueError):
                    toggle_button_schema(nodes)

    def test_repair_rejects_unrecognized_bundle(self):
        with self.assertRaisesRegex(ValueError, "unrecognized"):
            repair(b"unverified")

    @unittest.skipUnless(os.environ.get("ONI_QUEST_HUD_TEST_BUNDLE"), "requires local converted HUD")
    def test_actual_hud_keeps_every_object_payload_and_repairs_both_toggles(self):
        result, proof = repair(Path(os.environ["ONI_QUEST_HUD_TEST_BUNDLE"]).read_bytes())
        self.assertEqual(proof["changed_metadata_objects"], [731, 733])
        self.assertGreater(proof["preserved_payloads"], 300)
        self.assertNotEqual(proof["source_sha256"], proof["sha256"])
        with self.assertRaisesRegex(ValueError, "unrecognized"):
            repair(result)
