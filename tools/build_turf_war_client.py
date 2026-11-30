"""Build the local-test client override for the Turf War map and battlefield."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_country_fix import pack_app, replace_entry
from tools.build_item25_client import ASSEMBLY, compare, offline_output, references_to, unpack


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("app", "references", "cecil", "out"):
        parser.add_argument("--" + key, type=Path, required=True)
    parser.add_argument("--powershell", default="powershell.exe")
    parser.add_argument("--field-only", action="store_true", help="use an app with the map patch already installed")
    args = parser.parse_args()
    output = offline_output(args.out)
    original = args.app.read_bytes()
    body, entries, _ = unpack(original)
    patcher = Path(__file__).with_name("patch_turf_war_client.ps1")
    with TemporaryDirectory(prefix="oni-turf-war-") as temporary:
        inputs = Path(temporary)
        references_to(inputs, args.references, entries)
        patched = inputs / "patched.dll"
        command = [args.powershell, "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                   "-File", str(patcher), "-Original", str(inputs / ASSEMBLY), "-Output", str(patched),
                   "-References", str(inputs), "-Cecil", str(args.cecil.resolve(strict=True))]
        subprocess.run(command + (["-FieldOnly"] if args.field_only else []), check=True)
        payload, data_offset = replace_entry(body, ASSEMBLY, patched.read_bytes())
        candidate = pack_app(original, payload, data_offset)
    proof = compare(original, candidate)
    output.mkdir(parents=True)
    (output / "app.unity3d").write_bytes(candidate)
    (output / "manifest.json").write_text(json.dumps(proof, indent=2) + "\n", encoding="utf-8")
    print(f"Preserved {len(proof['preserved_entries'])} other app entries")


if __name__ == "__main__":
    main()
