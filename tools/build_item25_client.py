"""Build/verify/restore an OFFLINE Item25 app; never install into a runtime.

Requires dnfile/dncil (requirements-analysis.txt), PowerShell and an explicitly
supplied Cecil DLL (net40 for Windows PowerShell, netstandard for PowerShell 7).
The reference directory supplies the original UnityEngine and Mono libraries.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
from pathlib import Path
import shutil
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_country_fix import pack_app, replace_entry
from tools.oni_il import AssemblyModel, parse_unity_web_data
from tools.repair_unityweb_lzma import layout, repair

ASSEMBLY = "Assembly-CSharp.dll"
SCHEMA = 1


def digest(data: bytes) -> dict:
    return dict(bytes=len(data), md5=hashlib.md5(data).hexdigest(), sha256=hashlib.sha256(data).hexdigest())


def offline_output(path: Path) -> Path:
    path = path.resolve()
    if any(part.lower() in {"onisoul-local", "oni-soul"} for part in path.parts):
        raise ValueError("output inside the runtime is forbidden")
    if path.exists():
        raise ValueError("output must be new; overwriting is forbidden")
    return path


def unpack(blob: bytes) -> tuple[bytes, dict[str, bytes], dict]:
    offset, compressed, size = layout(blob)
    _, lzma_proof = repair(blob)  # bounded decode, exact length and no trailing bytes
    if lzma_proof["changed"]:
        raise ValueError("unknown LZMA length is unsafe for the legacy loader")
    body = lzma.decompress(blob[offset:], format=lzma.FORMAT_ALONE)
    parsed = parse_unity_web_data(body)
    files = {e.name: body[e.offset:e.end] for e in parsed.entries}
    if len(files) != len(parsed.entries) or ASSEMBLY not in files:
        raise ValueError("duplicate app entries or missing Assembly-CSharp.dll")
    if any(Path(name).name != name or "\\" in name for name in files):
        raise ValueError("unsafe app entry name")
    version_end = 13
    versions = []
    for _ in range(2):
        end = blob.index(b"\0", version_end)
        versions.append(blob[version_end:end].decode("ascii"))
        version_end = end + 1
    if struct.unpack_from(">I", blob, version_end)[0] != len(blob):
        raise ValueError("UnityWeb complete file length disagrees")
    return body, files, dict(format=struct.unpack_from(">I", blob, 9)[0], versions=versions,
        header_bytes=offset, header_sha256=hashlib.sha256(blob[:offset]).hexdigest(),
        header_hex=blob[:offset].hex(), compressed_bytes=compressed, payload_bytes=size,
        lzma_known_length=lzma_proof["declared_after"], entries=len(files))


def compare(source: bytes, candidate: bytes) -> dict:
    _, before, source_header = unpack(source)
    _, after, header = unpack(candidate)
    if list(before) != list(after):
        raise ValueError("app entry names/order changed")
    if any(before[name] != after[name] for name in before if name != ASSEMBLY):
        raise ValueError("unrelated app entry changed")
    if before[ASSEMBLY] == after[ASSEMBLY]:
        raise ValueError("client assembly was not patched")
    if (source_header["format"], source_header["versions"]) != (header["format"], header["versions"]):
        raise ValueError("UnityWeb format/version changed")
    return dict(source=digest(source), candidate=digest(candidate), source_header=source_header,
        candidate_header=header, assembly_before=digest(before[ASSEMBLY]), assembly_after=digest(after[ASSEMBLY]),
        preserved_entries={name: digest(data) for name, data in before.items() if name != ASSEMBLY})


def run_patch(original: Path, output: Path, cecil: Path, powershell: str, *, verify: bool = False) -> str:
    command = [powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
        str(Path(__file__).with_name("patch_item25_client.ps1")), "-Original", str(original),
        "-Output", str(output), "-CecilPath", str(cecil.resolve(strict=True))]
    if verify:
        command.append("-Verify")
    result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
    if result.returncode:
        raise ValueError("Item25 IL patch/verification failed:\n" + result.stdout + result.stderr)
    return result.stdout.strip()


def references_to(folder: Path, reference_root: Path, entries: dict[str, bytes]) -> None:
    for name in ("mscorlib.dll", "UnityEngine.dll"):
        if not (reference_root / name).is_file():
            raise ValueError("missing original reference: " + name)
    for path in reference_root.glob("*.dll"):
        shutil.copyfile(path, folder / path.name)
    # The bundle's dependencies take precedence over external references.
    for name, data in entries.items():
        if name.endswith(".dll"):
            (folder / name).write_bytes(data)


def verify_mono(assembly: Path, references: Path, mono: Path, csc: Path) -> dict:
    """Load/JIT four patched methods in the existing Unity Mono, no game code."""
    model = AssemblyModel(assembly)
    helpers = {"oniDispatchRecoverable25", "oniMissionOverflow25"}
    tokens = []
    for rid, owner, row in model.iter_method_rows():
        name = str(row.Name)
        selected = name in helpers
        if not selected and row.Rva and (owner.startswith("WebApiClient/<_httpCall>") or owner == "PoliticMissionProgressList"):
            selected = any(target and target.name in helpers for target in (
                model.instruction_target(i) for i in model.body_for_rid(rid).body.instructions))
        if selected:
            tokens.append(dict(token=f"{model.method_token(rid):08x}", owner=owner, method=name))
    if len(tokens) != 4:
        raise ValueError("expected exactly two helpers and two native Mono JIT targets")
    executable = references / "verify-item25-mono.exe"
    compile_result = subprocess.run([str(csc.resolve(strict=True)), "/nologo", "/platform:x86", "/optimize+",
        "/out:" + str(executable), str(Path(__file__).with_name("verify_item25_mono.cs").resolve())], capture_output=True, text=True)
    if compile_result.returncode:
        raise ValueError("native Mono probe compiler failed:\n" + compile_result.stdout + compile_result.stderr)
    result = subprocess.run([str(executable), str(mono.resolve(strict=True)), str(references), str(assembly),
        *(row["token"] for row in tokens)], capture_output=True, text=True, timeout=45)
    if result.returncode or "assembly_loaded=true; game_code_executed=false" not in result.stdout:
        raise ValueError("original Mono loader/JIT failed:\n" + result.stdout + result.stderr)
    return dict(runtime=digest(mono.read_bytes()), targets=tokens, verification=result.stdout.strip(),
        boundary="assembly metadata/JIT only; Unity bundle loading, rendering and panel behavior remain pending")


def build(app: Path, expected: str, cecil: Path, references: Path, output: Path, powershell: str,
          *, mono: Path | None = None, csc: Path | None = None) -> dict:
    if (mono is None) != (csc is None):
        raise ValueError("supply both --mono and --csc for the original Mono JIT probe")
    output = offline_output(output)
    source = app.read_bytes()
    if digest(source)["sha256"] != expected.lower():
        raise ValueError("source SHA256 differs from the approved baseline")
    body, files, _ = unpack(source)
    with TemporaryDirectory(prefix="oni-item25-") as temporary:
        folder = Path(temporary)
        references_to(folder, references, files)
        original, patched = folder / ASSEMBLY, folder / "patched.dll"
        verification = run_patch(original, patched, cecil, powershell)
        changed, offset = replace_entry(body, ASSEMBLY, patched.read_bytes())
        candidate = pack_app(source, changed, offset)
        proof = compare(source, candidate)
        # Verify the assembly extracted from the rebuilt package, not only the
        # pre-pack DLL; also independently re-read all original method bodies.
        (folder / "repacked.dll").write_bytes(unpack(candidate)[1][ASSEMBLY])
        extracted_verification = run_patch(original, folder / "repacked.dll", cecil, powershell, verify=True)
        if extracted_verification != verification:
            raise ValueError("repacked IL verification differs")
        mono_proof = verify_mono(folder / "repacked.dll", folder, mono, csc) if mono else None
        manifest = dict(schema=SCHEMA, **proof, il_verification=verification,
            original_filename="app.original.unity3d", candidate_filename="app.unity3d",
            original_mono_probe=mono_proof, engine_playtest="pending; no running client or server was changed")
        output.mkdir(parents=True)
        (output / "app.original.unity3d").write_bytes(source)
        (output / "app.unity3d").write_bytes(candidate)
        (output / "Assembly-CSharp.original.dll").write_bytes(files[ASSEMBLY])
        (output / "Assembly-CSharp.patched.dll").write_bytes(patched.read_bytes())
        (output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if app.read_bytes() != source:
        raise ValueError("source changed during the build; candidate must not be installed")
    verify_output(output, expected)
    return manifest


def verify_output(output: Path, expected: str) -> dict:
    manifest = json.loads((output / "manifest.json").read_text(encoding="utf-8"))
    if manifest.get("schema") != SCHEMA:
        raise ValueError("unknown manifest schema")
    # Fixed names, never use manifest-provided paths for writes or reads.
    source = (output / "app.original.unity3d").read_bytes()
    candidate = (output / "app.unity3d").read_bytes()
    if digest(source)["sha256"] != expected.lower():
        raise ValueError("rollback source SHA256 differs from approved baseline")
    proof = compare(source, candidate)
    if any(manifest.get(name) != value for name, value in proof.items()):
        raise ValueError("candidate/backup/structure differs from the manifest")
    for name, blob in (("original", source), ("patched", candidate)):
        if (output / f"Assembly-CSharp.{name}.dll").read_bytes() != unpack(blob)[1][ASSEMBLY]:
            raise ValueError("extracted assembly differs from app")
    return proof


def rollback(output: Path, expected: str, restored: Path) -> dict:
    restored = offline_output(restored)
    proof = verify_output(output, expected)
    source = (output / "app.original.unity3d").read_bytes()
    with restored.open("xb") as stream:
        stream.write(source)
    if restored.read_bytes() != source:
        raise ValueError("rollback byte comparison failed")
    return dict(restored=digest(source), byte_identical=True, candidate_sha256=proof["candidate"]["sha256"])


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    build_parser = sub.add_parser("build")
    build_parser.add_argument("--app", type=Path, required=True)
    build_parser.add_argument("--base-sha256", required=True)
    build_parser.add_argument("--cecil", type=Path, required=True)
    build_parser.add_argument("--references", type=Path, required=True)
    build_parser.add_argument("--output", type=Path, required=True, help="new offline directory")
    build_parser.add_argument("--powershell", default="powershell")
    build_parser.add_argument("--mono", type=Path, help="existing PC mono-1-vc.dll, read-only x86 loader/JIT probe")
    build_parser.add_argument("--csc", type=Path, help="host C# compiler for the x86 Mono probe; requires --mono")
    for name in ("verify", "rollback"):
        child = sub.add_parser(name)
        child.add_argument("--output", type=Path, required=True, help="existing offline build directory")
        child.add_argument("--base-sha256", required=True)
        if name == "rollback":
            child.add_argument("--restored", type=Path, required=True, help="new offline file")
    args = parser.parse_args()
    if args.command == "build":
        result = build(args.app, args.base_sha256, args.cecil, args.references, args.output, args.powershell, mono=args.mono, csc=args.csc)
    elif args.command == "verify":
        result = verify_output(args.output, args.base_sha256)
    else:
        result = rollback(args.output, args.base_sha256, args.restored)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
