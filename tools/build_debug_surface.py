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
CASTLE_PERK = ("PoliticButton", "gotoBooster")
NATIVE_BOOSTER_CALLS = {
    ("BoosterPackObject", "setIds"): ("NativeBoosterEnd", "LoadBoosterCover"),
    ("BoosterPackObject", "setUp"): ("HasBoosterSelection", "HideNativeBoosterTicket"),
    ("BoosterPackObject", "prevPack"): ("HasBoosterSelection",),
    ("BoosterPackObject", "nextPack"): ("HasBoosterSelection",),
    ("BoosterPackObject", "viewHTML"): ("LocalBoosterDetails",),
    ("BoosterPackScene", "setCreditAndCharacterNum"): ("RefreshBoosterSelection",),
    ("BoosterPackScene", "buyCredit"): ("LocalBoosterRecharge",),
    ("BoosterPack_Work", "buyCallBack"): ("PrepareNativeBoosterReply",),
    ("BoosterPack_Work", "createItemList"): ("OrderedBoosterPrizes", "OrderedBoosterPrizes"),
    ("BoosterPack_Work", "startEffect"): ("ShowNativeBoosterInbox",),
    ("BoosterPack_BuyButton", "setButton"): ("NativeBoosterCapacity",),
    ("BoosterPackResultObj", "setPrize"): ("NativeBoosterThumbnail",),
    ("WindowController", "createUIMask"): ("BindBoosterMaskCamera",),
    ("WebApiClient", "httpCall"): ("PrepareMutation",),
}


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def unpack(blob: bytes) -> dict[str, bytes]:
    payload = lzma.decompress(blob[layout(blob)[0]:], format=lzma.FORMAT_ALONE)
    return {entry.name: payload[entry.offset:entry.end]
            for entry in parse_unity_web_data(payload).entries}


def validate_assembly(before: Path, after: Path, *, upgrade: bool = False, native_booster: bool = False) -> dict:
    """Strictly decode the new methods; Cecil verifies every original method."""
    modified = AssemblyModel(after)
    hooks, helper_methods, guarded = set(), 0, []
    expected_hooks = HOOKS | {CASTLE_PERK} if upgrade else HOOKS
    helpers = {"OniDebugSurface", "OniPaidPackCompat"} if upgrade else {"OniDebugSurface"}
    methods = set()
    for rid, owner, row in modified.iter_method_rows():
        key = (owner, str(row.Name))
        if owner not in helpers and key not in expected_hooks and owner not in {
            "DebugMakeEquipMenu", "DebugFindItemInfoMenu", "DebugMakeCharacterMenu"}:
            continue
        body = modified.body_for_rid(rid)
        if owner in {"DebugMakeEquipMenu", "DebugFindItemInfoMenu", "DebugMakeCharacterMenu"}:
            if any(target and target.owner == "OniDebugSurface" and target.name == "NativeEnabled"
                   for target in (modified.instruction_target(i) for i in body.body.instructions)):
                guarded.append([owner, str(row.Name)])
            continue
        if owner in helpers:
            helper_methods += 1
            methods.add((owner, str(row.Name)))
            continue
        instructions = body.body.instructions if upgrade else body.body.instructions[:2]
        calls = [modified.instruction_target(insn) for insn in instructions]
        if key == CASTLE_PERK:
            found = [i for i, call in enumerate(calls)
                     if call and (call.owner, call.name) == ("OniPaidPackCompat", "TryOpenCastlePerk")]
            if len(found) != 1:
                raise ValueError("Missing or duplicated castle perk hook")
            index = found[0]
            swipe, = [i for i, call in enumerate(calls) if call and call.name == "get_IsSwipe"]
            branch, exit_on_success, native = instructions[index + 1:index + 4]
            if (instructions[swipe + 1].opcode.name != "brfalse"
                    or instructions[swipe + 1].operand != instructions[index].offset
                    or branch.opcode.name != "brfalse" or branch.operand != native.offset
                    or exit_on_success.opcode.name != "ret" or not any(
                        modified.instruction_string(insn) == "boosterPack" for insn in instructions[index + 3:])):
                raise ValueError("Castle perk hook does not preserve the native guards and fallback")
            hooks.add(key)
            continue
        expected = "Install" if owner == "ClockTimer" else "BeforeBattle"
        if sum(bool(call and call.owner == "OniDebugSurface" and call.name == expected) for call in calls) != 1:
            raise ValueError(f"Missing lifecycle hook: {owner}.{row.Name}")
        hooks.add((owner, str(row.Name)))
    if hooks != expected_hooks or not helper_methods:
        raise ValueError("Missing debug surface or lifecycle hooks")
    if upgrade and not {("OniPaidPackCompat", "OnPackStatus"), ("OniDebugSurface", "PlayerActionReply")} <= methods:
        raise ValueError("Missing F8/F9 reply handlers")
    native_hooks = {}
    if native_booster:
        for rid, owner, row in modified.iter_method_rows():
            name = str(row.Name)
            key = (owner, name)
            receive = owner == "BoosterPackScene" and name.startswith("<Start>")
            if key not in NATIVE_BOOSTER_CALLS and not receive:
                continue
            instructions = modified.body_for_rid(rid).body.instructions
            calls = tuple(call.name for instruction in instructions
                          if (call := modified.instruction_target(instruction)) and call.owner == "OniPaidPackCompat")
            if calls:
                if key in native_hooks:
                    raise ValueError(f"Duplicate native booster hook on {owner}.{name}")
                native_hooks[key] = calls
        receive_hooks = [calls for (owner, name), calls in native_hooks.items()
                         if owner == "BoosterPackScene" and name.startswith("<Start>")]
        if (receive_hooks != [("ReadNativeBooster",)]
                or any(native_hooks.get(key) != calls for key, calls in NATIVE_BOOSTER_CALLS.items())):
            raise ValueError("Missing or mismatched native booster hooks")
    return {"hooks": sorted([list(key) for key in hooks]), "helper_methods": helper_methods,
            "native_booster_hooks": sorted([list(key) for key in native_hooks]),
            "native_window_guards": guarded,
            "unrelated_original_methods": "Cecil semantic IL / locals / exception-handler comparison passed"}


