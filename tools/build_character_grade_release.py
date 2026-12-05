"""Build the paired offline PC app and tableAssets update for ordinary evolution."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.assets import legacy_pc
from app.business.character_evolution import (
    EVOLUTION_COST_EVENT_COEFFICIENT, MAX_EVOLUTION_GRADE, evolution_gold_cost,
)
from app.minijson import parse_json_document
from tools.build_country_fix import pack_app, replace_entry
from tools.build_item25_client import ASSEMBLY, compare, offline_output, unpack
from tools.build_widescreen_client import run
from tools.verify_il_bodies import verify_assembly

TOOLS = Path(__file__).resolve().parent
DEFINES = "defines.json"
GRADES = "characterGrade.json"
EVENT_COEF = "eventCoef.json"
ITEM_NAMES = "item01message.json"
EVENT_COST = "grade_up_cost_coef"
# Japanese Capcom notices establish these tier labels. See character-evolution-evidence.md.
OFFERING_TIERS = {
    "ITEM_MSG_01_0134101_NAME": "壹",
    "ITEM_MSG_01_0207101_NAME": "四",
    "ITEM_MSG_01_0207201_NAME": "伍",
    "ITEM_MSG_01_0207301_NAME": "六",
    "ITEM_MSG_01_0207401_NAME": "七",
    "ITEM_MSG_01_0207501_NAME": "八",
    "ITEM_MSG_01_0207601_NAME": "九",
}


def checked_bytes(path: Path, expected: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected.lower():
        raise ValueError(f"{path.name}: source SHA256 differs from the approved baseline")
    return data


def build_tables(source: bytes, server_tables: Path, coefficient: float = 1) -> tuple[bytes, bytes]:
    import UnityPy

    before = UnityPy.load(source).container
    def table(name: str) -> dict:
        return parse_json_document(bytes(before[name.lower()].read().m_Script))

    def server_table(name: str) -> dict:
        return parse_json_document((server_tables / name).read_bytes())

    event = server_table(EVENT_COEF)
    event_cost = event["eventCoef"][EVENT_COST]
    evolution_gold_cost(0, event_cost["value"])
    event_cost["value"] = 1
    if table(EVENT_COEF) != event or table("characterLevel.json") != server_table("characterLevel.json"):
        raise ValueError("eventCoef or characterLevel: PC and server records differ")
    event_cost["value"] = coefficient

    base_grades = server_table(GRADES)
    preview = table(GRADES)
    for key, row in preview["characterGrade"].items():
        full_cost = base_grades["characterGrade"][key]["cost"]
        if row["cost"] not in (full_cost, evolution_gold_cost(full_cost, EVOLUTION_COST_EVENT_COEFFICIENT)):
            raise ValueError(f"{GRADES}: unexpected PC cost for G{key}")
        row["cost"] = full_cost
    if preview != base_grades:
        raise ValueError(f"{GRADES}: PC and server records differ")
    # The PC reads characterGrade.cost directly. Apply the coefficient to its
    # preview rows, while the server keeps the original amounts as its base.
    for row in preview["characterGrade"].values():
        row["cost"] = evolution_gold_cost(row["cost"], coefficient)

    defines = table(DEFINES)
    row = defines["defines"]["character_grade_limit"]
    if row.get("id") != "character_grade_limit" or row.get("value") not in (4, MAX_EVOLUTION_GRADE):
        raise ValueError("unexpected character grade limit")
    row["value"] = MAX_EVOLUTION_GRADE

    item_names = table(ITEM_NAMES)
    for key, tier in OFFERING_TIERS.items():
        name = item_names["message"][key]
        label = f"万能进化祭品【{tier}】"
        if name["tw"] not in ("万能进化祭品", label):
            raise ValueError(f"{key}: unexpected offering name")
        name["tw"] = label

    edited = {DEFINES: defines, GRADES.lower(): preview, ITEM_NAMES: item_names}
    expected = {}
    replacements = {}
    for name, document in edited.items():
        obj = before[name].get_obj()
        tree = obj.read_typetree()
        tree["m_Script"] = json.dumps(document, ensure_ascii=False, separators=(",", ":"))
        expected[name] = tree["m_Script"].encode("utf-8")
        replacements[obj.path_id] = obj.save_typetree(tree)
    header, _, original_node = legacy_pc.unpack(source)
    body = legacy_pc.repack_serialized(original_node, before[DEFINES].get_obj().assets_file, replacements)
    candidate = legacy_pc.pack_pc(header, "CustomAssetBundle-" + hashlib.md5(body).hexdigest(), body)
    after = UnityPy.load(candidate).container
    if before.keys() != after.keys():
        raise ValueError("tableAssets container bindings changed")
    for name, pointer in after.items():
        script = expected[name] if name in expected else bytes(before[name].read().m_Script)
        if bytes(pointer.read().m_Script) != script:
            raise ValueError(f"{name}: round-trip TextAsset mismatch")
    return candidate, json.dumps(event, ensure_ascii=False, indent=2).encode("utf-8") + b"\n"


def build_app(source: bytes, cecil: Path, webplayer: Path, csc: Path) -> tuple[bytes, int, int]:
    body, entries, _ = unpack(source)
    mono = webplayer / "mono/Stable3.x.x"
    with TemporaryDirectory(prefix="oni-character-grade-") as directory:
        stage = Path(directory)
        for lib_dir in (mono / "Data/lib", webplayer / "player/Stable3.x.x/Data/lib"):
            for library in lib_dir.glob("*.dll"):
                shutil.copyfile(library, stage / library.name)
        for name, data in entries.items():
            if name.endswith(".dll"):
                (stage / name).write_bytes(data)
        original = stage / ASSEMBLY
        patched = stage / "patched.dll"
        tokens = run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                      "-File", TOOLS / "patch_character_grade_client.ps1", "-Original", original,
                      "-Output", patched, "-CecilPath", cecil, "-OpenGrade", str(MAX_EVOLUTION_GRADE)]).splitlines()
        if len(tokens) != 5 or any(len(token) != 8 or not token.startswith("06") for token in tokens):
            raise ValueError("expected five patched method tokens")
        replaced, offset = replace_entry(body, ASSEMBLY, patched.read_bytes())
        candidate = pack_app(source, replaced, offset)
        proof = compare(source, candidate)
        original.write_bytes(unpack(candidate)[1][ASSEMBLY])
        structural = verify_assembly(original)
        if not structural["valid"]:
            raise ValueError(f"structural IL verification failed: {structural}")
        probe = stage / "jit.exe"
        run([csc, "/nologo", "/platform:x86", "/out:" + str(probe), TOOLS / "verify_perf_tier3_mono.cs"])
        jit = run([probe, mono / "mono-1-vc.dll", stage, original, *tokens])
        if jit.count("original_mono_jit token=") != len(tokens):
            raise ValueError("the shipped Mono did not JIT every changed method")
    return candidate, len(tokens), len(proof["preserved_entries"])


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    for name in ("table", "server-tables", "output"):
        cli.add_argument("--" + name, type=Path, required=True)
    for name in ("app", "cecil", "webplayer", "csc"):
        cli.add_argument("--" + name, type=Path)
    cli.add_argument("--app-sha256")
    cli.add_argument("--table-sha256", required=True)
    cli.add_argument("--table-only", action="store_true", help="keep an already installed G7 app bundle")
    cli.add_argument("--evolution-campaign", action="store_true", help="build matching one-tenth evolution prices")
    args = cli.parse_args()
    if not args.table_only and not all((args.app, args.app_sha256, args.cecil, args.webplayer, args.csc)):
        cli.error("full release requires --app, --app-sha256, --cecil, --webplayer and --csc")
    output = offline_output(args.output)
    table = checked_bytes(args.table, args.table_sha256)
    coefficient = EVOLUTION_COST_EVENT_COEFFICIENT if args.evolution_campaign else 1
    table_candidate, server_event = build_tables(table, args.server_tables, coefficient)
    files = [(legacy_pc.request_file("tableAssets"), table_candidate, args.table_sha256),
             (EVENT_COEF, server_event, hashlib.sha256((args.server_tables / EVENT_COEF).read_bytes()).hexdigest())]
    proof = {"evolution_grade": MAX_EVOLUTION_GRADE, "evolution_cost_coefficient": coefficient, "files": {}}
    if not args.table_only:
        app = checked_bytes(args.app, args.app_sha256)
        app_candidate, jit_methods, preserved_entries = build_app(app, args.cecil, args.webplayer, args.csc)
        proof.update(mono_jit_methods=jit_methods, preserved_app_entries=preserved_entries)
        files.append(("app.unity3d", app_candidate, args.app_sha256))
    output.mkdir()
    for filename, data, baseline in files:
        (output / filename).write_bytes(data)
        proof["files"][filename] = {"source_sha256": baseline.lower(), "sha256": hashlib.sha256(data).hexdigest(),
                                    "bytes": len(data)}
    (output / "build.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
