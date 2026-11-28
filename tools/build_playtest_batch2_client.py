"""Build and verify the Item 65 UnityWeb candidate outside the installation."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_country_fix import pack_app, replace_entry
from tools.build_item25_client import ASSEMBLY, compare, digest, offline_output, references_to, unpack
from tools.build_widescreen_client import run
from tools.oni_il import AssemblyModel
from tools.verify_il_bodies import verify_assembly


def build(app: Path, expected: str, cecil: Path, references: Path, csc: Path, mono: Path, output: Path) -> dict:
    output = offline_output(output)
    source = app.read_bytes()
    if digest(source)["sha256"] != expected.lower():
        raise ValueError("source SHA256 differs from selected baseline")
    body, entries, _ = unpack(source)
    tools = Path(__file__).resolve().parent
    with TemporaryDirectory(prefix="oni65-build-") as temporary:
        folder = Path(temporary)
        references_to(folder, references, entries)
        helper, patched = folder / "OniPlaytest65.dll", folder / "patched.dll"
        compile_log = run([csc, "/nologo", "/noconfig", "/nostdlib", "/optimize+", "/codepage:65001",
                           "/target:library", "/out:" + str(helper),
                           *("/reference:" + str(folder / name) for name in (
                               "mscorlib.dll", "System.dll", "UnityEngine.dll", "Assembly-CSharp-firstpass.dll", ASSEMBLY)),
                           tools / "client_playtest_batch2.cs"])
        preservation = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                            tools / "patch_playtest_batch2.ps1", "-Original", folder / ASSEMBLY, "-Output", patched,
                            "-CecilPath", cecil, "-Helper", helper])
        modified, offset = replace_entry(body, ASSEMBLY, patched.read_bytes())
        candidate = pack_app(source, modified, offset)
        proof = compare(source, candidate)
        extracted = folder / "candidate.dll"
        extracted.write_bytes(unpack(candidate)[1][ASSEMBLY])
        structural = verify_assembly(extracted)
        if not structural["valid"]:
            raise ValueError("IL verification failed: " + str(structural))
        changed = set(preservation.splitlines()[1:])
        names = {line.split(" ", 1)[1].split("(", 1)[0] for line in changed}
        model = AssemblyModel(extracted)
        tokens = [f"{model.method_token(rid):08x}" for rid, owner, row in model.iter_method_rows()
                  if row.Rva and (owner.startswith("OniPlaytest65") or str(row.Name) in {
                      "oniCloseDaily65", "oniCriticalDownloads65", "oniScriptCriticalWait65"}
                      or f"{owner}::{row.Name}" in names)]
        probe = folder / "jit.exe"
        run([csc, "/nologo", "/platform:x86", "/out:" + str(probe), tools / "verify_item25_mono.cs"])
        jit = run([probe, mono, folder, extracted, *tokens])
        if "assembly_loaded=true; game_code_executed=false" not in jit or jit.count(" ok") != len(tokens):
            raise ValueError("Original Mono verification incomplete")
        if app.read_bytes() != source:
            raise ValueError("Source changed during build")
        manifest = {"schema": 1, **proof, "preservation": preservation, "compile": compile_log,
                    "structural": structural, "mono_jit": jit, "jit_methods": len(tokens),
                    "runtime_playtest": "pending"}
        output.mkdir(parents=True)
        (output / "app.original.unity3d").write_bytes(source)
        (output / "app.unity3d").write_bytes(candidate)
        (output / "Assembly-CSharp.patched.dll").write_bytes(extracted.read_bytes())
        (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def verify_output(output: Path) -> dict:
    before = (output / "app.original.unity3d").read_bytes()
    after = (output / "app.unity3d").read_bytes()
    reference = json.loads((output / "manifest.json").read_bytes())
    proof = compare(before, after)
    if reference.get("schema") != 1 or any(reference.get(k) != v for k, v in proof.items()):
        raise ValueError("UnityWeb candidate or backup differs from manifest")
    if (output / "Assembly-CSharp.patched.dll").read_bytes() != unpack(after)[1][ASSEMBLY]:
        raise ValueError("Repacked assembly differs from verified DLL")
    return proof


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    command = sub.add_parser("build")
    for name in ("app", "cecil", "references", "csc", "mono", "output"):
        command.add_argument("--" + name, required=True, type=Path)
    command.add_argument("--base-sha256", required=True)
    sub.add_parser("verify").add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    result = (build(args.app, args.base_sha256, args.cecil, args.references, args.csc, args.mono, args.output)
              if args.command == "build" else verify_output(args.output))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
