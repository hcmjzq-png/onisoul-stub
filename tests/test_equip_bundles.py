"""Offline Unity readback, provenance and add-only publication checks."""
from __future__ import annotations

import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest

pytest.importorskip("UnityPy")
pytest.importorskip("PIL")

from PIL import Image

from app.assets.legacy_pc import pack_pc, repack_serialized, unpack
from tools import build_equip_bundles as builder, manage_equip_bundles as manager
from tools.build_gacha_skillplates import sha
from tools.equip_bundle_art import motif


@pytest.fixture
def sample():
    logical = "equip_00001_01"
    relative = builder.route("equip", logical)
    blob = b"unit-test payload"
    structure = {"archive": "sample", "objects": [{"source": "COMPAT"}]}
    return blob, dict(kind="equip", logical=logical, path=relative, source="COMPAT", art_source="COMPAT",
                      structure=structure, bytes=len(blob), sha256=sha(blob))


@pytest.fixture
def delivery(tmp_path, monkeypatch, sample):
    blob, row = sample
    out = tmp_path / "files"
    path = out / row["path"]
    path.parent.mkdir(parents=True)
    path.write_bytes(blob)
    (out / builder.MANIFEST).write_text(builder.encode_manifest(
        dict(schema=1, inputs={}, preserved=[], packages=[row])), encoding="utf-8")
    monkeypatch.setattr(builder, "inspect", lambda *_: row["structure"])
    return out


def test_request_names_and_path_scope(tmp_path, sample):
    _, row = sample
    assert row["path"] == "bundles/equip/495eef2287eebf2710e92b3a44776711.unity3d"
    assert builder.route("eskillplate", "eskill1_01001_01").startswith("bundles/eskillplate/")
    with pytest.raises(ValueError, match="invalid"):
        builder.route("eskillplate", "eskill1_01001_01_L")
    with pytest.raises(ValueError, match="unsafe"):
        builder.protected_path(tmp_path, "../" + row["path"])


def test_publisher_reference_distinguishes_powder_and_matchlock():
    assert motif("杂贺发破", {}) == "powder"
    assert motif("杂贺三连铳", {}) == "matchlock"


def test_verifier_checks_separate_manifest_and_payload(delivery, sample, tmp_path):
    blob, row = sample
    expected = tmp_path / "expected.json"
    expected.write_bytes((delivery / builder.MANIFEST).read_bytes())
    assert builder.verify(delivery, expected)["packages"] == [row]
    (delivery / row["path"]).write_bytes(blob[::-1])
    with pytest.raises(ValueError, match="SHA-256"):
        builder.verify(delivery, expected)
    expected.write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="reviewed manifest"):
        builder.verify(delivery, expected)


def test_verifier_rejects_objects_without_compat_provenance(delivery):
    path = delivery / builder.MANIFEST
    data = json.loads(path.read_bytes())
    data["packages"][0]["structure"]["objects"][0]["source"] = "bundle"
    path.write_text(builder.encode_manifest(data), encoding="utf-8")
    with pytest.raises(ValueError, match="provenance"):
        builder.verify(delivery)


def test_inspect_requires_exact_texture_and_preload_binding(monkeypatch):
    name = "equip_00001_01"
    ptr = {"m_FileID": 0, "m_PathID": 2}
    tree = {"m_Name": "", "m_Container": [(name, {"preloadIndex": 0, "preloadSize": 1, "asset": ptr})],
            "m_PreloadTable": [ptr], "m_MainAsset": {"preloadIndex": 0, "preloadSize": 0,
                                                    "asset": {"m_FileID": 0, "m_PathID": 0}}}
    texture_tree = dict(m_Name=name, m_Width=400, m_Height=560, m_TextureFormat=12, m_MipMap=False,
                        m_CompleteImageSize=224000, m_TextureSettings=dict(m_FilterMode=0, m_WrapMode=1))
    texture_tree["image data"] = bytes(224000)
    image = Image.new("RGBA", (400, 560), (50, 50, 50, 255))
    image.putpixel((0, 0), (100, 40, 20, 255))
    bundle = SimpleNamespace(path_id=1, type=SimpleNamespace(name="AssetBundle"), read_typetree=lambda: tree)
    texture = SimpleNamespace(path_id=2, type=SimpleNamespace(name="Texture2D"),
                              read_typetree=lambda: texture_tree, read=lambda: SimpleNamespace(image=image))
    archive = "fixture"
    objects = [bundle, texture]
    monkeypatch.setattr(builder, "bundle_objects", lambda _: (
        dict(content_archive=archive, engine_version="3.5.6f4"), archive, objects, bundle))
    proof = builder.inspect(b"", "equip", name)
    assert [obj["source"] for obj in proof["objects"]] == ["COMPAT", "COMPAT"]
    tree["m_PreloadTable"] = [{"m_FileID": 1, "m_PathID": 2}]
    with pytest.raises(ValueError, match="preload pointer"):
        builder.inspect(b"", "equip", name)
    tree["m_PreloadTable"] = [ptr]
    texture_tree["m_TextureFormat"] = 4
    with pytest.raises(ValueError, match="format"):
        builder.inspect(b"", "equip", name)
    objects.append(SimpleNamespace(type=SimpleNamespace(name="GameObject")))
    with pytest.raises(ValueError, match="Texture2D-only"):
        builder.inspect(b"", "equip", name)


