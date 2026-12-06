"""Exercise v12 rendering, native serialization and paired publication with synthetic inputs."""
from __future__ import annotations

from collections import Counter
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
import pytest

from unittest.mock import patch

from app.assets.character_bundles import Source
from app.assets.legacy_pc import request_file
from tests.test_card_facelift import synthetic_card
from tools.card_facelift import friend_publish, friend_table, friend_v12, rollback
from tools.card_facelift.bundles import inspect_bundle, sha
from tools.card_facelift.specs import SIZES
from tools.card_facelift.v12_paint import CREST_CENTER, background
from tools.card_facelift.v12_render import CardRenderer, name_layout, name_masks
from tools.card_facelift.v12_trim import BIG, GRADES, LANCZOS, SMALL

REPO = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def renderer():
    native = Image.new("RGBA", BIG)
    pen = ImageDraw.Draw(native)
    pen.rectangle((0, 0, 179, 13), fill="#8f6c4e")
    pen.rectangle((112, 221, 179, 239), fill="#906941")
    with patch("tools.card_facelift.v12_render.face", lambda path, size: ImageFont.load_default(size=size)):
        return CardRenderer(dict.fromkeys(CREST_CENTER, native), (), Path("digits.ttf"))


@pytest.fixture(scope="module")
def portrait():
    image = Image.new("RGBA", (1024, 1024))
    ImageDraw.Draw(image).ellipse((395, 220, 690, 970), fill=(104, 120, 88, 255))
    return image


@pytest.mark.parametrize("grade", GRADES)
def test_v12_grade_windows_and_lanczos(renderer, portrait, monkeypatch, grade):
    monkeypatch.setattr("tools.card_facelift.v12_render.glyph_path", lambda fonts, char: Path("names.ttf"))
    monkeypatch.setattr("tools.card_facelift.v12_render.face", lambda path, size: ImageFont.load_default(size=size))
    logical = f"chara1_00481_{grade:02}"
    cards = renderer.render(logical, "AB", "oni", grade, portrait)
    large = cards["_1_03"].crop((0, 0, *BIG))
    assert cards["_1_02"].crop((0, 0, *SMALL)).tobytes() == large.resize(SMALL, LANCZOS).tobytes()
    assert {suffix: image.size for suffix, image in cards.items()} == SIZES
    assert cards["_1_02"].getchannel("A").getbbox() == (0, 0, *SMALL)
    assert cards["_1_03"].getchannel("A").getbbox() == (0, 0, *BIG)
    assert cards["_1_01"].getchannel("A").getbbox() == (0, 0, 75, 100)
    assert cards["_3_01"].tobytes() == portrait.tobytes()


def test_v12_background_and_metal_follow_grade_and_faction(renderer):
    assert len({background(grade, faction).tobytes()
                for grade in GRADES[1:] for faction in CREST_CENTER}) == 9
    green = background(5, "oni")
    red, g, blue, _ = green.getpixel((105, 61))
    assert g > 1.5 * max(red, blue)
    assert green.getpixel((105, 61))[1] > green.getpixel((170, 229))[1]
    assert len({renderer.layers["oni", g][2].tobytes() for g in GRADES}) == 4
    assert len({renderer.layers["oni", g][3].tobytes() for g in GRADES}) == 4


def test_v12_uses_fallback_glyph_in_its_original_cell(monkeypatch):
    from tools import skillplate_fonts
    from tools.card_facelift import v12_render

    primary, fallback = Path("primary.ttf"), Path("fallback.ttf")
    mocked_fonts = []

    def load(path, size):
        mocked_fonts.append(path)
        return ImageFont.load_default(size=size)

    monkeypatch.setattr(skillplate_fonts, "covers", lambda path, char: path == str(fallback) or char != "Ω")
    monkeypatch.setattr(v12_render, "face", load)
    _, ink = name_masks("AΩ", CREST_CENTER["human"], (primary, fallback))
    assert mocked_fonts == [str(primary), str(fallback)]
    first_y, step, _ = name_layout(8)
    assert first_y + 7 * step < 200 and step < name_layout(4)[1]
    for start, end in ((47, 70), (71, 96)):
        x0, _, x1, _ = ink.crop((0, start * 8, 180 * 8, end * 8)).getbbox()
        assert abs((x0 + x1) / 16 - CREST_CENTER["human"]) < 2
    with pytest.raises(ValueError, match="lacks original glyph"):
        name_masks("Ω", CREST_CENTER["oni"], (primary,))


