"""Item 75 approvals and their first playable local source."""
import json
import os
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest

from app.business.card_issuance import CARD_ISSUANCE, CardChannel, CardIssuance
from app.business.character_skill_policy import CharacterSkillPolicy
from app.business.character_unique_skills import CLASSIC_REFERENCE, SLOT_NAMES, load_config, validate_config
from app.business.social_inbox_services import SocialInboxServices
from tests.test_character_skill_generation import fixture_tables
from tests.test_local_paid_booster import PaidBoosterTest as BoosterHarness
from tools.sync_unique_skill_catalog import ARCHIVE, CONFIG_PATH, OWNER_REVIEW, generate, pending_review, read_tables

CARD = "chara1_00506_01"
PRIZE = "item01_0050601"
G2, G4 = "skill1_03087_01", "skill1_03582_01"
ISSUANCE = CardIssuance(CardChannel.PAID_PACK, CLASSIC_REFERENCE)
POLICY_MODULE = "app.business.character_skill_policy"


def test_generated_approvals_are_exact_current_archive_rows():
    text = ARCHIVE.read_text(encoding="utf8")
    archive = json.loads(text)
    config = load_config()
    sync = config["catalog_sync"]
    assert sync["catalog_sha256"] == sha256(text.encode()).hexdigest()
    assert sync["source"] == "compat"
    assert 0 < sync["chance"] < 1
    assert len(config["characters"]) == 41
    assert len(sync["local_classic_items"]) == sync["counts"]["classic_test_cards"] == 27
    policy = CharacterSkillPolicy(None)
    rows = {
        (r["source_region"], r["source_kind"], r["source_scope"], r["source_date"],
         r["character_id"], SLOT_NAMES[r["unlock_grade"]], r["skill_id"])
        for r in archive["entries"]
    }
    unslotted = {(r["character_id"], r["skill_id"]) for r in archive["unslotted"]}
    unresolved = {(c, s, SLOT_NAMES.get(r["reported_unlock_grade"]))
                  for r in archive["unresolved_claims"]
                  for c in r["character_id_candidates"] for s in r["skill_id_candidates"]}
    triples = set()
    for (channel, ref, card, slot), rule in policy.approved.items():
        scope = sync["scopes"][ref]
        assert rule["source"] == "compat" and rule["mode"] == "chance"
        assert channel not in {CardChannel.SOUL, CardChannel.LOCAL_SOUL, CardChannel.STARTER,
                               CardChannel.TRAVEL, CardChannel.MISSION, CardChannel.STORY}
        for item in rule["pool"]:
            code = item["skill_id"]
            assert item["weight"] == 1
            assert (*[scope[k] for k in ("region", "kind", "scope", "date")], card, slot, code) in rows
            assert (card, code) not in unslotted
            assert (card, code, slot) not in unresolved and (card, code, None) not in unresolved
            assert code in policy.reserved_ids
            triples.add((card, code, slot))
    assert len({card for card, _, _ in triples}) == sync["counts"]["cards"] == 572
    assert len({(card, skill) for card, skill, _ in triples}) == sync["counts"]["card_skill_pairs"] == 918
    assert len(triples) == sync["counts"]["card_skill_slot_tuples"] == 919


def test_same_scope_conflict_is_rejected():
    config = deepcopy(load_config())
    config["catalog_sync"]["scopes"][CLASSIC_REFERENCE]["cards"][CARD]["g6"] = [G2]
    with pytest.raises(ValueError, match="conflicting generated catalog slot"):
        validate_config(config)


@pytest.fixture
def classic(monkeypatch):
    harness = BoosterHarness()
    harness.setUp()
    try:
        tables = fixture_tables()
        harness.tables.update({name: rows for name, rows in tables.items() if name.startswith("skill")})
        harness.tables["character"][CARD] = tables["character"][CARD]
        harness.tables["item01"][PRIZE] = {"enable": True, "category": "character", "parameterId": CARD}
        harness.player["entity"]["playerId"] = "local"
        harness.player["entity"]["country"] = "country01"
        monkeypatch.setattr(harness.service, "classic_pool", lambda: (PRIZE,))
        yield harness
    finally:
        harness.doCleanups()


