"""Build the local PC prize icon fix and native equipment preview table offline."""
from __future__ import annotations

import argparse
from hashlib import md5, sha256
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

from app.assets import legacy_pc
from app.minijson import parse_json_document
from tools.build_character_grade_release import checked_bytes
from tools.build_country_fix import pack_app, replace_entry
from tools.build_item25_client import ASSEMBLY, compare, offline_output, unpack
from tools.build_widescreen_client import run
from tools.verify_il_bodies import verify_assembly

TOOLS = Path(__file__).resolve().parent
SWITCHES = "onoff_table.json"
SKILL_LOT_SHA256 = "b0c814333c1f39b42205ec18aa8122c70ca73e59d882bf872da2c4941df05e30"


def enable_equip(document: dict) -> None:
    switches = document["onoff_table"]
    gate = switches["enable_type"]["open"]
    if gate not in {"enable1", "enable2", "enable3", "enable4", "enable5"} or type(switches["equip"][gate]) is not bool:
        raise ValueError("unsupported native equipment gate")
    switches["equip"][gate] = True


def build_table(source: bytes) -> tuple[bytes, bytes]:
    import UnityPy

    before = UnityPy.load(source).container
    skill_lot = bytes(before["equipskilllot.json"].read().m_Script)
    if sha256(skill_lot).hexdigest() != SKILL_LOT_SHA256:
        raise ValueError("tableAssets equipSkillLot differs from the archived server contract")
    switch = before[SWITCHES].get_obj()
    tree = switch.read_typetree()
    document = parse_json_document(bytes(before[SWITCHES].read().m_Script))
    enable_equip(document)
    edited = json.dumps(document, ensure_ascii=False, separators=(",", ":"))
    tree["m_Script"] = edited
    header, _, original = legacy_pc.unpack(source)
    node = legacy_pc.repack_serialized(original, switch.assets_file, {switch.path_id: switch.save_typetree(tree)})
    result = legacy_pc.pack_pc(header, "CustomAssetBundle-" + md5(node).hexdigest(), node)
    after = UnityPy.load(result).container
    if before.keys() != after.keys() or bytes(after[SWITCHES].read().m_Script) != edited.encode("utf-8"):
        raise ValueError("native equipment gate did not round-trip")
    old_objects = switch.assets_file.objects
    new_objects = after[SWITCHES].get_obj().assets_file.objects
    if old_objects.keys() != new_objects.keys() or any(
            obj.get_raw_data() != new_objects[key].get_raw_data()
            for key, obj in old_objects.items() if key != switch.path_id):
        raise ValueError("unrelated tableAssets object changed")
    return result, skill_lot


def build_app(source: bytes, cecil: Path, webplayer: Path, csc: Path) -> tuple[bytes, dict]:
    body, entries, _ = unpack(source)
    mono = webplayer / "mono/Stable3.x.x"
    with TemporaryDirectory(prefix="oni-onikuji-icons-") as directory:
        stage = Path(directory)
        # Mono's system libraries and the WebPlayer engine live in separate dirs.
        for lib_dir in (mono / "Data/lib", webplayer / "player/Stable3.x.x/Data/lib"):
            for library in lib_dir.glob("*.dll"):
                shutil.copyfile(library, stage / library.name)
        for name, data in entries.items():
            if name.endswith(".dll"):
                (stage / name).write_bytes(data)
        assembly, patched = stage / ASSEMBLY, stage / "patched.dll"
        tokens = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                      "-File", TOOLS / "patch_onikuji_icons.ps1", "-Original", assembly, "-Output", patched,
                      "-CecilPath", cecil]).splitlines()
        if len(tokens) != 4 or len(set(tokens)) != 4 or any(len(t) != 8 or not t.startswith("06") for t in tokens):
            raise ValueError("expected two changed overloads and two added callbacks")
        replaced, offset = replace_entry(body, ASSEMBLY, patched.read_bytes())
        candidate = pack_app(source, replaced, offset)
        proof = compare(source, candidate)
        assembly.write_bytes(unpack(candidate)[1][ASSEMBLY])
        structural = verify_assembly(assembly)
        if not structural["valid"]:
            raise ValueError(f"IL verification failed: {structural}")
        probe = stage / "jit.exe"
        run([csc, "/nologo", "/platform:x86", "/out:" + str(probe), TOOLS / "verify_perf_tier3_mono.cs"])
        jit = run([probe, mono / "mono-1-vc.dll", stage, assembly, *tokens])
        if jit.count("original_mono_jit token=") != len(tokens):
            raise ValueError("shipped Mono did not JIT both overloads and callbacks")
        return candidate, {**proof, "jit_methods": len(tokens)}


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("app", "table", "cecil", "webplayer", "csc", "output"):
        cli.add_argument("--" + name, type=Path, required=True)
    for name in ("app", "table"):
        cli.add_argument("--" + name + "-sha256", required=True)
    args = cli.parse_args()
    output = offline_output(args.output)
    app = checked_bytes(args.app, args.app_sha256)
    table = checked_bytes(args.table, args.table_sha256)
    app_candidate, app_proof = build_app(app, args.cecil, args.webplayer, args.csc)
    table_candidate, lot = build_table(table)
    if args.app.read_bytes() != app or args.table.read_bytes() != table:
        raise ValueError("source changed while building")
    output.mkdir(parents=True)
    products = {"app.unity3d": app_candidate, args.table.name: table_candidate, "equipSkillLot.json": lot}
    for name, content in products.items():
        (output / name).write_bytes(content)
    report = {"app": app_proof, "table_source_sha256": args.table_sha256.lower(), "files": {
        name: sha256(content).hexdigest() for name, content in products.items()}}
    (output / "build.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["files"]))


if __name__ == "__main__":
    main()
