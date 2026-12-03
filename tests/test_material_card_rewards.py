"""Reviewed donor issue, parcel provenance and same-position inheritance."""
import json
import os
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

import pytest

from app.business import decks
from app.business.card_issuance import CARD_ISSUANCE, CardChannel, CardIssuance
from app.business.character_inheritance import CharacterInheritance
from app.business.character_material_rewards import MATERIAL_REWARDS
from app.business.character_skill_policy import CharacterSkillPolicy
from app.business.item_delivery import ItemDelivery
from app.business.reward_delivery import RewardDelivery, grant_or_parcel
from app.business.social_inbox_services import SocialInboxServices
from tests.test_character_skill_generation import fixture_tables, service_for
from tools.sync_unique_skill_catalog import ARCHIVE, material_catalog, read_tables

TARGET = "chara1_00318_01"
REGULAR_SKILL = "skill1_02004_01"
RED, TEA = MATERIAL_REWARDS
RED_ITEM = MATERIAL_REWARDS[RED].item_id
TEA_ITEM = MATERIAL_REWARDS[TEA].item_id
REVIEW = CardIssuance(CardChannel.MATERIAL_REVIEW, RED_ITEM)
STORY = CardIssuance(CardChannel.STORY, MATERIAL_REWARDS[RED].story_rewards[0])
ISSUER = {"kind": "administrator", "authority": "test", "reference": "material review"}
ROLL = "app.business.character_skill_policy.choice"


@pytest.fixture
def setup():
    tables = fixture_tables()
    tables["item01"] = {}
    tables["characterGrade"] = {str(grade): {"levelCap": 1} for grade in range(1, 7)}
    tables["characterLevel"] = {f"{grade}_1": {} for grade in range(1, 7)}
    for card, rule in MATERIAL_REWARDS.items():
        tables["character"][card] = dict(tables["character"][TARGET], id=card, characterCode=60001)
        tables["item01"][rule.item_id] = {"enable": False, "category": "character", "parameterId": card}
        for code in rule.skills:
            sense = tables["skill"][REGULAR_SKILL]
            tables["skill"][code] = dict(sense, id=code, inheritFlag=True, inheritClass=["all"],
                                        inheritGrade=1, inheritConditions=[], inheritRatio=65, inheritCost=100000)
    service = service_for(tables)
    player = {"entity": {"created": True, "playerId": "test"}, "characters": {},
              "resources": {"gold": {"amount": 200000, "maxAmount": 300000}}}
    return service, player, tables


@pytest.mark.parametrize("base", (RED, TEA))
def test_material_reward_sets_all_three_physical_slots_at_g1(setup, base):
    service, player, _ = setup
    entry = MATERIAL_REWARDS[base]
    a, b = entry.skills
    issuance = CardIssuance(CardChannel.STORY, entry.story_rewards[1])
    with patch(ROLL, side_effect=[a, b, a]) as roll:
        RewardDelivery(service, issuance=issuance).grant(player, {entry.item_id: 1})
    card = player["characters"]["1"]
    assert card["baseId"] == base and card["grade"] == 1
    assert card["skills"] == {str(i): CharacterSkillPolicy.record(code, 1) for i, code in enumerate((a, b, a))}
    assert roll.call_count == 3
    assert all(set(call.args[0]) == {a, b} for call in roll.call_args_list)


def test_material_reward_rejects_unscoped_or_drifted_data_before_any_credit(setup):
    service, player, tables = setup
    original = deepcopy(player)
    for delivery in (ItemDelivery(service), RewardDelivery(service),
                     RewardDelivery(service, issuance=CardIssuance(CardChannel.PAID_PACK, STORY.reference)),
                     RewardDelivery(service, issuance=CardIssuance(CardChannel.MATERIAL_REVIEW, TEA_ITEM))):
        with pytest.raises(ValueError, match="disabled"):
            delivery.grant(player, {"item11_0000101": 1, RED_ITEM: 1})
        assert player == original
    del tables["skill"][MATERIAL_REWARDS[RED].skills[1]]
    with patch(ROLL) as roll, pytest.raises(ValueError, match="invalid inheritance material skill"):
        RewardDelivery(service, issuance=REVIEW).grant(player, {RED_ITEM: 1})
    roll.assert_not_called()
    assert player == original


def test_material_review_parcel_requires_admin_and_keeps_scope_through_claim(setup):
    service, player, _ = setup
    inbox = SocialInboxServices(service)
    payload = dict(issuance_id="material-review", created_time=1, rewards={RED_ITEM: 1})
    with pytest.raises(ValueError, match="requires an administrator"):
        inbox.stage_parcel(player, source=dict(ISSUER, kind="gameplay"), card_issuance=REVIEW, **payload)
    with pytest.raises(ValueError, match="disabled"):
        inbox.stage_parcel(player, source=ISSUER, **payload)
    with patch(ROLL) as roll:
        parcel = inbox.stage_parcel(player, source=ISSUER, card_issuance=REVIEW, **payload)
        assert inbox.stage_parcel(player, source=ISSUER, card_issuance=REVIEW, **payload) == parcel
        assert CARD_ISSUANCE not in inbox.parcels(player, {"start": 0, "end": -1})["parcels"][parcel]
        roll.assert_not_called()
    request = {"responses": {parcel: "accept"}}
    with patch(ROLL, side_effect=lambda candidates: candidates[0]) as roll:
        inbox.resolve(player, request)
        assert player["characters"]["1"][CARD_ISSUANCE] == REVIEW.record()
        snapshot = deepcopy(player)
        assert inbox.stage_parcel(player, source=ISSUER, card_issuance=REVIEW, **payload) == parcel
        inbox.resolve(player, request)
        assert player == snapshot and roll.call_count == 3


