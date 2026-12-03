"""Opt-in offline patch verification against an already extracted PC assembly."""
import os
from pathlib import Path
import shutil
import subprocess
from unittest import TestCase

from tools.oni_il import AssemblyModel

ROOT = Path(__file__).resolve().parents[1]
CSC = Path(os.environ.get("WINDIR", "C:/Windows")) / "Microsoft.NET/Framework/v4.0.30319/csc.exe"


class GiganticSceneExitPatchTests(TestCase):
    def test_only_native_scene_callbacks_are_patched_and_load_in_unity_mono(self):
        from tempfile import TemporaryDirectory

        names = ("ONISOUL_GIGANTIC_EXIT_ASSEMBLY", "ONISOUL_GIGANTIC_EXIT_CECIL", "ONISOUL_GIGANTIC_EXIT_MONO")
        if not CSC.is_file() or any(not os.environ.get(name) for name in names):
            self.skipTest("requires CSC and extracted PC assembly, Cecil and Unity Mono")
        original, cecil, mono = (Path(os.environ[name]).resolve(strict=True) for name in names)
        refs = original.parent

        def run(*args: object) -> str:
            result = subprocess.run(list(map(str, args)), capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            return result.stdout

        with TemporaryDirectory(prefix="onisoul-gigantic-exit-") as folder:
            out = Path(folder)
            helper = out / "SceneExit.dll"
            candidate = out / "Assembly-CSharp.dll"
            patcher = out / "patch.exe"
            probe = out / "mono-probe.exe"
            shutil.copy2(cecil, out / cecil.name)
            run(CSC, "/nologo", "/noconfig", "/nostdlib", "/optimize+", "/target:library", "/out:" + str(helper),
                *("/reference:" + str(path) for path in (original, refs / "mscorlib.dll", refs / "UnityEngine.dll")),
                ROOT / "tools/client_gigantic_scene_exit.cs")
            run(CSC, "/nologo", "/optimize+", "/out:" + str(patcher), "/reference:" + str(cecil),
                ROOT / "tools/patch_debug_surface.cs", ROOT / "tools/patch_gigantic_scene_exit.cs")
            self.assertIn("Patched five native scene callbacks", run(patcher, original, helper, candidate))
            run(CSC, "/nologo", "/platform:x86", "/out:" + str(probe), ROOT / "tools/verify_item25_mono.cs")

            model = AssemblyModel(candidate)
            callbacks, helper_tokens = [], []
            for rid, owner, row in model.iter_method_rows():
                token = f"{model.method_token(rid):08x}"
                if owner.startswith("giganticRaidBossScene") and row.Rva:
                    calls = (model.instruction_target(i) for i in model.body_for_rid(rid).body.instructions)
                    if any(call and call.owner == "OniGiganticSceneExit" and call.name == "Consume" for call in calls):
                        callbacks.append(token)
                if owner.startswith("OniGiganticSceneExit") and str(row.Name) in {"Consume", "RefusalMessage", "MoveNext"}:
                    helper_tokens.append(token)
            self.assertEqual(len(callbacks), 5)
            self.assertEqual(len(helper_tokens), 3)
            self.assertIn("assembly_loaded=true; game_code_executed=false", run(probe, mono, refs, candidate,
                                                                           *callbacks, *helper_tokens))
