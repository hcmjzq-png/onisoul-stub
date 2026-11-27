"""Offline synthetic tests; no OST, installed client, database or network needed."""
from __future__ import annotations

import argparse
import importlib.util
import json
import math
from pathlib import Path
import shutil
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools import build_ost_bgm_bundles as bgm
from tools import audit_ost_bgm_mapping as audit


def encoder():
    executable = shutil.which("ffmpeg")
    if not executable and importlib.util.find_spec("imageio_ffmpeg"):
        import imageio_ffmpeg
        executable = imageio_ffmpeg.get_ffmpeg_exe()
    return Path(executable) if executable else None


def tone(frequency=440, frames=96000, channels=2):
    # A modulated signal exercises real codec sample count, gain and SNR checks.
    return b"".join(struct.pack("<h", int(11000*math.sin(2*math.pi*frequency*i/48000)*
        (.7+.3*math.sin(i/8000)))) * channels for i in range(frames))


def synthetic_template(audio: bytes) -> bytes:
    """Construct an independent tiny Unity 3.5/v9 template, without game bytes.

    The type trees describe only the fields the builder consumes. Everything,
    including the old-format recursive schema and object table, is synthetic.
    """
    def string(value):
        value = value.encode()
        return (struct.pack("<i",len(value))+value).ljust((4+len(value)+3)&~3,b"\0")
    def node(kind, name, size=-1, flags=0, children=()):
        return kind,name,size,flags,children
    def string_node(name):
        return node("string",name,flags=0x8000,children=[node("Array","Array",children=[
            node("int","size",4),node("char","data",1)])])
    clip_nodes = node("AudioClip","Base",children=[string_node("m_Name"),
        node("int","m_Format",4),node("int","m_Type",4),node("bool","m_3D",1),
        node("bool","m_UseHardware",1,0x4000),node("int","m_Stream",4),
        node("vector","m_AudioData",children=[node("Array","Array",flags=0x4000,children=[
            node("int","size",4),node("UInt8","data",1)])])])
    container_nodes = node("AssetBundle","Base",children=[string_node("m_Name"),
        node("map","m_Container",children=[node("Array","Array",children=[node("int","size",4),
            node("pair","data",children=[string_node("first"),node("AssetInfo","second",children=[
                node("int","preloadIndex",4),node("int","preloadSize",4),
                node("PPtr<Object>","asset",8,children=[node("int","m_FileID",4),node("int","m_PathID",4)])])])])])])
    def schema(tree, index=None):
        index = [0] if index is None else index
        kind,name,size,flags,children = tree
        current = index[0]
        index[0] += 1
        return kind.encode()+b"\0"+name.encode()+b"\0"+struct.pack("<6i",size,current,0,1,flags,len(children))+b"".join(schema(c,index) for c in children)
    clip = string("mm_02")+struct.pack("<ii??2xii",2,14,False,False,0,len(audio))+audio
    clip += bytes(-len(clip)%4)
    container = string("")+struct.pack("<i",1)+string("mm_02")+struct.pack("<iiii",0,1,0,2)
    metadata = b"3.5.7f6\0"+struct.pack("<ii",7,2)
    metadata += struct.pack("<i",83)+schema(clip_nodes)+struct.pack("<i",142)+schema(container_nodes)
    metadata += struct.pack("<ii",0,2)
    payload = container+bytes(-len(container)%8)
    metadata += struct.pack("<iIIiHH",1,0,len(container),142,142,0)
    metadata += struct.pack("<iIIiHH",2,len(payload),len(clip),83,83,0)
    metadata += struct.pack("<i",0)+b"\0"
    payload += clip
    offset = (20+len(metadata)+15)&~15
    raw = (struct.pack(">IIII",len(metadata),offset+len(payload),9,offset)+bytes(4)+metadata).ljust(offset,b"\0")+payload
    header = b"UnityWeb\0"+struct.pack(">I",3)+b"3.x.x\0"+b"3.5.7f6\0"+bytes(33)
    return bgm.pack_pc(header,"CustomAssetBundle-synthetic",raw)


class OstPureTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_hash_is_utf16le_and_rejects_path_traversal(self):
        self.assertEqual(bgm.request_hash("mm_02"),"5b7ebaae6b9ea0a8e79c014237bb83cd")
        for logical in ("../mm_16","mm_16/child","MM_16",""):
            with self.assertRaises(ValueError):
                bgm.request_hash(logical)

    def test_original_music_trailing_commas_preserve_strings(self):
        path=self.root/"music.json"
        path.write_text('{"music":{"id":{"fileName":"mm_16","note":"x,}\\\"",},},}',encoding="utf-8")
        self.assertEqual(bgm.load_music(path)["id"]["note"],'x,}"')

    def test_signal_proof_and_silence_or_partial_samples(self):
        data=struct.pack("<hhhh",1000,-1000,1000,-1000)
        proof=bgm.signal_proof(data,48000,2)
        self.assertEqual(proof["frames"],2)
        self.assertEqual(proof["pcm_sha256"],bgm.sha(data))
        for invalid in (b"",bytes(8),data[:-1]):
            with self.assertRaises(ValueError):
                bgm.signal_proof(invalid,48000,2)

    def test_output_rejects_repository_sources_runtime_and_nonempty(self):
        source=self.root/"input"
        source.mkdir()
        runtime=self.root/"runtime"
        (runtime/"Client").mkdir(parents=True)
        (runtime/"assets/pc/bundles/bgm").mkdir(parents=True)
        nonempty=self.root/"used"
        nonempty.mkdir()
        (nonempty/"keep").write_text("keep")
        for output,inputs in [(Path(__file__).resolve().parents[1]/"out",[]),
            (source/"out",[source]),(self.root,[source]),(nonempty,[]),
            (runtime/"unrelated/out",[runtime/"assets/pc/bundles/bgm"])]:
            with self.assertRaises(ValueError):
                bgm.review_output(output,inputs)
        self.assertEqual(bgm.review_output(self.root/"safe",[source]),self.root/"safe")

    def test_mapping_requires_unique_explicit_evidence_and_relative_resolution(self):
        (self.root/"tone.wav").write_bytes(b"audio")
        path=self.root/"mapping.json"
        path.write_text(json.dumps({"mm_16":{"source":"tone.wav","mapping_basis":"candidate only"}}))
        args=argparse.Namespace(mapping=path,source=[])
        self.assertEqual(bgm.mappings(args)["mm_16"]["source"],self.root/"tone.wav")
        args.source=["mm_16=another.wav"]
        with self.assertRaises(ValueError): bgm.mappings(args)
        args.source=[]
        path.write_text(json.dumps({"mm_16":{"source":"tone.wav"}}))
        with self.assertRaisesRegex(ValueError,"mapping_basis"): bgm.mappings(args)

    def test_id3_utf16_japanese_title(self):
        payload=b"\1"+"天下分け目 - 布陣 -".encode("utf-16")
        frame=b"TIT2"+len(payload).to_bytes(4,"big")+bytes(2)+payload
        size=len(frame)
        header=b"ID3\3\0\0"+bytes([(size>>21)&127,(size>>14)&127,(size>>7)&127,size&127])
        self.assertEqual(audit.id3_title(header+frame),"天下分け目 - 布陣 -")
        with self.assertRaises(ValueError): audit.id3_title(header+frame[:-1])
        payload=b"\0"+"冥府魔道".encode("utf-8")
        frame=b"TIT2"+len(payload).to_bytes(4,"big")+bytes(2)+payload
        header=b"ID3\3\0\0"+bytes([0,0,0,len(frame)])
        self.assertEqual(audit.id3_title(header+frame),"冥府魔道")

    def test_ape_decode_uses_seekable_source_and_rejects_truncation(self):
        header=bytearray(76)
        header[:4]=b"MAC "
        struct.pack_into("<H",header,4,3980)
        struct.pack_into("<I",header,8,52)
        struct.pack_into("<III",header,56,100,100,2)
        struct.pack_into("<HHI",header,68,16,2,44100)
        with patch("tools.build_gacha_raid_media_assets.subprocess.run",return_value=SimpleNamespace(stdout=bytes(400))) as run:
            with self.assertRaisesRegex(ValueError,"truncated"):
                bgm.decode_original_ape(bytes(header),Path("ffmpeg"),self.root/"original.ape")
            self.assertIn(str(self.root/"original.ape"),run.call_args.args[0])
            self.assertIsNone(run.call_args.kwargs["input"])

    def test_invalid_ogg_and_empty_manifest_fail(self):
        for invalid in (b"",b"OggS",b"RIFF"+bytes(100)):
            with self.assertRaises(ValueError): bgm.validate_ogg(invalid)
        path=self.root/"manifest.json"
        path.write_text('{"schema_version":1,"files":[]}')
        with self.assertRaises(ValueError): bgm.verify(path,Path("unused"))


