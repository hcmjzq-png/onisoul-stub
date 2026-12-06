"""Synthetic v9 bundles and temporary files only; no fonts/game/private disks."""
from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch
import numpy as np
import pytest
from PIL import Image, ImageFont
from tools.card_facelift import bundles, deploy, pilot, render, rollback
from tools.card_facelift import batch, batch_render
from tools.card_facelift.grades import digit_box, replace_grade
from tools.card_facelift.specs import TARGETS
from tools.card_facelift.templates import mode_pixels
from tools.legacy_pc_container import pack, unpack
from tools.port_ps3_lottery_scene import encode
from tools.port_ps3_quest_scene import serialize
from tests.test_perf_tier2_media import texture_bundle


def test_batch_preserves_native_small_and_detects_art_damage():
    logical = "chara1_00474_01"
    source = synthetic_card(pair=True)
    candidate, _ = bundles.replace_cards(source, logical, {"_1_03": card_pixels()["_1_03"]})
    assert batch.preservation(source, candidate, logical, ["_1_03"])["native_small_bytes_identical"]
    header, archive, raw, sf, objects, index = bundles.read_bundle(candidate)
    mapped = bundles.exports(objects, index.read_typetree())
    art = mapped[logical+"_3_01"]
    image = bundles.texture_image(art)
    image.putpixel((400, 400), (1, 2, 3, 255))
    dirty = art.save_typetree(bundles.rgba_tree(art.read_typetree(), image, logical+"_3_01"))
    from tools.port_legacy_media import repack_serialized
    corrupted = pack(header, archive, repack_serialized(raw, sf, {art.path_id: dirty}), "lzma")
    with pytest.raises(ValueError, match="untouched object drift|original _3_01"):
        batch.preservation(source, corrupted, logical, ["_1_03"])


@pytest.mark.parametrize("image,expected", [
    (Image.new("RGBA", (128, 256)), "transparent_or_sparse"),
    (Image.new("RGBA", (128, 256), (24, 48, 66, 255)), "solid_placeholder"),
    (Image.new("RGBA", (120, 160), "red"), "bad_dimensions"),
])
def test_batch_small_screening(image, expected):
    assert batch.classify_small(image)["classification"] == expected


def test_batch_blocks_transparent_portrait_and_retains_high_helmet():
    with pytest.raises(ValueError, match="transparent"):
        batch_render.visible_figure(Image.new("RGBA", (1024, 1024)))
    art = Image.new("RGBA", (1024, 1024))
    from PIL import ImageDraw
    draw = ImageDraw.Draw(art)
    draw.rectangle((350, 80, 650, 950), fill=(100, 110, 120, 255))
    draw.rectangle((10, 15, 20, 25), fill="white")
    cleaned, proof = batch_render.visible_figure(art)
    assert cleaned.getpixel((400, 90))[3] == 255
    assert cleaned.getpixel((15, 20))[3] == 0
    assert proof["alpha_bbox"][1] == 80


def test_batch_head_prior_ignores_small_gold_accessory():
    art = Image.new("RGBA", (1024, 1024))
    from PIL import ImageDraw
    draw = ImageDraw.Draw(art)
    draw.rectangle((400, 380, 650, 1000), fill=(80, 90, 100, 255))
    draw.rectangle((480, 450, 580, 550), fill=(220, 170, 120, 255))
    draw.rectangle((405, 390, 430, 420), fill=(220, 170, 120, 255))
    spec, _, proof = batch_render.anchors(art, {"logical": "synthetic", "name": "甲", "faction": "human"})
    face = proof["source_face_box"]
    assert 500 <= (face[0]+face[2])/2 <= 550
    assert 470 <= (face[1]+face[3])/2 <= 530
    assert spec["scale"] <= .57


def test_batch_missing_glyph_and_tofu_never_pass(monkeypatch):
    fonts = [Path("YujiSyuku-Regular.ttf"), Path("MaShanZheng-Regular.ttf")]
    with pytest.raises(ValueError, match="tofu"):
        batch.glyph_audit(["□"], fonts)
    def missing(*_):
        raise ValueError("font chain lacks original glyph")
    monkeypatch.setattr(batch, "select_glyph", missing)
    with pytest.raises(ValueError, match="lacks original glyph"):
        batch.glyph_audit(["稀"], fonts)


def test_batch_long_name_fits_above_grade_badge():
    from tools.card_facelift.typography import name_layout
    assert name_layout(5) == (30, 30, 33)
    step, _, height = name_layout(24)
    assert 60+23*step+height/2 < 225


