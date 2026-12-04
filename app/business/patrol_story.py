"""RETIRED preview adapter: removed from main registration; pending later cleanup.

Local PC patrol chapters: persistent steps, owned encounters and completion.

Wire fields are from QuestScriptCommand/QuestDataCache (bundle). The bounded
15-step schedule, no MP debit/rewards, and zero enemy attack are local flow
placeholders (待验证), not recovered original server rules.
"""
from __future__ import annotations

from copy import deepcopy
from functools import cached_property, partial
import json
from pathlib import Path
import re
from time import time

from app import paths
from app.business.player_services import PlayerServices, integer
from app.business.placeholders import make_handler
from app.business.raid_battles import RaidBattles
from app.business.raid_encounters import RaidEncounters


class PatrolStory(PlayerServices):
    KEY = "patrolStoryV1"  # server-internal save namespace

    @cached_property
    def raid_encounters(self):
        return RaidEncounters(RaidBattles(self.service))

    def register(self, registry):
        actions = {
            "quest/getQuestProgress": self.progress,
            "quest/getChapterData": self.chapter,
            "quest/getQuestCompleteFlags": self.flags,
            "quest/getQuestRewardOpenFlags": self.reward_flags,
            "quest/executeQuestEx": self.step,
            "quest/getQuestEncount": self.encounters,
            "quest/getQuestBossPunish": self.punish,
            "quest/checkCompleteQuestEx": self.complete,
            "battle/executeBattle": self.battle,
        }
        for api, action in actions.items():
            previous = registry._handlers.get(api, make_handler(api))
            handler = self.service._guard(api, partial(self.call, api, action))
            registry.register(api, self.route(api, handler, previous))

    @staticmethod
    def route(api, handler, previous):
        def dispatch(params, session):
            if api == "quest/getQuestCompleteFlags" and params.get("questType") != "story":
                return previous(params, session)
            if api == "battle/executeBattle":
                info = params.get("battleInformation", {})
                if (not isinstance(info, dict) or info.get("battleType") != "QUEST_BATTLE"
                        or not 2_000_001 <= info.get("encountId", 0) <= 2_000_020):
                    return previous(params, session)
            elif api in {"quest/getQuestProgress", "quest/getQuestCompleteFlags", "quest/getQuestEncount"}:
                base = previous(params, session)
                extra = handler(params, session)
                return {**base, **extra} if extra.get("succeeded", True) else extra
            elif params.get("questType") != "story" or params.get("questId") != 1:
                return previous(params, session)
            return handler(params, session)
        return dispatch

    @staticmethod
    def location(params):
        if params.get("questType") != "story" or params.get("questId") != 1:
            raise ValueError("patrol requires story quest 1")
        return integer(params.get("chapterId"), 1, 2), integer(params.get("areaId"), 1, 10)

    def ledger(self, player):
        return player.setdefault(self.KEY, {"version": 1, "areas": {}})

    def area(self, player, chapter, area):
        return self.ledger(player)["areas"].setdefault(f"{chapter}_{area}",
            {"step": 0, "complete": False, "receipts": {}, "battle": None})

    @staticmethod
    def encounter_id(chapter, area):
        return 2_000_000 + (chapter - 1) * 10 + area

    def progress(self, player, params):
        saved = self.ledger(player)
        position = saved.get("current", {"quest": 1, "chapter": 1, "area": 1, "step": 0})
        return {"story": {"last": dict(position), "current": dict(position)}}

    def chapter(self, player, params):
        chapter = integer(params.get("chapterId"), 1, 2)
        result = {"complete": 0.0, "clearCount": 0.0}
        for area in range(1, 11):
            saved = self.area(player, chapter, area)
            row = {"complete": float(saved["complete"]), "step": float(saved["step"]), "maxStep": 15.0}
            first = self.table("quest_1_0001")[f"{chapter}_{area}_1"]
            for slot in range(1, 5):
                if first.get(f"item{slot}") not in (None, "", "none"):
                    row[f"item{slot}"] = {"open": 0.0}
            result[f"area{area}"] = row
        result["complete"] = float(all(result[f"area{area}"]["complete"] for area in range(1, 11)))
        result["clearCount"] = result["complete"]
        return result

    def flags(self, player, params):
        saved = self.ledger(player)["areas"]
        return {"quest_1_0001": {f"chapter{c}": float(c <= 2 and all(
            saved.get(f"{c}_{a}", {}).get("complete", False) for a in range(1, 11))) for c in range(1, 6)}}

    @staticmethod
    def reward_flags(player, params):
        return {f"chapter{c}": False for c in range(1, 6)}

    @staticmethod
    def punish(player, params):
        return {}

    def response(self, player, chapter, area, saved):
        event = {"eventType": 0.0, "eventScript": "none"}
        if saved["step"] == 15 and not saved.get("battle"):
            event = {"eventType": 6.0, "eventScript": f"stq1_patrol{chapter:02}{area:02}_01",
                     "encountInfo": {"monsterId": f"q_boss_0001_{(chapter - 1) * 10 + area:02}",
                                     "encountId": float(self.encounter_id(chapter, area))}}
        return {"executeInfo": {"step": float(saved["step"]),
                                "missionPoint": float(player["actionPoints"]["missionPoint"]["point"]),
                                "now": float(int(time()))},
                "eventInfo": event, "rewardInfo": {}, "bonusInfo": {}}

    def step(self, player, params):
        chapter, area = self.location(params)
        expected = integer(params.get("expectedStep"), 0, 15)
        operation = params.get("operationId", "")
        if not isinstance(operation, str) or not re.fullmatch(r"[0-9a-f]{32}", operation):
            raise ValueError("stable operationId required")
        saved = self.area(player, chapter, area)
        if operation in saved["receipts"]:
            return deepcopy(saved["receipts"][operation])
        if expected != saved["step"]:
            raise ValueError("stale patrol step")
        advanced = saved["step"] < 15
        if saved["step"] < 15:
            saved["step"] += 1
        self.ledger(player)["current"] = {"quest": 1, "chapter": chapter, "area": area, "step": saved["step"]}
        result = self.response(player, chapter, area, saved)
        if advanced and result["eventInfo"]["eventType"] == 0:
            event = self.raid_encounters.advance(player, 1, chapter)
            if event:
                result["eventInfo"] = event
        saved["receipts"][operation] = deepcopy(result)
        return result

    def encounters(self, player, params):
        ledger = self.ledger(player)
        current = ledger.get("current")
        if current:
            saved = ledger["areas"].get(f"{current['chapter']}_{current['area']}", {})
            if saved.get("step") == 15 and not saved.get("battle"):
                return {"story": {"questId": "quest_1_0001", "chapter": float(current["chapter"]),
                                   "area": float(current["area"]), "step": 15.0}}
        return {}

    def battle(self, player, params):
        from tools.native_story_battle import NativeStoryBattle
        info = params["battleInformation"]
        if info.get("questType") != "story" or info.get("deckIndex") != {"attacker": 0, "defender": 0}:
            raise ValueError("patrol requires story deck zero")
        number = integer(info.get("encountId"), 2_000_001, 2_000_020) - 2_000_001
        chapter, area = number // 10 + 1, number % 10 + 1
        saved = self.area(player, chapter, area)
        if saved["step"] != 15:
            raise ValueError("no owned patrol encounter")
        if saved["battle"]:
            return deepcopy(saved["battle"])
        monster_id = f"q_boss_0001_{number + 1:02}"
        monster = self.table("monster_story_1")[monster_id]
        messages = {name: json.loads((Path(paths.TABLE_DIR) / (name + ".json")).read_text(encoding="utf-8"))["message"]
                    for name in ("monsterMessage", "item01Message")}
        resolver = NativeStoryBattle(self.service, messages)
        formation = [{"position": int(position), "characterId": str(value)}
                     for position, value in player["decks"]["quest"]["0"]["ids"].items() if value != "empty"]
        inputs = {"ownerId": player["entity"]["playerId"], "formation": formation,
                  "encounter": {"monsterId": monster_id, "monster": deepcopy(monster)}}
        bonus = self.table("commonEffect")["effect_00001_01"]
        faction = self.table("country_setting")[player["entity"]["country"]]["attribute"]
        moment = int(time())
        _, hp, feed = resolver.resolve_tutorial(player, inputs, faction, bonus,
                                                {"createdAt": moment, "combatSeed": f"patrol-{number}"})
        process = list(feed["process"].values())[:-1]
        total_damage = feed["information"]["attacker"]["totalDamage"]
        # Keep source HP. Repeat native attack rounds until defeated; absent
        # enemy attack/defence remains the documented local placeholder.
        turn = 0
        while hp > 0:
            turn += 1
            if turn > 2048 or total_damage <= 0:
                raise ValueError("patrol formation cannot damage this encounter")
            inputs["encounter"]["monster"]["maxHp"] = hp
            _, hp, following = resolver.resolve_tutorial(player, inputs, faction, bonus,
                {"createdAt": moment, "combatSeed": f"patrol-{number}-{turn}"})
            total_damage += following["information"]["attacker"]["totalDamage"]
            events = list(following["process"].values())
            begin = next(i for i, event in enumerate(events) if event["event"] == "beginTurn")
            for event in events[begin:-1]:
                if "turn" in event["value"]:
                    event["value"]["turn"] = turn
                process.append(event)
        process.append({"event": "endBattle", "value": {"winner": "attacker"}})
        feed["process"] = {str(i): event for i, event in enumerate(process)}
        feed["log"]["winner"] = "attacker"
        feed["information"]["defender"]["hp"] = hp
        feed["information"]["attacker"]["totalDamage"] = total_damage
        feed["result"]["record"]["totalDamage"]["value"] = total_damage
        saved["battle"] = deepcopy(feed)
        return feed

    def complete(self, player, params):
        chapter, area = self.location(params)
        saved = self.area(player, chapter, area)
        if saved["step"] != 15 or not saved.get("battle"):
            raise ValueError("patrol encounter must be won before completion")
        saved["complete"] = True
        return {"reward": {"area": {}, "chapter": {}, "quest": {}}}


def register(registry, gameplay) -> None:
    # The existing local PC patrol adapter is deliberately not a cloud story implementation.
    from app.business.local_compat.local_quest_debug import enabled
    if enabled():
        PatrolStory(gameplay).register(registry)
