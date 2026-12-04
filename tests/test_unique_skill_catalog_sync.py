"""Item 75 approvals and their first playable local source."""
import json
import os
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch

import pytest

from app.business.local_compat import local_paid_booster as paid
from app.business.card_issuance import CARD_ISSUANCE, CardChannel, CardIssuance
from app.business.character_inheritance import CharacterInheritance
from app.business.character_skill_policy import CharacterSkillPolicy
from app.business.character_unique_skills import (
    CLASSIC_REFERENCE, SLOT_NAMES, catalog_reference, load_config, validate_config,
)
from app.business.reward_delivery import RewardDelivery
from app.business.social_inbox_services import SocialInboxServices
from tests.test_character_skill_generation import fixture_tables, service_for
from tests.test_local_paid_booster import PaidBoosterTest as BoosterHarness
from tools.sync_unique_skill_catalog import (
    ARCHIVE, CONFIG_PATH, OWNER_REVIEW, generate, material_catalog, pending_review, read_tables,
)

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
    assert len({card for card, _, _ in triples}) == sync["counts"]["cards"] == 576
    assert len({(card, skill) for card, skill, _ in triples}) == sync["counts"]["card_skill_pairs"] == 928
    assert len(triples) == sync["counts"]["card_skill_slot_tuples"] == 929


def test_supplement_never_authorizes_unverified_slots_or_ordinary_channels():
    archive = json.loads(ARCHIVE.read_bytes())
    policy = CharacterSkillPolicy(None)
    scope = catalog_reference("JP", "step_up_bonus", "2013-11-28 日服阶梯 BP 特典", "2013-11-28")
    card = "chara1_01807_01"
    pool = policy.approved[CardChannel.STEP_BONUS, scope, card, "g4"]["pool"]
    assert {item["skill_id"] for item in pool} == {"skill1_15068_01", "skill1_15069_01"}
    for channel in (CardChannel.SOUL, CardChannel.MISSION, CardChannel.STORY, CardChannel.PAID_PACK):
        assert (channel, scope, card, "g4") not in policy.approved
    denied = {"chara1_02202_01", "chara1_02203_01"}
    assert not any(card in denied and slot == "g4" for _, _, card, slot in policy.approved)
    for row in archive["entries"]:
        if "supplement_row" in row:
            assert row["skill_id"] in policy.reserved_ids


def test_material_catalog_covers_all_audited_bindings_without_enabling_retired_items():
    archive = json.loads(ARCHIVE.read_bytes())
    policy = CharacterSkillPolicy(None)
    bindings = {(row["character_id"], row["skill_id"]): row for row in archive["inheritance_material_bindings"]}
    assert len(policy.donors) == 118
    assert len(bindings) == sum(len(row["candidates"]) for row in policy.donors.values()) == 295
    assert len({skill for _, skill in bindings}) == 289
    assert {card for card, entry in policy.donors.items() if entry["preset"]} == {"chara1_01633_01"}
    for card, entry in policy.donors.items():
        for code, slots in entry["candidates"].items():
            row = bindings[card, code]
            assert [SLOT_NAMES[grade] for grade in row["allowed_grades"]] == slots
            assert row["item_id"] == entry["item_id"]
            assert row["item_enabled"] is entry["preset"] is row["preset"]
            assert row["inherit_flag"] and row["skill_chain"][0] == code
    config = deepcopy(load_config())
    config["catalog_sync"]["inheritance_materials"]["chara1_01633_01"]["candidates"]["skill1_03209_01"].append("g4")
    with pytest.raises(ValueError, match="invalid inheritance material candidates"):
        validate_config(config)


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


