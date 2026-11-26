"""Byte-exact extraction, including the Unicode corruption found in production."""
import json
import lzma
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from app.minijson import parse_json_document
from tools.extract_tables_from_bundle import extract_assets
from tools import extract_tables_from_bundle as extractor


def asset(name: str, script: bytes) -> bytes:
    name_bytes = name.encode("ascii")
    header = struct.pack("<I", len(name_bytes)) + name_bytes
    header += b"\0" * (-len(header) % 4)
    result = header + struct.pack("<I", len(script)) + script
    return result + b"\0" * (-len(result) % 4)


class TableExtractionTest(unittest.TestCase):
    def test_split_bundle_completion_and_repeat_only_missing(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            out = root / "tables"
            report = root / "report.json"
            main_raw = b'{"assetbundle":{"original":{}}}'
            table_raw = b'{"building":{"castle":{}}}'
            main_bundle = root / "main.unity3d"
            table_bundle = root / "tables.unity3d"
            for bundle, data in (
                (main_bundle, asset("assetbundle.json", main_raw)),
                (table_bundle, asset("building.json", table_raw)),
            ):
                bundle.write_bytes(b"UnityWeb\0" + lzma.compress(data, format=lzma.FORMAT_ALONE))
            declared = [
                {"table_file": "assetbundle.json", "root_key": "assetbundle"},
                {"table_file": "building.json", "root_key": "building"},
            ]

            def run(bundle, only_missing=True):
                stdout = StringIO()
                args = ["--bundle", str(bundle), "--out", str(out), "--report", str(report)]
                if only_missing:
                    args.append("--only-missing")
                with patch.object(extractor, "read_manifest", return_value=declared), redirect_stdout(stdout):
                    code = extractor.main(args)
                return code, stdout.getvalue(), json.loads(report.read_text(encoding="utf-8"))

            code, output, evidence = run(main_bundle)
            self.assertEqual(code, 1)
            self.assertEqual(evidence["missing"], ["building.json"])
            self.assertIn("stub has no assets: building.json", output)

            code, output, evidence = run(table_bundle)
            self.assertEqual(code, 0)
            self.assertEqual(evidence["missing"], [])
            self.assertIn("validated=1 written=1 skipped=1 missing=0", output)
            self.assertNotIn("stub has no assets", output)
            self.assertEqual((out / "assetbundle.json").read_bytes(), main_raw)
            self.assertEqual((out / "building.json").read_bytes(), table_raw)

            # Different destination bytes prove a repeat does not overwrite either table.
            preserved = b'{"building":{"preserved":{}}}'
            (out / "building.json").write_bytes(preserved)
            code, output, evidence = run(table_bundle)
            self.assertEqual(code, 0)
            self.assertEqual(evidence["missing"], [])
            self.assertIn("validated=1 written=0 skipped=2 missing=0", output)
            self.assertEqual((out / "building.json").read_bytes(), preserved)
            self.assertEqual((out / "assetbundle.json").read_bytes(), main_raw)

            # Without the flag, existing files do not satisfy source-bundle coverage.
            code, output, evidence = run(table_bundle, only_missing=False)
            self.assertEqual(code, 1)
            self.assertEqual(evidence["missing"], ["assetbundle.json"])
            self.assertEqual((out / "building.json").read_bytes(), table_raw)

    def test_preserves_unicode_and_comma_sequences_inside_strings(self):
        raw = '{"country_setting":{"country37":{"defaultMapName":"城", "note":"原文,}",},},}'.encode()
        found = extract_assets(asset("country_setting.json", raw), {"country_setting.json": "country_setting"})
        result = found["country_setting.json"]
        self.assertEqual(result.raw, raw)
        row = parse_json_document(result.raw)["country_setting"]["country37"]
        self.assertEqual(row, {"defaultMapName": "城", "note": "原文,}"})
        self.assertEqual(result.rows, 1)

    def test_root_markers_alone_do_not_count_as_textassets(self):
        data = b'{"quest_1_0000":{"id":{}}}'
        self.assertEqual(extract_assets(data, {"quest_1_0000.json": "quest_1_0000"}), {})

    def test_wrong_root_truncated_script_and_invalid_utf8_are_rejected(self):
        name = "quest_1_0000.json"
        declared = {name: "quest_1_0000"}
        samples = [asset(name, b'{"wrong":{}}'), asset(name, b'{"quest_1_0000":{"x":"\xff"}}'),
                   asset(name, b'{"quest_1_0000":{}}')[:-8]]
        for sample in samples:
            with self.subTest(sample=sample):
                self.assertEqual(extract_assets(sample, declared), {})

    def test_empty_tables_are_valid_and_undeclared_names_are_ignored(self):
        name = "quest_1_0000.json"
        data = asset(name, b'{"quest_1_0000":{}}') + asset("other.json", b'{"other":{}}')
        found = extract_assets(data, {name: "quest_1_0000"})
        self.assertEqual(list(found), [name])
        self.assertEqual(found[name].rows, 0)

    def test_duplicate_named_assets_are_ambiguous(self):
        name = "quest_1_0000.json"
        data = asset(name, b'{"quest_1_0000":{}}')
        with self.assertRaisesRegex(ValueError, "duplicate TextAsset"):
            extract_assets(data + data, {name: "quest_1_0000"})
