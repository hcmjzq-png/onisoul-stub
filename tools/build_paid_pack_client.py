"""Build local controls; --daily restores entry, --mutations adds retry identity."""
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


def build(source, output, expected, csc, unity, mscorlib, cecil, pwsh, replace=False, daily=False, mutations=False):
    blob = source.read_bytes()
    if hashlib.sha256(blob).hexdigest() != expected:
        raise ValueError("paid-pack source checksum mismatch")
    if output.exists() or output.resolve() == source.resolve():
        raise ValueError("choose a new paid-pack candidate")
    entries = unpack(blob)
    with TemporaryDirectory(prefix="oni-paid-pack-") as directory:
        stage = Path(directory)
        for name, data in entries.items():
            if name.endswith(".dll"): (stage/name).write_bytes(data)
        shutil.copyfile(unity, stage/"UnityEngine.dll")
        shutil.copyfile(mscorlib, stage/"mscorlib.dll")
        helper = stage/"OniPaidPackCompat.dll"
        root = Path(__file__).resolve().parent
        subprocess.run([str(csc), "/nologo", "/noconfig", "/codepage:65001", "/target:library", "/optimize+", "/nostdlib+",
                        f"/reference:{unity.resolve()}", f"/reference:{mscorlib.resolve()}",
                        f"/out:{helper}", str(root/"client_paid_pack_compat.cs")], check=True)
        patched = stage/"paid.dll"
        result = subprocess.run([pwsh, "-NoProfile", "-File", str(root/"patch_paid_pack_client.ps1"),
            "-Original", str(stage/"Assembly-CSharp.dll"), "-Helper", str(helper), "-Output", str(patched),
            "-CecilPath", str(cecil.resolve()), *(["-Replace"] if replace else []), *(["-Daily"] if daily else [])], capture_output=True, text=True)
        if result.returncode: raise ValueError(result.stdout + result.stderr)
        mutation_proof = ""
        if mutations:
            next_file = stage/"mutations.dll"
            nonce = subprocess.run([pwsh,"-NoProfile","-File",str(root/"patch_mutation_client.ps1"),
                "-Original",str(patched),"-Output",str(next_file),"-CecilPath",str(cecil.resolve())],capture_output=True,text=True)
            if nonce.returncode: raise ValueError(nonce.stdout+nonce.stderr)
            mutation_proof=nonce.stdout.strip()
            patched=next_file
        model = AssemblyModel(patched)
        helpers = [(rid, row) for rid, owner, row in model.iter_method_rows() if owner == "OniPaidPackCompat"]
        if not helpers: raise ValueError("missing compatibility helper")
        for rid, _ in helpers: model.body_for_rid(rid)
        if daily:
            rid, = [rid for rid, owner, row in model.iter_method_rows() if owner == "StreamingSceneChanger" and str(row.Name) == "processForce"]
            body = model.body_for_rid(rid)
            calls = [model.instruction_target(i) for i in body.body.instructions[:4]]
            if not any(call and call.owner == "OniPaidPackCompat" and call.name == "TryOpenDaily" for call in calls):
                raise ValueError("missing local daily-scene guard")
        payload = lzma.decompress(blob[layout(blob)[0]:], format=lzma.FORMAT_ALONE)
        changed, start = replace_entry(payload, "Assembly-CSharp.dll", patched.read_bytes())
        final = pack_app(blob, changed, start)
    actual = unpack(final)
    preserved = [key for key in entries if key != "Assembly-CSharp.dll"]
    if set(actual) != set(entries) or any(actual[key] != entries[key] for key in preserved):
        raise ValueError("unrelated client resource changed")
    with output.open("xb") as stream: stream.write(final)
    proof = {"source_sha256": expected, "sha256": hashlib.sha256(final).hexdigest(),
             "preserved_entries": preserved, "verification": result.stdout.strip(),
             "helper_methods": len(helpers), "daily_scene_intercept": daily,
             "mutation_identity_verification": mutation_proof,
             "normal_transport": "WebApiClient.httpCall; real Token; paid-pack operationId; daily server-day/index receipts"}
    output.with_suffix(".manifest.json").write_text(json.dumps(proof, indent=2)+"\n", encoding="utf-8")
    return proof


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "output", "csc", "unity", "mscorlib", "cecil"):
        parser.add_argument("--"+name, type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--pwsh", default="pwsh")
    parser.add_argument("--replace", action="store_true")
    parser.add_argument("--daily", action="store_true")
    parser.add_argument("--mutations", action="store_true")
    args=parser.parse_args()
    print(json.dumps(build(args.source,args.output,args.source_sha256,args.csc,args.unity,args.mscorlib,args.cecil,args.pwsh,args.replace,args.daily,args.mutations)))
