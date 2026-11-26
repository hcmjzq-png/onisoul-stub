"""Only approved A/B/C components; no interpretation of D/none country groups."""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json

from app.business.player_services import PlayerServices
from app.business.reward_delivery import grant_or_parcel

FIXED = {"A": ("item01_0033001", 1), "B": ("item01_0054001", 1), "C": ("item11_0000101", 5000)}


def digest(value: dict) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class StoryRewards(PlayerServices):
    def components(self) -> tuple[dict, dict, str, str]:
        section = self.table("quest_1_0001").get("1_1_1", {})
        reward_id = section.get("firstClearReward")
        row = self.table("quest_1_0001_reward").get(reward_id)
        if not isinstance(row, dict):
            raise ValueError("story first-clear reward source not found")
        rewards, components = {}, {}
        for group, (item, amount) in FIXED.items():
            slots = [i for i in range(1, 11) if row.get(f"group{i}") == group]
            if len(slots) != 1:
                raise ValueError("story fixed reward group changed")
            slot = slots[0]
            if (row.get(f"itemId{slot}") != item or row.get(f"count{slot}min") != amount
                    or row.get(f"count{slot}max") != amount):
                raise ValueError("story fixed reward source changed")
            rewards[item] = amount
            components[group] = dict(issued=False, itemId=item, count=amount)
        components.update(D=dict(issued=False, reason="country random deferred"),
                          none=dict(issued=False, reason="special group deferred"))
        return rewards, components, reward_id, digest(dict(section=section, reward=row))

    def grant(self, player: dict, run: dict, now: int) -> dict:
        rewards, components, source_id, source_digest = self.components()
        run_id = run["runId"]
        issuance = "story-mvp:" + run_id
        before = set(player["characters"])
        balance = player["resources"]["gold"]["amount"]
        to_inbox = grant_or_parcel(self.service, player, rewards, issuance_id=issuance,
                                   authority="story-quest-mvp", reference=run_id, created_time=now)
        for group in FIXED:
            components[group]["issued"] = True
            components[group]["issuedId"] = issuance
        # grant_or_parcel replaces the player dict on direct delivery. Reacquire
        # ledger references in the caller, never mutate a detached run object.
        return dict(issuedId=issuance, runId=run_id, sourceId=source_id, sourceDigest=source_digest,
                    components=components, reward=deepcopy(rewards), toInbox=deepcopy(to_inbox),
                    characterIds=sorted(set(player["characters"]) - before),
                    goldDelta=player["resources"]["gold"]["amount"] - balance, createdAt=now,
                    originalFullRewardIssued=False)
