import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from tools.build_debug_surface import unpack
from tools.oni_il import AssemblyModel


@unittest.skipUnless(os.environ.get("ONI_GIGANTIC_CLIENT_BUNDLE"), "requires built compatibility client")
class GiganticClientBinaryTest(unittest.TestCase):
    def test_scheduled_native_icon_and_battle_result_are_bound_before_http_retry(self):
        entries=unpack(Path(os.environ["ONI_GIGANTIC_CLIENT_BUNDLE"]).read_bytes())
        with TemporaryDirectory() as folder:
            path=Path(folder)/"Assembly-CSharp.dll";path.write_bytes(entries[path.name])
            model=AssemblyModel(path)
            methods={(owner,str(row.Name)):rid for rid,owner,row in model.iter_method_rows()}
            def body(owner,name):return model.body_for_rid(methods[owner,name]).body.instructions
            def strings(name):return {model.instruction_string(i) for i in body("OniGiganticCompat",name) if i.opcode.name=="ldstr"}
            self.assertIn("common/getEventStatuses",strings("Poll"))
            self.assertIn("PoliticEventGiganticRaidBossButton",strings("OnEvent"))
            self.assertNotIn("OniDebugSurface",strings("Allowed"))
            self.assertTrue({"GIGANTIC_RAIDBOSS_BATTLE","eventId","operationId",
                "giganticRaidBoss/getGiganticRaidBossBattleResult"}<=strings("Prepare"))
            http=body("WebApiClient","httpCall")
            call=model.instruction_target(http[2])
            self.assertEqual((call.owner,call.name),("OniGiganticCompat","Prepare"))
            click=model.instruction_target(body("PoliticButton","goGiganticRaidBoss")[0])
            self.assertEqual((click.owner,click.name),("OniGiganticCompat","OpenFromTown"))
            self.assertNotIn("debug/forceProgressGiganticPhase",strings("OnEvent"))

    def test_client_only_uses_normal_entry_and_info_http_not_local_phase_values(self):
        entries=unpack(Path(os.environ["ONI_GIGANTIC_CLIENT_BUNDLE"]).read_bytes())
        with TemporaryDirectory() as folder:
            path=Path(folder)/"Assembly-CSharp.dll";path.write_bytes(entries[path.name])
            model=AssemblyModel(path)
            methods={(owner,str(row.Name)):rid for rid,owner,row in model.iter_method_rows()}
            def strings(name):
                return {model.instruction_string(i) for i in model.body_for_rid(methods["OniPaidPackCompat",name]).body.instructions if i.opcode.name=="ldstr"}
            self.assertTrue({"giganticRaidBoss/entryGiganticRaidBoss","giganticRaidBoss/getGiganticRaidBossInformation"}<=strings("DrawGigantic"))
            self.assertTrue({"phase","chain","hp","monsterId","chainTimeLeft"}<=strings("OnGiganticReply"))
            self.assertFalse(any(s.startswith("debug/") for s in strings("DrawGigantic")))