@unittest.skipUnless(importlib.util.find_spec("numpy"),"optional numpy fingerprint dependency")
class FingerprintTest(unittest.TestCase):
    def test_common_fade_does_not_identify_unrelated_audio(self):
        import numpy as np
        rng=np.random.default_rng(20261127)
        fade=np.exp(-np.linspace(0,10,240000))
        raw=[(rng.normal(size=240000)*fade*5000).astype("<i2").tobytes() for _ in range(2)]
        with patch("tools.audit_ost_bgm_mapping.subprocess.run",
                   side_effect=[SimpleNamespace(stdout=v) for v in raw]):
            a=audit.features(Path("unused"),b"first")
            b=audit.features(Path("unused"),b"second")
        self.assertLess(audit.match(a,b)["score"],.3)

    def test_shifted_fingerprint_identifies_recording_and_rejects_unrelated(self):
        import numpy as np
        rng=np.random.default_rng(20261127)
        a=rng.normal(size=(400,24))
        ea=rng.normal(size=400)
        b=a[53:353]+rng.normal(scale=.01,size=(300,24))
        eb=ea[53:353]+rng.normal(scale=.01,size=300)
        matched=audit.match((a,ea),(b,eb))
        self.assertGreater(matched["score"],.99)
        self.assertEqual(matched["offset_seconds"],5.3)
        self.assertLess(audit.match((a,ea),(rng.normal(size=(300,24)),rng.normal(size=300)))["score"],.15)


@unittest.skipUnless(importlib.util.find_spec("UnityPy") and encoder(),"optional UnityPy/FFmpeg media dependencies")
class SyntheticMediaTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.command=encoder()

    def write_tone(self,name,frequency):
        path=self.root/"input"/name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(bgm.wav_bytes(tone(frequency),48000,2))
        return path

    def test_real_synthetic_build_readback_repeatability_and_tamper(self):
        baseline=self.write_tone("baseline.wav",220)
        a=self.write_tone("candidate16.wav",440)
        b=self.write_tone("candidate17.wav",880)
        original_hashes=[bgm.file_proof(p) for p in (baseline,a,b)]
        audio,_=bgm.encode_source(baseline,self.command)
        bundles=self.root/"input/bgm"
        bundles.mkdir()
        (bundles/(bgm.request_hash("mm_02")+".unity3d")).write_bytes(synthetic_template(audio))
        music=self.root/"input/music.json"
        music.write_text(json.dumps({"music":{"battle":{"fileName":"mm_16"},"menu":{"fileName":"mm_17"}}}))
        args=argparse.Namespace(mapping=None,source=["mm_16="+str(a),"mm_17="+str(b)],music=music,
            bundles=bundles,ffmpeg=self.command,output=self.root/"review")
        result=bgm.build(args)
        self.assertEqual(len(result["files"]),2)
        self.assertTrue(all(row["mapping_status"]=="candidate" for row in result["files"]))
        manifest=args.output/bgm.MANIFEST
        self.assertEqual(bgm.verify(manifest,self.command)["verified"],2)
        row=result["files"][0]
        ogg,proof=bgm.encode_source(a,self.command)
        self.assertEqual(proof["audio_sha256"],row["encoding"]["audio_sha256"])
        self.assertGreater(proof["decoded_snr_db"],24)
        rebuilt=bgm.build_bundle(synthetic_template(audio),"mm_16",ogg)
        self.assertEqual(bgm.sha(rebuilt),row["verification"]["sha256"])
        with self.assertRaisesRegex(ValueError,"clones"):
            bgm.verify_bundle(rebuilt,"mm_16",self.command,bgm.sha(ogg))
        with self.assertRaisesRegex(ValueError,"name/codec"):
            bgm.verify_bundle(rebuilt,"mm_17",self.command,bgm.sha(audio))
        unlisted=args.output/"bundles/bgm/unlisted.unity3d"
        unlisted.write_bytes(rebuilt)
        with self.assertRaisesRegex(ValueError,"unlisted"):
            bgm.verify(manifest,self.command)
        unlisted.unlink()
        result["files"][0]["path"]="../escape.unity3d"
        manifest.write_text(json.dumps(result))
        with self.assertRaisesRegex(ValueError,"path"):
            bgm.verify(manifest,self.command)
        self.assertEqual(original_hashes,[bgm.file_proof(p) for p in (baseline,a,b)])

    def test_mp3_fallback_and_silent_audio(self):
        source=self.write_tone("tone.wav",523)
        mp3=self.root/"input/fallback.mp3"
        mp3.write_bytes(bgm.ffmpeg(self.command,source.read_bytes(),["-c:a","libmp3lame","-q:a","2","-f","mp3"]))
        _,proof=bgm.encode_source(mp3,self.command)
        self.assertEqual(proof["source_kind"],"lossy_mp3_fallback")
        silent=self.root/"input/silent.wav"
        silent.write_bytes(bgm.wav_bytes(bytes(192000),48000,2))
        with self.assertRaisesRegex(ValueError,"silent"):
            bgm.encode_source(silent,self.command)


if __name__ == "__main__":
    unittest.main()