def test_batch_manifest_hash_paths_and_art_consistency(tmp_path):
    logical = "chara1_00474_01"
    source = synthetic_card()
    path = tmp_path/"source.unity3d"
    path.write_bytes(source)
    row = batch.scan_one(("chara/"+bundles.request_file(logical), str(path)))
    images = card_pixels()
    candidate, _ = bundles.replace_cards(source, logical, images)
    destination = tmp_path/"payload"/row["file"]
    destination.parent.mkdir(parents=True)
    destination.write_bytes(candidate)
    (tmp_path/"renders").mkdir()
    for suffix, image in images.items():
        image.save(tmp_path/"renders"/(logical+suffix+".png"))
    row.update(priority="P1", name="一", action="dual_v3", changed_suffixes=list(images),
               bytes=len(candidate), sha256=bundles.sha(candidate), inspection=bundles.inspect_bundle(candidate, logical),
               render_proof={"glyphs": [{"char": "一", "cmap_and_non_notdef": True}]})
    assert batch.validate_row(tmp_path, row)["original_art_pixels_identical"]
    with pytest.raises(ValueError, match="MD5"):
        batch.validate_row(tmp_path, row | {"file": "chara/wrong.unity3d"})
    with pytest.raises(ValueError, match="original portrait digest"):
        batch.validate_row(tmp_path, row | {"art_raw_sha256": "0"*64})
    with pytest.raises(ValueError, match="hash mismatch"):
        batch.validate_row(tmp_path, row | {"sha256": "0"*64})
    row["recipe_fingerprint"] = "same-recipe"
    batch.write_json(tmp_path/"records"/(logical+".json"), row)
    with patch("tools.card_facelift.batch_render.render", side_effect=AssertionError("must resume without rendering")):
        assert batch.build_one((row, str(tmp_path), "same-recipe"))["sha256"] == row["sha256"]
    with pytest.raises(ValueError, match="resume recipe"):
        batch.build_one((row, str(tmp_path), "different-recipe"))


def test_batch_guard_and_unrelated_directory(tmp_path):
    source = tmp_path/"source"
    source.mkdir()
    with pytest.raises(ValueError, match="overlaps"):
        batch.guard(source/"stage", [source])
    unrelated = tmp_path/"unrelated"
    unrelated.mkdir()
    (unrelated/"sentinel").write_text("keep")
    with pytest.raises(ValueError, match="unrelated"):
        batch.guard(unrelated, [])


def index_schema() -> list:
    from UnityPy.helpers.TypeTreeHelper import TypeTreeNode

    def n(kind, name, size=-1, flags=0, children=()):
        return kind, name, size, flags, children

    def string(name):
        return n("string", name, flags=0x8000, children=[n("Array", "Array", children=[n("int", "size", 4), n("char", "data", 1)])])

    def ptr(name):
        return n("PPtr<Object>", name, children=[n("int", "m_FileID", 4), n("int", "m_PathID", 4)])

    def info(name):
        return n("AssetInfo", name, children=[n("int", "preloadIndex", 4), n("int", "preloadSize", 4), ptr("asset")])

    def vector(name, item):
        return n("vector", name, children=[n("Array", "Array", children=[n("int", "size", 4), item])])

    tree = n("AssetBundle", "Base", children=[string("m_Name"), vector("m_PreloadTable", ptr("data")),
        n("map", "m_Container", children=[n("Array", "Array", children=[n("int", "size", 4),
            n("pair", "data", children=[string("first"), info("second")])])]),
        info("m_MainAsset"), string("m_CustomSentinel")])
    result = []

    def flatten(node, level=0):
        kind, name, size, flags, children = node
        result.append(TypeTreeNode(m_Level=level, m_Type=kind, m_Name=name, m_ByteSize=size,
                                  m_Index=len(result), m_TypeFlags=0, m_Version=1, m_MetaFlag=flags))
        for child in children:
            flatten(child, level+1)
    flatten(tree)
    return result