def test_existing_stock_blocks_before_receipt(delivery, sample, tmp_path):
    _, row = sample
    target = tmp_path / "target"
    stock = target / row["path"]
    stock.parent.mkdir(parents=True)
    stock.write_bytes(b"existing stock")
    receipt = tmp_path / "receipt"
    with pytest.raises(FileExistsError):
        manager.install(delivery, target, receipt, delivery / builder.MANIFEST)
    assert stock.read_bytes() == b"existing stock"
    assert not receipt.exists()


def test_publish_race_preserves_foreign_file(delivery, sample, tmp_path, monkeypatch):
    _, row = sample
    target = tmp_path / "target"
    target.mkdir()
    receipt = tmp_path / "receipt"
    link = os.link

    def competitor(src, dst):
        dst.write_bytes(b"arrived during install")
        link(src, dst)

    monkeypatch.setattr(manager.os, "link", competitor)
    with pytest.raises(FileExistsError):
        manager.install(delivery, target, receipt, delivery / builder.MANIFEST)
    assert (target / row["path"]).read_bytes() == b"arrived during install"
    assert manager.rollback(receipt)["files"] == 0


def test_interruption_after_publication_cleans_up(delivery, sample, tmp_path, monkeypatch):
    _, row = sample
    target = tmp_path / "target"
    target.mkdir()
    receipt = tmp_path / "receipt"
    link = os.link

    def interrupt(src, dst):
        link(src, dst)
        raise KeyboardInterrupt

    monkeypatch.setattr(manager.os, "link", interrupt)
    with pytest.raises(KeyboardInterrupt):
        manager.install(delivery, target, receipt, delivery / builder.MANIFEST)
    assert not (target / row["path"]).exists()
    assert manager.rollback(receipt)["files"] == 0


def test_rollback_requires_owned_unchanged_bytes(delivery, sample, tmp_path):
    blob, row = sample
    target = tmp_path / "target"
    target.mkdir()
    receipt = tmp_path / "receipt"
    path = target / row["path"]
    expected = delivery / builder.MANIFEST
    assert manager.install(delivery, target, receipt, expected)["files"] == 1
    assert path.samefile(receipt / row["path"])
    path.write_bytes(b"edited in place")
    with pytest.raises(ValueError, match="changed or unowned"):
        manager.rollback(receipt)
    path.write_bytes(blob)
    assert manager.rollback(receipt)["files"] == 1
    assert not path.exists()
    assert manager.rollback(receipt)["files"] == 0


def test_rollback_protects_byte_identical_replacements(delivery, sample, tmp_path):
    blob, row = sample
    target = tmp_path / "target"
    target.mkdir()
    receipt = tmp_path / "receipt"
    manager.install(delivery, target, receipt, delivery / builder.MANIFEST)
    path = target / row["path"]
    path.unlink()
    path.write_bytes(blob)
    with pytest.raises(ValueError, match="changed or unowned"):
        manager.rollback(receipt)
    assert path.read_bytes() == blob


def test_full_offline_batch(tmp_path):
    artifacts = os.environ.get("ONI_EQUIP_REVIEW_DELIVERY")
    if not artifacts:
        pytest.skip("set ONI_EQUIP_REVIEW_DELIVERY to an offline build")
    delivery = Path(artifacts)
    expected = builder.ROOT / "docs/analysis/equip-bundles-offline-manifest-20261202.json"
    manifest = builder.read_manifest(delivery, expected)
    assert builder.summary(manifest)["counts"] == {"equip": 71, "eskillplate": 117}
    assert builder.summary(manifest)["objects"] == 493
    protected, = manifest["preserved"]
    target = tmp_path / "files"
    stock = target / protected["path"]
    stock.parent.mkdir(parents=True)
    stock.write_bytes(b"existing stock placeholder for the offline rehearsal")
    receipt = tmp_path / "receipt"
    assert manager.install(delivery, target, receipt, expected)["files"] == 188
    assert builder.verify(delivery, expected, asset_root=target) == manifest

    # Rewrite a real serialized container's pointer to a missing path ID.
    row = next(row for row in manifest["packages"] if row["kind"] == "eskillplate")
    data = (target / row["path"]).read_bytes()
    header, archive, raw = unpack(data)
    _, _, _, container = builder.bundle_objects(data)
    tree = container.read_typetree()
    tree["m_PreloadTable"][0]["m_PathID"] = 999
    node = repack_serialized(raw, container.assets_file, {container.path_id: container.save_typetree(tree)})
    malformed = pack_pc(header, archive, node)
    with pytest.raises(ValueError, match="preload pointer"):
        builder.inspect(malformed, row["kind"], row["logical"], generated=False)

    assert manager.rollback(receipt)["files"] == 188
    assert list(target.rglob("*.unity3d")) == [stock]
    assert stock.read_bytes() == b"existing stock placeholder for the offline rehearsal"
