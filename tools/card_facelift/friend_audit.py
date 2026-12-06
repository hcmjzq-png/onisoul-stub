"""Reproduce the friend-pack artwork audit against the existing local asset tree."""
from __future__ import annotations

from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
import json
from pathlib import Path
import re

import numpy as np
from PIL import Image
import UnityPy

from app.assets.legacy_pc import request_file, unpack
from tools.card_facelift.bundles import sha
from tools.card_facelift.friend_table import DUMMY, active_table, character_document, existing_g1

GRADES = (1, 3, 5, 7)
EXPECTED = {1: 74, 3: 286, 5: 147, 7: 58}
LOGICAL = re.compile(r"chara\d+_(\d{5})_01")
VIEWER = re.compile(r"3DMTEX \((\d+)\)\.png")
# Side-by-side review found the G1 figure substantially unchanged. Bind the
# decision to candidate bytes so a different source does not inherit the hold.
G1_POSE_HOLDS = {
    "chara1_00012_03": "0cff04f8b12cfa073fea7fbf8ee5dfcf4226cbe8e1516358fa82d43cb8c0d587",
    "chara1_00611_03": "b5cfcf877d5cdf0ff10b5d2a7327d91acd406be36dcabb3e3a4ade153281cee0",
    "chara1_00762_03": "f7ca6d2d78cb18f2a0ccb9c49f432846beef57697b05d20a0197f0bb272fbe8c",
    "chara1_00980_03": "9d1eb7528a3d72fc4e1c86459b8be27cdde23eadd866b79f814fea8c15d52453",
}


def read_json(path: Path):
    return json.loads(path.read_bytes())


def fingerprint(image: Image.Image) -> np.ndarray | None:
    visible = image.getchannel("A").point(lambda alpha: 255 if alpha >= 16 else 0)
    box = visible.getbbox()
    if box is None or box[2] - box[0] < 85 or box[3] - box[1] < 135:
        return None
    portrait = image.crop(box).convert("RGBa").resize((28, 36), Image.Resampling.LANCZOS)
    return np.asarray(portrait, dtype=np.int16).ravel()


def original_ref(art: dict, ref: dict) -> bool:
    name = Path(ref.get("file", "")).name
    return art.get("originalPortraitPixels") is True and (
        bool(VIEWER.fullmatch(name)) or "/original-pc-textures/" in ref.get("file", "")
    )


