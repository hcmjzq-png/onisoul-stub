"""Exercise the registered expansion routes and their durable player state."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Barrier, Lock
from unittest.mock import patch
from urllib.parse import urlencode

import pytest

from app import auth, state
from app.business.gameplay import GameplayService
from app.business.item_delivery import InventoryFull, ItemDelivery
from app.business.storage_expansion import CHARACTER_API, EQUIP_API, STORE_API, TICKET_API, StorageExpansion
from app.main import build_registry
from app.protocol.envelope import parse_params
from app.tables import TableCatalog
from tests.test_card_growth_services import GrowthCatalog
from tools.gameplay_smoke import MemorySessions, MemoryState

DAY = 86400


class ExpansionCatalog(GrowthCatalog):
    offers = TableCatalog(Path(__file__).parent / "fixtures" / "storage_expansion")

    def load(self, name):
        if name in ("enlarge_character_limit", "enlarge_equip_limit"):
            return deepcopy(self.offers.load(name))
        return super().load(name)


class Game:
    def __init__(self):
        self.now = 1893456000
        self.states, self.sessions = MemoryState(), MemorySessions()
        self.reload()
        self.session, _ = self.service._issue_login("storage-expansion")
        self.pid = self.session["playerId"]
        assert self.service.create_player(dict(username="Storage test", countryId="country01",
                                              navigatorId="navi8000101", colorIndex="color1"),
                                          self.session)["succeeded"]
        player = self.saved()
        player["resources"]["credit"]["amount"] = 1500
        self.save(player)

    def reload(self, **overrides):
        deps = {"load_state": self.states.load, "save_state": self.states.save, **overrides}
        self.service = GameplayService(catalog=ExpansionCatalog(), session_store=self.sessions, **deps)
        with patch("app.main.GameplayService", return_value=self.service):
            self.registry = build_registry()

    def saved(self):
        return self.states.load(self.pid)

    def save(self, player):
        self.states.save(player, self.pid)

    def call(self, api, **params):
        return self.registry.dispatch(api, params, self.session)[1]


@pytest.fixture
def game(monkeypatch):
    result = Game()
    monkeypatch.setattr("app.business.storage_expansion.time.time", lambda: result.now)
    return result


@pytest.mark.parametrize(("api", "product", "kind", "days", "price", "bonus", "cap"), [
    (CHARACTER_API, "enlarge_0001", "character", 10, 108, 500, 900),
    (CHARACTER_API, "enlarge_0002", "character", 30, 268, 500, 900),
    (STORE_API, "enlarge_0004", "store", 30, 268, 1000, 1100),
    (EQUIP_API, "enlarge_0001", "equip", 10, 200, 500, 600),
    (EQUIP_API, "enlarge_0002", "equip", 30, 500, 500, 600),
])
def test_paid_storage_reloads_and_rejects_retry_after_expiry(game, api, product, kind, days, price, bonus, cap):
    op = "1" * 32
    params = parse_params(urlencode({"params": f'{{"enlargeId":"{product}","operationId":"{op}"}}'}).encode())
    reply = game.call(api, **params)
    assert reply["succeeded"]
    expiry = game.now + days * DAY
    if kind == "store":
        assert reply["extendSlot"] == bonus and reply["extendLimit"] == expiry
        assert reply["nextOpenLimit"] == 3600 and reply["characterCount"] == 0
        assert StorageExpansion(game.service).storage_capacity(reply["extendSlot"]) == cap
    else:
        assert reply["possessionLimits"][kind] == {
            "credit": bonus, "creditExpireAt": expiry, "result": cap, "base": cap - bonus,
        }
    if kind == "equip":
        assert reply["credit"]["amount"] == 1500 - price
    committed = game.saved()
    assert committed["resources"]["credit"]["amount"] == 1500 - price
    game.reload()
    game.session, _ = game.service._issue_login("storage-expansion")
    assert "already committed" in game.call(api, token=game.session["token"], **params)["message"]
    assert "already active" in game.call(api, **{**params, "operationId": "2" * 32})["message"]

    game.now = expiry
    if kind == "store":
        assert game.call("deck/getCharacterStoreInfo")["extendSlot"] == bonus
    else:
        assert game.call("common/getPlayerParams")["possessionLimits"][kind]["result"] == cap
    game.now += 1
    if kind == "store":
        assert game.call("deck/getCharacterStoreInfo")["extendSlot"] == 0
    else:
        assert game.call("deck/getDecks")["possessionLimits"][kind]["result"] == cap - bonus
    assert "already committed" in game.call(api, **params)["message"]
    assert game.saved()["resources"]["credit"]["amount"] == 1500 - price
    assert game.call(api, **{**params, "operationId": "2" * 32})["succeeded"]
    assert game.saved()["resources"]["credit"]["amount"] == 1500 - 2 * price


@pytest.mark.parametrize(("kind", "bonus", "days"), [
    ("character", 500, 10), ("store", 1000, 30), ("equip", 500, 10),
])
def test_ticket_grant_and_use_commits_once(game, kind, bonus, days):
    item = "storage_expand_" + kind
    player = game.saved()
    ItemDelivery(game.service).grant(player, {item: 2})
    game.save(player)
    request = {"itemId": item, "operationId": "a" * 32}
    reply = game.call(TICKET_API, **request)
    assert reply["succeeded"] and reply["itemId"] == item and reply["amount"] == 1
    expiry = game.now + days * DAY
    if kind == "store":
        assert (reply["extendSlot"], reply["extendLimit"]) == (bonus, expiry)
    else:
        limits = reply["possessionLimits"][kind]
        assert (limits["credit"], limits["creditExpireAt"]) == (bonus, expiry)
    game.now = expiry + 1
    assert "already committed" in game.call(TICKET_API, **request)["message"]
    assert "another request" in game.call(CHARACTER_API, enlargeId="enlarge_0001",
                                          operationId=request["operationId"])["message"]
    assert game.saved()["items"][item] == 1
    assert game.saved()["resources"]["credit"]["amount"] == 1500


def test_invalid_storage_requests_never_debit(game):
    player = game.saved()
    player["resources"]["credit"]["amount"] = 107
    game.save(player)
    before = game.saved()
    op = "b" * 32
    denied = [
        (CHARACTER_API, {"enlargeId": "enlarge_0001"}),  # no identity
        (CHARACTER_API, {"enlargeId": "enlarge_0001", "operationId": op}),  # low balance
        (CHARACTER_API, {"enlargeId": "enlarge_0004", "operationId": op}),  # wrong category
        (STORE_API, {"enlargeId": "enlarge_0003", "operationId": op}),  # disabled
        (TICKET_API, {"itemId": "storage_expand_equip", "operationId": op}),  # no ticket
        (TICKET_API, {"itemId": "item06_0000101", "operationId": op}),  # unknown ticket
        (TICKET_API, {"itemId": "storage_expand_store", "operationId": op, "quantity": 2}),
    ]
    for api, params in denied:
        assert game.call(api, **params)["succeeded"] is False
        assert game.registry.dispatch(api, params, None)[1]["succeeded"] is False
        assert game.saved() == before
    assert "errorReason" in game.call(CHARACTER_API, enlargeId="enlarge_0001", operationId=op)
    assert auth.denial_body(STORE_API, "invalid token")["errorReason"] == "invalid token"


def test_storage_oversized_offer_fails_before_charge(game):
    before = game.saved()
    load = game.service.catalog.load

    def oversized(name):
        rows = load(name)
        if name == "enlarge_character_limit":
            rows["enlarge_0004"]["enlarge"] = 1001
        return rows

    with patch.object(game.service.catalog, "load", side_effect=oversized):
        reply = game.call(STORE_API, enlargeId="enlarge_0004", operationId="b" * 32)
    assert reply["succeeded"] is False
    assert game.saved() == before


def test_storage_caps_legacy_metadata_and_preserves_cards(game):
    player = game.saved()
    card = player["characters"]["1"]
    player["characters"]["90"] = deepcopy(card)
    player["storedCharacters"] = {str(i): deepcopy(card) for i in range(2000, 2102)}
    player["characterStore"] = {"extendSlot": 50000, "extendLimit": game.now + 1}
    player["possessionExpansions"] = {"character": {"extendSlot": 50000, "extendLimit": game.now + 1}}
    game.save(player)
    assert game.call("deck/getDecks")["possessionLimits"]["character"]["result"] == 900
    assert game.call("deck/getCharacterStoreInfo")["extendSlot"] == 1000
    game.service._save(game.saved(), game.pid)
    clipped = game.saved()
    assert clipped["characterStore"]["extendSlot"] == 1000
    assert clipped["possessionExpansions"]["character"]["extendSlot"] == 500
    assert clipped["storedCharacters"] == player["storedCharacters"]

    game.now += 2
    readback = game.call("deck/getCharacterStoreInfo")
    assert readback["extendSlot"] == readback["extendLimit"] == 0
    assert readback["characterCount"] == 102
    transfer = "deck/transferStoreCharacters"
    assert "capacity" in game.call(transfer, toStoreIds=[90], toCharacterIds=[2000])["errorReason"]
    assert game.call(transfer, toStoreIds=[], toCharacterIds=[2000])["characterCount"] == 101
    assert sum(len(game.saved()[key]) for key in ("characters", "storedCharacters")) == 102 + len(player["characters"])


def test_incomplete_legacy_storage_expansion_reads_base_and_rejects_writes(game):
    player = game.saved()
    player["characterStore"] = {"extendSlot": 500}
    game.save(player)
    result = game.call("deck/getCharacterStoreInfo")
    assert result["succeeded"] and result["extendSlot"] == result["extendLimit"] == 0
    assert "incomplete" in game.call(STORE_API, enlargeId="enlarge_0004", operationId="1" * 32)["errorReason"]
    assert game.saved()["characterStore"] == {"extendSlot": 500}
    assert game.saved()["resources"]["credit"]["amount"] == 1500


def test_expired_equip_capacity_stops_grants_without_removing_owned_equips(game):
    player = game.saved()
    player["equips"] = {str(i): {} for i in range(1, 102)}
    player["possessionExpansions"] = {"equip": {"extendSlot": 500, "extendLimit": game.now - 1}}
    with pytest.raises(InventoryFull):
        ItemDelivery(game.service).instances(player, "equip", "equip_00000_01", 1)
    assert len(player["equips"]) == 101


@pytest.mark.parametrize(("api", "params", "cost"), [
    (CHARACTER_API, {"enlargeId": "enlarge_0001"}, 108),
    (TICKET_API, {"itemId": "storage_expand_character"}, 0),
])
def test_storage_same_intent_concurrency_and_save_failure(game, api, params, cost):
    player = game.saved()
    player["items"]["storage_expand_character"] = 2
    game.save(player)
    request = {**params, "operationId": "c" * 32}
    before = game.saved()
    with patch.object(game.service, "save_state", side_effect=RuntimeError("write failed")):
        status, reply = game.registry.dispatch(api, request, game.session)
        assert status == 500 and not reply["succeeded"]
    assert game.saved() == before
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: game.call(api, **request), range(2)))
    assert sum(reply["succeeded"] for reply in replies) == 1
    assert any("already committed" in reply.get("message", "") for reply in replies)
    committed = game.saved()
    assert committed["resources"]["credit"]["amount"] == 1500 - cost
    assert committed["items"]["storage_expand_character"] == (1 if api == TICKET_API else 2)
    assert len(committed["cardGrowthOperations"]) == 1


def test_storage_paid_and_ticket_race_across_service_instances(game):
    player = game.saved()
    item = "storage_expand_character"
    player["items"][item] = 1
    game.save(player)
    barrier, lock = Barrier(2), Lock()

    def load(pid):
        snapshot = game.states.load(pid)
        barrier.wait(timeout=5)
        return snapshot

    def save(candidate, pid):
        with lock:
            revision = game.states.load(pid).get("_revision", 0)
            if candidate.get("_revision", 0) != revision:
                raise state.StateConflictError("competing instance committed")
            game.states.save({**candidate, "_revision": revision + 1}, pid)

    game.reload(load_state=load, save_state=save)
    paid = game.registry
    game.reload(load_state=load, save_state=save)
    ticket = game.registry
    requests = [
        (CHARACTER_API, {"enlargeId": "enlarge_0001", "operationId": "d" * 32}),
        (TICKET_API, {"itemId": item, "operationId": "e" * 32}),
    ]
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(registry.dispatch, api, params, game.session)
                   for registry, (api, params) in zip((paid, ticket), requests, strict=True)]
        results = [future.result()[1] for future in futures]
    assert sum(reply["succeeded"] for reply in results) == 1
    loser = 0 if not results[0]["succeeded"] else 1
    assert "concurrently" in results[loser]["message"]
    committed = game.saved()
    assert committed["resources"]["credit"]["amount"] == (1500 if loser == 0 else 1392)
    assert committed["items"][item] == (0 if loser == 0 else 1)
    game.reload()
    for index, (api, params) in enumerate(requests):
        expected = "already active" if index == loser else "already committed"
        assert expected in game.call(api, **params)["message"]
    assert game.saved() == committed
