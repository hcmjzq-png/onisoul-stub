"""Bounded, revision-checked read views; never hand a cached tree to a writer."""
from __future__ import annotations

import copy
import time
from collections import OrderedDict
from threading import RLock
from typing import Any, Callable

# Audited projections and map's narrowly copied conditional restoration path.
# A GET name alone is not proof of purity; callers must explicitly opt in.
READ_APIS = frozenset({
    "deck/getDecks", "deck/getDeckBonus", "deck/getCharacterStoreInfo",
    "deck/getProtectedCharacterIds", "deck/getProtectedEquipIds",
    "deck/getAvatarCharacters", "deck/getCharactersInStore",
    "common/getCharacters", "common/getSelectCharacters", "common/getEquips",
    "common/getTactics", "common/getEventStatuses", "common/getShopsale",
    # Audited HUD projection (prepared limits + read-only stamp date) and
    # identity-only projections. Actual migration/recovery still evicts in _save.
    "common/getPlayerParams", "common/getPlayerEntity", "common/getPlayerCogid",
    "politic/mission/getStatesFromAllMissions", "politic/mission/getMissionsInProgress",
    "politic/map/getMapData", "politic/building/getBuildCounts", "politic/building/getDrafts",
    "politic/mypage/getPlayerProfile", "politic/mypage/getLessonStates",
    "politic/mypage/getCharacterCollection",
    "politic/support_item/getPotions", "politic/shop/getShopItems",
    "politic/errantry/getStatus3", "quest/getQuestProgress", "quest/getChapterData",
    "quest/getQuestCompleteFlags", "quest/getQuestRewardOpenFlags",
})


def _immutable(*args: Any, **kwargs: Any) -> None:
    raise TypeError("read snapshot cannot be mutated")


class ReadDict(dict):
    __setitem__ = __delitem__ = clear = pop = popitem = setdefault = update = __ior__ = _immutable

    def __deepcopy__(self, memo: dict) -> dict:
        return {copy.deepcopy(k, memo): copy.deepcopy(v, memo) for k, v in self.items()}


class ReadList(list):
    __setitem__ = __delitem__ = append = clear = extend = insert = pop = remove = reverse = sort = __iadd__ = __imul__ = _immutable

    def __deepcopy__(self, memo: dict) -> list:
        return [copy.deepcopy(v, memo) for v in self]


def freeze(value: Any) -> Any:
    if isinstance(value, dict):
        return ReadDict((k, freeze(v)) for k, v in value.items())
    if isinstance(value, list):
        return ReadList(freeze(v) for v in value)
    return value


class ReadSnapshots:
    """Small scene-window LRU. Probe durable version on EVERY hit, including peers' writes."""
    def __init__(self, version: Callable[[str], Any] | None, *, maxsize: int = 8,
                 ttl: float = 3.0) -> None:
        self.version = version
        self.maxsize, self.ttl = maxsize, ttl
        self.entries: OrderedDict = OrderedDict()
        self.lock = RLock()

    def invalidate(self, pid: str) -> None:
        with self.lock:
            for key in tuple(self.entries):
                if key[0] == pid:
                    del self.entries[key]

    def read(self, pid: str, kind: str, loader: Callable, *, valid: Callable = lambda p: True,
             signature: Any = None) -> tuple[dict, bool]:
        # Injected stores without a reliable version probe retain the old path.
        if self.version is None:
            return loader()
        signature_fn = signature if callable(signature) else lambda: signature
        signature = signature_fn()
        version = self.version(pid)
        key = (pid, kind)
        now = time.monotonic()
        with self.lock:
            cached = self.entries.get(key)
            if cached and cached[:2] == (version, signature) and now < cached[2] and valid(cached[3]):
                self.entries.move_to_end(key)
                return cached[3], False
            self.entries.pop(key, None)
        player, dirty = loader()
        # Migrations/recovery are returned mutable and must use the existing save/CAS.
        # Probe/load races cannot publish a tree under another revision.
        if not dirty and version is not None and player.get("_revision", 0) == version[0]:
            view = freeze(player)
            with self.lock:
                self.entries[key] = (version, signature_fn(), now + self.ttl, view)
                self.entries.move_to_end(key)
                while len(self.entries) > self.maxsize:
                    self.entries.popitem(last=False)
            return view, False
        return player, dirty
