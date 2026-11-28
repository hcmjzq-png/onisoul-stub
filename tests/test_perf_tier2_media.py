"""Independent synthetic bundles; no installed game assets or server needed."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import optimize_pc_media as media
from tools import legacy_pc_container as container
from tools import report_pc_media as report
from tools.build_ost_bgm_bundles import wav_bytes
from tests.test_ost_bgm_bundles import synthetic_template, tone, encoder

HAS_MEDIA = all(importlib.util.find_spec(x) for x in ("UnityPy", "etcpak", "numpy", "PIL"))


def texture_bundle(width=16, height=16, name="chara_test", texture_format=4):
    """Generate our own legacy recursive Texture2D schema and v9 object table."""
    def node(kind, name, size=-1, flags=0, children=()):
        return kind, name, size, flags, children
    def string_node(name):
        return node("string", name, flags=0x8000, children=[node("Array", "Array", children=[
            node("int", "size", 4), node("char", "data", 1)])])
    tree = node("Texture2D", "Base", children=[string_node("m_Name"),
        *[node("int", n, 4) for n in ("m_Width", "m_Height", "m_CompleteImageSize", "m_TextureFormat")],
        node("bool", "m_MipMap", 1), node("bool", "m_IsReadable", 1), node("bool", "m_ReadAllowed", 1, 0x4000),
        node("int", "m_ImageCount", 4), node("int", "m_TextureDimension", 4),
        node("GLTextureSettings", "m_TextureSettings", children=[node("int", "m_FilterMode", 4),
            node("int", "m_Aniso", 4), node("float", "m_MipBias", 4), node("int", "m_WrapMode", 4)]),
        node("int", "m_LightmapFormat", 4), node("int", "m_ColorSpace", 4),
        node("TypelessData", "image data", flags=0x4000, children=[node("int", "size", 4), node("UInt8", "data", 1)])])
    def schema(n, counter=None):
        counter = [0] if counter is None else counter
        kind, name, size, flags, children = n
        index = counter[0]
        counter[0] += 1
        return (kind.encode()+b"\0"+name.encode()+b"\0"+struct.pack("<6i", size, index, 0, 1, flags, len(children))
                + b"".join(schema(c, counter) for c in children))
    def string(value):
        encoded = value.encode()
        return (struct.pack("<I", len(encoded))+encoded).ljust((4+len(encoded)+3)&~3, b"\0")
    # Color quadrants and transparent/soft-alpha blocks exercise orientation,
    # BC3 alpha endpoints and exact-zero transparency without game imagery.
    pixels = b"".join(bytes((40+(x//4)*8, 80+(y//4)*8, 120, (0, 64, 128, 255)[(x//4)%4]))
                      for y in range(height) for x in range(width))
    if texture_format == 12:
        pixels = bytes(width*height)
    data = string(name)+struct.pack("<4i???x2i2if3i", width, height, len(pixels), texture_format,
        False, False, True, 1, 2, 0, 1, 0., 0, 0, 1)+struct.pack("<i", len(pixels))+pixels
    data += bytes(-len(data)%4)
    metadata = b"3.5.6f4\0"+struct.pack("<ii", 7, 1)+struct.pack("<i", 28)+schema(tree)
    metadata += struct.pack("<ii", 0, 1)+struct.pack("<iIIiHH", 2, 0, len(data), 28, 28, 0)
    metadata += struct.pack("<i", 0)+b"\0"
    offset = (20+len(metadata)+15)&~15
    raw = (struct.pack(">4I", len(metadata), offset+len(data), 9, offset)+bytes(4)+metadata).ljust(offset, b"\0")+data
    header = b"UnityWeb\0"+struct.pack(">I", 3)+b"3.x.x\0"+b"3.5.6f4\0"+bytes(33)
    return container.pack(header, "CAB-synthetic-texture", raw, "lzma")


class MediaPolicyTests(unittest.TestCase):
    def test_whitelist_blacklist_and_dimensions(self):
        tree = dict(m_Name="painting", m_TextureFormat=4, m_Width=1024, m_Height=512, m_MipMap=False)
        for group in media.GROUPS:
            self.assertIsNone(media.texture_skip(group, tree))
        for group in ("font", "font12_18_24", "skillplate", "mskillplate", "item", "scene"):
            self.assertEqual(media.texture_skip(group, tree, True), "protected_text_or_icon")
        for name in ("font12_18_24", "UI_FONT_atlas", "skillplate_a", "mskillplate_a", "item_a"):
            self.assertEqual(media.texture_skip("chara", tree | dict(m_Name=name)), "protected_text_or_icon")
        self.assertEqual(media.texture_skip("giganticBack", tree | dict(m_Name="MONSTER_MSG_NAME_2_00001_01")), "protected_gigantic_nameplate")
        for fmt in (10, 12, 1):
            self.assertEqual(media.texture_skip("chara", tree | dict(m_TextureFormat=fmt)), "already_compressed_or_not_rgba32")
        for dimensions in ((511, 512), (512, 513), (0, 512)):
            self.assertEqual(media.texture_skip("chara", tree | dict(zip(("m_Width", "m_Height"), dimensions))), "not_block_aligned")
        self.assertEqual(media.texture_skip("other", tree), "outside_whitelist")
        self.assertIsNone(media.texture_skip("other", tree, True))
        self.assertEqual(media.texture_skip("chara", tree | dict(m_MipMap=True)), "mipmapped_texture")

    def test_transcode_parameters_and_cli_defaults(self):
        args = media.parser().parse_args(["build", "--kind", "bgm", "--bundles", "input", "--output", "review"])
        self.assertEqual((args.mode, args.bitrate, args.compression), ("ogg", "192k", "raw"))
        options = media.transcode_options("192k")
        for expected in (("-b:a", "192k"), ("-ac", "2"), ("-ar", "44100"), ("-c:a", "libvorbis")):
            self.assertEqual(options[options.index(expected[0])+1], expected[1])
        self.assertFalse({"-t", "-ss", "-to", "-af"} & set(options))
        for value in ("0k", "192k -t 1", "-1k", "a"):
            with self.assertRaises(ValueError):
                media.transcode_options(value)

    def test_output_guards(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/"runtime/assets/pc/bundles"
            source.mkdir(parents=True)
            for output in (source, source/"candidates", root/"runtime/server/work", root):
                with self.assertRaises(ValueError):
                    media.offline_output(output, source)
            self.assertEqual(media.offline_output(root/"review", source), root/"review")
            for path in ("../foo", "/root", "C:/root", "a\\b"):
                with self.assertRaises(ValueError):
                    media.inside(root, path)

    def test_json_write_failure_cleans_temp_and_preserves_manifest(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root/"manifest.json"
            original = b'{"original": true}\n'
            path.write_bytes(original)
            create_file = tempfile.NamedTemporaryFile

            def fail_write(_data):
                raise OSError("synthetic disk full")

            def failing_file(*args, **kwargs):
                stream = create_file(*args, **kwargs)
                stream.write = fail_write
                return stream

            with patch.object(media.tempfile, "NamedTemporaryFile", side_effect=failing_file):
                with self.assertRaisesRegex(OSError, "disk full"):
                    media.json_write(path, {"replacement": True})
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(list(root.iterdir()), [path])

    def test_synthetic_report_manifest_override_metrics_and_selection(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output = root/"source", root/"report"
            source.mkdir()
            texture = dict(name="synthetic", width=16, height=16, skip=None, before_bytes=1024,
                           after_bytes=256, metrics=dict(composite_psnr_db=40, alpha_edge_max_error=2,
                                                       transparent_alpha_leaks=0))
            entry = dict(kind="textures", relative="chara/synthetic.unity3d",
                         path="candidates/chara/synthetic.unity3d", rollback="rollback/original.unity3d",
                         source_sha256="a"*64, sha256="b"*64, source_bytes=500, bytes=200,
                         verification=dict(textures=[texture]), samples=[])
            directories = [root/"first", root/"reviewed"]
            for directory, candidate_bytes, digest in zip(directories, (200, 180), ("b"*64, "c"*64)):
                directory.mkdir()
                manifest = dict(source_root=str(source), settings=dict(kind="textures"), skipped=[],
                                files=[entry | dict(bytes=candidate_bytes, sha256=digest)])
                (directory/media.MANIFEST).write_text(json.dumps(manifest), encoding="utf-8")
            summary = report.summarize(directories, output)
            stats = summary["textures"]["groups"]["chara"]
            self.assertEqual(stats["candidates"], 1)
            self.assertEqual((stats["total_directory_bytes_before"], stats["total_directory_bytes_after"]), (500, 180))
            self.assertEqual((stats["rgba_bytes_before"], stats["bc3_bytes_after"]), (1024, 256))
            self.assertEqual(summary["qa"], [dict(group="chara", bundle=entry["relative"], name="synthetic",
                                                 width=16, height=16, **texture["metrics"])])
            self.assertEqual(json.loads((output/"summary.json").read_text(encoding="utf-8")), summary)
            selection = json.loads((output/"selection.json").read_text(encoding="utf-8"))
            self.assertEqual(len(selection["files"]), 1)
            selected = selection["files"][0]
            self.assertEqual(selected["sha256"], "c"*64)
            self.assertEqual((output/selected["candidate"]).resolve(), directories[1]/entry["path"])
            self.assertEqual((output/selected["rollback"]).resolve(), directories[1]/entry["rollback"])
            self.assertFalse(selection["installed"])
            self.assertIn("Native WebPlayer", (output/"index.html").read_text(encoding="utf-8"))


@unittest.skipUnless(HAS_MEDIA, "optional offline media dependencies")
class MediaBundleTests(unittest.TestCase):
    def test_raw_lzma_readback_and_bounds(self):
        blob = texture_bundle()
        header, archive, raw = container.unpack(blob)
        for compression, signature in (("raw", "UnityRaw"), ("lzma", "UnityWeb")):
            rebuilt = container.pack(header, archive, raw, compression)
            self.assertEqual(container.header_info(rebuilt)["signature"], signature)
            self.assertEqual(container.unpack(rebuilt)[1:], (archive, raw))
            self.assertEqual(media.objects(rebuilt)[3][0].read_typetree()["m_Name"], "chara_test")
        invalid = bytearray(container.pack(header, archive, raw))
        struct.pack_into(">I", invalid, 9, 6)
        with self.assertRaises(ValueError):
            container.unpack(bytes(invalid))
        with self.assertRaises(ValueError):
            container.unpack(blob[:-1])

    def test_bc3_repeatable_roundtrip_zero_alpha_and_settings(self):
        source = texture_bundle()
        candidate, proof, previews = media.build_textures(source, "chara")
        self.assertIsNotNone(candidate)
        self.assertEqual(candidate, media.build_textures(source, "chara")[0])
        record = proof["textures"][0]
        self.assertEqual(record["after_bytes"]*4, record["before_bytes"])
        self.assertEqual(record["metrics"]["transparent_alpha_leaks"], 0)
        before = media.objects(source)[3][0].read_typetree()
        after = media.objects(candidate)[3][0].read_typetree()
        for key in ("m_Name", "m_Width", "m_Height", "m_MipMap", "m_TextureSettings"):
            self.assertEqual(before[key], after[key])
        self.assertEqual(after["m_TextureFormat"], 12)
        self.assertEqual(len(previews), 1)
        giant, giant_proof, _ = media.build_textures(source, "giganticRaidBoss")
        self.assertIsNotNone(giant)
        self.assertEqual(giant_proof["textures"][0]["dither_strength"], 2)
        self.assertEqual(giant, media.build_textures(source, "giganticRaidBoss")[0])

    def test_blacklisted_objects_remain_unmodified_and_quality_gate(self):
        for name in ("MONSTER_MSG_NAME_2_00001_01", "font12_18_24", "skillplate_a", "item_a"):
            self.assertIsNone(media.build_textures(texture_bundle(name=name), "giganticBack")[0])
        self.assertIsNone(media.build_textures(texture_bundle(width=15), "chara")[0])
        self.assertIsNone(media.build_textures(texture_bundle(texture_format=12), "chara")[0])
        metrics = dict(transparent_alpha_leaks=1, alpha_max_error=0, composite_psnr_db=99)
        self.assertFalse(media.qa_passes(metrics))
        self.assertFalse(media.qa_passes(metrics | dict(transparent_alpha_leaks=0, composite_psnr_db=20)))
        self.assertFalse(media.qa_passes(metrics | dict(transparent_alpha_leaks=0, alpha_max_error=33)))
        with patch.object(media, "objects", return_value=(None, None, None,
                [SimpleNamespace(type=SimpleNamespace(name="MeshRenderer"))])):
            with self.assertRaisesRegex(ValueError, "empty-root"):
                media.build_textures(b"synthetic", "giganticBack")

    def test_manifest_incremental_restore_and_tamper(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/"source"
            path = source/"chara/synthetic.unity3d"
            path.parent.mkdir(parents=True)
            blob = texture_bundle()
            path.write_bytes(blob)
            args = media.parser().parse_args(["build", "--kind", "textures", "--bundles", str(source),
                "--output", str(root/"review"), "--group", "chara", "--samples-per-group", "0",
                "--include", "chara/synthetic.unity3d"])
            self.assertEqual(media.build(args)["candidates"], 1)
            self.assertEqual(media.verify(args.output, source)["verified"], 1)
            self.assertEqual(media.build(args)["candidates"], 1)
            self.assertEqual(media.restore(args.output, root/"rollback-export", source)["rollback_exported"], 1)
            self.assertEqual((root/"rollback-export/chara/synthetic.unity3d").read_bytes(), blob)
            self.assertEqual(path.read_bytes(), blob)
            manifest = json.loads((args.output/media.MANIFEST).read_text())
            backup = args.output/manifest["files"][0]["rollback"]
            backup.write_bytes(b"tampered")
            with self.assertRaisesRegex(ValueError, "SHA256"):
                media.verify(args.output)

    def test_dot_include_normalized_for_verify_restore_and_incremental(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root/"source"
            path = source/"painting/synthetic.unity3d"
            path.parent.mkdir(parents=True)
            blob = texture_bundle()
            path.write_bytes(blob)
            args = media.parser().parse_args(["build", "--kind", "textures", "--bundles", str(source),
                "--output", str(root/"review"), "--group", "chara", "--samples-per-group", "0",
                "--include", "./painting/synthetic.unity3d"])
            self.assertEqual(media.build(args)["candidates"], 1)
            manifest = json.loads((args.output/media.MANIFEST).read_text(encoding="utf-8"))
            self.assertEqual(manifest["settings"]["includes"], ["painting/synthetic.unity3d"])
            self.assertEqual(media.verify(args.output, source)["verified"], 1)
            self.assertEqual(media.restore(args.output, root/"restored", source)["rollback_exported"], 1)
            self.assertEqual((root/"restored/painting/synthetic.unity3d").read_bytes(), blob)
            args.include = ["painting/synthetic.unity3d"]
            self.assertEqual(media.build(args)["candidates"], 1)

    @unittest.skipUnless(encoder(), "FFmpeg unavailable")
    def test_bgm_full_duration_dual_containers_and_lossless(self):
        wav = wav_bytes(tone(frames=48000), 48000, 2)
        template = synthetic_template(wav)
        clip = next(o for o in media.objects(template)[3] if o.type.name == "AudioClip")
        tree = clip.read_typetree()
        tree.update(m_Name="mm_14", m_Format=0, m_Type=20)
        template, _ = media.repackage(template, {clip.path_id: tree}, "lzma")
        audio_hashes = []
        for compression in ("raw", "lzma"):
            output, proof = media.build_bgm(template, "mm_14", encoder(), compression=compression)
            audio_hashes.append(proof["audio_after_sha256"])
            self.assertLess(abs(proof["before"]["seconds"]-proof["after"]["seconds"]), .05)
            self.assertEqual(proof["after"]["rate"], 44100)
            self.assertEqual(proof["after"]["channels"], 2)
            self.assertEqual(container.header_info(output)["signature"], "UnityRaw" if compression == "raw" else "UnityWeb")
        self.assertEqual(len(set(audio_hashes)), 1)
        output, proof = media.build_bgm(template, "mm_14", encoder(), mode="lossless-raw")
        self.assertEqual(proof["audio_before_sha256"], proof["audio_after_sha256"])
        self.assertEqual(media.objects(output)[3][1].get_raw_data(), media.objects(template)[3][1].get_raw_data())
        with self.assertRaises(ValueError):
            media.build_bgm(template, "mm_01", encoder())
        with self.assertRaises(ValueError):
            media.audio_info(b"OggSbroken")
        with patch.object(media, "ffmpeg", return_value=b"OggSbroken"):
            with self.assertRaises(ValueError):
                media.build_bgm(template, "mm_14", encoder())


if __name__ == "__main__":
    unittest.main()