def build(source: Path, output: Path, expected: str, instance: str, csc: Path,
          unity: Path, mscorlib: Path, cecil: Path, pwsh: str = "pwsh", *, upgrade: bool = False,
          native_booster: bool = False) -> dict:
    if native_booster and not upgrade:
        raise ValueError("The native booster route requires the current local F8/F9 helpers")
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
            has_other_callback = refs and any(str(row.Name).startswith("RegisterLogCallback") for row in refs.rows)
            if has_other_callback and upgrade and name == "Assembly-CSharp.dll":
                # The existing F8 helper itself has this reference. Check the
                # consuming instructions before deciding whether it is safe.
                has_other_callback = False
            if has_other_callback:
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
        if upgrade:
            model = AssemblyModel(original)
            if any(body.owner != "OniDebugSurface" and any(
                    target and target.name.startswith("RegisterLogCallback") for target in
                    (model.instruction_target(i) for i in body.body.instructions)) for body in model.iter_bodies()):
                callback_owners.append(original.name)
        helper_source = stage / "OniDebugSurface.cs"
        helper_source.write_text((ROOT / "tools/client_debug_surface.cs").read_text(encoding="utf-8")
                                 .replace("__ONI_LOCAL_INSTANCE__", instance)
                                 .replace("__ONI_NO_LOG_CALLBACK__", "false" if callback_owners else "true"), encoding="utf-8-sig")
        helper = stage / "OniDebugSurface.dll"
        compiler = [str(csc), "/nologo", "/noconfig", "/codepage:65001", "/target:library", "/optimize+", "/nostdlib+",
                    f"/reference:{unity.resolve()}", f"/reference:{mscorlib.resolve()}"]
        subprocess.run([*compiler, f"/out:{helper}", str(helper_source)], check=True)
        upgrade_args = []
        if upgrade:
            paid = stage / "OniPaidPackCompat.dll"
            defines = ["/define:ONI_NATIVE_BOOSTER"] if native_booster else []
            subprocess.run([*compiler, *defines, f"/out:{paid}", str(ROOT / "tools/client_paid_pack_compat.cs")], check=True)
            upgrade_args = ["-PaidHelper", str(paid)]
        patched = stage / "patched.dll"
        subprocess.run([pwsh, "-NoProfile", "-File", str(ROOT / "tools/patch_debug_surface.ps1"),
                        "-Original", str(original), "-Helper", str(helper), "-Output", str(patched),
                        "-CecilPath", str(cecil.resolve()), *upgrade_args], check=True)
        verification = validate_assembly(original, patched, upgrade=upgrade, native_booster=native_booster)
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
            "native_booster": native_booster,
            "preserved_entries": preserved, "original_log_callback_owners": callback_owners, **verification}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("source", "output", "csc", "unity", "mscorlib", "cecil"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--instance", required=True)
    parser.add_argument("--pwsh", default="pwsh")
    parser.add_argument("--upgrade", action="store_true", help="replace both existing F8/F9 helpers, preserving other client code")
    parser.add_argument("--native-booster", action="store_true", help="use the native entry with the local booster scene delivery")
    args = parser.parse_args()
    report = build(args.source, args.output, args.source_sha256, args.instance,
                   args.csc, args.unity, args.mscorlib, args.cecil, args.pwsh, upgrade=args.upgrade,
                   native_booster=args.native_booster)
    args.output.with_suffix(".manifest.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
