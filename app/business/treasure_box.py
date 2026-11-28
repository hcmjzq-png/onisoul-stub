"""Owned original type-9 treasure encounters and transactional one-shot issuance."""
from __future__ import annotations

from copy import deepcopy
from random import Random
from secrets import token_hex
from typing import Any

from app.business.card_issuance import CardChannel, CardIssuance
from app.business.player_services import integer
from app.business.reward_delivery import grant_or_parcel
from app.business.story_rewards import StoryRewards, SKILL_EXP, digest

KEY = "randomQuest"
POLICY = "random-quest-stage1-v1"


class RandomRewards(StoryRewards):
    """Reuse pure reward/skill rules, without writing any story issuance ledger."""
    def __init__(self, service: Any, data: Any) -> None:
        super().__init__(service)
        self.data = data

    def source(self, source_id: str) -> dict:
        return self.data.reward(source_id)

    def grant(self, player: dict, source: str, issuance: str, seed: str, now: int) -> dict:
        chosen = self.select(source, seed, player["entity"]["country"])
        skill = chosen["reward"].get(SKILL_EXP, 0)
        if skill:
            chosen["skillGrowth"] = self.grow_skills(player, skill)
            chosen["skillOverflow"] = skill if not chosen["skillGrowth"] else 0
        rewards = {k: v for k, v in chosen["reward"].items() if k != SKILL_EXP}
        overflow = grant_or_parcel(self.service, player, rewards, issuance_id=issuance,
            authority=POLICY, reference=source, created_time=now,
            card_issuance=CardIssuance(CardChannel.STORY, source)) if rewards else {}
        return dict(reward=chosen["reward"], toInbox=overflow, sourceDigest=chosen["sourceDigest"],
                    components=chosen["components"], skillGrowth=chosen.get("skillGrowth", {}),
                    skillOverflow=chosen.get("skillOverflow", 0))


def box_key(actor: str, treasure_id: int) -> tuple[str, str]:
    return "random-quest-treasure-v1", f"{actor}:{treasure_id}"


class TreasureBox:
    def __init__(self, service: Any, data: Any) -> None:
        self.rewards = RandomRewards(service, data)

    def create(self, player: dict, run: dict, event: list) -> dict:
        saved = player[KEY]
        number = integer(saved.get("nextTreasureId", 1), 1)
        saved["nextTreasureId"] = integer(number + 1, 1)
        box = dict(treasureId=number, owner=player["entity"]["playerId"], runId=run["runId"],
                   step=run["step"], payload=deepcopy(event), seed=token_hex(16), status="pending",
                   sourceVersion=run["sourceVersion"], poolDigest=digest(self.rewards.source(event[3])))
        run.update(status="pending_treasure", treasure=box)
        return box

    @staticmethod
    def wire(player: dict, box: dict) -> dict:
        event = box["payload"]
        return dict(treasureId=float(box["treasureId"]), rewardId=event[3], keyItemId=event[5],
                    keyItemCount=float(event[6]), haveCount=float(player.get("items", {}).get(event[5], 0)))

    def open(self, player: dict, params: dict, receipt: dict | None, now: int) -> tuple[dict, dict]:
        treasure_id = integer(params.get("treasureId"), 1)
        use = params.get("useItem")
        if not isinstance(use, dict) or any(type(v) not in (int, float) or isinstance(v, bool) for v in use.values()):
            raise ValueError("useItem must be an item quantity map")
        use = {k: integer(v, 1) for k, v in use.items()}
        if receipt:
            if receipt["useItem"] != use:
                raise ValueError("treasure already consumed using a different method")
            return deepcopy(receipt["response"]), receipt
        saved = player.get(KEY, {})
        run = saved.get("runs", {}).get(str(saved.get("currentQuest", 1)), {})
        box = run.get("treasure", {})
        if (run.get("status") != "pending_treasure" or box.get("treasureId") != treasure_id
                or box.get("owner") != player["entity"]["playerId"] or box.get("runId") != run.get("runId")
                or box.get("step") != run.get("step") or box.get("status") != "pending"):
            raise ValueError("no owned pending treasure; refresh random quest progress")
        event = box["payload"]
        if box["sourceVersion"] != self.rewards.data.version or box["poolDigest"] != digest(self.rewards.source(event[3])):
            raise ValueError("treasure content changed; restore the pinned original source")
        expected = {event[5]: integer(event[6], 1)}
        if use and use != expected:
            raise ValueError("treasure key type or quantity does not match original source")
        if use:
            owned = integer(player.get("items", {}).get(event[5], 0))
            if owned < event[6]:
                raise ValueError("not enough treasure keys; retry without a key or acquire the required key")
            player["items"][event[5]] = owned - event[6]
        opened = bool(use) or Random(box["seed"] + ":open").randrange(100) < integer(event[4], 0, 100)
        chosen = self.rewards.grant(player, event[3], f"random-treasure:{box['owner']}:{treasure_id}",
                                    box["seed"], now) if opened else dict(reward={}, toInbox={})
        run = player[KEY]["runs"][str(run["quest"])]  # delivery can replace the player dict
        run.update(status="in_progress")
        run.pop("treasure")
        response = dict(open=opened, reward={k: float(v) for k, v in chosen["reward"].items()},
                        item={self.rewards.table(k[:6])[k]["parameterId"]: float(v) for k, v in use.items()},
                        toInbox={k: float(v) for k, v in chosen["toInbox"].items()})
        receipt = dict(owner=box["owner"], runId=box["runId"], step=box["step"],
                       source=event[3], useItem=use, response=deepcopy(response),
                       sourceDigest=box["poolDigest"], createdAt=now)
        return response, receipt
