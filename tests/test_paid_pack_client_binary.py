import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tools.build_debug_surface import unpack
from tools.oni_il import AssemblyModel


@unittest.skipUnless(os.environ.get("ONI_PAID_PACK_CLIENT_BUNDLE"), "requires built local paid-pack client")
class PaidPackClientBinaryTest(unittest.TestCase):
    def test_lifecycle_uses_existing_local_gate_and_real_token_http_transport(self):
        entries = unpack(Path(os.environ["ONI_PAID_PACK_CLIENT_BUNDLE"]).read_bytes())
        with TemporaryDirectory() as directory:
            path = Path(directory)/"Assembly-CSharp.dll"
            path.write_bytes(entries[path.name])
            model = AssemblyModel(path)
            methods = {(owner,str(row.Name)):rid for rid,owner,row in model.iter_method_rows()}
            def instructions(owner,name): return model.body_for_rid(methods[owner,name]).body.instructions
            calls = [model.instruction_target(i) for i in instructions("ClockTimer","OnGUI")]
            self.assertEqual([t.owner for t in calls if t and t.name == "Install"
                              and t.owner in {"OniPaidPackCompat", "OniDebugSurface"}],
                             ["OniPaidPackCompat","OniDebugSurface"])
            strings = lambda name: {model.instruction_string(i) for i in instructions("OniPaidPackCompat",name) if i.opcode.name == "ldstr"}
            self.assertTrue({"instance","authorized","OniDebugSurface"} <= strings("Allowed"))
            self.assertTrue({"WebApiClient","Token","httpCall","token"} <= strings("Send"))
            draw = instructions("OniPaidPackCompat","Draw")
            self.assertEqual(sum(bool(t and t.name == "NewGuid") for t in map(model.instruction_target,draw)),1)
            self.assertIn("operationId",strings("Draw"))
            self.assertIn("politic/boosterPack/buy", strings("Draw"))
            if ("OniPaidPackCompat", "RefreshPack") in methods:
                self.assertTrue({"debug/localPlayerTools", "packStatus"} <= strings("RefreshPack"))
            else:
                self.assertIn("politic/boosterPack/getRemains", strings("Draw"))
            self.assertIn("common/getPlayerParams",strings("OnReply"))
            self.assertTrue({"updateResources","updateCharacterCount"} <= strings("OnStatus"))
            self.assertTrue(any(t and t.name == "GetAssemblies" for t in map(model.instruction_target,
                instructions("OniPaidPackCompat","Type"))))
