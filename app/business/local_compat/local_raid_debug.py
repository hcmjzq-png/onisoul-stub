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
RANK_KEY = ("raid_rankings_v1", "scores")


def points(player: dict) -> dict:
    return player["actionPoints"]["battlePoint"]


def snapshot(player: dict) -> dict:
    return deepcopy({
        "ledger": player.get(RAIDS), "bp": points(player), "score": player.get(POINTS),
        "purple": player["souls"].get(PURPLE),
        "tactics": {code: row["amount"] for code, row in player["tactics"].items()},
        "items": player.get("items", {}),
    })


def restore_field(box: dict, key: str, value: object) -> None:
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
        ledger = player.get(RAIDS, {})
        return ledger.get("encounters", {}).get(ledger.get("activeBoss", self.boss), {})

    def spawn(self, player: dict) -> None:
        ledger = self.raid.ledger(player)
        ledger.get("encounters", {}).pop(self.boss, None)
        if hasattr(self.raid, "spawn"):
            self.raid.spawn(player, self.boss)
        else:
            self.raid.entries(player, {})

    def prepare(self, player_id: str, *, rescue: bool = False) -> None:
        key = (NAMESPACE, player_id)
        with self.state.atomic(player_ids=(player_id,), shared_keys=(key, RANK_KEY)) as unit:
            previous = unit.records[key] or {}
            if previous.get("active"):
                if previous.get("boss", self.boss) != self.boss or previous.get("rescue", False) != rescue:
                    raise ValueError("请先恢复当前恶鬼测试场景，再生成其他目标。")
                return
            player = unit.players[player_id]
            self.raid.formation(player)
            before = snapshot(player)
            if hasattr(self.raid, "rollover"):
                self.raid.rollover(player)
            bp = points(player)
            if bp["maxPoint"] < self.definition["costBp"]:
                raise ValueError("角色的恶鬼点上限不足以出战。")
            bp.update(point=max(bp["point"], bp["maxPoint"]), confirmTime=0.0)
            self.spawn(player)
            if rescue:
                self.encounter(player)["rescue"] = True
            unit.records[key] = {"_revision": previous.get("_revision", 0), "active": True,
                                 "boss": self.boss, "rescue": rescue,
                                 "original": before, "prepared": snapshot(player),
                                 "ranking": deepcopy((unit.records[RANK_KEY] or {}).get("players", {}).get(player_id))}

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
            transition = receipt.get("transition")
            if transition:
                self.raid.advance_index(expected)
                encounter.clear()
                encounter.update(deepcopy(transition["encounter"]))
                if transition["defeated"] is not None:
                    expected["defeated"] = deepcopy(transition["defeated"])
                if "records" in transition:
                    expected["records"] = deepcopy(transition["records"])
                if transition.get("levels") is not None:
                    expected["levels"] = deepcopy(transition["levels"])
            else:
                encounter.update(hp=defender["hp"], index=self.raid.advance_index(expected))
            if hasattr(self.raid, "append_log"):
                self.raid.append_log(expected, self.raid.result_log(feed))
            for operation, intent in actual.get("operations", {}).items():
                if intent == [player["entity"]["playerId"], int(key), receipt["deckIndex"]]:
                    expected.setdefault("operations", {})[operation] = deepcopy(intent)
            expected["receipts"][key] = receipt
        if actual != expected:
            raise ValueError("这只恶鬼已被其他操作更改，暂时无法安全恢复。")
        return results

    def restore(self, player_id: str, *, original: bool = False) -> None:
        key = (NAMESPACE, player_id)
        with self.state.atomic(player_ids=(player_id,), shared_keys=(key, RANK_KEY)) as unit:
            record = unit.records[key]
            if not record or not record.get("active"):
                raise ValueError("当前角色没有可恢复的测试场景。")
            player = unit.players[player_id]
            scenario = self if record.get("boss", self.boss) == self.boss else RaidScenario(self.raid, record["boss"], self.soul_item)
            prepared = record["prepared"]
            feeds = scenario.settlements(player, prepared)
            ranks = unit.records[RANK_KEY]
            rank_row = (ranks or {}).get("players", {}).get(player_id)
            transitions = [next(r.get("transition", {}) for r in player[RAIDS].get("receipts", {}).values()
                                if r["feed"] == feed) for feed in feeds]
            expected_rank = next((r["rankingAfter"] for r in reversed(transitions) if "rankingAfter" in r), record.get("ranking"))
            if rank_row != expected_rank:
                raise ValueError("恶鬼积分排行发生其他变化，已保留当前存档。")
            used = Counter()
            score_gain = purple_gain = 0
            drops = Counter()
            for feed in feeds:
                used.update(feed["information"]["battle"]["usedTactics"]["attacker"].values())
                score_gain += feed["result"].get("point", 0)
                purple_gain += feed["result"]["payment"].get(self.soul_item, 0)
                drops.update({code: count for code, count in feed["result"]["payment"].items() if code != self.soul_item})
            if any(player.get("items", {}).get(code, 0) != prepared.get("items", {}).get(code, 0) + count for code, count in drops.items()):
                raise ValueError("恶鬼珍宝掉落物发生其他变化，已保留当前存档。")
            bp = points(player)
            start_bp = prepared["bp"]["point"]
            spent_bp = max(0, start_bp - scenario.definition["costBp"] * len(feeds))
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
            for code in drops:
                restore_field(player.setdefault("items", {}), code, baseline.get("items", {}).get(code))
            if ranks is not None:
                restore_field(ranks["players"], player_id, deepcopy(record.get("ranking")))

            if original:
                # Keep the high-water index so delayed requests cannot hit a future encounter.
                unit.records[key] = {"_revision": record["_revision"], "active": False}
            else:
                scenario.spawn(player)
                if record.get("rescue"):
                    scenario.encounter(player)["rescue"] = True
                record["prepared"] = snapshot(player)
                if feeds:
                    record["previous"] = scenario.result(feeds[-1])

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
        boss = params.get("monsterId")
        if (not isinstance(boss, str) or not isinstance(options, dict)
                or options.keys() != {"rescue"} or type(options["rescue"]) is not bool):
            return service._failure(API, "请选择有效恶鬼，并指定救援开关。")
        try:
            if boss != self.boss and (not hasattr(self.raid, "table") or boss not in self.raid.table("raidBoss")):
                raise ValueError("unknown raid boss")
            scenario = self if boss == self.boss else RaidScenario(self.raid, boss, self.soul_item)
            scenario.state = self.state
            scenario.prepare(player_id, rescue=options["rescue"])
        except ValueError as exc:
            return service._failure(API, str(exc))
        return response_shapes.success(API)


def register(registry, gameplay) -> None:
    if enabled():
        from app.business.raid_battles import PURPLE_SOUL, STARTER, RaidBattles

        scenario = RaidScenario(RaidBattles(gameplay), STARTER, PURPLE_SOUL)
        registry.register(API, gameplay._guard(API, scenario.request))
