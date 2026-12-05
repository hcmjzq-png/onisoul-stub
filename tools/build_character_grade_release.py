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
from app.business.character_evolution import MAX_EVOLUTION_GRADE
from app.minijson import parse_json_document
from tools.build_country_fix import pack_app, replace_entry
from tools.build_item25_client import ASSEMBLY, compare, offline_output, unpack
from tools.build_widescreen_client import run
from tools.verify_il_bodies import verify_assembly

TOOLS = Path(__file__).resolve().parent
DEFINES = "defines.json"


def checked_bytes(path: Path, expected: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected.lower():
        raise ValueError(f"{path.name}: source SHA256 differs from the approved baseline")
    return data


def build_tables(source: bytes, server_tables: Path) -> bytes:
    import UnityPy

    before = UnityPy.load(source).container
    for name in ("characterGrade", "characterLevel", "eventCoef"):
        filename = name + ".json"
        downlink = bytes(before[filename.lower()].read().m_Script)
        if parse_json_document(downlink) != parse_json_document((server_tables / filename).read_bytes()):
            raise ValueError(f"{filename}: PC and server records differ")

    obj = before[DEFINES].get_obj()
    if obj.type.name != "TextAsset":
        raise ValueError("expected defines.json TextAsset")
    document = parse_json_document(bytes(obj.read().m_Script))
    row = document["defines"]["character_grade_limit"]
    if row.get("id") != "character_grade_limit" or row.get("value") != 4:
        raise ValueError("expected the original G4 defines row")
    row["value"] = MAX_EVOLUTION_GRADE
    tree = obj.read_typetree()
    tree["m_Script"] = json.dumps(document, ensure_ascii=False, separators=(",", ":"))
    header, _, original_node = legacy_pc.unpack(source)
    body = legacy_pc.repack_serialized(original_node, obj.assets_file,
                                      {obj.path_id: obj.save_typetree(tree)})
    candidate = legacy_pc.pack_pc(header, "CustomAssetBundle-" + hashlib.md5(body).hexdigest(), body)
    after = UnityPy.load(candidate).container
    if before.keys() != after.keys():
        raise ValueError("tableAssets container bindings changed")
    for name, pointer in after.items():
        expected = tree["m_Script"].encode("utf-8") if name == DEFINES else bytes(before[name].read().m_Script)
        if bytes(pointer.read().m_Script) != expected:
            raise ValueError(f"{name}: round-trip TextAsset mismatch")
    return candidate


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
    for name in ("app", "table", "server-tables", "cecil", "webplayer", "csc", "output"):
        cli.add_argument("--" + name, type=Path, required=True)
    cli.add_argument("--app-sha256", required=True)
    cli.add_argument("--table-sha256", required=True)
    args = cli.parse_args()
    output = offline_output(args.output)
    app = checked_bytes(args.app, args.app_sha256)
    table = checked_bytes(args.table, args.table_sha256)
    table_candidate = build_tables(table, args.server_tables)
    app_candidate, jit_methods, preserved_entries = build_app(app, args.cecil, args.webplayer, args.csc)
    output.mkdir()
    paths = (("app.unity3d", app_candidate, args.app_sha256),
             (legacy_pc.request_file("tableAssets"), table_candidate, args.table_sha256))
    proof = {"evolution_grade": MAX_EVOLUTION_GRADE, "mono_jit_methods": jit_methods,
             "preserved_app_entries": preserved_entries, "files": {}}
    for filename, data, baseline in paths:
        (output / filename).write_bytes(data)
        proof["files"][filename] = {"source_sha256": baseline.lower(), "sha256": hashlib.sha256(data).hexdigest(),
                                    "bytes": len(data)}
    (output / "build.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(proof))


if __name__ == "__main__":
    main()
