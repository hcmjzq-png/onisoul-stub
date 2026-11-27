"""Native CRC32 identity, exact texture selection and no synthetic missing icons."""
import hashlib
import importlib.util
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

from app.transport.static import StaticFiles
from tools.build_tier1_web_icons import build, web_path


class WebIconTest(unittest.TestCase):
    def test_native_crc_bindings(self):
        self.assertEqual(web_path("item11_0001601"), "7b602930/3ba69d0e")
        self.assertEqual(web_path("item01_0002040"), "91f164c0/4cbd7cae")
        self.assertEqual(web_path("item01_0002046"), "7892c1f5/69d62372")

    @unittest.skipUnless(importlib.util.find_spec("PIL") and importlib.util.find_spec("UnityPy"),
                         "optional Pillow/UnityPy media dependencies are not installed")
    def test_existing_texture_is_exported_losslessly_and_served_at_exact_native_path(self):
        from PIL import Image

        with TemporaryDirectory() as temp:
            root = Path(temp)
            tables, bundles = root / "tables", root / "bundles"
            tables.mkdir(); (bundles / "item").mkdir(parents=True)
            icon = "item11_0001601"
            (tables / "item11.json").write_text(json.dumps({"item11": {icon: {"iconName": icon}}}))
            source = bundles / "item" / (hashlib.md5(icon.encode("utf-16le")).hexdigest() + ".unity3d")
            source.write_bytes(b"synthetic-source")
            image = Image.new("RGBA", (2, 2), (255, 0, 0, 255)); image.putpixel((0, 0), (0, 255, 0, 255))
            obj = SimpleNamespace(type=SimpleNamespace(name="Texture2D"), read=lambda:
                SimpleNamespace(m_Name=icon + "_01", image=image))
            output = root / "delivery"
            with patch("UnityPy.load", return_value=SimpleNamespace(objects=[obj])):
                result = build(tables, bundles, output)
            staged = [row for row in result if row["status"] == "staged"]
            self.assertEqual(len(staged), 1)
            resource = StaticFiles(output / "web", bundles).resolve("/client/assets/item/7b602930/3ba69d0e.png")
            self.assertIsNotNone(resource)
            self.assertEqual(resource.content_type, "image/png")
            with Image.open(resource.path) as restored:
                self.assertEqual(restored.convert("RGBA").tobytes(), image.tobytes())
            self.assertEqual(len(list(output.rglob("*.png"))), 1)
            with self.assertRaisesRegex(ValueError, "new offline"):
                build(tables, bundles, output)

    def test_missing_optional_dependencies_skip_media_case_without_eager_imports(self):
        import builtins

        source = Path(__file__).read_text(encoding="utf-8")
        real_find, real_import = importlib.util.find_spec, builtins.__import__
        for missing in ("PIL", "UnityPy"):
            with self.subTest(missing=missing):
                def find(name, *args, **kwargs):
                    return None if name == missing else real_find(name, *args, **kwargs)
                def guarded_import(name, *args, **kwargs):
                    if name.split(".")[0] == missing:
                        raise AssertionError("optional dependency imported before skip")
                    return real_import(name, *args, **kwargs)
                module = ModuleType("media_dependency_probe")
                module.__file__ = __file__
                with patch("importlib.util.find_spec", side_effect=find), patch(
                        "builtins.__import__", side_effect=guarded_import):
                    exec(compile(source, __file__, "exec"), module.__dict__)
                    result = unittest.TestResult()
                    module.WebIconTest("test_existing_texture_is_exported_losslessly_and_served_at_exact_native_path").run(result)
                self.assertEqual(result.errors, [])
                self.assertEqual(result.failures, [])
                self.assertEqual(len(result.skipped), 1)


if __name__ == "__main__": unittest.main()
