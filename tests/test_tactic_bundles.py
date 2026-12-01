"""Offline COMPAT card QA using synthetic Unity data and temporary paths."""
import csv
import json
import os

import pytest


for dependency in ("UnityPy", "PIL", "numpy", "etcpak"):
    pytest.importorskip(dependency)

import UnityPy
from PIL import Image
from UnityPy.helpers.TypeTreeHelper import TypeTreeNode

from app.assets.legacy_pc import pack_pc, repack_serialized, unpack
from app.transport.static import StaticFiles
from tests.test_perf_tier2_media import texture_bundle
from tools import build_tactic_bundles as build
from tools import manage_tactic_bundles as manage
from tools.port_ps3_lottery_scene import encode
from tools.port_ps3_quest_scene import serialize


KEY = "card1_00001"
KEY2 = "card1_00004"


def index_schema() -> list[TypeTreeNode]:
    nodes: list[TypeTreeNode] = []

    def add(level: int, kind: str, name: str, size: int = -1, flags: int = 0) -> None:
        nodes.append(TypeTreeNode(m_Level=level, m_Type=kind, m_Name=name, m_ByteSize=size,
                                  m_Index=len(nodes), m_TypeFlags=0, m_Version=1, m_MetaFlag=flags))

    def string(level: int, name: str) -> None:
        add(level, "string", name, flags=0x8000)
        add(level + 1, "Array", "Array")
        add(level + 2, "int", "size", 4)
        add(level + 2, "char", "data", 1)

    def pointer(level: int, name: str) -> None:
        add(level, "PPtr<Object>", name, 8)
        add(level + 1, "int", "m_FileID", 4)
        add(level + 1, "int", "m_PathID", 4)

    def info(level: int, name: str) -> None:
        add(level, "AssetInfo", name)
        add(level + 1, "int", "preloadIndex", 4)
        add(level + 1, "int", "preloadSize", 4)
        pointer(level + 1, "asset")

    def array(kind: str, name: str) -> None:
        add(1, kind, name)
        add(2, "Array", "Array")
        add(3, "int", "size", 4)

    add(0, "AssetBundle", "Base")
    string(1, "m_Name")
    array("vector", "m_PreloadTable")
    pointer(3, "data")
    array("map", "m_Container")
    add(3, "pair", "data")
    string(4, "first")
    info(4, "second")
    info(1, "m_MainAsset")
    for name in ("m_ScriptCompatibility", "m_ClassCompatibility"):
        array("vector", name)
        add(3, "int", "data", 4)
    return nodes


@pytest.fixture
def writer(monkeypatch):
    template = texture_bundle(16, 16, build.DONOR_TEXTURE, texture_format=12)
    tex, = UnityPy.load(template).objects
    schema = index_schema()
    header, _, _ = unpack(template)
    objects = [(1, 142, 142, schema, encode(build.asset_tree(build.DONOR_TEXTURE), schema))]
    objects.extend((pid, 28, 28, tex.get_typetree_nodes(), tex.get_raw_data()) for pid in (2, 3))
    donor = pack_pc(header, "synthetic-item", serialize(objects, []))
    monkeypatch.setattr(build, "DONOR_SHA", build.digest(donor))
    return build.BundleWriter(donor)


@pytest.fixture
def art():
    image = Image.new("RGBA", build.SIZE)
    image.paste("#183e69", (4, 4, 116, 156))
    image.paste("#efb569", (12, 12, 64, 48))
    return image


def test_mapping_matches_client_routes_and_counts():
    with build.MAPPING.open(encoding="utf-8") as stream:
        rows = list(csv.DictReader(stream, delimiter="\t"))
    assert len({r["id"] for r in rows}) == len(rows) == 595
    assert len({r["bundle"] for r in rows}) == 315
    assert sum(r["images"] == KEY for r in rows) == 281
    assert build.bundle_name(KEY2) == "0368d935857ed2c94f1378482b2cfb1e.unity3d"
    for row in rows:
        assert row["bundle"] == "bundles/card/" + build.bundle_name(row["images"])
        assert row["texture"] == row["images"] + "_01"


def test_deterministic_build_and_preload(writer, art):
    blob = writer.build(KEY, art)
    assert writer.build(KEY, art) == blob
    proof = build.validate_pixels(blob, KEY, art)
    assert proof["metrics"]["transparent_alpha_leaks"] == 0
    assert proof["metrics"]["alpha_max_error"] == 0
    assert proof["metrics"]["composite_psnr_db"] >= 30
    env = UnityPy.load(blob)
    assert list(env.container.keys()) == [KEY + "_01"]
    assert env.container[KEY + "_01"].read().image.getpixel((13, 13))[3] == 255
    assert env.container[KEY + "_01"].read().image.getpixel((13, 200))[3] == 0


def test_readback_rejects_wrong_key_pointer_or_pixels(writer, art):
    blob = writer.build(KEY, art)
    with pytest.raises(ValueError, match="archive or objects"):
        build.validate_pixels(blob, KEY2, art)
    header, archive, node, objects = build.read_objects(blob)
    container = objects[1]
    tree = container.read_typetree()
    tree["m_PreloadTable"][0]["m_PathID"] = 2
    invalid = repack_serialized(node, container.assets_file, {1: container.save_typetree(tree)})
    with pytest.raises(ValueError, match="preload closure"):
        build.validate_pixels(pack_pc(header, archive, invalid), KEY, art)
    changed = art.copy()
    changed.paste("#fff", (8, 8, 108, 152))
    with pytest.raises(ValueError, match="pixel readback"):
        build.validate_pixels(blob, KEY, changed)


