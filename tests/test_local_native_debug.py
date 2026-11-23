import hashlib
import lzma
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.build_local_native_debug import build
from tools.oni_il import AssemblyModel, parse_unity_web_data
from tools.repair_unityweb_lzma import layout


def assembly_bytes(bundle: bytes) -> bytes:
    payload = lzma.decompress(bundle[layout(bundle)[0]:], format=lzma.FORMAT_ALONE)
    assembly = next(entry for entry in parse_unity_web_data(payload).entries
                    if entry.name == "Assembly-CSharp.dll")
    return payload[assembly.offset:assembly.end]


class LocalNativeDebugTest(unittest.TestCase):
    @unittest.skipUnless(os.environ.get("ONI_NATIVE_DEBUG_TEST_BUNDLE"),
                         "requires the local input bundle")
    def test_patch_is_limited_to_original_observation_controls(self):
        source = Path(os.environ["ONI_NATIVE_DEBUG_TEST_BUNDLE"])
        expected = {
            ("BattleEnvironment", "Start"), ("BattleTestButtons", ".ctor"),
            ("BattleTestButtons", "Start"),
            ("ClockTimer", ".ctor"), ("ClockTimer", "OnGUI"),
            ("GlobalDebugMenu", ".cctor"), ("GlobalDebugMenu", "Update"),
            ("PoliticDebugMenu", "OnGUI"), ("PoliticDebugMenu", "Update"),
            ("Quest", "OnGUI"),
        }
        initial = source.read_bytes()
        with TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "app.unity3d"
            build(source, output, hashlib.sha256(initial).hexdigest())
            before = assembly_bytes(initial)
            after = assembly_bytes(output.read_bytes())
            self.assertEqual(len(before), len(after))
            (root / "before.dll").write_bytes(before)
            (root / "after.dll").write_bytes(after)
            original = AssemblyModel(root / "before.dll")
            patched = AssemblyModel(root / "after.dll")
            restored = bytearray(after)
            changed = set()
            for rid, owner, row in original.iter_method_rows():
                key = owner, str(row.Name)
                if key not in expected:
                    continue
                body = original.body_for_rid(rid)
                updated = patched.body_for_rid(rid)
                region = slice(body.code_start, body.code_end)
                self.assertEqual((updated.code_start, updated.code_end),
                                 (body.code_start, body.code_end))
                self.assertNotEqual(before[region], after[region], key)
                restored[region] = before[region]
                changed.add(key)
            self.assertEqual(changed, expected)
            self.assertEqual(bytes(restored), before)
