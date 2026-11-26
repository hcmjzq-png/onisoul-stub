"""Verify a staged selection patch without loading/executing the game or GUI."""
from __future__ import annotations
import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from types import SimpleNamespace
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def methods(path):
    from tools.oni_il import AssemblyModel
    model = AssemblyModel(path)
    wanted = {("QuestStorySelector", "setQuestId"), ("QuestStorySelector", "setStoryNextButtonSetting"),
              ("QuestStorySelector", "Prev_isOpen"), ("QuestStoryAreaSelector", "setup"),
              ("OniNativeStory", "IsPatrolAreaUnlocked"), ("OniNativeStory", "IsPatrolEpisodeUnlocked")}
    return model, {(owner, str(row.Name)): model.body_for_rid(rid).body.instructions
                   for rid, owner, row in model.iter_method_rows() if (owner, str(row.Name)) in wanted}


def canonical(model, instructions):
    positions = {ins.offset: index for index, ins in enumerate(instructions)}
    result = []
    for ins in instructions:
        op, value = ins.opcode.name, ins.operand
        token = getattr(value, "value", None)
        if op.startswith(("br", "blt", "bgt", "ble", "bge", "beq", "bne", "leave")) and isinstance(value, int):
            value = positions[value]
        elif isinstance(token, int) and token >> 24 == 0x70:
            value = model.user_string(token)
        elif isinstance(token, int) and op in {"ldfld", "stfld", "ldsfld", "stsfld", "ldflda"}:
            value = model.resolve_field_token(token)
        elif isinstance(token, int) and token >> 24 in (6, 10, 43):
            method = model.resolve_method_token(token)
            value = re.sub(r"TypeSpec\(.*?\)", "generic-owner", method.owner)+"::"+method.name
        elif isinstance(token, int) and token >> 24 in (1, 2, 27):
            value = model.resolve_type_token(token).full_name
        elif value is not None and not isinstance(value, (int, float, str)):
            match = re.fullmatch(r"(?:local|argument)\(0x([0-9a-fA-F]+)\)", str(value))
            value = int(match[1], 16) if match else str(value)
        if op in {"ldloc.s", "ldarg.s"}:
            op = op[:-2]
        result.append([op, value])
    return result


def evaluate_guard(code, args):
    """Restricted pure-IL evaluator: no CLR, native calls, IO or game objects."""
    stack, pc = [], 0
    for _ in range(100):
        op, value = code[pc]
        pc += 1
        if op.startswith("ldarg."):
            stack.append(args[int(op.rsplit(".", 1)[1])])
        elif op == "ldarg": stack.append(args[value])
        elif op == "ldc.i4.0": stack.append(0)
        elif op == "ldc.i4.1": stack.append(1)
        elif op == "ldc.i4.2": stack.append(2)
        elif op in {"ldstr", "ldc.r8"}: stack.append(value)
        elif op in {"box", "castclass"}: pass
        elif op == "unbox.any":
            assert type(stack[-1]) is float
        elif op in {"bne.un", "ble", "blt"}:
            right, left = stack.pop(), stack.pop()
            if (left != right if op == "bne.un" else left < right if op == "blt" else left <= right): pc = value
        elif op == "ceq": stack.append(int(stack.pop() == stack.pop()))
        elif op == "call" and value == "System.String::Concat":
            right, left = stack.pop(), stack.pop(); stack.append(str(left)+str(right))
        elif op == "callvirt" and value == "System.Collections.Hashtable::get_Item":
            key, table = stack.pop(), stack.pop(); stack.append(table[key])
        elif op == "ret":
            assert len(stack) == 1
            return bool(stack.pop())
        else: raise AssertionError((op, value))
    raise AssertionError("guard did not terminate")