def synthetic_card(logical="chara1_00474_01", pair=False, wrong_names=False) -> bytes:
    import UnityPy
    template = texture_bundle(16, 16, "synthetic")
    tex, = UnityPy.load(template).objects
    nodes = tex.get_typetree_nodes()
    base = tex.read_typetree()
    index = dict(m_Name="synthetic", m_PreloadTable=[], m_Container=[],
                 m_MainAsset=dict(preloadIndex=0, preloadSize=0, asset=dict(m_FileID=0, m_PathID=0)),
                 m_CustomSentinel="preserve native metadata and unrelated objects")
    objects = []
    suffixes = ["_3_01", "_1_01", *( ["_1_02", "_1_03"] if pair else [])]
    for pid, suffix in enumerate(suffixes, 2):
        name = logical+suffix
        image = Image.new("RGBA", bundles.SIZES[suffix], (80, 100, 130, 255))
        tree = bundles.rgba_tree(base, image, name.replace(logical, "chara1_00866_01") if wrong_names else name)
        objects.append((pid, 28, 28, nodes, encode(tree, nodes)))
        ptr = dict(m_FileID=0, m_PathID=pid)
        index["m_Container"].append((name, dict(preloadIndex=len(index["m_PreloadTable"]), preloadSize=1, asset=ptr)))
        index["m_PreloadTable"].append(ptr)
    schema = index_schema()
    objects.append((1, 142, 142, schema, encode(index, schema)))
    header, archive, _ = unpack(template)
    return pack(header, archive, serialize(objects, []), "lzma")


def card_pixels() -> dict:
    images = {}
    for suffix in ("_1_02", "_1_03"):
        width, height = bundles.SIZES[suffix]
        y, x = np.mgrid[:height, :width]
        array = np.zeros((height, width, 4), np.uint8)
        array[:, :, :3] = np.stack((x % 256, y % 256, (x+y) % 256), axis=-1)
        array[:160 if suffix == "_1_02" else 240, :120 if suffix == "_1_02" else 180, 3] = 255
        images[suffix] = Image.fromarray(array)
    return images


def test_friend_v3_native_exports_and_unretouched_portrait():
    from tools.card_facelift.friend_v3 import avatar, pack_card

    logical = "chara1_00481_07"
    images = card_pixels()
    images["_1_01"] = avatar(images["_1_03"], {"face_box": [60, 45, 153, 105]})
    original = Image.new("RGBA", (1024, 1024))
    original.putpixel((511, 748), (91, 172, 32, 178))
    images["_3_01"] = original
    payload, pixels = pack_card(synthetic_card(pair=True), "chara1_00474_01", logical, images)
    assert pixels["_3_01"] == bundles.sha(original.tobytes())
    textures = bundles.inspect_bundle(payload, logical, tuple(images))["textures"]
    assert {key: tex["size"] for key, tex in textures.items()} == {
        "_1_01": [128, 128], "_1_02": [128, 256], "_1_03": [256, 256], "_3_01": [1024, 1024],
    }


def test_friend_evidence_requires_grade_and_matching_faction():
    from tools.card_facelift.friend_audit import match_record

    card = "chara1_00481_01"
    grade_match = dict(grade=3, viewerImage=531, inliers=40, rosterFactionAgrees=True)
    catalogue = {"art": {card: {"recordId": 123}},
                 "publicArtEvidence": {card: {"cardId": card, "recordId": 123, "evidence": [grade_match]}}}
    ref = {"file": "3DMTEX (531).png"}
    assert match_record(catalogue, card, 3, ref) == ("publicArtEvidence", grade_match)
    assert match_record(catalogue, card, 5, ref) is None
    grade_match["rosterFactionAgrees"] = False
    assert match_record(catalogue, card, 3, ref) is None


def test_friend_table_restores_only_proven_image_key_with_available_g1():
    from tools.card_facelift.friend_table import restore_images

    card = "chara1_00481_01"
    row = dict(card=card, number=481, faction="oni")
    character = dict(id=card, characterNum=481, attribute="oni", images="chara1_99999", atk=65)
    document = {"character": {card: character, "other": {"images": "chara1_99999"}}}
    with pytest.raises(ValueError, match="verified G1"):
        restore_images(document, [row], set())
    with pytest.raises(ValueError, match="identity differs"):
        restore_images(document, [row | {"faction": "evil"}], {card})
    assert restore_images(document, [row, row], {card}) == {card: "chara1_00481"}
    assert character == dict(id=card, characterNum=481, attribute="oni", images="chara1_00481", atk=65)
    assert document["character"]["other"] == {"images": "chara1_99999"}


