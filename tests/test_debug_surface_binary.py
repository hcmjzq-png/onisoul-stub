"""Regression for ECMA primitive signatures rejected by the old Mono verifier."""
from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.build_debug_surface import unpack
from tools.oni_il import AssemblyModel


@unittest.skipUnless(os.environ.get("ONI_DEBUG_SURFACE_BUNDLE"), "requires the locally built F8 bundle")
class DebugSurfaceBinaryTest(unittest.TestCase):
    def test_primitive_field_signatures_and_hooks(self):
        entries = unpack(Path(os.environ["ONI_DEBUG_SURFACE_BUNDLE"]).read_bytes())
        with TemporaryDirectory() as directory:
            assembly = Path(directory) / "Assembly-CSharp.dll"
            assembly.write_bytes(entries[assembly.name])
            model = AssemblyModel(assembly)
            expected = {"visible": b"\x06\x02", "authorized": b"\x06\x02", "retryAt": b"\x06\x0c",
                        "tab": b"\x06\x08", "expectedInstance": b"\x06\x0e"}
            for index, field in enumerate(model.md.Field.rows, 1):
                if model.resolve_field_token(0x04000000 | index).startswith("OniDebugSurface::"):
                    name = str(field.Name)
                    if name in expected:
                        self.assertEqual(bytes(field.Signature.value), expected.pop(name), name)
            self.assertFalse(expected)
            found, native_guards, full_test = set(), {}, set()
            for rid, owner, row in model.iter_method_rows():
                if (owner, str(row.Name)) in {("ClockTimer", "OnGUI"), ("BattleEnvironment", "Start")}:
                    body = model.body_for_rid(rid)
                    self.assertEqual(sum(bool(target and target.owner == "OniDebugSurface" and target.name in {"Install", "BeforeBattle"})
                                         for target in (model.instruction_target(i) for i in body.body.instructions)), 1)
                    found.add(owner)
                if owner in {"DebugMakeEquipMenu", "DebugFindItemInfoMenu", "DebugMakeCharacterMenu"} and str(row.Name) == "OnGUI":
                    body = model.body_for_rid(rid)
                    native_guards[owner] = sum(bool(target and target.owner == "OniDebugSurface" and target.name == "NativeEnabled")
                                               for target in (model.instruction_target(i) for i in body.body.instructions))
                if owner == "BattleFullTestScene" and str(row.Name) in {"load", "save"}:
                    body = model.body_for_rid(rid)
                    calls = [target.name for target in (model.instruction_target(i) for i in body.body.instructions)
                             if target and target.owner == "OniDebugSurface"]
                    self.assertIn("NativeEnabled" if str(row.Name) == "load" else "SaveFullTestFile", calls)
                    full_test.add(str(row.Name))
            self.assertEqual(found, {"ClockTimer", "BattleEnvironment"})
            self.assertEqual(native_guards, {"DebugMakeEquipMenu": 2, "DebugFindItemInfoMenu": 2, "DebugMakeCharacterMenu": 2})
            self.assertEqual(full_test, {"load", "save"})


if __name__ == "__main__":
    unittest.main()
