from pathlib import Path
import os
import shutil
import subprocess

import pytest


ROOT = Path(__file__).resolve().parents[1]
WINDOWS_CSC = Path(os.environ.get("WINDIR", "C:/Windows")) / "Microsoft.NET/Framework/v4.0.30319/csc.exe"


def test_actual_f8_controls_lock_input_confirm_reset_and_route_replies(tmp_path):
    source = (ROOT / "tools/client_debug_surface.cs").read_text(encoding="utf-8")
    helper = tmp_path / "OniDebugSurface.cs"
    helper.write_text(source.replace("__ONI_NO_LOG_CALLBACK__", "true"), encoding="utf-8-sig")
    harness = ROOT / "tests/fixtures/player_debug_client.cs"
    binary = tmp_path / "PlayerDebug.exe"
    if os.name == "nt" and WINDOWS_CSC.is_file():
        args = [str(WINDOWS_CSC), "/nologo", "/codepage:65001", f"/out:{binary}"]
        run = [str(binary)]
    elif shutil.which("mcs") and shutil.which("mono"):
        args = ["mcs", f"-out:{binary}"]
        run = ["mono", str(binary)]
    else:
        pytest.skip("requires Windows C# compiler or Mono")
    result = subprocess.run([*args, str(helper), str(harness)], capture_output=True, timeout=30)
    assert result.returncode == 0, (result.stdout + result.stderr).decode(errors="replace")
    result = subprocess.run(run, capture_output=True, timeout=10)
    assert result.returncode == 0, (result.stdout + result.stderr).decode(errors="replace")
