"""Build the F8 client console from the existing local app; never edits the input."""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import dnfile

from tools.build_country_fix import pack_app, replace_entry
from tools.oni_il import AssemblyModel, parse_unity_web_data
from tools.repair_unityweb_lzma import layout

ROOT = Path(__file__).resolve().parents[1]
HOOKS = {("ClockTimer", "OnGUI"), ("BattleEnvironment", "Start")}


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def unpack(blob: bytes) -> dict[str, bytes]:
    payload = lzma.decompress(blob[layout(blob)[0]:], format=lzma.FORMAT_ALONE)
    return {entry.name: payload[entry.offset:entry.end]
            for entry in parse_unity_web_data(payload).entries}


def validate_assembly(before: Path, after: Path) -> dict:
    """Strictly decode the new methods; Cecil verifies every original method."""
    modified = AssemblyModel(after)
    hooks, helper_methods, guarded = set(), 0, []
    for rid, owner, row in modified.iter_method_rows():
        if owner != "OniDebugSurface" and (owner, str(row.Name)) not in HOOKS and owner not in {
            "DebugMakeEquipMenu", "DebugFindItemInfoMenu", "DebugMakeCharacterMenu"}:
            continue
        body = modified.body_for_rid(rid)
        if owner in {"DebugMakeEquipMenu", "DebugFindItemInfoMenu", "DebugMakeCharacterMenu"}:
            if any(target and target.owner == "OniDebugSurface" and target.name == "NativeEnabled"
                   for target in (modified.instruction_target(i) for i in body.body.instructions)):
                guarded.append([owner, str(row.Name)])
            continue
        if owner == "OniDebugSurface":
            helper_methods += 1
            continue
        calls = [modified.instruction_target(insn) for insn in body.body.instructions[:2]]
        if not any(call and call.owner == "OniDebugSurface" for call in calls):
            raise ValueError(f"Missing lifecycle hook: {owner}.{row.Name}")
        hooks.add((owner, str(row.Name)))
    if hooks != HOOKS or not helper_methods:
        raise ValueError("Missing debug surface or lifecycle hooks")
    return {"hooks": sorted([list(key) for key in hooks]), "helper_methods": helper_methods,
            "native_window_guards": guarded,
            "unrelated_original_methods": "Cecil semantic IL / locals / exception-handler comparison passed"}


def build(source: Path, output: Path, expected: str, instance: str, csc: Path,
          unity: Path, mscorlib: Path, cecil: Path, pwsh: str = "pwsh") -> dict:
    blob = source.read_bytes()
    if sha(blob) != expected.lower():
        raise ValueError("Source checksum differs from the selected local build")
    if not instance.startswith("local-") or not instance.replace("-", "").isalnum():
        raise ValueError("An existing local-test instance ID is required")
    if source.resolve() == output.resolve() or output.exists():
        raise ValueError("Choose a new output file separate from the source")
    entries = unpack(blob)
    callback_owners = []
    for name, contents in entries.items():
        if not name.endswith(".dll"):
            continue
        pe = dnfile.dnPE(data=contents)
        try:
            refs = getattr(pe.net.mdtables, "MemberRef", None)
            if refs and any(str(row.Name).startswith("RegisterLogCallback") for row in refs.rows):
                callback_owners.append(name)
        finally:
            pe.close()
    with TemporaryDirectory(prefix="oni-debug-build-") as directory:
        stage = Path(directory)
        for name, contents in entries.items():
            if name.endswith(".dll"):
                (stage / name).write_bytes(contents)
        shutil.copyfile(unity, stage / "UnityEngine.dll")
        shutil.copyfile(mscorlib, stage / "mscorlib.dll")
        original = stage / "Assembly-CSharp.dll"
        original.write_bytes(entries[original.name])
        helper_source = stage / "OniDebugSurface.cs"
        helper_source.write_text((ROOT / "tools/client_debug_surface.cs").read_text(encoding="utf-8")
                                 .replace("__ONI_LOCAL_INSTANCE__", instance)
                                 .replace("__ONI_NO_LOG_CALLBACK__", "false" if callback_owners else "true"), encoding="utf-8")
        helper = stage / "OniDebugSurface.dll"
        subprocess.run([str(csc), "/nologo", "/noconfig", "/target:library", "/optimize+", "/nostdlib+",
                        f"/reference:{unity.resolve()}", f"/reference:{mscorlib.resolve()}",
                        f"/out:{helper}", str(helper_source)], check=True)
        patched = stage / "patched.dll"
        subprocess.run([pwsh, "-NoProfile", "-File", str(ROOT / "tools/patch_debug_surface.ps1"),
                        "-Original", str(original), "-Helper", str(helper), "-Output", str(patched),
                        "-CecilPath", str(cecil.resolve())], check=True)
        verification = validate_assembly(original, patched)
        payload = lzma.decompress(blob[layout(blob)[0]:], format=lzma.FORMAT_ALONE)
        changed, start = replace_entry(payload, original.name, patched.read_bytes())
        result = pack_app(blob, changed, start)
    result_entries = unpack(result)
    preserved = [name for name in entries if name != "Assembly-CSharp.dll"]
    if any(entries[name] != result_entries[name] for name in preserved):
        raise ValueError("An unrelated bundle entry changed")
    with output.open("xb") as stream:
        stream.write(result)
    return {"source_sha256": sha(blob), "sha256": sha(result), "bytes": len(result), "local_instance": instance,
            "preserved_entries": preserved, "original_log_callback_owners": callback_owners, **verification}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "output", "csc", "unity", "mscorlib", "cecil"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--instance", required=True)
    parser.add_argument("--pwsh", default="pwsh")
    args = parser.parse_args()
    report = build(args.source, args.output, args.source_sha256, args.instance,
                   args.csc, args.unity, args.mscorlib, args.cecil, args.pwsh)
    args.output.with_suffix(".manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
