"""Synthetic legacy bundles and loopback HTTP for the dynamic asset fallback."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import threading
from unittest.mock import patch
from urllib.request import urlopen

import numpy as np
from PIL import Image
import pytest
import UnityPy
from UnityPy.enums import ClassIDType
from UnityPy.helpers.Tpk import get_typetree_nodes
from UnityPy.streams import EndianBinaryWriter

from app import paths
from app.assets.card_bundle import rgba_tree
from app.assets.character_bundles import BUST, CARD_SIZES, Source, derive_card, derive_portrait
from app.assets.card_grades import digit_box, replace_grade
from app.assets.legacy_pc import header_info, pack, rebuild_v9_objects, repack_serialized, request_file, unpack
from app.business.registry import Registry
from app.transport import http_server
from app.transport.dynamic_character_assets import TABLE_SCENE
from app.transport.local_library_assets import LibraryOverlay
from app.transport.static import NO_STORE, StaticFiles
from tests.test_card_facelift import index_schema, synthetic_card
from tools.card_facelift.bundles import replace_cards
from tools.port_ps3_lottery_scene import encode
from tools.port_ps3_quest_scene import serialize

PREFIX = "chara1_01398"
G1 = PREFIX + "_01"
RELEASE = "local-library-captured-r25-20261123"


def url(kind: str, logical: str, mount: str = "assets") -> str:
    return f"/client/pc/jp/{mount}/{kind}/{request_file(logical)}?r=25"


def write(path: Path, data: bytes) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def table_document(*prefixes: str) -> bytes:
    return json.dumps({"character": {prefix + "_01": {"images": prefix} for prefix in prefixes}}).encode()


def card_pixels(small: bool, color: str = "#223366") -> Image.Image:
    image = Image.new("RGBA", CARD_SIZES["_1_02" if small else "_1_03"])
    image.paste(color, (0, 0, 120 if small else 180, 160 if small else 240))
    x0, y0, x1, y1 = digit_box(small)
    image.paste("black", (x0, y0, x1, y1))
    image.paste("white", (x0 + 2, y0 + 1, x0 + 3, y1 - 1))
    return image


@pytest.fixture(scope="module")
def g1() -> bytes:
    return replace_cards(synthetic_card(G1, pair=True), G1, {
        "_1_02": card_pixels(True),
        "_1_03": card_pixels(False),
    })[0]


@pytest.fixture
def files(tmp_path, monkeypatch, g1) -> StaticFiles:
    monkeypatch.setattr("app.environment.identity", lambda: {
        "environment": "local-test", "instance_id": "synthetic-instance", "build_id": "synthetic-build",
    })
    tables = tmp_path / "tables"
    monkeypatch.setattr(paths, "TABLE_DIR", tables)
    write(tables / "character.json", table_document(PREFIX))
    write(tmp_path / "bundles/chara" / request_file(G1), g1)
    return StaticFiles(tmp_path / "web", tmp_path / "bundles", tmp_path / "cache")


def live_overlay(files: StaticFiles, published: dict[str, bytes]) -> tuple[StaticFiles, Path]:
    root = files.bundle_dir.parent
    directory = root / RELEASE
    for name, data in published.items():
        write(directory / name, data)
    manifest = write(directory / "active.json", json.dumps({
        "bundles": list(published), "tableRevision": 25, "rootRevision": 25,
    }).encode())
    overlay = LibraryOverlay.load(root, RELEASE)
    return StaticFiles(files.web_dir, files.bundle_dir, files.cache_dir, library_overlay=overlay), manifest


def decoded(blob: bytes) -> dict[str, Image.Image]:
    env = UnityPy.load(blob)
    results = {}
    index, = [obj for obj in env.objects if obj.type.name == "AssetBundle"]
    tree = index.read_typetree()
    assert set(env.container.keys()) == {key for key, _ in tree["m_Container"]}
    assert len(list(env.objects)) == len(env.container) + 1
    for name, ptr in env.container.items():
        texture = ptr.get_obj()
        assert texture.type.name == "Texture2D"
        assert texture.read_typetree()["m_Name"] == name
        image = texture.read().image.convert("RGBA")
        assert image.getchannel("A").getbbox()
        results[name] = image
    assert header_info(blob)["signature"] == "UnityWeb"
    assert header_info(blob)["engine_version"] == "3.5.6f4"
    return results


@pytest.mark.parametrize("small", [False, True])
def test_all_numerals_change_only_the_badge_and_g10_fits(small):
    source = card_pixels(small)
    x0, y0, x1, y1 = digit_box(small)
    before = np.array(source)
    seen = set()
    for grade in range(2, 11):
        result = replace_grade(source, grade, small)
        after = np.array(result)
        np.testing.assert_array_equal(before[:, :, 3], after[:, :, 3])
        changed = np.any(before != after, axis=2)
        assert changed[y0:y1, x0:x1].any()
        changed[y0:y1, x0:x1] = False
        assert not changed.any()
        patch = after[y0:y1, x0:x1, 0]
        assert patch.max() > 175
        assert np.count_nonzero(patch > 100) >= 4
        seen.add(patch.tobytes())
    assert len(seen) == 9
    # The two glyphs use both halves of the bounded numeral box.
    mid = patch.shape[1] // 2
    assert patch[:, :mid].max() > 150 and patch[:, mid:].max() > 150


@pytest.mark.parametrize("grade", [2, 7, 8, 9, 10])
def test_derived_card_export_names_pixels_and_native_textures(g1, grade):
    target = f"{PREFIX}_{grade:02d}"
    generated = derive_card(g1, G1, grade)
    actual = decoded(generated)
    assert set(actual) == {target + suffix for suffix in CARD_SIZES}
    before = Source.read(g1)
    after = Source.read(generated)
    for suffix, size in CARD_SIZES.items():
        assert actual[target + suffix].size == size
        source_obj, image = before.texture(G1, suffix)
        if suffix in ("_1_02", "_1_03"):
            expected = replace_grade(image, grade, suffix == "_1_02")
        else:
            expected = image
            derived_tree = after.textures[target + suffix].read_typetree()
            assert derived_tree == source_obj.read_typetree() | {"m_Name": target + suffix}
        assert actual[target + suffix].tobytes() == expected.tobytes()


def test_missing_avatar_prefers_the_same_characters_base_and_can_use_the_preview(g1):
    source = Source.read(g1)
    tree = source.index
    avatar = source.textures[G1 + "_1_01"]
    ptr = {"m_FileID": 0, "m_PathID": avatar.path_id}
    tree["m_PreloadTable"].remove(ptr)
    tree["m_Container"] = [
        (name, binding | {"preloadIndex": tree["m_PreloadTable"].index(binding["asset"])})
        for name, binding in tree["m_Container"] if binding["asset"] != ptr
    ]
    updates = {source.index_obj.path_id: source.index_obj.save_typetree(tree)}
    raw = rebuild_v9_objects(source.raw, source.serialized, source.objects, updates,
                             additions={}, keep=set(source.objects) - {avatar.path_id})
    no_avatar = pack(source.header, "no-avatar-test", raw, "lzma")
    expected = decoded(g1)[G1 + "_1_01"]
    target_avatar = PREFIX + "_02_1_01"
    recovered = decoded(derive_card(no_avatar, G1, 2, g1))[target_avatar]
    assert recovered.tobytes() == expected.tobytes()
    cropped = decoded(derive_card(no_avatar, G1, 2))[target_avatar]
    assert cropped.getchannel("A").getbbox() == (0, 0, 75, 100)


def test_native_and_live_whitelist_override_cached_fallback(files):
    g2 = url("chara", PREFIX + "_02")
    g4 = url("chara", PREFIX + "_04")
    overlay_g4 = "chara/" + request_file(PREFIX + "_04")
    write(files.bundle_dir / overlay_g4, b"native G4")
    files, manifest = live_overlay(files, {overlay_g4: b"published G4"})
    with patch.object(files.dynamic_characters, "_build", wraps=files.dynamic_characters._build) as build:
        assert files.resolve(g4).path.read_bytes() == b"published G4"
        (manifest.parent / overlay_g4).unlink()
        assert files.resolve(g4).path.read_bytes() == b"native G4"
        derived = files.resolve(g2)
        assert derived.path.is_relative_to(files.dynamic_characters.root)
        assert derived.cache_control == NO_STORE
        assert build.call_count == 1

        native_name = "chara/" + request_file(PREFIX + "_02")
        native = write(files.bundle_dir / native_name, b"installed G2")
        assert files.resolve(g2).path == native
        published = write(manifest.parent / native_name, b"published G2")
        assert files.resolve(g2).path == native  # Unpublished files never become overlays.
        data = json.loads(manifest.read_bytes())
        data["bundles"].append(native_name)
        write(manifest, json.dumps(data).encode())
        assert files.resolve(g2).path == published
        assert derived.path.is_file()
        assert build.call_count == 1


def test_costume_uses_nearest_native_then_grades_from_g1(files, g1):
    target = "cch1_01398_03"
    request = url("cch", target + BUST, "assets2")
    source = Source.read(g1)
    before = source.texture(G1, BUST)[1].tobytes()
    derived = files.resolve(request)
    actual = decoded(derived.path.read_bytes())
    assert set(actual) == {target + BUST}
    assert actual[target + BUST].tobytes() == before

    texture = source.textures[G1 + BUST]
    tree = texture.read_typetree()
    solid = Image.new("RGBA", CARD_SIZES[BUST], "green")
    changed_node = repack_serialized(source.raw, source.serialized, {
        texture.path_id: texture.save_typetree(rgba_tree(tree, solid, G1 + BUST)),
    })
    changed = Source.read(pack(source.header, "native-test", changed_node, "lzma"))
    common = "cch1_01398_"
    for level, donor in ((1, source), (2, changed), (4, source)):
        name = f"{common}{level:02d}"
        write(files.bundle_dir / "cch" / request_file(name + BUST), derive_portrait(donor, G1, name))
    for name in (target + BUST, target):
        newer = files.resolve(url("cch", name))
        assert newer.path != derived.path
        assert decoded(newer.path.read_bytes())[target + BUST].tobytes() == solid.tobytes()
    original = write(files.bundle_dir / "cch" / request_file(target + BUST), b"native costume 03")
    assert files.resolve(request).path == original


def test_missing_transparent_dummy_and_unknown_do_not_publish(files, g1):
    dummy, absent, unseen = ("chara1_99999", "chara1_99998", "chara1_99997")
    write(Path(paths.TABLE_DIR) / "character.json", table_document(PREFIX, dummy, absent))
    write(files.bundle_dir / "chara" / request_file(dummy + "_01"), g1)
    assert all(files.resolve(url("chara", name + "_02")) is None for name in (dummy, absent, unseen))
    assert files.resolve(url("cch", "cch1_99999_02" + BUST)) is None
    invisible, _ = replace_cards(g1, G1, {"_1_02": Image.new("RGBA", CARD_SIZES["_1_02"])})
    write(files.bundle_dir / "chara" / request_file(G1), invisible)
    assert files.resolve(url("chara", PREFIX + "_02")) is None
    assert not files.dynamic_characters.root.exists()


def _published_table(payload: bytes, donor: bytes) -> bytes:
    schema = index_schema()
    ptr = {"m_FileID": 0, "m_PathID": 2}
    binding = {"preloadIndex": 0, "preloadSize": 1, "asset": ptr}
    index = dict(
        m_Name="", m_PreloadTable=[ptr], m_Container=[("character.json", binding)],
        m_MainAsset={"preloadIndex": 0, "preloadSize": 0, "asset": {"m_FileID": 0, "m_PathID": 0}},
        m_CustomSentinel="",
    )
    text = EndianBinaryWriter(endian="<")
    text.write_aligned_string("character.json")
    text.write_int(len(payload))
    text.write_bytes(payload)
    nodes = get_typetree_nodes(ClassIDType.TextAsset, (3, 5, 6, 0))
    header, _, _ = unpack(donor)
    return pack(header, "table-assets-test", serialize([
        (1, 142, 142, schema, encode(index, schema)), (2, 49, 49, nodes, text.bytes),
    ], []), "lzma")


def test_operating_catalogue_and_effective_g1_take_precedence(files, g1):
    scene = "scene/" + TABLE_SCENE
    source = "chara/" + request_file(G1)
    overlay_g1, _ = replace_cards(g1, G1, {"_1_02": card_pixels(True, "green")})
    files, manifest = live_overlay(files, {scene: _published_table(table_document(), g1), source: overlay_g1})
    target = PREFIX + "_03"
    assert files.resolve(url("chara", target)) is None
    write(manifest.parent / scene, _published_table(table_document(PREFIX), g1))
    actual = decoded(files.resolve(url("chara", target)).path.read_bytes())
    assert actual[target + "_1_02"].getpixel((0, 40)) == (0, 128, 0, 255)


def test_concurrent_same_hash_builds_once_and_source_changes_refresh_cache(files, g1):
    request = url("chara", PREFIX + "_10")
    barrier = threading.Barrier(6)

    def resolve():
        barrier.wait(timeout=5)
        resource = files.resolve(request)
        return resource.path, resource.path.read_bytes()

    with patch.object(files.dynamic_characters, "_build", wraps=files.dynamic_characters._build) as build:
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = [future.result(timeout=10) for future in [pool.submit(resolve) for _ in range(6)]]
        path, blob = results[0]
        assert all(result == (path, blob) for result in results)
        assert files.resolve(request).path == path
        assert build.call_count == 1
        change, _ = replace_cards(g1, G1, {"_1_03": card_pixels(False, "red")})
        write(files.bundle_dir / "chara" / request_file(G1), change)
        new_path = files.resolve(request).path
        assert build.call_count == 2
        assert new_path != path and new_path.read_bytes() != blob
        assert not list(files.dynamic_characters.root.rglob("*.tmp"))


def test_dynamic_http_serves_exact_cached_body(files):
    request = url("chara", PREFIX + "_02")
    server = http_server.serve("127.0.0.1", 0, Registry(), files)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_address[1]}"
        with urlopen(base + request, timeout=10) as response:
            assert response.status == 200
            assert response.headers["Content-Type"] == "application/octet-stream"
            assert response.headers["Cache-Control"] == NO_STORE
            body = response.read()
        assert body == files.resolve(request).path.read_bytes()
        assert len(decoded(body)) == 4
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def test_cloud_identity_serves_native_only(files, monkeypatch):
    monkeypatch.setattr("app.environment.identity", lambda: {"environment": "cloud"})
    assert files.resolve(url("chara", PREFIX + "_02")) is None
    assert files.resolve(url("chara", G1)).path == files.bundle_dir / "chara" / request_file(G1)
