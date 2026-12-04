from contextlib import contextmanager
from copy import deepcopy
import os
from types import SimpleNamespace

import pytest

from app import environment, state
from app.business.local_compat import local_gigantic as giant, local_paid_booster as paid, local_quest_debug as quest
from app.business.action_points import ACTION_POINT_KEYS
from app.business.gameplay import GameplayService
from app.business.local_compat.local_player_tools import API, TEST_CREDIT_TARGET, register
from app.business.production_inventory import RESOURCES, SOULS
from app.business.registry import Registry
from tools.local_player_panel import card_choice, named_results, skill_cards, skill_targets


@pytest.fixture
def local_tools(monkeypatch):
    player = {"entity": {"created": True}, "resources": {key: {"amount": 10, "maxAmount": 50}
               for key in (*RESOURCES.values(), "credit")}, "actionPoints": {
                   key: {"point": 1, "maxPoint": 30, "confirmTime": 111} for key in ACTION_POINT_KEYS},
               "souls": {"purple": 101}, "characters": {"1": {"baseId": "unrelated"}},
               quest.PATROL_STATE: {"areas": {"1_1": {"complete": True}}}}
    player["resources"]["credit"]["maxAmount"] = -1
    player["resources"]["gold"]["amount"] = 60
    records = {}
    tables = {"defines": {"soul_limit": {"value": 100}, "gigantic_chain_expire_time": {"value": 120}},
              "booster_packs": {paid.PACK: {"creditSingleA": 25, "creditSingleB": 35}, paid.CLASSIC_PACK: {}},
              "giganticRaidBoss": {giant.BOSS: {"minHp": 100, "phase": 5, "firstCost": [10]}}}

    @contextmanager
    def atomic(*, player_ids=(), shared_keys=()):
        assert not set(player_ids) - {"local"}
        work = SimpleNamespace(players={pid: deepcopy(player) for pid in player_ids},
                               records={key: deepcopy(records.get(key)) for key in shared_keys})
        yield work
        if "local" in work.players:
            player.clear()
            player.update(work.players["local"])
        records.update(work.records)

    monkeypatch.setattr(state, "atomic", atomic)
    monkeypatch.setattr(environment, "identity", lambda: {"environment": "local-test"})
    monkeypatch.setattr(paid.LocalPaidBooster, "classic_pool", lambda self: ("original-pool",))
    monkeypatch.setattr(quest, "enabled", lambda: True)
    game = GameplayService(catalog=SimpleNamespace(load=tables.__getitem__))
    registry = Registry()
    register(registry, game, None)

    def request(action, *, session=True, **extra):
        status, body = registry.dispatch(API, {"action": action, **extra}, {"playerId": "local"} if session else None)
        assert status == 200
        return body

    return request, player, records, game


def test_refill_caps_all_colors_and_points_without_taking_owned_balances(local_tools):
    request, player, _, _ = local_tools
    nonce = "a" * 32
    body = request("refill", requestId=nonce)
    assert body["succeeded"] and body["requestId"] == nonce and "补给已到账" in body["message"]
    assert {key: row["amount"] for key, row in player["resources"].items()} == {
        "gold": 60, "wood": 50, "food": 50, "iron": 50, "credit": TEST_CREDIT_TARGET}
    assert player["souls"] == {**dict.fromkeys(SOULS.values(), 100), "purple": 101}
    assert all(row == {"point": 30, "maxPoint": 30, "confirmTime": 0.0} for row in player["actionPoints"].values())
    before = deepcopy(player)
    assert request("refill")["succeeded"]
    assert player == before


def test_debug_shortcuts_require_local_profile_own_session_and_explicit_confirmation(local_tools, monkeypatch):
    request, player, records, game = local_tools
    before = deepcopy(player)
    for action, extra in (("refill", {"session": False}), ("refill", {"playerId": "someone-else"}),
                          ("storyReset", {"confirmed": "true"}), ("giantRestart", {}), ("raidRestart", {}),
                          ([], {}), ("unknown", {})):
        body = request(action, requestId="a" * 32, **extra)
        assert not body["succeeded"] and body["requestId"] == "a" * 32
    monkeypatch.setattr(environment, "identity", lambda: {"environment": "production"})
    registry = Registry()
    register(registry, game, None)
    assert API not in registry.known()
    assert not request("refill")["succeeded"]
    assert player == before and records == {}