def test_friend_publish_backs_up_only_replaced_files_and_clears_only_target_slot(tmp_path, monkeypatch):
    from tools.card_facelift import friend_publish

    runtime = tmp_path / "runtime"
    (runtime / "server/app").mkdir(parents=True)
    assets = runtime / "assets/pc"
    release = "local-library-captured-r45-20261204"
    active = assets / release / "active.json"
    active.parent.mkdir(parents=True)
    table = active.parent / friend_publish.TABLE_RELATIVE
    table.parent.mkdir()
    table.write_bytes(b"original table")
    original = json.dumps(dict(rootRevision=45, tableRevision=45, bundles={
        "item/keep.unity3d": "keep", friend_publish.TABLE_RELATIVE: bundles.sha(b"original table"),
    })).encode()
    active.write_bytes(original)
    logical = "chara1_00481_03"
    filename = bundles.request_file(logical)
    cache = assets / "derived-character-bundles/v1/chara"
    stale = cache / Path(filename).stem / ("a" * 32 + ".unity3d")
    unrelated = cache / ("b" * 32) / ("c" * 32 + ".unity3d")
    for path in (stale, unrelated):
        path.parent.mkdir(parents=True)
        path.write_bytes(b"derived")
    stage = tmp_path / "staging"
    payload = stage / "payload" / filename
    payload.parent.mkdir(parents=True)
    payload.write_bytes(b"v3")
    (payload.parent / table.name).write_bytes(b"patched table")
    row = dict(logical=logical, filename=filename, status="built", sha256=bundles.sha(b"v3"))
    batch.write_json(stage / "manifest.json", dict(schema=friend_publish.SCHEMA, rows=[row],
                     release=release, active_before_sha256=bundles.sha(original),
                     table=dict(relative=friend_publish.TABLE_RELATIVE, before_sha256=bundles.sha(b"original table"),
                                sha256=bundles.sha(b"patched table"), edits={"card": "image"})))
    monkeypatch.setenv("ONI_ENVIRONMENT", "local-test")
    monkeypatch.setenv("ONI_INSTANCE_ID", "synthetic")
    monkeypatch.setenv("ONI_BUILD_ID", "review")
    monkeypatch.setattr(friend_publish, "health", lambda *_: None)
    backup = tmp_path / "backup"
    installed = friend_publish.install(stage, runtime, backup, "synthetic")
    published = assets / release / "chara" / filename
    assert installed == dict(installed=1, overwritten=2, cleared_cache_files=1, root_revision=46, table_revision=46)
    assert published.read_bytes() == b"v3"
    assert table.read_bytes() == b"patched table"
    assert not stale.exists() and unrelated.read_bytes() == b"derived"
    saved = {p.relative_to(backup / "files" / release).as_posix()
             for p in (backup / "files" / release).rglob("*") if p.is_file()}
    assert saved == {"active.json", friend_publish.TABLE_RELATIVE}
    assert rollback.rollback(backup)["restored"] == 1
    assert not published.exists() and active.read_bytes() == original
    assert table.read_bytes() == b"original table"


@pytest.mark.parametrize("pair", [False, True])
def test_v9_insertion_and_replacement_preserve_art_and_metadata(pair):
    source = synthetic_card(pair=pair)
    images = card_pixels()
    candidate, proof = bundles.replace_cards(source, "chara1_00474_01", images)
    before = bundles.read_bundle(source)
    after = bundles.read_bundle(candidate)
    assert after[1] == before[1]
    for pid in proof["untouched_byte_identical_path_ids"]:
        assert before[4][pid].get_raw_data() == after[4][pid].get_raw_data()
    assert bool(proof["added_path_ids"]) is not pair
    index = after[5].read_typetree()
    assert index["m_CustomSentinel"] == before[5].read_typetree()["m_CustomSentinel"]
    exports = bundles.exports(after[4], index)
    for suffix, expected in images.items():
        obj = exports["chara1_00474_01"+suffix]
        assert bundles.texture_image(obj).tobytes() == expected.tobytes()
        assert bundles.texture_profile(obj.read_typetree()) == bundles.NATIVE_PROFILE | {"m_TextureFormat": 4}
    assert bundles.inspect_bundle(candidate, "chara1_00474_01")["serialized_version"] == 9


def test_grade_aliases_fix_only_small_names():
    source = synthetic_card("chara1_00866_03", pair=True, wrong_names=True)
    candidate, _ = bundles.replace_cards(source, "chara1_00866_03", card_pixels())
    before, after = bundles.read_bundle(source), bundles.read_bundle(candidate)
    for pid in (1, 2, 3):
        assert before[4][pid].get_raw_data() == after[4][pid].get_raw_data()
    exported = bundles.exports(after[4], after[5].read_typetree())
    assert exported["chara1_00866_03_1_02"].read().m_Name == "chara1_00866_03_1_02"