def test_classic_purchase_grants_exact_slots_and_replays(classic):
    classic.service.prepare("local", classic=True)
    with patch(f"{POLICY_MODULE}.randbelow", return_value=0):
        reply = classic.buy()
    assert reply["succeeded"]
    card = next(iter(classic.player["characters"].values()))
    assert card[CARD_ISSUANCE] == ISSUANCE.record()
    assert (card["skills"]["0"]["id"], card["skills"]["0"]["learning"]) == (G2, 2)
    assert (card["skills"]["1"]["id"], card["skills"]["1"]["learning"]) == (G4, 4)
    assert classic.player["resources"]["credit"]["amount"] == 75
    after = deepcopy(classic.player)
    with patch(f"{POLICY_MODULE}.randbelow", side_effect=AssertionError("replayed skill roll")):
        assert classic.buy()["characters"] == reply["characters"]
    assert classic.player == after


def test_classic_overflow_claim_preserves_exact_scope_and_is_idempotent(classic):
    classic.game._possession_limits = lambda _: {"character": {"result": 0}}
    classic.service.prepare("local", classic=True)
    with patch(f"{POLICY_MODULE}.randbelow", side_effect=AssertionError("parcel staged before skill roll")):
        reply = classic.buy()
        assert reply["succeeded"] and reply["toInbox"] == {PRIZE: 1} and not reply["characters"]
        assert classic.buy()["toInbox"] == {PRIZE: 1}
    assert classic.player["resources"]["credit"]["amount"] == 75
    pending = classic.player["socialInbox"]["pending"]
    assert len(pending) == 1
    parcel_id, parcel = next(iter(pending.items()))
    assert parcel[CARD_ISSUANCE] == ISSUANCE.record()
    classic.game._possession_limits = lambda _: {"character": {"result": 1}}
    inbox = SocialInboxServices(classic.game)
    intent = {"responses": {parcel_id: "accept"}}
    with patch(f"{POLICY_MODULE}.randbelow", return_value=0):
        assert not inbox.resolve(classic.player, intent)["failed"]
    card = next(iter(classic.player["characters"].values()))
    assert card[CARD_ISSUANCE] == ISSUANCE.record()
    assert [card["skills"][slot]["id"] for slot in ("0", "1")] == [G2, G4]
    before = deepcopy(classic.player)
    inbox.resolve(classic.player, intent)
    assert classic.player == before


def test_normal_channels_cannot_borrow_classic_scope_and_legacy_evolution_remains_generic():
    tables = fixture_tables()
    card = tables["character"][CARD]
    from types import SimpleNamespace
    policy = CharacterSkillPolicy(SimpleNamespace(load=tables.__getitem__))
    with patch(f"{POLICY_MODULE}.randbelow", side_effect=AssertionError("unapproved special roll")):
        for channel in (CardChannel.STARTER, CardChannel.MISSION, CardChannel.STORY, CardChannel.TRAVEL,
                        CardChannel.SOUL, CardChannel.LOCAL_SOUL, CardChannel.PREMIUM_SOUL):
            skills = policy.initial(card, issuance=CardIssuance(channel, CLASSIC_REFERENCE))
            for skill in skills.values():
                row = tables["skill"][skill["id"]]
                assert skill["id"] not in policy.reserved_ids
                assert row["rarity"] in (1, 2) and row["inheritFlag"] is True
        legacy = {"baseId": CARD, "skills": {}, CARD_ISSUANCE: {"channel": "paid-pack", "reference": CLASSIC_REFERENCE}}
        policy.fill_crossed_slots(legacy, card, 3, 4)
        assert legacy["skills"]["1"]["id"] != G4
    scoped = {"baseId": CARD, "skills": {}, CARD_ISSUANCE: ISSUANCE.record()}
    with patch(f"{POLICY_MODULE}.randbelow", return_value=0):
        policy.fill_crossed_slots(scoped, card, 3, 4)
    assert scoped["skills"] == {"1": policy.record(G4, 4)}


@pytest.mark.skipif(not os.environ.get("ONI_AUDIT_TABLE_DIR"), reason="requires the original PC tables")
def test_installed_tables_rebuild_identical_approvals_and_owner_review():
    text = ARCHIVE.read_text(encoding="utf8")
    archive = json.loads(text)
    tables = read_tables(Path(os.environ["ONI_AUDIT_TABLE_DIR"]), archive)
    legacy = json.loads(CONFIG_PATH.read_text(encoding="utf8"))
    sync, skipped = generate(archive, tables, legacy, sha256(text.encode()).hexdigest())
    assert sync == load_config()["catalog_sync"]
    assert pending_review(archive, tables, skipped) == OWNER_REVIEW.read_text(encoding="utf8")
