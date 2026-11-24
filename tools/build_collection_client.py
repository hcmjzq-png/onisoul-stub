"""Add stable per-click collection claim IDs to the existing local PC bundle."""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory

from tools.build_country_fix import pack_app, replace_entry
from tools.build_debug_surface import unpack
from tools.oni_il import AssemblyModel
from tools.repair_unityweb_lzma import layout


def build(source: Path, output: Path, expected: str, cecil: Path, pwsh: str,
          unity: Path, mscorlib: Path) -> dict:
    blob = source.read_bytes()
    if hashlib.sha256(blob).hexdigest() != expected:
        raise ValueError("collection client source checksum mismatch")
    if output.exists() or output.resolve() == source.resolve():
        raise ValueError("choose a new collection client output")
    entries = unpack(blob)
    with TemporaryDirectory(prefix="oni-collection-build-") as directory:
        stage = Path(directory)
        for name, contents in entries.items():
            if name.endswith(".dll"):
                (stage / name).write_bytes(contents)
        shutil.copyfile(unity, stage / "UnityEngine.dll")
        shutil.copyfile(mscorlib, stage / "mscorlib.dll")
        assembly = stage / "Assembly-CSharp.dll"
        patched = stage / "collection.dll"
        patcher = Path(__file__).with_name("patch_collection_client.ps1")
        result = subprocess.run([pwsh, "-NoProfile", "-File", str(patcher), "-Original", str(assembly),
                                 "-Output", str(patched), "-CecilPath", str(cecil.resolve())],
                                capture_output=True, text=True)
        if result.returncode:
            raise ValueError("collection patch failed: " + result.stdout + result.stderr)
        model = AssemblyModel(patched)
        methods = {(owner, str(row.Name)): rid for rid, owner, row in model.iter_method_rows()}
        closure = "mypageCollectionWork/<execReward>c__AnonStorey3F2"
        for name in ("<>m__841", "<>m__842"):
            body = model.body_for_rid(methods[closure, name]).body.instructions
            fields = [model.resolve_field_token(i.operand.value) for i in body if i.opcode.name == "ldfld"]
            if fields.count(closure + "::oniCollectionOperationId") != 1:
                raise ValueError("RPC retry does not retain the intent ID")
        for name in ("getJewelSeriesReward", "getArtifactSeriesReward"):
            body = model.body_for_rid(methods["WebApiClient", name]).body.instructions
            if sum(model.instruction_string(i) == "operationId" for i in body if i.opcode.name == "ldstr") != 1:
                raise ValueError("collection wrapper identity missing")
        payload = lzma.decompress(blob[layout(blob)[0]:], format=lzma.FORMAT_ALONE)
        changed, start = replace_entry(payload, assembly.name, patched.read_bytes())
        final = pack_app(blob, changed, start)
    result_entries = unpack(final)
    preserved = [name for name in entries if name != "Assembly-CSharp.dll"]
    if set(result_entries) != set(entries) or any(result_entries[name] != entries[name] for name in preserved):
        raise ValueError("unrelated client resource changed")
    with output.open("xb") as stream:
        stream.write(final)
    proof = {"source_sha256": expected, "sha256": hashlib.sha256(final).hexdigest(),
             "preserved_entries": preserved, "changed_methods": 5,
             "identity": "one GUID per execReward closure; both RPC retries reuse it",
             "verification": result.stdout.strip()}
    output.with_suffix(".manifest.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    return proof


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("source", "output", "cecil", "unity", "mscorlib"):
        parser.add_argument("--" + field, required=True, type=Path)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--pwsh", default="pwsh")
    args = parser.parse_args()
    print(json.dumps(build(args.source, args.output, args.source_sha256, args.cecil, args.pwsh, args.unity, args.mscorlib)))


if __name__ == "__main__":
    main()
