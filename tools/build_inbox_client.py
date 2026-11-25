"""Build a local PC inbox bridge on a verified installed app bundle."""
from __future__ import annotations

import argparse
import hashlib
import json
import lzma
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.build_country_fix import pack_app, replace_entry
from tools.oni_il import parse_unity_web_data
from tools.repair_unityweb_lzma import layout

ASSEMBLY = "Assembly-CSharp.dll"


def entries(app: bytes) -> tuple[bytes, dict[str, bytes]]:
    body = lzma.decompress(app[layout(app)[0]:], format=lzma.FORMAT_ALONE)
    return body, {entry.name: body[entry.offset:entry.end] for entry in parse_unity_web_data(body).entries}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", required=True, type=Path)
    parser.add_argument("--base-sha256", required=True)
    parser.add_argument("--cecil", required=True, type=Path)
    parser.add_argument("--references", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--csc", type=Path, help="C# compiler, required for COMPAT UIs")
    patches = parser.add_mutually_exclusive_group()
    patches.add_argument("--delivery", action="store_true", help="Add generic reward overflow/reconciliation to an existing same-page bridge")
    patches.add_argument("--trophies", action="store_true", help="Add multi-tier trophy intent and reward reconciliation after the delivery bridge")
    patches.add_argument("--trophy-targets", action="store_true", help="Reconcile raid/VS native point-trophy callbacks after the ordinary trophy patch")
    patches.add_argument("--resource-auction", action="store_true", help="Add resource auction retry identity and current selling-slot reconciliation")
    patches.add_argument("--gigantic", action="store_true", help="Add scheduled native giant icon polling and missing-scene COMPAT")
    args = parser.parse_args()
    source = args.app.read_bytes()
    if hashlib.sha256(source).hexdigest() != args.base_sha256:
        raise ValueError("Inbox client base fingerprint differs from the verified local app")
    body, original = entries(source)
    with TemporaryDirectory() as temp:
        dll = Path(temp) / ASSEMBLY
        patched = Path(temp) / "patched.dll"
        for name, data in original.items():
            if name.endswith(".dll") and Path(name).name == name:
                (Path(temp) / name).write_bytes(data)
        script = ("patch_gigantic_client.ps1" if args.gigantic else
                  "patch_resource_auction_client.ps1" if args.resource_auction else
                  "patch_trophy_targets_client.ps1" if args.trophy_targets else
                  "patch_trophy_client.ps1" if args.trophies else
                  "patch_inbox_delivery_client.ps1" if args.delivery else "patch_inbox_client.ps1")
        helper_args = []
        if args.resource_auction or args.gigantic:
            if args.csc is None:
                parser.error("COMPAT UI builds require --csc")
            helper_name = "OniGiganticCompat" if args.gigantic else "OniResourceAuctionCompat"
            helper = Path(temp) / (helper_name + ".dll")
            subprocess.run([str(args.csc.resolve(strict=True)), "/nologo", "/noconfig", "/target:library", "/optimize+", "/nostdlib+",
                "/reference:" + str((args.references / "UnityEngine.dll").resolve(strict=True)),
                "/reference:" + str((args.references / "mscorlib.dll").resolve(strict=True)),
                "/out:" + str(helper), str(Path(__file__).with_name("client_gigantic_compat.cs" if args.gigantic else "client_resource_auction_compat.cs"))], check=True)
            helper_args = ["-Helper", str(helper)]
        process = subprocess.run(["pwsh", "-NoProfile", "-File", str(Path(__file__).with_name(script)),
                        "-Original", str(dll), "-Output", str(patched), "-CecilPath",
                        str(args.cecil.resolve(strict=True)), "-References", str(args.references.resolve(strict=True)), *helper_args],capture_output=True,text=True)
        if process.returncode:
            raise ValueError(process.stdout + process.stderr)
        assembly = patched.read_bytes()
    changed, offset = replace_entry(body, ASSEMBLY, assembly)
    result = pack_app(source, changed, offset)
    if entries(result)[1] != {**original, ASSEMBLY: assembly}:
        raise ValueError("Unrelated app entries changed")
    with args.output.open("xb") as stream:
        stream.write(result)
    args.output.with_suffix(".manifest.json").write_text(json.dumps({
        "source_sha256":args.base_sha256,"sha256":hashlib.sha256(result).hexdigest(),
        "preserved_entries":[name for name in original if name!=ASSEMBLY],
        "verification":process.stdout.strip(),"generic_delivery":args.delivery,"trophies":args.trophies,"trophy_targets":args.trophy_targets,"resource_auction":args.resource_auction,"gigantic":args.gigantic},indent=2),encoding="utf8")
    print(f"app sha256={hashlib.sha256(result).hexdigest()}, verified {len(original) - 1} unchanged entries")


if __name__ == "__main__":
    main()