def test_material_story_overflow_replays_without_a_second_card(setup):
    service, player, _ = setup
    service._possession_limits = lambda state: {"character": {"result": len(state["characters"])}}
    args = dict(issuance_id="story-material", authority="story", reference=STORY.reference,
                created_time=1, card_issuance=STORY)
    for _ in range(2):
        assert grant_or_parcel(service, player, {RED_ITEM: 1}, **args) == {RED_ITEM: 1}
    assert player["characters"] == {} and len(player["socialInbox"]["pending"]) == 1


def test_reviewed_material_cannot_be_added_to_a_deck(setup):
    service, player, tables = setup
    RewardDelivery(service, issuance=REVIEW).grant(player, {RED_ITEM: 1})
    player["characters"]["2"] = service._new_character(TARGET, tables["character"][TARGET], skills={})
    value = decks.initialize(player, {}, {}, {})
    value["avatar"]["id"] = 2
    value["quest"]["0"]["ids"]["0"] = 2
    assert decks.validate(value, player, {})["quest"]["0"]["ids"] == {"0": 2.0}
    value["quest"]["0"]["ids"]["1"] = 1
    with pytest.raises(ValueError, match="inheritance material cannot join a deck"):
        decks.validate(value, player, {})


@pytest.mark.parametrize("slot,grade", (("0", 2), ("1", 4), ("2", 6)))
def test_reviewed_material_inherits_only_into_the_unlocked_corresponding_slot(setup, slot, grade):
    service, player, tables = setup
    RewardDelivery(service, issuance=REVIEW).grant(player, {RED_ITEM: 1})
    donor = player["characters"]["1"]
    skill = donor["skills"][slot]["id"]
    player["characters"]["2"] = dict(service._new_character(TARGET, tables["character"][TARGET], skills={
        slot: CharacterSkillPolicy.record(REGULAR_SKILL, grade)
    }), grade=grade - 1)
    inheritance = CharacterInheritance(service)
    params = dict(destCharacterId=2, destSkillSlot=int(slot), srcCharacterId=1,
                  srcSkillSlot=int(slot), potionId="empty")
    bad_skill = dict(donor["skills"][slot], id=REGULAR_SKILL)
    cases = (("unlearned", {}, {}),
             ("cross slot", {"destSkillSlot": (int(slot) + 1) % 3}, {}),
             ("wrong skill", {}, {"skills": {**donor["skills"], slot: bad_skill}}),
             ("wrong source", {}, {CARD_ISSUANCE: CardIssuance().record()}))
    for name, changes, bad_donor in cases:
        attempt = deepcopy(player)
        if name != "unlearned":
            attempt["characters"]["2"]["grade"] = grade
        attempt["characters"]["1"].update(bad_donor)
        before = deepcopy(attempt)
        with patch("app.business.character_inheritance.randbelow") as roll, pytest.raises(ValueError):
            inheritance.inherit(attempt, dict(params, **changes))
        roll.assert_not_called()
        assert attempt == before
    player["characters"]["2"]["grade"] = grade
    with patch("app.business.character_inheritance.randbelow", return_value=64):
        result = inheritance.inherit(player, params)
    assert result["isSucceed"] and result["removeCharacterId"] == "1"
    assert player["characters"]["2"]["skills"][slot] == CharacterSkillPolicy.record(skill, grade)
    assert player["resources"]["gold"]["amount"] == 100000


@pytest.mark.skipif(not os.environ.get("ONI_AUDIT_TABLE_DIR"), reason="requires the original PC tables")
def test_material_rewards_match_original_quest_country_and_skill_tables():
    root = Path(os.environ["ONI_AUDIT_TABLE_DIR"])
    archive = json.loads(ARCHIVE.read_bytes())
    tables = read_tables(root, archive)
    materials = material_catalog(archive, tables)
    policy = CharacterSkillPolicy(service_for(dict(tables, **{"skillMessage.json": tables["skillMessage"]})).catalog)

    def table(name):
        return json.loads((root / (name + ".json")).read_bytes())[name]

    countries = table("reward99_country")
    for card, entry in MATERIAL_REWARDS.items():
        quest_name = "_".join(entry.story_rewards[0].split("_")[:3])
        section = table(quest_name)["1_1_1"]
        rewards = table(quest_name + "_reward")
        assert (section["firstClearReward"], section["clearReward"]) == entry.story_rewards
        for reward in entry.story_rewards:
            country_row = rewards[reward]["itemId1"].removesuffix("_random")
            assert entry.item_id in countries[country_row].values()
            slots = policy.donor_preset(tables["character"][card], CardIssuance(CardChannel.STORY, reward))
            assert {slot: set(ids) for slot, ids in slots.items()} == dict.fromkeys(("g2", "g4", "g6"), set(entry.skills))
        assert set(materials[card]["candidates"]) == set(entry.skills)
