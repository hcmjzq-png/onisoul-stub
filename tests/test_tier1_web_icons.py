"""Native CRC32 identity, exact texture selection and no synthetic missing icons."""
import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image

from app.transport.static import StaticFiles
from tools.build_tier1_web_icons import build, web_path


class WebIconTest(unittest.TestCase):
    def test_native_crc_bindings(self):
        self.assertEqual(web_path("item11_0001601"), "7b602930/3ba69d0e")
        self.assertEqual(web_path("item01_0002040"), "91f164c0/4cbd7cae")
        self.assertEqual(web_path("item01_0002046"), "7892c1f5/69d62372")

    def test_existing_texture_is_exported_losslessly_and_served_at_exact_native_path(self):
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


if __name__ == "__main__": unittest.main()