@pytest.mark.parametrize("damage", ["duplicate", "preload", "external", "missing"])
def test_container_rejects_bad_load_bindings(damage):
    *_, objects, obj = bundles.read_bundle(synthetic_card())
    tree = obj.read_typetree()
    if damage == "duplicate":
        tree["m_Container"].append(tree["m_Container"][0])
    elif damage == "preload":
        tree["m_Container"][0][1]["preloadSize"] = 100
    elif damage == "external":
        tree["m_PreloadTable"][0]["m_FileID"] = 1
    else:
        del objects[2]
    with pytest.raises(ValueError):
        bundles.exports(objects, tree)


def test_mode_is_native_rgba_tuple_and_tie_is_stable():
    a = np.array([[[[20, 50, 80, 255]]], [[[10, 60, 90, 255]]], [[[20, 50, 80, 255]]]], np.uint8)
    mode, freq = mode_pixels(a)
    assert mode.tolist() == [[[20, 50, 80, 255]]]
    assert freq.item() == 2/3
    assert mode_pixels(a[:2])[0].tolist() == [[[10, 60, 90, 255]]]


@pytest.mark.parametrize("small", [False, True])
@pytest.mark.parametrize("grade", range(2, 8))
def test_grade_changes_only_numeral_roi_without_private_font(small, grade):
    image = Image.new("RGBA", (128, 256) if small else (256, 256), (120, 120, 120, 255))
    font = ImageFont.load_default()
    with patch("tools.card_facelift.grades.ImageFont.truetype", return_value=font):
        changed = replace_grade(image, grade, small, Path("synthetic-font.ttf"))
    assert pilot.numeral_proof(image, changed, small)["outside_pixels_identical"]
    a, b = np.asarray(image), np.asarray(changed)
    assert np.array_equal(a[:, :, 3], b[:, :, 3])
    x0, y0, x1, y1 = digit_box(small)
    assert not np.array_equal(a[y0:y1, x0:x1], b[y0:y1, x0:x1])


def test_blue_classifier_ignores_transparent_padding_and_faction_blue():
    image = Image.new("RGBA", (128, 256))
    image.paste((24, 48, 66, 255), (0, 0, 120, 160))
    assert pilot.blue_placeholder(image)
    image.paste((29, 51, 64, 255), (0, 0, 120, 160))
    assert not pilot.blue_placeholder(image)


def test_composition_has_native_canvases_and_rejects_face_overlap():
    spec = dict(id="synthetic", name="A", grade=1, faction="human", scale=.6, face=[480, 480, 560, 560], target=[112, 80], zoom=1.03)
    templates = {("human", small): Image.new("RGBA", (120, 160) if small else (180, 240)) for small in (True, False)}
    font = ImageFont.load_default()
    with patch("tools.card_facelift.typography.select_glyph", return_value=Path("synthetic.ttf")), \
            patch("tools.card_facelift.typography.ImageFont.truetype", return_value=font):
        images, proof = render.compose(spec, Image.new("RGBA", (1024, 1024), "white"), templates,
                                       Image.new("RGBA", (313, 108), "white"), [Path("synthetic.ttf")], Path("digits.ttf"))
        assert proof["name_face_overlap"] == 0
        for suffix, image in images.items():
            assert image.size == bundles.SIZES[suffix]
            pilot.image_check(image, suffix)
        with pytest.raises(ValueError, match="face"):
            render.compose(spec | dict(target=[21, 60]), Image.new("RGBA", (1024, 1024), "white"), templates,
                           Image.new("RGBA", (313, 108), "white"), [Path("synthetic.ttf")], Path("digits.ttf"))


def test_staging_guards_reject_repo_runtime_input_and_existing(tmp_path):
    source = tmp_path/"source"
    source.mkdir()
    runtime = tmp_path/"runtime"
    (runtime/"assets/pc").mkdir(parents=True)
    for out in (source, source/"child", tmp_path, runtime/"review", Path(__file__).parents[1]/"review"):
        with pytest.raises(ValueError):
            pilot.stage_guard(out, [source])
    assert pilot.stage_guard(tmp_path/"review", [source]) == tmp_path/"review"


