"""Quest-produced raids; wire fields from QuestScriptCommand.onEventRaidBoss.

The source supplies step bounds, minimum ratio and candidate weights. The
linear probability ramp with a forced maximum and frozen search while a target
exists are explicit server policies; no original server algorithm was shipped.
Called inside the quest step transaction, before its stable operation receipt.
"""
from __future__ import annotations

from random import SystemRandom

from app.business.player_services import integer


class RaidEncounters:
    def __init__(self, raids, *, rng=None):
        self.raids = raids
        self.rng = rng if rng is not None else SystemRandom()

    def advance(self, player: dict, quest: int, chapter: int) -> dict | None:
        raid = self.raids
        index = raid.definition("quest_1_index", f"{quest}_{chapter}")
        pool_id = index.get("raidBossEncountId")
        if pool_id in (None, "", "none") or raid.active(player):
            return None
        pool = raid.definition("raidBossEncount", pool_id)
        minimum, maximum = integer(pool["stepMin"], 1), integer(pool["stepMax"], 1)
        ratio = integer(pool["encountRatioMin"], 0, 100)
        ids, weights = pool["ids"], pool["ratio"]
        if minimum > maximum or not isinstance(ids, list) or not ids or len(ids) != len(weights):
            raise ValueError("invalid raid encounter pool")
        weights = [integer(value, 0) for value in weights]
        total = sum(weights)
        if not total:
            raise ValueError("empty raid encounter weights")
        for boss in ids:
            raid.definition("raidBoss", boss)
        search = raid.ledger(player).setdefault("search", {})
        steps = integer(search.get(pool_id, 0), 0) + 1
        search[pool_id] = steps
        if steps < minimum:
            return None
        chance = ratio + (100 - ratio) * (steps - minimum) // max(1, maximum - minimum)
        if steps < maximum and self.rng.randrange(100) >= chance:
            return None
        roll = self.rng.randrange(total)
        for boss, weight in zip(ids, weights):
            roll -= weight
            if roll < 0:
                raid.spawn(player, boss)
                search[pool_id] = 0
                current = raid.active(player)[1]
                return dict(eventType=8.0, eventScript=raid.definition("raidBoss", boss)["script"],
                    encountInfo=dict(monsterId=boss, monsterLevel=current["level"],
                                     entry=dict(owner=player["entity"]["playerId"], index=current["index"])))
        raise ValueError("invalid raid encounter selection")
