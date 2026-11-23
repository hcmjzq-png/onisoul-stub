"""Build a local PC client bundle with the native observation controls enabled."""

from __future__ import annotations

import argparse
import hashlib
import lzma
from pathlib import Path
from tempfile import TemporaryDirectory

from tools.build_country_fix import pack_app, replace_entry
from tools.oni_il import AssemblyModel, parse_unity_web_data
from tools.repair_unityweb_lzma import layout


def patch_assembly(path: Path) -> bytes:
    model = AssemblyModel(path)
    patched = bytearray(model.data)
    methods = {
        (owner, str(row.Name)): rid
        for rid, owner, row in model.iter_method_rows()
        if owner in {"GlobalDebugMenu", "ClockTimer", "PoliticDebugMenu",
                     "BattleEnvironment", "BattleTestButtons", "Quest"}
    }

    def instructions(owner, name):
        return model.body_for_rid(methods[owner, name]).body.instructions

    def is_call(insn, owner, name):
        if insn.opcode.name not in ("call", "callvirt"):
            return False
        target = model.resolve_method_token(insn.operand.value)
        return target is not None and (target.owner, target.name) == (owner, name)

    def unique(matches, label):
        matches = list(matches)
        if len(matches) != 1:
            raise ValueError(f"Expected one {label}; found {len(matches)}")
        return matches[0]

    def hide_by_default(owner, method, field):
        body = instructions(owner, method)
        value = unique(
            (previous for previous, insn in zip(body, body[1:])
             if insn.opcode.name in ("stfld", "stsfld")
             and model.resolve_field_token(insn.operand.value) == f"{owner}::{field}"
             and previous.opcode.name == "ldc.i4.1"),
            f"initial value of {owner}.{field}",
        )
        patched[value.offset] = 0x16  # ldc.i4.0

    def stop_before(insn):
        # Return at a verified empty-stack point and keep downstream IL offsets intact.
        patched[insn.offset:insn.offset + insn.size] = b"\x2a" + bytes(insn.size - 1)

    # Keep the original D toggle, server clock, city revision and battle viewer.
    # Changing Configs.IsDebugMode itself redirects login, quest and asset traffic.
    for owner, method in (
        ("GlobalDebugMenu", "Update"), ("ClockTimer", "OnGUI"),
        ("PoliticDebugMenu", "Update"), ("PoliticDebugMenu", "OnGUI"),
        ("BattleEnvironment", "Start"), ("BattleTestButtons", "Start"), ("Quest", "OnGUI"),
    ):
        guard = unique(
            (insn for insn in instructions(owner, method)
             if is_call(insn, "Configs", "get_IsDebugMode")
             and insn.opcode.name == "callvirt" and insn.size == 5),
            f"debug guard in {owner}.{method}",
        )
        # A boolean getter consumes the Configs instance. Preserve that stack effect.
        patched[guard.offset:guard.offset + guard.size] = b"\x26\x17\x00\x00\x00"  # pop, ldc.i4.1, nop

    hide_by_default("GlobalDebugMenu", ".cctor", "enableDebug_")
    hide_by_default("ClockTimer", ".ctor", "isDebugDraw_")
    hide_by_default("BattleTestButtons", ".ctor", "bShowDebugButton")

    global_body = instructions("GlobalDebugMenu", "Update")
    stop_before(unique(
        (following for insn, following in zip(global_body, global_body[1:])
         if is_call(insn, "GlobalDebugMenu", "changeDebugSwitch")
         and following.opcode.name == "ldarg.0"),
        "instruction after the observation hotkey",
    ))
    city_body = instructions("PoliticDebugMenu", "OnGUI")
    stop_before(unique(
        (following for insn, following in zip(city_body, city_body[1:])
         if is_call(insn, "UnityEngine.GUILayout", "EndArea")
         and is_call(following, "UnityEngine.Screen", "get_width")),
        "start of city state-changing controls",
    ))
    return bytes(patched)


