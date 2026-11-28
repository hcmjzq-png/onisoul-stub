"""Ordinary trophies with explicit tier identity and durable rewards.

Evidence and local compatibility decisions: H deep-review.json / README.md.
The original request identifies a category, NOT a tier or operation nonce.
tierId/operationId/inventoryStatus are compatible-client extensions. Only categories with authoritative gameplay counters are exposed.
"""
from __future__ import annotations

import copy
from functools import partial
import time
from typing import Any

from app.business import response_shapes
from app.business.player_services import PlayerServices, integer
from app.business.reward_delivery import RewardDelivery, grant_or_parcel
from app.business.rpc_identity import operation_id
from app.business.card_issuance import CardChannel, CardIssuance
from app.business.story_completion_facts import story_quest_clear_times
from app.business.trophy_rewards import inventory_status


class AccountProgressTrophies(PlayerServices):
    CATEGORY = "playerLevel"
    FIRST = "playerLevel_001"
    CATEGORIES = ("playerLevel", "totalWin", "raidBossKill", "errantryTimes", "onikujiTimes")
    SOURCES = {"totalWin": ("localVsV1", "won"),
               "raidBossKill": ("localRaidV1", "records", "totalWin"),
               "errantryTimes": ("counters", "errantryTimes"),
               "onikujiTimes": ("ordinaryLotteryV1", "drawCount")}
    FACT_SOURCES = {"storyQuestClearTimes": story_quest_clear_times}
    UNAVAILABLE = {
        "entryTurfWarTimes": "normal turf-war enrollment/count production is not implemented",
        "entryStrategyTimes": "normal strategy enrollment/count production is not implemented",
        "randomQuestClearTimes": "original trophy setting has zero active tiers",
        "maxCastleGrade": "original trophy setting and native category list do not enable this category",
    }

    def register(self, registry: Any, *, apis: frozenset[str] | None = None) -> None:
        for api, action in {
            "trophy/getTrophyProgress": self.progress,
            "trophy/completeTrophy": self.claim,
            "trophy/messageWindowTrophy": self.acknowledge,
        }.items():
            if apis is None or api in apis:
                registry.register(api, self.service._guard(api, partial(self.call, api, action)))

    def call(self, api: str, action: Any, params: dict, session: dict | None) -> dict:
        player_id = self.service._player_id(session)
        if not player_id:
            return self.service._failure(api, "authentication required")
        player, dirty = self.service._load(player_id)
        staged = copy.deepcopy(player)
        try:
            if params.get("access") != "mypage":
                raise ValueError("no stub response: only mypage trophy access is supported")
            if not staged["entity"].get("created"):
                raise ValueError("player must be created")
            payload = action(staged, params)
        except ValueError as exc:
            return self.service._failure(api, str(exc))
        if dirty or staged != player:
            self.service._save(staged, player_id)
        return response_shapes.success(api, copy.deepcopy(payload))

    def ledger(self, player: dict) -> dict:
        stored = player.get("accountProgress", {})
        if (not isinstance(stored, dict) or not isinstance(stored.get("trophyClaims", {}), dict)
                or type(stored.get("levelTrophyNoticeSeen", False)) is not bool
                or not isinstance(stored.get("trophyNoticesV1", {}), dict)
                or any(not isinstance(key, str) or value is not True
                       for key, value in stored.get("trophyNoticesV1", {}).items())
                or not isinstance(stored.get("trophyOperationsV1", {}), dict)):
            raise ValueError("no stub response: invalid trophy ledger; migration required")
        # Existing stub saves predate trophy awards. An absent ledger starts empty;
        # imported original-server histories must be migrated before using this code.
        return stored

    def rules(self, category: str = CATEGORY) -> list[dict]:
        if category not in (*self.CATEGORIES, *self.FACT_SOURCES):
            raise ValueError("no stub response: trophy gameplay counter is not available")
        setting = self.table("trophy_setting").get(category)
        if not isinstance(setting, dict) or setting.get("access") != "mypage":
            raise ValueError("no stub response: invalid ordinary trophy setting row")
        maximum = integer(setting.get("maxLevel"), 2, 100)
        table = self.table("mypage_trophy")
        rows = []
        previous = 0
        for index in range(1, maximum + 1):
            key = f"{category}_{index:03}"
            row = table.get(key)
            if not isinstance(row, dict) or row.get("id") != key or row.get("category") != category:
                raise ValueError(f"no stub response: invalid trophy row reference {key}")
            threshold = integer(row.get("clearAmount"), 1)
            if threshold <= previous:
                raise ValueError("no stub response: non-increasing trophy thresholds")
            previous = threshold
            rows.append(row)
        return rows

    def completed(self, player: dict, rows: list[dict]) -> int:
        claims = self.ledger(player).get("trophyClaims", {})
        category = rows[0]["category"]
        keys = [key for key in claims if isinstance(key, str) and key.startswith(category + "_")]
        expected = {row["id"] for row in rows[:len(keys)]}
        if (set(keys) != expected or any(not isinstance(claims[key], dict)
                or not isinstance(claims[key].get("rewards"), dict) or not claims[key]["rewards"] for key in keys)):
            raise ValueError("no stub response: non-contiguous trophy ledger; migration required")
        return len(keys)

    def score(self, player: dict, category: str) -> int:
        if category in self.FACT_SOURCES:
            return self.FACT_SOURCES[category](player)
        path = ("entity", "level") if category == self.CATEGORY else self.SOURCES[category]
        value = player
        for key in path:
            if not isinstance(value, dict):
                raise ValueError("no stub response: invalid authoritative trophy counter")
            value = value.get(key, {} if key != path[-1] else 0)
        return integer(value, 0)

    def progress(self, player: dict, params: dict) -> dict:
        result = {}
        settings = self.table("trophy_setting")
        for category in (*self.CATEGORIES, *self.FACT_SOURCES):
            if category not in settings:
                continue
            rows = self.rules(category)
            count = self.completed(player, rows)
            qualified = count < len(rows) and self.score(player, category) >= integer(rows[count]["clearAmount"], 1)
            # bundle: TrophyWindow.cs:90-96 compares window with the tier's
            # ordinal, not a boolean. Confirmation is independent of rewards.
            stored = self.ledger(player)
            seen = count < len(rows) and (stored.get("trophyNoticesV1", {}).get(rows[count]["id"])
                or rows[count]["id"] == self.FIRST and stored.get("levelTrophyNoticeSeen", False))
            window = count + 1 if qualified and not seen else 0
            result[category] = {"level": float(min(count + 1, len(rows))),
                "status": "lock" if count == len(rows) else ("complete" if qualified else "accept"),
                "window": float(window)}
        return result

    def require_category(self, params: dict) -> str:
        category = params.get("category")
        if category not in (*self.CATEGORIES, *self.FACT_SOURCES):
            if isinstance(category, str) and category in self.UNAVAILABLE:
                raise ValueError("no stub response: " + self.UNAVAILABLE[category])
            raise ValueError("no stub response: trophy gameplay counter is not available")
        return category

    def acknowledge(self, player: dict, params: dict) -> dict:
        category = self.require_category(params)
        rows = self.rules(category)
        stored = self.ledger(player)
        count = self.completed(player, rows)
        # Native PC sends only category. tierId is an optional compatibility
        # extension: bind delayed/repeated confirmations to their original tier.
        tier = params.get("tierId", rows[min(count, len(rows) - 1)]["id"])
        index = next((i for i, row in enumerate(rows) if row["id"] == tier), None)
        if index is None:
            raise ValueError("invalid trophy notification tier")
        if stored.get("trophyNoticesV1", {}).get(tier) or tier == self.FIRST and stored.get("levelTrophyNoticeSeen", False):
            return {}
        if index > count or index == count and self.score(player, category) < integer(rows[index]["clearAmount"], 1):
            raise ValueError("no stub response: no supported trophy notification to acknowledge")
        # A claimed tier is already quiet; delayed acknowledgement is a no-op.
        if index < count:
            return {}
        player.setdefault("accountProgress", {}).setdefault("trophyNoticesV1", {})[tier] = True
        if tier == self.FIRST:
            player["accountProgress"]["levelTrophyNoticeSeen"] = True
        return {}

    def reward(self, rule: dict) -> dict[str, int]:
        code = rule.get("clearReward")
        row = self.table("reward06_trophy").get(code)
        if not isinstance(row, dict) or row.get("id") != code:
            raise ValueError("no stub response: trophy reward row reference is missing")
        amounts, groups = {}, set()
        for index in range(1, 11):
            item = row.get(f"itemId{index}")
            if item in (None, "", "none"):
                continue
            group = row.get(f"group{index}")
            if group == "none":
                group = f"fixed_slot_{index}"
            low, high = row.get(f"count{index}min"), row.get(f"count{index}max")
            if (not isinstance(group, str) or group in ("", "none") or group in groups
                    or integer(row.get(f"ratio{index}min"), 1) != row.get(f"ratio{index}max") or low != high):
                raise ValueError("no stub response: non-fixed trophy reward selection")
            groups.add(group)
            amounts[item] = integer(amounts.get(item, 0) + integer(low, 1), 1)
        return RewardDelivery(self.service).validate(amounts)

    def result(self, player: dict, response: dict) -> dict:
        return {**copy.deepcopy(response), "progress": self.progress(player, {}),
            "inventoryStatus": inventory_status(player)}

    def claim(self, player: dict, params: dict) -> dict:
        category = self.require_category(params)
        op = operation_id(params.get("operationId"))
        tier = params.get("tierId")
        if not isinstance(tier, str):
            raise ValueError("需要新版客户端成就档位，请刷新客户端。")
        stored = self.ledger(player)
        receipts = stored.get("trophyOperationsV1", {})
        intent = {"category": category, "tierId": tier}
        if op in receipts:
            receipt = receipts[op]
            if not isinstance(receipt, dict) or receipt.get("intent") != intent or not isinstance(receipt.get("response"), dict):
                raise ValueError("成就操作编号冲突，领取意图已改变。")
            return self.result(player, receipt["response"])
        rows = self.rules(category)
        count = self.completed(player, rows)
        if count == len(rows) or tier != rows[count]["id"]:
            raise ValueError("成就已领取或档位已改变，请刷新进度。")
        rule = rows[count]
        if self.score(player, category) < integer(rule["clearAmount"], 1):
            raise ValueError("trophy gameplay requirement not met")
        amounts = self.reward(rule)
        cards, equips = set(player.get("characters", {})), set(player.get("equips", {}))
        to_inbox = grant_or_parcel(self.service, player, amounts, issuance_id="trophy:" + tier,
            authority="trophy", reference=tier, created_time=time.time(),
            card_issuance=CardIssuance(CardChannel.EVENT, "trophy:" + tier))
        stored = player.setdefault("accountProgress", {})  # grant replaces its draft.
        stored.setdefault("trophyClaims", {})[tier] = {"rewards": copy.deepcopy(amounts)}
        stored.setdefault("trophyNoticesV1", {})[tier] = True
        if category == self.CATEGORY:
            stored["levelTrophyNoticeSeen"] = True
        response = {"rewards": {item: float(qty) for item, qty in amounts.items()},
            "characters": {key: {} for key in player.get("characters", {}).keys() - cards},
            "equips": {key: {} for key in player.get("equips", {}).keys() - equips}, "toInBox": to_inbox}
        stored.setdefault("trophyOperationsV1", {})[op] = {"intent": intent, "response": copy.deepcopy(response)}
        return self.result(player, response)
