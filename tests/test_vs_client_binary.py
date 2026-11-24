"""Check the actual compatibility assembly rather than matching patch source."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.build_debug_surface import unpack
from tools.oni_il import AssemblyModel


@unittest.skipUnless(os.environ.get("ONI_VS_CLIENT_BUNDLE"), "requires the built local VS client bundle")
class VsClientBinaryTest(unittest.TestCase):
    def test_five_intents_keep_identity_outside_retry_and_use_initialized_hashtables(self):
        entries = unpack(Path(os.environ["ONI_VS_CLIENT_BUNDLE"]).read_bytes())
        with TemporaryDirectory() as folder:
            path = Path(folder) / "Assembly-CSharp.dll"
            path.write_bytes(entries[path.name])
            model = AssemblyModel(path)
            methods = {(owner, str(row.Name)): rid for rid, owner, row in model.iter_method_rows()}
            closures = {"<onGetRivals>c__AnonStorey240", "<getParameterFromServerForDebug>c__AnonStorey313",
                        "<setParameter_as_VS>c__AnonStorey31E", "<executeSkipBattle>c__Iterator158"}
            observed = {str(row.TypeName): row for row in model.pe.net.mdtables.TypeDef.rows
                        if str(row.TypeName) in closures}
            self.assertEqual(set(observed), closures)
            for row in observed.values():
                self.assertTrue(row.Flags.tdNestedAssembly)
                self.assertFalse(row.Flags.tdNestedPrivate)
            for number in range(5):
                owner = "OniVsIntent" + str(number)
                constructor = model.body_for_rid(methods[owner, ".ctor"]).body.instructions
                invoke = model.body_for_rid(methods[owner, "Invoke"]).body.instructions
                self.assertEqual(sum(bool(t and t.owner == "System.Guid" and t.name == "NewGuid")
                                     for t in (model.instruction_target(i) for i in constructor)), 1)
                self.assertFalse(any(t and t.name == "NewGuid" for t in (model.instruction_target(i) for i in invoke)))
                fields = [model.resolve_field_token(i.operand.value) for i in invoke if i.opcode.name == "ldfld"]
                self.assertIn(owner + "::operationId", fields)
            for name, local in (("executeBattle", 2), ("receiveEventsTrophy", 1)):
                instructions = model.body_for_rid(methods["WebApiClient", name]).body.instructions
                index, = [i for i, ins in enumerate(instructions) if ins.opcode.name == "ldstr"
                          and model.instruction_string(ins) == "operationId"]
                self.assertEqual(instructions[index - 1].opcode.name, "ldloc." + str(local))
                self.assertTrue(any(i.opcode.name == "stloc." + str(local) for i in instructions[:index]))