def test_v12_packs_all_four_pc_textures(renderer, portrait, monkeypatch):
    monkeypatch.setattr("tools.card_facelift.v12_render.glyph_path", lambda fonts, char: Path("names.ttf"))
    monkeypatch.setattr("tools.card_facelift.v12_render.face", lambda path, size: ImageFont.load_default(size=size))
    donor_id, logical = "chara1_00474_01", "chara1_00481_07"
    donor = Source.read(synthetic_card(donor_id, pair=True))
    cards = renderer.render(logical, "AB", "oni", 7, portrait)
    payload, pixels = friend_v12.pack_card(donor, donor_id, logical, cards)
    info = inspect_bundle(payload, logical, tuple(SIZES))
    assert info["container"] == sorted(logical + suffix for suffix in SIZES)
    assert pixels == {suffix: sha(image.tobytes()) for suffix, image in cards.items()}


def test_v12_mapping_preserves_approved_scope():
    rows = friend_v12.read_cohort(REPO / "docs/project-status/friend-art-v12-20261206.tsv")
    assert Counter(row["grade"] for row in rows) == {1: 75, 3: 281, 5: 145, 7: 58}
    assert len({row["card"] for row in rows if row["published_image_key"] != "-"}) == 23
    assert "chara1_01553_01" in {row["logical"] for row in rows}
    assert "chara1_00011_03" not in {row["logical"] for row in rows}


def test_v12_table_changes_only_approved_image_fields():
    row = dict(card="chara1_01553_01", number=1553, faction="human")
    record = dict(id=row["card"], characterNum=1553, attribute="human", images=friend_table.DUMMY,
                  name="千于银")
    document = {"character": {row["card"]: record}}
    with pytest.raises(ValueError, match="verified G1"):
        friend_table.restore_images(document, [row], set())
    assert friend_table.restore_images(document, [row], {row["card"]}) == {row["card"]: "chara1_01553"}
    assert record["name"] == "千于银" and record["images"] == "chara1_01553"
    assert friend_table.restore_images(document, [row], {row["card"]}) == {}


def test_v12_local_replacement_limits_backup_and_cache(tmp_path, monkeypatch):
    root, stage, backup = [tmp_path / n for n in ("runtime", "stage", "backup")]
    (root / "server/app").mkdir(parents=True)
    payload = stage / "payload"
    payload.mkdir(parents=True)
    release = "local-library-captured-r45-20261204"
    assets = root / "assets/pc"
    live = assets / release
    logical = "chara1_01553_01"
    filename = request_file(logical)
    relative = f"chara/{filename}"
    old, new, table = b"known V3", b"built v12", b"already restored"
    for folder, file, blob in [(live, relative, old), (live, friend_table.TABLE_RELATIVE, table),
                               (payload, filename, new), (payload, friend_table.TABLE_FILE, table)]:
        path = folder / file
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(blob)
    active = live / "active.json"
    original = dict(rootRevision=46, tableRevision=49, bundles={
        relative: sha(old), friend_table.TABLE_RELATIVE: sha(table), "other/keep.unity3d": "keep"})
    active.write_text(json.dumps(original), encoding="utf-8")
    manifest = dict(schema=friend_v12.SCHEMA, release=release, active_before_sha256=sha(active.read_bytes()),
                    rows=[dict(logical=logical, grade=1, faction="human", filename=filename,
                               sha256=sha(new), v3_sha256=sha(old))],
                    table=dict(relative=friend_table.TABLE_RELATIVE, sha256=sha(table), before_sha256=sha(table),
                               restored={logical: "chara1_01553"}, changed=0))
    (stage / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    cache = assets / "derived-character-bundles/v1/chara" / Path(filename).stem
    cache.mkdir(parents=True)
    stale, keep = cache / filename, cache / "keep.txt"
    stale.touch()
    keep.touch()
    monkeypatch.setattr(friend_publish, "COUNTS", {1: 1})
    monkeypatch.setattr(friend_publish, "TABLE_ROWS", 1)
    monkeypatch.setattr(friend_publish.environment, "identity",
                        lambda: {"environment": "local-test", "instance_id": "local-test"})
    monkeypatch.setattr(friend_publish, "health", lambda *_: None)
    monkeypatch.setattr(friend_publish, "inspect_bundle", lambda *_: {"textures": {}})
    receipt = friend_publish.install(stage, root, backup, "local-test")
    assert (live / relative).read_bytes() == new
    assert receipt["root_revision"] == 47 and receipt["table_revision"] == 50
    assert not stale.exists() and keep.exists()
    assert len(list((backup / "files").rglob("*.unity3d"))) == 1
    assert json.loads(active.read_bytes())["bundles"]["other/keep.unity3d"] == "keep"
    rollback.rollback(backup)
    assert (live / relative).read_bytes() == old
    assert json.loads(active.read_bytes()) == original