def test_native_activity_quotes_both_buttons_and_replays_ten_draws(classic):
    read = lambda: classic.service.read({}, {"playerId": "local"})
    assert "localBooster" not in read()
    assert not classic.buy(boosterPackId=paid.CLASSIC_PACK)["succeeded"]
    classic.service.prepare("local", classic=True)
    before = read()
    assert before["localBooster"] == {"id": paid.CLASSIC_PACK, "limit": 20, "items": [PRIZE]}
    assert before["remains"]["busho"] == "20"
    classic.player["resources"]["credit"]["amount"] = 2000
    classic.game._possession_limits = lambda _: {"character": {"result": 20}}
    with patch(f"{POLICY_MODULE}.randbelow", return_value=0):
        assert classic.buy(cost=500, boosterPackId=paid.CLASSIC_PACK, quantity=10)["ErrorCode"] == 1
        first = classic.buy(cost=250, boosterPackId=paid.CLASSIC_PACK, quantity=10)
        assert first["credit"]["amount"] == 1750 and first["remains"] == 10
        assert first["creditStepCount"] == {"singleRange": "rangeA", "giftRange": "rangeB"}
        assert list(first["items"]) == list(map(str, range(10)))
        assert len(first["characters"]) == 10 and not first["toInbox"]
        assert classic.buy(cost=250, boosterPackId=paid.CLASSIC_PACK, quantity=10) == first
        assert not classic.buy(cost=250, boosterPackId=paid.CLASSIC_PACK, quantity=1)["succeeded"]
        second = classic.buy("paid-intent-00000002", 350, boosterPackId=paid.CLASSIC_PACK, quantity=10)
    assert second["credit"]["amount"] == 1400 and second["remains"] == 0
    assert read()["remains"]["busho"] == "0"
    rejected = classic.buy("paid-intent-00000003", 25, boosterPackId=paid.CLASSIC_PACK)
    assert rejected["ErrorCode"] == 1 and classic.player["resources"]["credit"]["amount"] == 1400


def test_native_ten_draw_overflow_enqueues_every_card_in_one_parcel(classic):
    classic.service.prepare("local", classic=True)
    classic.player["resources"]["credit"]["amount"] = 350
    classic.game._possession_limits = lambda _: {"character": {"result": 1}}
    with patch(f"{POLICY_MODULE}.randbelow", side_effect=AssertionError("roll on claim")):
        body = classic.buy(cost=250, boosterPackId=paid.CLASSIC_PACK, quantity=10)
    assert body["succeeded"] and body["credit"]["amount"] == 100
    assert body["toInbox"] == {PRIZE: 10} and not body["characters"]
    assert len(body["items"]) == 10 and body["remains"] == 10
    assert classic.buy(cost=250, boosterPackId=paid.CLASSIC_PACK, quantity=10) == body
    pending = classic.player["socialInbox"]["pending"]
    assert len(pending) == 1 and next(iter(pending.values()))[CARD_ISSUANCE] == ISSUANCE.record()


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
                assert row["rarity"] == 1 and row["inheritFlag"] is True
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


@pytest.mark.skipif(not os.environ.get("ONI_AUDIT_TABLE_DIR"), reason="requires the original PC tables")
def test_original_material_preset_and_all_inheritance_prerequisites():
    from types import SimpleNamespace
    archive = json.loads(ARCHIVE.read_bytes())
    tables = read_tables(Path(os.environ["ONI_AUDIT_TABLE_DIR"]), archive)
    materials = material_catalog(archive, tables)
    by_class = {row["troopClass"]: row for row in tables["character"].values()
                if not CharacterSkillPolicy.material(row)}
    for row in archive["inheritance_material_bindings"]:
        definition = tables["skill"][row["skill_id"]]
        assert definition["inheritCost"] == row["inherit_cost"]
        for grade in row["allowed_grades"]:
            targets = by_class.keys() if "all" in definition["inheritClass"] else definition["inheritClass"]
            for troop in targets:
                assert CharacterInheritance.odds(definition, by_class[troop], grade) == row["inherit_ratio"]
    catalog = SimpleNamespace(load=lambda name: tables[name.removesuffix(".json")])
    policy = CharacterSkillPolicy(catalog)
    kumada = tables["character"]["chara1_01633_01"]
    pool = materials[kumada["id"]]["candidates"]
    for code in pool:
        with patch(f"{POLICY_MODULE}.choice", return_value=code) as roll:
            assert policy.initial(kumada) == {"0": policy.record(code, 1)}
            assert set(roll.call_args.args[0]) == set(pool)
    retired = tables["character"]["chara1_02042_01"]
    with patch(f"{POLICY_MODULE}.choice", side_effect=AssertionError("retired item rolled")):
        assert policy.initial(retired) == {}
    service = service_for(dict(tables, **{"skillMessage.json": tables["skillMessage"]}))
    delivery = RewardDelivery(service)
    player = {"characters": {}}
    with patch(f"{POLICY_MODULE}.choice", return_value="skill1_03780_01"):
        delivery.grant(player, {"item01_0163301": 1})
    issued = player["characters"]["1"]
    assert issued["baseId"] == kumada["id"] and issued["grade"] == 1
    assert issued["skills"] == {"0": policy.record("skill1_03780_01", 1)}
    before = deepcopy(player)
    with pytest.raises(ValueError, match="item is disabled"):
        delivery.grant(player, {"item01_0204201": 1})
    assert player == before
