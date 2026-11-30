"""Exact skill provenance in the existing jewel redemption transaction."""
from copy import deepcopy
import os
from unittest.mock import patch

import pytest

from app.business.card_issuance import CARD_ISSUANCE, CardChannel, CardIssuance
from app.business.character_skill_policy import AWAKENING_SLOTS, skill_policy
from app.business.character_unique_skills import load_config
from app.business.collection_card_sources import JEWEL_CARD_SOURCES, jewel_card_source
from app.business.collection_rewards import CLAIMS, REWARD_APIS
from app.business.social_inbox_services import SocialInboxServices
from app.tables import TableCatalog
from tests import test_collection_rewards as collection_tests
from tests.test_character_skill_generation import FIRST, fixture_tables

RAID = "series08_01016"
DREAM = "series08_05133"
KASHIMA = "series08_05087"
ROLL = "app.business.character_skill_policy.randbelow"


@pytest.fixture
def collection():
    harness = collection_tests.CollectionRewardTests()
    harness.setUp()
    try:
        tables = fixture_tables()
        harness.tables.update({name: rows for name, rows in tables.items() if name.startswith("skill")})
        harness.tables["character"].update(tables["character"])
        yield harness
    finally:
        harness.doCleanups()


def configure(harness, series, *, enabled=True):
    source = JEWEL_CARD_SOURCES[series]
    card, = source.card_ids
    number = series.removeprefix("series08_")
    item = f"item01_{card[7:12]}01"
    jewel = f"item08_{number}01"
    first, repeat = (f"reward04_01_{number}_{i}" for i in (1, 2))
    harness.tables["jewelSeries"][series] = dict(items=[jewel], needAmount=source.need_amount,
                                                  rewardFirst=first, reward=repeat)
    harness.tables["reward04_mypage"].update({first: collection_tests.reward(item),
                                              repeat: collection_tests.reward(item)})
    harness.tables["item01"][item] = dict(category="character", enable=enabled, parameterId=card)
    harness.tables["character"][card] = dict(harness.tables["character"][FIRST], id=card)
    harness.player["items"] = {jewel: source.need_amount * 2}
    policy = skill_policy(harness.game)
    slots = {}
    for slot, grade in AWAKENING_SLOTS.items():
        rule = policy.approved.get((source.issuance.channel, source.issuance.reference, card, f"g{grade}"))
        if rule:
            codes = [row["skill_id"] for row in rule["pool"]]
            # Exercise the real selection path with a portable executable fixture.
            template = harness.tables["skill"]["skill1_06163_01"]
            for code in codes:
                harness.tables["skill"].setdefault(code, dict(template, id=code))
            slots[slot] = codes[0]
    return item, card, jewel, slots


def assert_slots(player, expected):
    card = list(player["characters"].values())[-1]
    assert {slot: skill["learning"] for slot, skill in card["skills"].items()} == AWAKENING_SLOTS
    assert {slot: card["skills"][slot]["id"] for slot in expected} == expected
    return card


def test_raid_collection_first_repeat_and_operation_replay(collection):
    item, _, jewel, slots = configure(collection, RAID)
    assert slots == {"0": "skill1_03321_01"}
    with patch(ROLL, return_value=0):
        first = collection.claim(series=RAID)
        assert first["succeeded"] and first["reward"] == {item: 1}
        assert first["toInbox"] == {}
        assert assert_slots(collection.player, slots)[CARD_ISSUANCE] == JEWEL_CARD_SOURCES[RAID].issuance.record()
        second = collection.claim("intent-collection-0002", series=RAID)
    assert second["succeeded"] and len(collection.player["characters"]) == 2
    assert_slots(collection.player, slots)
    assert collection.player["items"][jewel] == 0
    assert collection.player[CLAIMS]["jewel"][RAID] == 2
    saved = deepcopy(collection.player)
    with patch(ROLL, side_effect=AssertionError("replayed skill roll")):
        assert collection.claim(series=RAID) == first
    assert collection.player == saved