def deliver(tmp_path, writer, art, monkeypatch):
    tables = tmp_path / "tables"
    tables.mkdir()
    rows = {}
    messages = {}
    for images in (KEY, KEY2):
        key = images + "_01"
        messages[key] = {"tw": "Example"}
        rows[key] = dict(id=key, images=images, category="attack", name=key, cbtimages="", effect1Target="self")
    (tables / "tactics.json").write_text(json.dumps({"tactics": rows}), encoding="utf-8")
    (tables / "item03Message.json").write_text(json.dumps({"message": messages}), encoding="utf-8")
    mapping = tmp_path / "mapping.tsv"
    mapping.write_bytes(build.mapping_text(build.mapping_rows(tables)).encode("utf-8"))
    monkeypatch.setattr(build, "MAPPING", mapping)
    monkeypatch.setattr(build, "BundleWriter", lambda _: writer)
    monkeypatch.setattr(build, "render", lambda *_: art)
    donor_or_font = tmp_path / "test-input"
    donor_or_font.write_bytes(b"test-provided")
    output = tmp_path / "delivery"
    cache, bundles = tmp_path / "cache", tmp_path / "bundles"
    cache.mkdir()
    bundles.mkdir()
    return tables, donor_or_font, output, cache, bundles


def test_build_skips_existing_and_verify_detects_corruption(tmp_path, writer, art, monkeypatch):
    tables, input_file, output, cache, bundles = deliver(tmp_path, writer, art, monkeypatch)
    original = cache / ("card__" + build.bundle_name(KEY))
    original.write_bytes(b"factory")
    with pytest.raises(ValueError, match="protected"):
        build.build_delivery(tables, input_file, input_file, 0, cache / "out", [cache])
    result = build.build_delivery(tables, input_file, input_file, 0, output, [cache])
    assert result["preserved"] == [KEY]
    assert original.read_bytes() == b"factory"
    assert set(build.verify_delivery(output)) == {build.bundle_name(KEY2)}
    with pytest.raises(FileExistsError):
        build.build_delivery(tables, input_file, input_file, 0, output, [cache])
    path = output / "source" / (KEY2 + ".png")
    image = art.copy()
    image.putpixel((10, 10), (1, 2, 3, 255))
    image.save(path)
    with pytest.raises(ValueError, match="manifest differs"):
        build.verify_delivery(output)


def test_install_resolves_stock_url_and_rollback_keeps_existing(tmp_path, writer, art, monkeypatch):
    tables, input_file, output, cache, bundles = deliver(tmp_path, writer, art, monkeypatch)
    build.build_delivery(tables, input_file, input_file, 0, output, [cache])
    first, second = build.bundle_name(KEY), build.bundle_name(KEY2)
    original = cache / ("card__" + first)
    original.write_bytes((output / "bundles" / "card" / first).read_bytes())
    installed = manage.install(output, bundles, cache)
    assert (installed["added"], installed["preserved"]) == (1, [first])
    assert manage.install(output, bundles, cache)["already_installed"] == 1
    static = StaticFiles(tmp_path, bundles, cache)
    url = "/client/pc/jp/assets/card/" + second
    assert static.resolve(url).path == bundles / "card" / second
    assert manage.rollback(bundles, installed["receipt"])["removed"] == 1
    assert manage.rollback(bundles, installed["receipt"])["removed"] == 0
    assert static.resolve(url) is None and original.is_file()


def test_rollback_needs_ownership_and_pristine_bytes(tmp_path, writer, art, monkeypatch):
    tables, input_file, output, cache, bundles = deliver(tmp_path, writer, art, monkeypatch)
    build.build_delivery(tables, input_file, input_file, 0, output, [cache])
    receipt = manage.install(output, bundles, cache)["receipt"]
    first, second = build.bundle_name(KEY), build.bundle_name(KEY2)
    replaced = bundles / "card" / first
    # Even a same-byte replacement is an unowned file.
    data = replaced.read_bytes()
    replaced.unlink()
    replaced.write_bytes(data)
    (bundles / "card" / second).write_bytes(b"changed in place")
    result = manage.rollback(bundles, receipt)
    assert result["removed"] == 0
    assert result["modified_owned_files"] == [second]
    assert replaced.read_bytes() == data
    assert (bundles / "card" / second).read_bytes() == b"changed in place"


def test_partial_install_recovers_after_link_failure(tmp_path, writer, art, monkeypatch):
    tables, input_file, output, cache, bundles = deliver(tmp_path, writer, art, monkeypatch)
    build.build_delivery(tables, input_file, input_file, 0, output, [cache])
    original_link = os.link
    _, last = sorted([build.bundle_name(KEY), build.bundle_name(KEY2)])

    def link(source, target):
        if target == bundles / "card" / last:
            raise OSError("synthetic write failure")
        original_link(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(manage.os, "link", link)
        with pytest.raises(OSError, match="synthetic write failure"):
            manage.install(output, bundles, cache)
    assert list((bundles / "card").iterdir()) == []
    assert manage.install(output, bundles, cache)["added"] == 2
