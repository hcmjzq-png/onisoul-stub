import json
import os
from pathlib import Path
import unittest
from xml.etree import ElementTree as ET

from tools.build_navigator_expiry_compat import NAME, MESSAGE, build, script


class NavigatorExpiryCompatibilityTest(unittest.TestCase):
    def test_notice_resumes_town_after_message_instead_of_opening_selector(self):
        entry = ET.fromstring(script()).find(NAME)
        self.assertEqual(entry.find("message").attrib["id"], "local_expired")
        last = list(entry)[-1]
        self.assertEqual(last.attrib["id"], "politic_pushSelectAnswer")
        self.assertEqual(last.find("value_list/integer").text, "1")

    @unittest.skipUnless(os.environ.get("ONI_NAVIGATOR_NOTICE_TEMPLATE"), "requires installed PC startup script")
    def test_real_bundle_roundtrips_two_named_text_assets_and_pc_platform(self):
        import UnityPy

        blob = build(Path(os.environ["ONI_NAVIGATOR_NOTICE_TEMPLATE"]).read_bytes())
        bundle = UnityPy.load(blob)
        self.assertEqual(set(bundle.container), {NAME, NAME + "_stringtable.json"})
        for name, ptr in bundle.container.items():
            self.assertEqual(int(ptr.get_obj().platform), 7)
            self.assertEqual(ptr.read().m_Name, name)
        messages = json.loads(bytes(bundle.container[NAME + "_stringtable.json"].read().m_Script))
        self.assertEqual(messages["message"]["local_expired"]["JP"], MESSAGE)
