"""Offline packaging safety plus executable probes of the emitted IL patch."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools.build_country_fix import replace_entry, pack_app
from tools import build_item25_client as tool
from tests.test_unityweb_lzma import bundle
from tools.repair_unityweb_lzma import repair

ROOT = Path(__file__).resolve().parents[1]
CECIL = os.environ.get("ONI_ITEM25_CECIL")


def app(assembly=b"original-assembly"):
    # Generate a structurally valid legacy app with two independent entries.
    import struct
    data = b"\0\0\0\1Assembly-CSharp.dll\0" + struct.pack(">II", 36, len(assembly))
    data = data.ljust(36, b"\0") + assembly
    data, first = replace_entry(data, tool.ASSEMBLY, assembly)
    original, _ = repair(bundle(data))
    return pack_app(original, data, first)


class Item25BuildTests(unittest.TestCase):
    def test_roundtrip_manifest_checks_headers_untouched_entries_and_exact_rollback(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); output = root / "built"; output.mkdir()
            source = app(); body, files, _ = tool.unpack(source)
            changed, first = replace_entry(body, tool.ASSEMBLY, b"patched-assembly")
            candidate = pack_app(source, changed, first)
            proof = tool.compare(source, candidate)
            manifest = dict(schema=1, **proof)
            for name, value in (("app.original.unity3d", source), ("app.unity3d", candidate),
                                ("Assembly-CSharp.original.dll", files[tool.ASSEMBLY]),
                                ("Assembly-CSharp.patched.dll", b"patched-assembly")):
                (output / name).write_bytes(value)
            (output / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
            expected = tool.digest(source)["sha256"]
            self.assertEqual(tool.verify_output(output, expected), proof)
            result = tool.rollback(output, expected, root / "restored.unity3d")
            self.assertTrue(result["byte_identical"])
            self.assertEqual((root / "restored.unity3d").read_bytes(), source)
            with self.assertRaisesRegex(ValueError, "new"):
                tool.rollback(output, expected, root / "restored.unity3d")
            with self.assertRaisesRegex(ValueError, "baseline"):
                tool.verify_output(output, "0" * 64)
            (output / "app.unity3d").write_bytes(candidate[:-1])
            with self.assertRaises(ValueError):
                tool.rollback(output, expected, root / "must-not-exist")
            self.assertFalse((root / "must-not-exist").exists())

    def test_unsafe_output_unknown_baseline_and_tool_failure_never_publish_candidate(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary); source = root / "source"; source.write_bytes(app())
            expected = tool.digest(source.read_bytes())["sha256"]
            for forbidden in (root, root / "OniSoul-Local/server/output", root / "oni-soul/app"):
                with self.assertRaises(ValueError):
                    tool.offline_output(forbidden)
            with self.assertRaisesRegex(ValueError, "baseline"):
                tool.build(source, "0"*64, root, root, root / "bad-hash", "powershell")
            with patch.object(tool, "references_to"), patch.object(tool, "run_patch", side_effect=ValueError("tool failed")):
                with self.assertRaisesRegex(ValueError, "tool failed"):
                    tool.build(source, expected, root, root, root / "failed", "powershell")
            self.assertFalse((root / "failed").exists())
            self.assertEqual(tool.digest(source.read_bytes())["sha256"], expected)

    def test_reject_unknown_lzma_length_unchanged_dll_and_modified_assets(self):
        import struct
        source = app(); body, _, _ = tool.unpack(source)
        with self.assertRaisesRegex(ValueError, "not patched"):
            tool.compare(source, source)
        corrupt = bytearray(source); offset = tool.layout(source)[0]
        struct.pack_into("<Q", corrupt, offset + 5, (1 << 64) - 1)
        with self.assertRaisesRegex(ValueError, "unknown LZMA"):
            tool.unpack(corrupt)
        # Independently build an app with an asset entry; changing that asset
        # while changing the assembly must still be rejected.
        names = [(tool.ASSEMBLY, b"old"), ("level0", b"scene")]
        start = 4 + sum(len(n) + 9 for n, _ in names); start = (start + 3) & ~3
        directory = bytearray(struct.pack(">I", 2)); chunks = bytearray()
        for name, value in names:
            chunks += b"\0" * (-len(chunks) % 4)
            directory += name.encode() + b"\0" + struct.pack(">II", start + len(chunks), len(value)); chunks += value
        payload = bytes(directory).ljust(start, b"\0") + chunks
        old = pack_app(source, payload, start)
        changed, first = replace_entry(payload, tool.ASSEMBLY, b"new")
        changed, first = replace_entry(changed, "level0", b"broken")
        with self.assertRaisesRegex(ValueError, "unrelated"):
            tool.compare(old, pack_app(source, changed, first))


@unittest.skipUnless(CECIL and shutil.which("powershell"), "set ONI_ITEM25_CECIL to net40 Cecil for executable IL probes")
class Item25ILTests(unittest.TestCase):
    def test_actual_emitted_il_executes_and_rejects_reapplication_and_unrelated_changes(self):
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            unity = folder / "UnityEngine.dll"; original = folder / "Assembly-CSharp.dll"; patched = folder / "patched.dll"
            # Compile synthetic references using the installed Windows compiler;
            # original game assemblies are never loaded in this test process.
            unity_source = folder / "Unity.cs"
            unity_source.write_text('namespace UnityEngine { public static class Debug { public static void LogWarning(object value) {} } }', encoding="utf-8")
            compile_script = folder / "compile.ps1"
            compile_script.write_text("param([string]$UnitySource,[string]$Unity,[string]$Source,[string]$Output)\n$ErrorActionPreference='Stop'\n"
                "Add-Type -Path $UnitySource -OutputAssembly $Unity\n"
                "Add-Type -Path $Source -OutputAssembly $Output -ReferencedAssemblies @($Unity,'System.dll','System.Core.dll')\n", encoding="utf-8")
            process = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(compile_script),
                "-UnitySource", str(unity_source), "-Unity", str(unity), "-Source", str(ROOT / "tests/fixtures/item25_client.cs"), "-Output", str(original)], capture_output=True, text=True)
            self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
            verification = tool.run_patch(original, patched, Path(CECIL), "powershell")
            self.assertIn("changed_original_methods=2", verification)
            self.assertEqual(tool.run_patch(original, patched, Path(CECIL), "powershell", verify=True), verification)
            with self.assertRaisesRegex(ValueError, "already installed"):
                tool.run_patch(patched, folder / "duplicate.dll", Path(CECIL), "powershell")
            for old, new in (("Recoverable callback failed", "recoverable callback failed"), ("parser", "pArser")):
                changed = patched.read_bytes().replace(old.encode("utf-16-le"), new.encode("utf-16-le"))
                self.assertNotEqual(changed, patched.read_bytes())
                tampered = folder / "tampered.dll"; tampered.write_bytes(changed)
                with self.assertRaisesRegex(ValueError, "method changed|IL differs"):
                    tool.run_patch(original, tampered, Path(CECIL), "powershell", verify=True)
            # Paths are structured script arguments, never interpolated commands.
            probe = folder / "probe.ps1"
            probe.write_text("param([string]$Unity,[string]$Patched)\n$ErrorActionPreference='Stop'\n"
                "[Reflection.Assembly]::LoadFrom($Unity) | Out-Null\n"
                "[Reflection.Assembly]::LoadFrom($Patched) | Out-Null\n[ClientProbe]::Run()\n", encoding="utf-8")
            process = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(probe),
                "-Unity", str(unity), "-Patched", str(patched)], capture_output=True, text=True)
            self.assertEqual(process.returncode, 0, process.stdout + process.stderr)
            self.assertIn("verified:", process.stdout)
