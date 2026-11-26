"""Bounded original-table interpreter; all random rules are versioned local policy."""
from __future__ import annotations

from copy import deepcopy
from random import Random

from app.business.adventure_obstacle_services import displayed_cost, section_at
from app.business.player_services import PlayerServices, integer
from app.business.story_rewards import digest


class StoryPolicy(PlayerServices):
    def layout(self, chapter: int, area: int) -> dict:
        index = self.table("quest_1_index").get(f"1_{chapter}", {})
        if not index.get("enable") or not index.get("clientEnable") or area > index.get("areaCount", 0):
            raise ValueError("story area is disabled")
        total = integer(index.get(f"areaStep{area}"), 1)
        rows = self.table("quest_1_0001")
        counts, sections = [], []
        for step in range(total):
            section, _ = section_at(rows, chapter, area, step)
            source = rows[f"{chapter}_{area}_{section}"]
            if not sections or sections[-1] != source:
                sections.append(source)
                counts.append(integer(source.get("stepCount"), -1))
            if displayed_cost(rows, chapter, area, section) <= 0:
                raise ValueError("unknown story cost")
        if sum(1 if n == -1 else n for n in counts) != total or counts[-1] != -1:
            raise ValueError("story steps do not match original sections")
        terminal = [e for _, e in self.candidates(sections[-1]) if e[1] == 7]
        if len(terminal) != 1:
            raise ValueError("story requires one original terminal Boss")
        return dict(steps=total, sections=deepcopy(sections), sourceDigest=digest(dict(index=index, sections=sections)))

    @staticmethod
    def candidates(source: dict) -> list[tuple[int, list]]:
        result = []
        for slot in range(1, 16):
            event = source.get(f"event{slot}", [0])
            if not isinstance(event, list) or not event:
                raise ValueError("invalid story event")
            if integer(event[0]) > 0:
                if len(event) != 7 or integer(event[1], 1, 10) not in {1, 2, 3, 4, 6, 7, 9, 10}:
                    raise ValueError("unsupported original story event")
                result.append((slot, event))
        if not result:
            raise ValueError("empty story event source")
        return result

    def choose(self, source: dict, seed: str, step: int) -> dict:
        choices = self.candidates(source)
        rng = Random(f"{seed}:event:{step}")
        weight = rng.randrange(sum(e[0] for _, e in choices))
        for slot, event in choices:
            weight -= event[0]  # ratio > 100 is a WEIGHT, never a percentage.
            if weight < 0:
                return dict(slot=slot, source=deepcopy(event), sourceDigest=digest(source))
        raise AssertionError("weighted event selection")

    def rewards(self, event: dict, seed: str, step: int) -> dict:
        source = event["source"]
        row = self.table("quest_1_0001_reward").get(source[3])
        if not isinstance(row, dict):
            raise ValueError("story event reward reference missing")
        groups = {}
        for slot in range(1, 11):
            group = row.get(f"group{slot}")
            if group in (None, ""):
                continue
            item = row[f"itemId{slot}"]
            if group in {"none", "D"} or item.startswith(("_", "country")):
                raise ValueError("country/special story reward deferred")
            groups.setdefault(group, []).append(slot)
        rng, rewards = Random(f"{seed}:reward:{step}"), {}
        for candidates in groups.values():
            weights = [integer(row[f"ratio{i}min"], 1) for i in candidates]
            ticket = rng.randrange(sum(weights))
            for slot, weight in zip(candidates, weights):
                ticket -= weight
                if ticket < 0:
                    amount = rng.randint(integer(row[f"count{slot}min"], 1),
                                         integer(row[f"count{slot}max"], 1))
                    item = row[f"itemId{slot}"]
                    rewards[item] = rewards.get(item, 0) + amount
                    break
        if not rewards:
            raise ValueError("empty story reward source")
        event.update(rewardSourceId=source[3], rewardSourceDigest=digest(row))
        return rewards