def patch_quest_routes(path: Path, *, flags_only: bool = False) -> bytes:
    model = AssemblyModel(path)
    patched = bytearray(model.data)
    routes = {
        ("QuestDataCache/<cacheCompleteFlags>c__AnonStorey292/<cacheCompleteFlags>c__AnonStorey293", "<>m__33D"):
            ("get_debugGetQuestCompleteFlags", "debug_getQuestCompleteFlags", "getQuestCompleteFlags"),
    }
    if not flags_only:
        routes[("QuestDataCache/<openQuest>c__AnonStorey291", "<>m__336")] = (
            "get_IsDebugMode", "debug_openQuest", "openQuest",
        )
    for rid, owner, row in model.iter_method_rows():
        route = routes.pop((owner, str(row.Name)), None)
        if route is None:
            continue
        getter, debug_call, normal_call = route
        calls = []
        for insn in model.body_for_rid(rid).body.instructions:
            if insn.opcode.name == "callvirt":
                target = model.resolve_method_token(insn.operand.value)
                if target is not None:
                    calls.append((target.owner, target.name, insn))
        guards = [insn for owner, name, insn in calls
                  if (owner, name) == ("Configs", getter) and insn.size == 5]
        api_calls = {name for owner, name, _ in calls if owner == "WebApiClient"}
        if len(guards) != 1 or not {debug_call, normal_call}.issubset(api_calls):
            raise ValueError(f"Unexpected call sites for QuestDataCache.{normal_call}")
        guard = guards[0]
        # Consume the Configs instance and take the native debug wrapper branch.
        patched[guard.offset:guard.offset + guard.size] = b"\x26\x17\x00\x00\x00"
    if routes:
        raise ValueError(f"Missing quest route delegates: {list(routes)}")
    return bytes(patched)


def patch_equip_stock(path: Path) -> bytes:
    model = AssemblyModel(path)
    method = next((rid for rid, owner, row in model.iter_method_rows()
                   if owner == "DeckScene" and str(row.Name) == "changeEquipmentFromButton"), None)
    if method is None:
        raise ValueError("Missing original DeckScene equipment tab")
    instructions = model.body_for_rid(method).body.instructions
    for name, index, check, branch in zip(instructions, instructions[1:], instructions[2:], instructions[3:]):
        target = model.instruction_target(check)
        if (model.instruction_string(name) == "equip" and index.opcode.name == "ldc.i4.1"
                and check.opcode.name == "callvirt" and check.size == 5
                and target and (target.owner, target.name) == ("OnOffTableAccessor", "checkEnable")
                and branch.opcode.name == "brtrue"):
            patched = bytearray(model.data)
            # Keep the native stock flow. Consume the accessor, feature name, and index.
            patched[check.offset:check.offset + check.size] = b"\x26\x26\x26\x17\x00"
            return bytes(patched)
    raise ValueError("Unexpected equipment tab feature check")


def build(source: Path, output: Path, expected_sha256: str, *, quest_routes_only: bool = False,
          quest_flags_only: bool = False, equip_stock_only: bool = False) -> str:
    if source.resolve() == output.resolve():
        raise ValueError("Choose an output path separate from the input bundle")
    original = source.read_bytes()
    if hashlib.sha256(original).hexdigest() != expected_sha256.lower():
        raise ValueError("Source bundle checksum differs from the selected local build")
    offset, _, _ = layout(original)
    payload = lzma.decompress(original[offset:], format=lzma.FORMAT_ALONE)
    entry = next(entry for entry in parse_unity_web_data(payload).entries
                 if entry.name == "Assembly-CSharp.dll")
    with TemporaryDirectory() as temp:
        assembly = Path(temp) / entry.name
        assembly.write_bytes(payload[entry.offset:entry.end])
        if quest_routes_only or quest_flags_only:
            patched = patch_quest_routes(assembly, flags_only=quest_flags_only)
        elif equip_stock_only:
            patched = patch_equip_stock(assembly)
        else:
            patched = patch_assembly(assembly)
    changed, start = replace_entry(payload, entry.name, patched)
    bundle = pack_app(original, changed, start)
    with output.open("xb") as stream:
        stream.write(bundle)
    return hashlib.sha256(bundle).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--source-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--quest-routes-only", action="store_true")
    mode.add_argument("--quest-flags-only", action="store_true")
    mode.add_argument("--equip-stock-only", action="store_true")
    args = parser.parse_args()
    print(build(args.source, args.output, args.source_sha256, quest_routes_only=args.quest_routes_only,
                quest_flags_only=args.quest_flags_only, equip_stock_only=args.equip_stock_only))


if __name__ == "__main__":
    main()