def test_three_exact_slots_survive_full_inventory_and_inbox_retry(collection):
    item, _, jewel, slots = configure(collection, KASHIMA)
    # This is the original binding with a deliberately enabled test prize.
    assert slots == {"0": "skill1_15252_01", "1": "skill1_15254_01", "2": "skill1_15255_01"}
    collection.game._possession_limits = lambda _: {"character": {"result": 0}}
    with patch(ROLL, side_effect=AssertionError("rolled before inventory had space")):
        first = collection.claim(series=KASHIMA)
        assert first["succeeded"] and first["toInbox"] == {item: 1}
        assert collection.claim(series=KASHIMA) == first
    parcel_id, parcel = next(iter(collection.player["socialInbox"]["pending"].items()))
    assert not collection.player["characters"]
    assert collection.player["items"][jewel] == 5
    assert parcel[CARD_ISSUANCE] == JEWEL_CARD_SOURCES[KASHIMA].issuance.record()
    inbox = SocialInboxServices(collection.game)
    request = {"responses": {parcel_id: "accept"}}
    assert parcel_id in inbox.resolve(collection.player, request)["failed"]
    collection.game._possession_limits = lambda _: {"character": {"result": 1}}
    with patch(ROLL, return_value=0):
        assert not inbox.resolve(collection.player, request)["failed"]
    assert_slots(collection.player, slots)
    saved = deepcopy(collection.player)
    with patch(ROLL, side_effect=AssertionError("replayed inbox skill roll")):
        inbox.resolve(collection.player, request)
        assert collection.claim(series=KASHIMA) == first
    assert collection.player == saved


def test_disabled_dream_prize_spends_no_stock_and_enabled_first_only_is_scoped(collection):
    item, _, jewel, slots = configure(collection, DREAM, enabled=False)
    assert slots == {"0": "skill1_03910_01", "1": "skill1_09329_01"}
    saved = deepcopy(collection.player)
    with patch(ROLL, side_effect=AssertionError("disabled prize was rolled")):
        assert not collection.claim(series=DREAM)["succeeded"]
    assert collection.player == saved and collection.record is None
    collection.tables["item01"][item]["enable"] = True
    with patch(ROLL, return_value=0):
        assert collection.claim(series=DREAM)["succeeded"]
    assert assert_slots(collection.player, slots)[CARD_ISSUANCE] == JEWEL_CARD_SOURCES[DREAM].issuance.record()
    with patch(ROLL, side_effect=AssertionError("unproven repeat scope was rolled")):
        assert collection.claim("intent-collection-0002", series=DREAM)["succeeded"]
    reply = list(collection.player["characters"].values())[-1]
    assert reply[CARD_ISSUANCE]["channel"] == CardChannel.COLLECTION
    assert not {row["id"] for row in reply["skills"].values()} & skill_policy(collection.game).reserved_ids
    assert collection.player["items"][jewel] == 0


def test_forged_scope_other_series_and_ordinary_channels_use_generic_slots(collection):
    item, card, jewel, _ = configure(collection, RAID)
    source = JEWEL_CARD_SOURCES[RAID].issuance
    # Same prize row and stock in a different series cannot borrow its scope.
    alias = "series08_09999"
    collection.tables["jewelSeries"][alias] = collection.tables["jewelSeries"][RAID]
    with patch(ROLL, side_effect=AssertionError("untrusted source was rolled")):
        params = {"seriesId": alias, "operationId": "intent-collection-0001", CARD_ISSUANCE: source.record()}
        _, reply = collection.registry.dispatch(REWARD_APIS["jewel"], params, {"playerId": "local"})
        assert reply["succeeded"] and reply["reward"] == {item: 1}
        policy = skill_policy(collection.game)
        issued = [*collection.player["characters"].values()]
        for channel in (CardChannel.SOUL, CardChannel.LOCAL_SOUL, CardChannel.MISSION, CardChannel.STORY):
            issued.append(collection.game._new_character(card, collection.tables["character"][card],
                                                         issuance=CardIssuance(channel, source.reference)))
        assert all(row["id"] not in policy.reserved_ids for card in issued for row in card["skills"].values())
    assert collection.player["items"][jewel] == 5


@pytest.mark.skipif(not os.environ.get("ONI_AUDIT_TABLE_DIR"), reason="requires the original PC tables")
def test_installed_jewel_sources_match_reward_slots_and_existing_permissions():
    catalog = TableCatalog(os.environ["ONI_AUDIT_TABLE_DIR"])
    scopes = load_config()["catalog_sync"]["scopes"]
    items = catalog.load("item01")
    rewards = catalog.load("reward04_mypage")
    for series, binding in JEWEL_CARD_SOURCES.items():
        row = catalog.load("jewelSeries")[series]
        scope = scopes[binding.issuance.reference]
        assert scope["channel"] == binding.issuance.channel
        assert set(binding.card_ids) <= scope["cards"].keys()
        assert all(catalog.load("item08")[item]["enable"] for item in row["items"])
        for key in ("rewardFirst", "reward"):
            reward_id = row[key]
            prize = {code: items[code] for field, code in rewards[reward_id].items()
                     if field.startswith("itemId") and code in items}
            assert {item["parameterId"] for item in prize.values()} == set(binding.card_ids)
            allowed = key == "rewardFirst" or binding.repeat
            for code, item in prize.items():
                expected = binding.issuance if allowed and item["enable"] else None
                assert jewel_card_source(series, row, reward_id, {code: 1}, items) == expected