def fake_deployment(tmp_path):
    root, stage, backup = [tmp_path/name for name in ("existing-runtime", "staging", "backup")]
    (root/"server/app").mkdir(parents=True)
    assets = root/"assets/pc"
    release = "local-library-captured-r25-20261123"
    active = assets/release/"active.json"
    active.parent.mkdir(parents=True)
    active_bytes = b'{"rootRevision":39,"tableRevision":25,"bundles":{"unrelated/keep.unity3d":"preserve"},"custom":7}'
    active.write_bytes(active_bytes)
    rows = []
    for i, logical in enumerate(TARGETS):
        relative = "chara/"+bundles.request_file(logical)
        content = ("new-"+logical).encode()
        path = stage/"payload"/release/relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        target = assets/release/relative
        if i % 2:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(b"old")
        rows.append(dict(file=relative, install=release+"/"+relative, sha256=bundles.sha(content),
                         previous_sha256=bundles.sha(b"old") if i % 2 else None))
    (stage/"manifest.json").write_text(json.dumps(dict(release=release, files=rows, active_before_sha256=bundles.sha(active_bytes))))
    return root, stage, backup, active, active_bytes, rows


def test_apply_backup_whitelist_revision_and_standalone_rollback(tmp_path):
    root, stage, backup, active, old, rows = fake_deployment(tmp_path)
    with patch.object(deploy.environment, "identity", return_value={"environment": "local-test"}), patch.object(deploy, "verify"):
        assert deploy.apply_local(stage, root, backup)["installed"] == 19
    current = json.loads(active.read_bytes())
    assert current["rootRevision"] == 40 and current["tableRevision"] == 25
    assert current["custom"] == 7 and current["bundles"]["unrelated/keep.unity3d"] == "preserve"
    assert len(current["bundles"]) == 20
    assert (backup/"rollback.cmd").is_file() and (backup/"rollback.py").is_file()
    result = subprocess.run([sys.executable, str(backup/"rollback.py"), "--backup-dir", str(backup)],
                            cwd=tmp_path, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["restored"] == 19
    assert active.read_bytes() == old
    for i, row in enumerate(rows):
        path = root/"assets/pc"/row["install"]
        assert path.read_bytes() == b"old" if i % 2 else not path.exists()


def test_apply_failure_restores_every_written_file(tmp_path):
    root, stage, backup, active, old, rows = fake_deployment(tmp_path)
    write = deploy.atomic_write
    calls = 0

    def fail_once(path, data):
        nonlocal calls
        calls += 1
        if calls == 5:
            raise OSError("synthetic disk full")
        return write(path, data)
    with patch.object(deploy.environment, "identity", return_value={"environment": "local-test"}), \
            patch.object(deploy, "verify"), patch.object(deploy, "atomic_write", side_effect=fail_once):
        with pytest.raises(OSError, match="disk full"):
            deploy.apply_local(stage, root, backup)
    assert active.read_bytes() == old
    for i, row in enumerate(rows):
        path = root/"assets/pc"/row["install"]
        assert path.read_bytes() == b"old" if i % 2 else not path.exists()


def test_apply_refuses_cloud_and_stale_activation_before_writes(tmp_path):
    root, stage, backup, active, _, _ = fake_deployment(tmp_path)
    with patch.object(deploy.environment, "identity", return_value={"environment": "cloud"}):
        with pytest.raises(ValueError, match="local-test"):
            deploy.apply_local(stage, root, backup)
    active.write_bytes(b"{}")
    with patch.object(deploy.environment, "identity", return_value={"environment": "local-test"}), patch.object(deploy, "verify"):
        with pytest.raises(ValueError, match="changed since staging"):
            deploy.apply_local(stage, root, backup)
    assert not backup.exists()


def test_rollback_refuses_later_edits_and_does_not_partially_restore(tmp_path):
    root, stage, backup, active, _, rows = fake_deployment(tmp_path)
    with patch.object(deploy.environment, "identity", return_value={"environment": "local-test"}), patch.object(deploy, "verify"):
        deploy.apply_local(stage, root, backup)
    before = active.read_bytes()
    (root/"assets/pc"/rows[-1]["install"]).write_bytes(b"later unrelated work")
    with pytest.raises(ValueError, match="changed after install"):
        rollback.rollback(backup)
    assert active.read_bytes() == before


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -1, True])
def test_bad_revisions(value):
    with pytest.raises(ValueError):
        deploy.merge_activation(dict(rootRevision=value, bundles=[]), {}, "local-library-captured-r25-20261123")


def test_list_whitelist_preserves_order_and_revision_release_floor():
    source = dict(rootRevision=5, tableRevision=25, bundles=["keep", "same"])
    changed = deploy.merge_activation(source, {"same": "a", "new": "b"}, "local-library-captured-r25-20261123")
    assert changed["bundles"] == ["keep", "same", "new"] and changed["rootRevision"] == 26
    assert source["bundles"] == ["keep", "same"]
