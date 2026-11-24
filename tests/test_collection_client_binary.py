"""Exercise the actual built local PC assembly, including its Hashtable local."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.build_debug_surface import unpack
from tools.oni_il import AssemblyModel


@unittest.skipUnless(os.environ.get("ONI_COLLECTION_CLIENT_BUNDLE"), "requires the built local PC bundle")
class CollectionClientBinaryTest(unittest.TestCase):
    def test_nonce_uses_initialized_request_and_survives_rpc_retries(self):
        entries = unpack(Path(os.environ["ONI_COLLECTION_CLIENT_BUNDLE"]).read_bytes())
        with TemporaryDirectory() as directory:
            assembly = Path(directory) / "Assembly-CSharp.dll"
            assembly.write_bytes(entries[assembly.name])
            model = AssemblyModel(assembly)
            methods = {(owner, str(row.Name)): rid for rid, owner, row in model.iter_method_rows()}
            closure = "mypageCollectionWork/<execReward>c__AnonStorey3F2"
            ctor = model.body_for_rid(methods[closure, ".ctor"]).body.instructions
            self.assertEqual(sum(bool(target and target.owner == "System.Guid" and target.name == "NewGuid")
                                 for target in (model.instruction_target(i) for i in ctor)), 1)
            for name in ("getJewelSeriesReward", "getArtifactSeriesReward"):
                instructions = model.body_for_rid(methods["WebApiClient", name]).body.instructions
                slot = next(index for index, i in enumerate(instructions) if i.opcode.name == "ldstr"
                            and model.instruction_string(i) == "operationId")
                # The new Hashtable is initialized in local 1. Local 0 is the
                # later httpCall argument and is null at the injection point.
                self.assertEqual(instructions[1].opcode.name, "stloc.1")
                self.assertEqual(instructions[slot - 1].opcode.name, "ldloc")
                self.assertEqual(instructions[slot - 1].operand.index, 1)
                self.assertFalse(any(i.opcode.name == "stloc.0" for i in instructions[:slot]))
            for name in ("<>m__841", "<>m__842"):
                instructions = model.body_for_rid(methods[closure, name]).body.instructions
                fields = [model.resolve_field_token(i.operand.value) for i in instructions if i.opcode.name == "ldfld"]
                self.assertEqual(fields.count(closure + "::oniCollectionOperationId"), 1)
                self.assertFalse(any(target and target.name == "NewGuid"
                                     for target in (model.instruction_target(i) for i in instructions)))