def blob_path(friend: Path, digest: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("invalid digest in friend catalogue")
    return friend / "portable-character-art" / digest[:2] / digest


def load_portrait(friend: Path, digest: str) -> Image.Image:
    data = blob_path(friend, digest).read_bytes()
    if sha(data) != digest:
        raise ValueError("friend portrait SHA-256 differs")
    with Image.open(BytesIO(data)) as image:
        return image.convert("RGBA")


def local_portraits(path: Path) -> list[np.ndarray]:
    blob = path.read_bytes()
    objects = UnityPy.load(blob).objects
    if not objects and blob.startswith((b"UnityWeb", b"UnityRaw")):
        objects = UnityPy.load(unpack(blob)[2]).objects
    result = []
    for obj in objects:
        if obj.type.name != "Texture2D":
            continue
        texture = obj.read()
        if not re.fullmatch(r"(?:chara|cch)\d+_\d+_\d+_3_01", texture.m_Name):
            continue
        signature = fingerprint(texture.image.convert("RGBA"))
        if signature is not None:
            result.append(signature)
    return result


def local_baseline(assets: Path, release: str, workers: int) -> tuple[set[str], np.ndarray, int]:
    paths = sorted(p for p in assets.rglob("*.unity3d") if p.parent.name in {"chara", "cch"}
                   and "derived-character-bundles" not in p.relative_to(assets).parts)
    groups = defaultdict(list)
    with ThreadPoolExecutor(workers) as pool:
        for path, digest in zip(paths, pool.map(lambda p: sha(p.read_bytes()), paths)):
            groups[digest].append(path)
        chosen = [min(group, key=lambda p: (p.parts[len(assets.parts)] != release,
                                           p.parts[len(assets.parts)] != "bundles", p))
                  for group in groups.values()]
        matrix = np.asarray([sig for batch in pool.map(local_portraits, chosen) for sig in batch])
    return {p.name for p in paths if p.parent.name == "chara"}, matrix, len(groups)


def match_record(catalogue: dict, card: str, grade: int, ref: dict) -> tuple[str, dict] | None:
    viewer = VIEWER.fullmatch(Path(ref["file"]).name)
    if not viewer:
        return None
    record_id = catalogue["art"][card].get("recordId")
    for section, field in (("numberedArtEvidence", "matchedSourceImages"), ("publicArtEvidence", "evidence")):
        record = catalogue.get(section, {}).get(card, {})
        # Public mappings can use a separate catalogue record for the art family.
        ids = (record.get("recordId"), record.get("catalogueRecordId"))
        if record_id is None or record_id not in ids or record.get("cardId", card) != card:
            continue
        for match in record.get(field, []):
            if (match.get("grade") == grade and match.get("viewerImage") == int(viewer[1])
                    and match.get("inliers", 0) >= 6 and match.get("rosterFactionAgrees", True) is True):
                return section, match
            # An explicit publisher-confirmed single pose can establish G1 only.
            explicit = record.get("explicitGradeSources", {})
            if (grade == 1 and record.get("humanReviewed") is True and match.get("grade") is None
                    and explicit.get("1") == match.get("viewerImage") == int(viewer[1])
                    and set(explicit.values()) == {int(viewer[1])} and match.get("inliers", 0) >= 6
                    and match.get("numberedWiki") and match.get("statsUsed") is True
                    and match.get("displayedGradeEvidence")):
                return section, match
    return None


def identity(card: str, art: dict, local: dict, friend: dict) -> tuple[dict, str]:
    key = LOGICAL.fullmatch(card)
    a, b = local.get(card, {}), friend.get(card, {})
    if not key or not a or not b:
        return {}, "roster_missing"
    for row in (a, b):
        if (row.get("id") != card or row.get("images") != card[:-3]
                or str(row.get("characterNum")) != str(int(key[1]))):
            return {}, "roster_number_mismatch"
    if art.get("imageBase") != card[:-3] or a.get("attribute") != b.get("attribute"):
        return {}, "roster_identity_mismatch"
    faction = a.get("attribute")
    if faction not in {"human", "oni", "evil"} or not art.get("name"):
        return {}, "roster_identity_mismatch"
    return dict(number=int(key[1]), faction=faction, name=art["name"]), ""


def roster_names(tables: Path) -> dict[str, set[str]]:
    items = read_json(tables / "item01.json")["item01"]
    messages = read_json(tables / "item01Message.json")["message"]
    names = defaultdict(set)
    for item in items.values():
        name = messages.get(item.get("nameId"), {}).get("tw")
        if item.get("category") == "character" and name:
            names[item["parameterId"]].add(name)
    return names


def qualify(rows: list[dict], catalogue: dict, local: dict, other: dict, names: dict) -> None:
    for row in rows:
        card, grade = row["card"], row["grade"]
        art = catalogue["art"][card]
        ref = art["grades"][str(grade)]["portrait"]
        fields, reason = identity(card, art, local, other)
        row.update(fields)
        if not reason:
            # The friend's middle dot can differ from the actual PC nameplate.
            pc_names = [name for name in names.get(card, set())
                        if name.replace("‧", "·") == fields["name"].replace("‧", "·")]
            if len(pc_names) == 1:
                row["name"] = pc_names[0]
            else:
                reason = "roster_name_mismatch"
        if reason:
            row["status"] = reason
            continue
        record = match_record(catalogue, card, grade, ref)
        if not record:
            disagreements = catalogue["publicArtEvidence"].get(card, {}).get("evidence", [])
            row["status"] = ("source_faction_conflict" if any(m.get("grade") == grade
                             and m.get("rosterFactionAgrees") is False for m in disagreements)
                             else "grade_viewer_evidence_missing")
            continue
        section, match = record
        status = "g1_pose_hold" if G1_POSE_HOLDS.get(row["logical"]) == ref["sha256"] else "verified"
        row.update(status=status, evidence=section, viewer=match["viewerImage"],
                   inliers=match["inliers"], reference_sha256=match["image"]["sha256"])


def paired_g1(rows: list[dict], friend: Path, catalogue: dict, assets: Path, release: str) -> list[dict]:
    live = character_document(active_table(assets, release).read_bytes())["character"]
    occupied = {row["card"] for row in rows if row["grade"] == 1}
    needs = {row["card"] for row in rows if row["status"] == "verified"
             and live[row["card"]]["images"] == DUMMY} - occupied
    paired = []
    for card in sorted(needs):
        if existing_g1(assets, release, card):
            continue
        art = catalogue["art"][card]
        ref = art["grades"]["1"]["portrait"]
        if not original_ref(art, ref) or fingerprint(load_portrait(friend, ref["sha256"])) is None:
            raise ValueError(f"missing verified G1 prerequisite: {card}")
        paired.append(dict(card=card, logical=card, grade=1, cohort="paired_g1",
                           source_sha256=ref["sha256"], source_ref=ref["file"]))
    return paired


def select(friend: Path, catalogue: dict, local_names: set[str], matrix: np.ndarray,
           workers: int) -> tuple[list[dict], Counter]:
    refs = {}
    proposals = []
    excluded = Counter()
    for card, art in catalogue["art"].items():
        grade_map = art["grades"]
        g1 = grade_map.get("1", {}).get("portrait", {}).get("sha256")
        proof = {int(g) for key in ("numberedArtEvidence", "publicArtEvidence")
                 for g in catalogue.get(key, {}).get(card, {}).get("matchedGrades", [])}
        for grade in GRADES:
            entry = grade_map.get(str(grade), {})
            ref = entry.get("portrait")
            if grade not in proof or not ref or not original_ref(art, ref):
                continue
            digest = ref["sha256"]
            if grade > 1 and (not g1 or digest == g1 or entry.get("sharedPoseFromGrade") == 1):
                excluded[grade, "reuses_g1_or_no_g1"] += 1
                continue
            if not blob_path(friend, digest).is_file():
                excluded[grade, "missing_source"] += 1
                continue
            target = f"{card[:-2]}{grade:02d}"
            if request_file(target) in local_names:
                excluded[grade, "local_package_exists"] += 1
                continue
            refs[digest] = None
            if g1 and blob_path(friend, g1).is_file():
                refs[g1] = None
            proposals.append((card, grade, target, ref, g1))
    with ThreadPoolExecutor(workers) as pool:
        signatures = dict(zip(refs, pool.map(lambda d: fingerprint(load_portrait(friend, d)), refs)))
    rows = []
    for card, grade, target, ref, g1 in proposals:
        sig = signatures[ref["sha256"]]
        base = signatures.get(g1)
        if sig is None or (grade > 1 and base is None):
            excluded[grade, "unreadable_portrait_or_g1"] += 1
            continue
        g1_distance = float(np.abs(sig - base).mean()) if grade > 1 else None
        if g1_distance is not None and g1_distance <= 2:
            excluded[grade, "near_g1"] += 1
            continue
        nearest = float(np.abs(matrix - sig).mean(axis=1).min())
        if nearest <= 4:
            excluded[grade, "locally_available_art"] += 1
            continue
        rows.append(dict(logical=target, card=card, grade=grade, source_sha256=ref["sha256"],
                         source_ref=ref["file"], nearest_local=round(nearest, 3),
                         g1_distance=round(g1_distance, 3) if g1_distance is not None else None))
    return sorted(rows, key=lambda row: (row["grade"], row["logical"])), excluded


def audit(friend: Path, assets: Path, release: str, workers: int) -> dict:
    releases = list((friend / "character-content-v1/releases").glob("*.json"))
    if len(releases) != 1:
        raise ValueError("expected one friend character catalogue")
    catalogue = read_json(releases[0])
    local = read_json(assets / "tables/character.json")["character"]
    other = read_json(friend / "quest-source-tables-v1/character.json")["character"]
    names, matrix, bundles = local_baseline(assets, release, workers)
    rows, rejected = select(friend, catalogue, names, matrix, workers)
    card_names = roster_names(assets / "tables")
    qualify(rows, catalogue, local, other, card_names)
    extra = paired_g1(rows, friend, catalogue, assets, release)
    qualify(extra, catalogue, local, other, card_names)
    return dict(rows=rows, supplemental=extra, counts=dict(Counter(row["grade"] for row in rows)),
                comparison_bundles=bundles, comparison_portraits=len(matrix),
                upstream_rejections={f"G{g}:{k}": n for (g, k), n in sorted(rejected.items())})
