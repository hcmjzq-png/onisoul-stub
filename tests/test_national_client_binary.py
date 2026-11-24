import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.build_debug_surface import unpack
from tools.oni_il import AssemblyModel


@unittest.skipUnless(os.environ.get("ONI_NATIONAL_CLIENT_BUNDLE"), "requires built national compatibility client")
class NationalClientBinaryTest(unittest.TestCase):
    def test_normal_donation_retains_intent_and_reads_real_shared_rank(self):
        entries=unpack(Path(os.environ["ONI_NATIONAL_CLIENT_BUNDLE"]).read_bytes())
        with TemporaryDirectory() as folder:
            path=Path(folder)/"Assembly-CSharp.dll";path.write_bytes(entries[path.name])
            model=AssemblyModel(path)
            methods={(owner,str(row.Name)):rid for rid,owner,row in model.iter_method_rows()}
            def body(name):return model.body_for_rid(methods["OniPaidPackCompat",name]).body.instructions
            def strings(name):return {model.instruction_string(i) for i in body(name) if i.opcode.name=="ldstr"}
            self.assertTrue({"common/dedicate","common/getBriefOfNationalPower","operationId","item11_0000101","gold"}<=strings("DrawNation"))
            self.assertEqual(sum(bool(t and t.name=="NewGuid") for t in map(model.instruction_target,body("DrawNation"))),1)
            self.assertTrue({"ranking/getBriefOfNationalPower","common/getPlayerParams"}<=strings("OnNationReply"))
            clock=model.body_for_rid(methods["ClockTimer","OnGUI"]).body.instructions
            calls=[t.owner for t in map(model.instruction_target,clock) if t and t.name=="Install"]
            self.assertEqual(calls[:2],["OniPaidPackCompat","OniDebugSurface"])
            self.assertEqual(calls.count("OniPaidPackCompat"),1)
