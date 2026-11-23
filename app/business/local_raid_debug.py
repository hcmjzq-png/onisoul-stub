"""Reversible local raid preparation for the native debug wrapper."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from functools import cached_property
from importlib.util import find_spec
from time import time

from app import environment, state
from app.business import response_shapes
from app.business.action_points import RECOVER_INTERVAL


API = "debug/debugCreateRaidBossWork"
NAMESPACE = "local_raid_debug_v1"
RAIDS = "localRaidV1"
POINTS = "raidBossPoint"
PURPLE = "purple"


def points(player: dict) -> dict:
    return player["actionPoints"]["battlePoint"]


def snapshot(player: dict) -> dict:
    return deepcopy({
        "ledger": player.get(RAIDS), "bp": points(player), "score": player.get(POINTS),
        "purple": player["souls"].get(PURPLE),
        "tactics": {code: row["amount"] for code, row in player["tactics"].items()},
    })


def restore_field(box: dict, key: str, value: int | None) -> None:
    if value is None:
        box.pop(key, None)
    else:
        box[key] = value


def enabled() -> bool:
    return (environment.identity().get("environment") == "local-test"
            and find_spec("app.business.raid_battles") is not None)


class RaidScenario:
    def __init__(self, raid, boss: str, soul_item: str) -> None:
        self.raid = raid
        self.boss = boss
        self.soul_item = soul_item
        self.state = state
        self.recover_interval = RECOVER_INTERVAL

    @cached_property
    def definition(self) -> dict:
        return self.raid.definition("raidBoss", self.boss)

    def encounter(self, player: dict) -> dict:
        return player.get(RAIDS, {}).get("encounters", {}).get(self.boss, {})

    def spawn(self, player: dict) -> None:
        ledger = self.raid.ledger(player)
        ledger.get("encounters", {}).pop(self.boss, None)
        self.raid.entries(player, {})

    def prepare(self, player_id: str) -> None:
        key = (NAMESPACE, player_id)
        with self.state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            previous = unit.records[key] or {}
            if previous.get("active"):
                return
            player = unit.players[player_id]
            self.raid.formation(player)
            before = snapshot(player)
            bp = points(player)
            if bp["maxPoint"] < self.definition["costBp"]:
                raise ValueError("角色的恶鬼点上限不足以出战。")
            bp.update(point=max(bp["point"], bp["maxPoint"]), confirmTime=0.0)
            self.spawn(player)
            unit.records[key] = {"_revision": previous.get("_revision", 0), "active": True,
                                 "original": before, "prepared": snapshot(player)}

    def settlements(self, player: dict, prepared: dict) -> list[dict]:
        """Follow the original raid index chain and verify which changes belong to this run."""
        actual = player.get(RAIDS) or {}
        expected = deepcopy(prepared["ledger"])
        encounter = expected["encounters"][self.boss]
        results = []
        while receipt := actual.get("receipts", {}).get(str(encounter["index"])):
            key = str(encounter["index"])
            feed = receipt["feed"]
            defender = feed["information"]["defender"]
            if feed["log"]["defenderId"] != self.boss or defender["initHp"] != encounter["hp"]:
                break
            results.append(feed)
            encounter.update(hp=defender["hp"], index=self.raid.advance_index(expected))
            expected["receipts"][key] = receipt
            if len(expected["receipts"]) > 16:
                del expected["receipts"][min(expected["receipts"], key=int)]
        if actual != expected:
            raise ValueError("这只恶鬼已被其他操作更改，暂时无法安全恢复。")
        return results

    def restore(self, player_id: str, *, original: bool = False) -> None:
        key = (NAMESPACE, player_id)
        with self.state.atomic(player_ids=(player_id,), shared_keys=(key,)) as unit:
            record = unit.records[key]
            if not record or not record.get("active"):
                raise ValueError("当前角色没有可恢复的测试场景。")
            player = unit.players[player_id]
            prepared = record["prepared"]
            feeds = self.settlements(player, prepared)
            used = Counter()
            score_gain = purple_gain = 0
            for feed in feeds:
                used.update(feed["information"]["battle"]["usedTactics"]["attacker"].values())
                score_gain += feed["result"].get("point", 0)
                purple_gain += feed["result"]["payment"].get(self.soul_item, 0)
            bp = points(player)
            start_bp = prepared["bp"]["point"]
            spent_bp = max(0, start_bp - self.definition["costBp"] * len(feeds))
            elapsed_recovery = max(0, (int(time()) - int(feeds[0]["log"]["time"]))
                                   // self.recover_interval) if feeds else 0
            ceiling = min(start_bp, spent_bp + elapsed_recovery)
            if (bp["maxPoint"] != prepared["bp"]["maxPoint"] or not spent_bp <= bp["point"] <= ceiling
                    or (player.get(POINTS) or 0) != (prepared["score"] or 0) + score_gain
                    or (player["souls"].get(PURPLE) or 0) != (prepared["purple"] or 0) + purple_gain
                    or any(player["tactics"].get(code, {}).get("amount") != prepared["tactics"][code] - count
                           for code, count in used.items())):
                raise ValueError("恶鬼点、奖励或已消耗的战技发生了其他变化，已保留当前存档。")

            baseline = record["original"] if original else prepared
            next_index = player[RAIDS]["nextIndex"]
            player[RAIDS] = deepcopy(baseline["ledger"]) or {"receipts": {}}
            player[RAIDS]["nextIndex"] = next_index
            player["actionPoints"]["battlePoint"] = deepcopy(baseline["bp"])
            restore_field(player, POINTS, baseline["score"])
            restore_field(player["souls"], PURPLE, baseline["purple"])
            for code in used:
                player["tactics"][code]["amount"] = baseline["tactics"][code]

            if original:
                # Keep the high-water index so delayed requests cannot hit a future encounter.
                unit.records[key] = {"_revision": record["_revision"], "active": False}
            else:
                self.spawn(player)
                record["prepared"] = snapshot(player)
                if feeds:
                    record["previous"] = self.result(feeds[-1])

    def result(self, feed: dict) -> dict:
        damage = feed["result"]["record"]["totalDamage"]["value"]
        return {"damage": damage, "spent": self.definition["costBp"],
                "won": feed["log"]["winner"] == "attacker"}

    def request(self, params: dict, session: dict | None) -> dict:
        service = self.raid.service
        player_id = service._player_id(session)
        if not enabled() or not player_id:
            return service._failure(API, "需要登录已启用恶鬼玩法的本地测试服。")
        options = params.get("options")
        if (params.get("monsterId") != self.boss or not isinstance(options, dict)
                or options.keys() != {"rescue"} or options["rescue"] is not False):
            return service._failure(API, "请选择本地可用的入门恶鬼，并关闭救援。")
        try:
            self.prepare(player_id)
        except ValueError as exc:
            return service._failure(API, str(exc))
        return response_shapes.success(API)


def register(registry, gameplay) -> None:
    if enabled():
        from app.business.raid_battles import PURPLE_SOUL, STARTER, RaidBattles

        scenario = RaidScenario(RaidBattles(gameplay), STARTER, PURPLE_SOUL)
        registry.register(API, gameplay._guard(API, scenario.request))
