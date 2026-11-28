"""Native daily mission protocol with explicit local goals and rewards.

Only committed normal gameplay produces progress. All targets, points, rewards
and the UTC+8 day boundary below are local policy, not historical server data.
"""
from __future__ import annotations

from copy import deepcopy
from functools import partial
import time

from app.business.card_issuance import CardChannel, CardIssuance
from app.business.item_delivery import ItemDelivery
from app.business.player_services import PlayerServices, integer

APIS = {"dailymission/getDailyMission": "page", "dailymission/getPoint": "points",
        "dailymission/getDailyMissionReward": "reward", "dailymission/exchangeDailyMissionItem": "exchange"}
KEY = "dailyMissionsV1"
GOALS = {"daily_mission_9": (1, 10), "daily_mission_21": (1, 10),
         "daily_mission_28": (1, 10), "daily_mission_41": (1, 10)}
REWARDS = (("item11_0000101", 100, 10), ("item11_0000201", 100, 20),
           ("item11_0000301", 100, 30), ("item11_0000401", 100, 40))
EXCHANGES = (("item07_0010001", 1, 10), ("item07_0010003", 1, 10))


def ledger(player: dict, now: float | None = None) -> dict:
    day = (int(time.time() if now is None else now) + 8 * 3600) // 86400
    saved = player.get(KEY)
    if saved is None:
        return dict(day=day, counts={}, rewardClaims=[], exchangeClaims=[], spent=0)
    if not isinstance(saved, dict) or type(saved.get("day")) is not int or saved["day"] > day:
        raise ValueError("invalid daily mission ledger")
    if saved["day"] < day:
        return dict(day=day, counts={}, rewardClaims=[], exchangeClaims=[], spent=0)
    if set(saved) != {"day", "counts", "rewardClaims", "exchangeClaims", "spent"}:
        raise ValueError("invalid daily mission ledger fields")
    counts = saved["counts"]
    if not isinstance(counts, dict) or counts.keys() - GOALS.keys():
        raise ValueError("invalid daily mission counters")
    for key, count in counts.items():
        integer(count, 0, GOALS[key][0])
    for field, rows in (("rewardClaims", REWARDS), ("exchangeClaims", EXCHANGES)):
        claims = saved[field]
        if not isinstance(claims, list) or any(type(v) is not int or not 0 <= v < len(rows) for v in claims) or len(set(claims)) != len(claims):
            raise ValueError("invalid daily mission claims")
    if integer(saved["spent"]) != sum(EXCHANGES[i][2] for i in saved["exchangeClaims"]):
        raise ValueError("invalid daily mission spending")
    if points(saved) < 0:
        raise ValueError("invalid daily mission balance")
    return deepcopy(saved)


def points(row: dict) -> int:
    return sum(score for key, (goal, score) in GOALS.items() if row["counts"].get(key, 0) >= goal) - row["spent"]


def record_progress(player: dict, mission: str, count: int = 1, *, now: float | None = None) -> None:
    count = integer(count, 1)
    row = ledger(player, now)
    row["counts"][mission] = min(GOALS[mission][0], row["counts"].get(mission, 0) + count)
    player[KEY] = row


class DailyMissions(PlayerServices):
    def register(self, registry):
        for api, action in APIS.items():
            registry.register(api, self.service._guard(api, partial(self.call, api, getattr(self, action))))

    @staticmethod
    def require_params(params, *, claim=False):
        if set(params) - ({"token", "rewardIndex"} if claim else {"token"}):
            raise ValueError("日常进度、日期和奖品由服务端决定。")

    def page(self, player, params):
        self.require_params(params)
        names = self.table("daily_mission")
        if not GOALS.keys() <= names.keys():
            raise ValueError("日常任务名称表不完整。")
        row = ledger(player)
        def rewards(rows, claims):
            return {str(i): {"itemId": code, "amount": amount, "point": cost, "state": i in claims}
                    for i, (code, amount, cost) in enumerate(rows)}
        # DailyMissionScene enumerates the outer map, then each section.
        return {"daily": {"point": points(row), "mission": {
            key: {"curCount": row["counts"].get(key, 0), "totalCount": goal, "getPoint": score}
            for key, (goal, score) in GOALS.items()},
            "reward": rewards(REWARDS, row["rewardClaims"]),
            "exchange": rewards(EXCHANGES, row["exchangeClaims"]), "item": {}}}

    def points(self, player, params):
        self.require_params(params)
        return {"Result": points(ledger(player))}

    def claim(self, player, params, *, exchange):
        self.require_params(params, claim=True)
        rows, field = (EXCHANGES, "exchangeClaims") if exchange else (REWARDS, "rewardClaims")
        index = integer(params.get("rewardIndex"), 0, len(rows) - 1)
        row = ledger(player)
        code, amount, required = rows[index]
        if index not in row[field]:
            if points(row) < required:
                raise ValueError("活跃点数不足。")
            # Caller stages the save; this shared delivery also rolls back its batch.
            issuance = CardIssuance(CardChannel.MISSION, f"daily:{field}:{index}")
            ItemDelivery(self.service, issuance=issuance).grant(player, {code: amount})
            row[field].append(index)
            if exchange:
                row["spent"] += required
            player[KEY] = row
        return {"Result": {str(index): points(row)} if exchange else index}

    def reward(self, player, params):
        return self.claim(player, params, exchange=False)

    def exchange(self, player, params):
        return self.claim(player, params, exchange=True)
