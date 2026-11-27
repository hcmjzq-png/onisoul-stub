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

    def event(self, player: dict, boss: str, current: dict) -> dict:
        return dict(eventType=8.0, eventScript=self.raids.definition("raidBoss", boss)["script"],
            encountInfo=dict(monsterId=boss, monsterLevel=current["level"],
                             entry=dict(owner=player["entity"]["playerId"], index=current["index"])))

    def defer_notice(self, player: dict, event: dict | None) -> None:
        """Attach to the encounter itself: attacks change index, spawns replace it.

        Story calls this in its paid-step transaction, before any reward delivery
        can replace player. Other quest producers retain their existing policy.
        """
        if event is None:
            return
        active = self.raids.active(player)
        info = event.get("encountInfo", {})
        if (active and info.get("monsterId") == active[0]
                and info.get("entry") == dict(owner=player["entity"]["playerId"], index=active[1]["index"])):
            active[1]["storyNotice"] = dict(owner=info["entry"]["owner"], boss=active[0], status="pending")

    def notice(self, player: dict, story: dict, *, publish: bool) -> dict | None:
        """Project old hidden notices on demand; never edit historical responses.

        The published marker lives on this target too, preventing old paidSteps
        from queuing it twice. Deletion/new spawn naturally discards both states.
        """
        active = self.raids.active(player)
        if not active:
            return None
        boss, current = active
        owner = player["entity"]["playerId"]
        if self.raids.status(current, int(self.raids.clock())) != "alive":
            current.pop("storyNotice", None)
            return None
        notice = current.get("storyNotice")
        if notice and (notice.get("owner"), notice.get("boss")) != (owner, boss):
            current.pop("storyNotice")
            notice = None
        if notice is None and self.hidden_notice(story, owner, boss, current):
            notice = current["storyNotice"] = dict(owner=owner, boss=boss, status="pending")
        if not notice or notice.get("status") != "pending":
            return None
        event = self.event(player, boss, current)  # Always use the latest attack index.
        if publish:
            notice["status"] = "published"
        return event

    def hidden_notice(self, story: dict, owner: str, boss: str, current: dict) -> bool:
        """Match the saved spawn, not a previously ended target of the same boss."""
        spawned_at = current["limitDate"] - integer(self.raids.definition("raidBoss", boss)["limitTime"], 1)
        for run in story.get("runs", {}).values():
            for step in run.get("paidSteps", []):
                info = (step.get("raidEvent") or {}).get("encountInfo", {})
                entry = info.get("entry", {})
                response = story.get("operations", {}).get(step.get("operationId"), {}).get("response")
                try:
                    created_at = integer(step.get("createdAt"), 0)
                except ValueError:
                    continue
                if (info.get("monsterId") == boss and entry.get("owner") == owner
                        and info.get("monsterLevel") == current["level"]
                        and entry.get("index") is not None and entry["index"] <= current["index"]
                        and abs(created_at - spawned_at) <= 1 and response is not None
                        and response.get("eventInfo", {}).get("eventType") != 8):
                    return True
        return False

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
                return self.event(player, boss, current)
        raise ValueError("invalid raid encounter selection")
