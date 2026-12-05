"""Add the deck-card patch to an approved Tier 3 app using the shipped x86 Mono."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_country_fix import pack_app, replace_entry
from tools.build_item25_client import ASSEMBLY, compare, digest, offline_output, unpack
from tools.build_widescreen_client import run
from tools.verify_il_bodies import verify_assembly

TOOLS = Path(__file__).resolve().parent


def build(app: Path, expected_sha256: str, cecil: Path, webplayer: Path, csc: Path, output: Path) -> dict:
    output = offline_output(output)
    source = app.read_bytes()
    if digest(source)["sha256"] != expected_sha256.lower():
        raise ValueError("source SHA256 differs from the approved baseline")
    body, entries, _ = unpack(source)
    mono_root = webplayer / "mono/Stable3.x.x"
    player_lib = webplayer / "player/Stable3.x.x/Data/lib"
    with TemporaryDirectory(prefix="oni-deck-build-") as scratch:
        work = Path(scratch)
        for directory in (mono_root / "Data/lib", player_lib):
            for library in directory.glob("*.dll"):
                shutil.copyfile(library, work / library.name)
        for name, data in entries.items():
            if name.endswith(".dll"):
                (work / name).write_bytes(data)
        helper = work / "OniDeckCards.dll"
        dll_names = ("mscorlib.dll", "System.Core.dll", "UnityEngine.dll", "Assembly-CSharp-firstpass.dll", ASSEMBLY)
        run([csc, "/nologo", "/noconfig", "/nostdlib", "/optimize+", "/target:library", "/out:" + str(helper),
             *("/reference:" + str(work / name) for name in dll_names), TOOLS / "client_deck_cards.cs"])
        patched = work / "patched.dll"
        tokens = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                      "-File", TOOLS / "patch_deck_cards.ps1", "-Original", work / ASSEMBLY,
                      "-Helper", helper, "-Output", patched, "-CecilPath", cecil]).splitlines()
        if not tokens or any(len(token) != 8 or not token.startswith("06") for token in tokens):
            raise ValueError("missing patched and added method tokens")
        replaced, offset = replace_entry(body, ASSEMBLY, patched.read_bytes())
        candidate = pack_app(source, replaced, offset)
        proof = compare(source, candidate)
        verified = work / ASSEMBLY
        verified.write_bytes(unpack(candidate)[1][ASSEMBLY])
        structural = verify_assembly(verified)
        if not structural["valid"]:
            raise ValueError(f"structural IL verification failed: {structural}")
        probe = work / "jit.exe"
        run([csc, "/nologo", "/platform:x86", "/out:" + str(probe), TOOLS / "verify_perf_tier3_mono.cs"])
        jit = run([probe, mono_root / "mono-1-vc.dll", work, verified, *tokens])
        if jit.count("original_mono_jit token=") != len(tokens):
            raise ValueError("the shipped Mono did not JIT every changed and added method")
    output.write_bytes(candidate)
    return {"sha256": proof["candidate"]["sha256"], "bytes": len(candidate),
            "jit_methods": len(tokens), "preserved_entries": len(proof["preserved_entries"])}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("app", "cecil", "webplayer", "csc", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--expected-sha256", required=True)
    args = parser.parse_args()
    print(json.dumps(build(args.app, args.expected_sha256, args.cecil, args.webplayer, args.csc, args.output)))