def verify(reference: Path, candidate: Path) -> dict:
    original, ref = methods(reference)
    after, patched = methods(candidate)
    for name in ("setStoryNextButtonSetting",):
        key = ("QuestStorySelector", name)
        assert canonical(original, ref[key]) == canonical(after, patched[key]), name
    episode_key = ("QuestStorySelector", "setQuestId")
    episode = list(patched[episode_key])
    episode_call = next(i for i, ins in enumerate(episode) if after.instruction_target(ins) and
                        after.instruction_target(ins).name == "IsPatrolEpisodeUnlocked")
    episode_start = episode_call-4
    episode_original = ref[episode_key][episode_start]
    equivalent = SimpleNamespace(opcode=episode_original.opcode, operand=episode_original.operand, offset=episode[episode_start].offset)
    assert canonical(original, ref[episode_key]) == canonical(after, episode[:episode_start]+[equivalent]+episode[episode_call+1:])
    assert canonical(after, episode[episode_start:episode_call+1]) == [["ldarg.1", None], ["ldarg.2", None],
        ["ldloc", 18], ["ldloc", 19], ["call", "OniNativeStory::IsPatrolEpisodeUnlocked"]]
    key = ("QuestStoryAreaSelector", "setup")
    rows = list(patched[key])
    call_index = next(i for i, ins in enumerate(rows) if (after.instruction_target(ins) and
        after.instruction_target(ins).name == "IsPatrolAreaUnlocked"))
    start = call_index-7
    oracle = ref[key][start]
    assert oracle.opcode.name == "ldloc.s"
    # Reconstruct the original boolean load, then compare the entire original
    # method, including all original branch targets and completion calculations.
    equivalent = SimpleNamespace(opcode=oracle.opcode, operand=oracle.operand, offset=rows[start].offset)
    collapsed = rows[:start]+[equivalent]+rows[call_index+1:]
    assert canonical(original, ref[key]) == canonical(after, collapsed), "area method changed beyond the trusted gate"
    args = canonical(after, rows[start:call_index+1])
    assert args == [["ldloc", 1], ["ldfld", "QuestDataCache/ProgressParameter::type_"],
        ["ldloc", 1], ["ldfld", "QuestDataCache/ProgressParameter::questId_"],
        ["ldloc", 8], ["ldloc", 23], ["ldloc", 26], ["call", "OniNativeStory::IsPatrolAreaUnlocked"]], args
    entry = canonical(after, patched[("QuestStorySelector", "Prev_isOpen")])
    assert entry[:8] == [["ldarg.1", None], ["ldc.i4.1", None], ["bne.un", 8], ["ldarg.2", None],
                         ["ldc.i4.1", None], ["bne.un", 8], ["ldc.i4.1", None], ["ret", None]]
    assert canonical(original, ref[("QuestStorySelector", "Prev_isOpen")]) == canonical(after, patched[("QuestStorySelector", "Prev_isOpen")][8:])
    code = canonical(after, patched[("OniNativeStory", "IsPatrolAreaUnlocked")])
    episode_code = canonical(after, patched[("OniNativeStory", "IsPatrolEpisodeUnlocked")])
    checks = 0
    for completed in range(11):
        chapter = {f"area{a}": dict(complete=float(a <= completed), item1=dict(open=1.0), item2=dict(open=1.0),
                                    item3=dict(open=1.0), item4=dict(open=1.0)) for a in range(1, 11)}
        for area in range(10):
            assert evaluate_guard(code, (1, 1, chapter, area, True)) == (area <= completed)
            checks += 1
    for kind, quest in ((0, 0), (2, 1), (1, 2)):
        for enabled in (False, True):
            assert evaluate_guard(code, (kind, quest, {}, 9, enabled)) == enabled
            checks += 1
    for chapter in range(5):
        for original_enabled in (False, True):
            assert evaluate_guard(episode_code, (1, 1, chapter, original_enabled)) == (chapter < 2 and original_enabled)
            checks += 1
    return dict(episodeAndAreaGuardsVerified=True, pureGuardCases=checks, itemCollectionDoesNotUnlock=True,
        quest1EntryScoped=True, originalSha256=hashlib.sha256(reference.read_bytes()).hexdigest(),
        candidateSha256=hashlib.sha256(candidate.read_bytes()).hexdigest(), guardInstructions=code,
        episodeGuardInstructions=episode_code, playableEpisodes=2)


def pack(app: Path, candidate: Path, output: Path) -> dict:
    import lzma
    from tools.build_country_fix import replace_entry, pack_app
    from tools.repair_unityweb_lzma import layout
    from tools.oni_il import parse_unity_web_data
    if output.exists(): raise ValueError("output already exists")
    blob = app.read_bytes(); offset, _, _ = layout(blob)
    raw = lzma.decompress(blob[offset:], format=lzma.FORMAT_ALONE)
    replaced, first = replace_entry(raw, "Assembly-CSharp.dll", candidate.read_bytes())
    built = pack_app(blob, replaced, first)
    position, _, _ = layout(built)
    check = lzma.decompress(built[position:], format=lzma.FORMAT_ALONE)
    entries = parse_unity_web_data(check).entries
    assert next(check[e.offset:e.end] for e in entries if e.name == "Assembly-CSharp.dll") == candidate.read_bytes()
    output.write_bytes(built)
    return dict(bundleSha256=hashlib.sha256(built).hexdigest(), unchangedOtherEntries=len(entries)-1, runtimeModified=False)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for name in ("reference", "candidate", "report"): p.add_argument("--"+name, type=Path, required=True)
    p.add_argument("--app", type=Path); p.add_argument("--output-app", type=Path)
    args = p.parse_args()
    result = verify(args.reference, args.candidate)
    if args.app or args.output_app:
        if not (args.app and args.output_app): p.error("--app and --output-app are required together")
        result.update(pack(args.app, args.candidate, args.output_app))
    args.report.write_text(json.dumps(result, indent=2)+"\n", encoding="utf-8")
    print(json.dumps({k:v for k,v in result.items() if not k.endswith("Instructions")}))


if __name__ == "__main__": main()