def test_classic_switch_keeps_old_grants_and_replays_and_starts_at_first_price(local_tools):
    request, player, records, _ = local_tools
    key = paid.NAMESPACE, "local"
    player[paid.STEPS] = {"single": 1, "gift": 0}
    player[paid.OPERATIONS] = {"old": {"status": "paid", "cost": 25}}
    records[key] = {"_revision": 5, "active": True, "classic": False, "operations": ["old"]}
    assert request("packStatus")["price"] == 35
    assert request("classicOpen")["succeeded"]
    assert request("packStatus")["packName"] == "经典卡包「天下布武‧壹」"
    assert request("packStatus")["price"] == 25
    assert records[key]["operations"] == [] and player[paid.OPERATIONS]["old"]["status"] == "paid"
    player[paid.STEPS]["single"] = 1
    assert request("classicOpen")["succeeded"] and request("packStatus")["price"] == 35
    assert request("classicClose")["succeeded"] and not request("packStatus")["packName"]
    assert player["characters"]["1"]["baseId"] == "unrelated"


def test_giant_restart_retires_old_actions_and_story_reset_has_undo_record(local_tools):
    request, player, records, _ = local_tools
    assert request("giantOpen")["succeeded"]
    key = giant.NAMESPACE, "local"
    records[key]["operations"]["earlier-click"] = {"status": "applied", "signature": "old"}
    records[giant.GLOBAL].update(phase=3, chain=4, participants=["local"])
    assert request("giantRestart", confirmed=True)["succeeded"]
    current = records[giant.GLOBAL]
    assert (current["phase"], current["chain"], current["participants"]) == (1, 0, [])
    assert records[key]["operations"]["earlier-click"]["status"] == "undone"
    current["owner"] = "other"
    assert not request("giantRestart", confirmed=True)["succeeded"]
    assert request("storyOpen")["succeeded"] and player[quest.DEBUG_FRONT] == {"chapter": 2, "area": 10}
    assert request("storyReset", confirmed=True)["succeeded"]
    assert quest.PATROL_STATE not in player and quest.DEBUG_FRONT not in player
    assert any(row.get("api") == "debug/resetQuest" and row.get("active") for row in records.values() if row)


def test_chinese_search_ranks_matches_and_preserves_same_name_choices():
    names = {"a": "信長", "b": "織田信長", "c": "織田信長", "d": "d"}
    assert list(named_results(names, "信長").values()) == ["a", "b", "c"]
    assert list(named_results({"a": "智略上昇"}, "智略").values()) == ["a"]
    assert named_results(names, "沒有這個人") == {}
    if os.name == "nt":
        assert list(named_results(names, "织田信长").values()) == ["b", "c"]
        assert list(named_results({"a": "天下佈武"}, "天下布武").values()) == ["a"]


def test_skill_only_match_can_use_known_slot_or_equip_on_explicit_card():
    skill, associated = next(iter(skill_cards().items()))
    base, grade = next(iter(associated.items()))
    card_service = SimpleNamespace(blueprint=lambda *args: {})
    card = card_choice(card_service, base, skill)
    assert card["status"] == {"grade": grade}
    assert card["skills"][str(grade // 2)] == {"id": skill, "learning": grade}
    assert card_choice(card_service, "test-card", skill)["skills"]["1"]["learning"] == 2
    choices, known = skill_targets({base: "已知武将", "chara1_00001_01": "测试武将"}, skill)
    assert known and choices == {"已知武将": base}
    choices, known = skill_targets({"chara1_00001_01": "测试武将"}, "unlinked-skill")
    assert not known and choices == {"测试武将": "chara1_00001_01"}
