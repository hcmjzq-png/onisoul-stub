"""Execute the real C# OnReply; GUI methods remain inert test signatures."""
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

ROOT = Path(__file__).resolve().parents[1]
CSC = shutil.which("csc") or str(Path(os.environ.get("WINDIR", "C:/Windows")) /
                              "Microsoft.NET/Framework64/v4.0.30319/csc.exe")


@skipUnless(os.name == "nt" and Path(CSC).is_file(), "requires installed Windows .NET C# compiler")
class GiganticEnvelopeTests(TestCase):
    def test_installed_native_scene_preserves_original_entry_and_result_paths(self):
        with TemporaryDirectory() as folder:
            binary = Path(folder)/"NativeSceneHarness.exe"
            compiled = subprocess.run([CSC, "/nologo", "/warn:0",
                "/define:ONI_GIGANTIC_NATIVE_SCENE", "/out:"+str(binary),
                str(ROOT/"tools/client_gigantic_compat.cs"),
                str(ROOT/"tests/fixtures/client_gigantic_envelope_harness.cs")],
                capture_output=True, timeout=30)
            self.assertEqual(compiled.returncode, 0, compiled.stdout.decode(errors="replace"))
            result = subprocess.run([str(binary)], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            self.assertIn(b"native scene and original town/result paths preserved", result.stdout)
            self.assertIn(b"6 actual OnReply envelope cases passed", result.stdout)

    def test_recoverable_failure_does_not_follow_enrollment_success_or_hide_reason(self):
        with TemporaryDirectory() as folder:
            binary = Path(folder)/"EnvelopeHarness.exe"
            compiled = subprocess.run([CSC, "/nologo", "/warn:0", "/out:"+str(binary),
                str(ROOT/"tools/client_gigantic_compat.cs"),
                str(ROOT/"tests/fixtures/client_gigantic_envelope_harness.cs")],
                capture_output=True, timeout=30)
            self.assertEqual(compiled.returncode, 0, compiled.stdout.decode(errors="replace"))
            result = subprocess.run([str(binary)], capture_output=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))
            self.assertIn(b"6 actual OnReply envelope cases passed", result.stdout)
