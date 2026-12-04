"""Local PC debug actions backed by the same save as the normal client routes."""
from __future__ import annotations

from copy import deepcopy
from functools import partial
import re

from app import environment, state
from app.business import decks
from app.business.local_compat import local_quest_debug
from app.business import response_shapes
from app.business.card_growth_services import CardGrowthServices
from app.business.city_services import CityServices
from app.business.player_services import integer
from app.business.progression import ProgressionServices
from app.business.shop_availability import remember_shop_unlocks
from app.business.local_compat.local_migration import CLEAR as CLEAR_MIGRATION, LocalMigration
from app.business.local_compat.local_navigator import NEAR as NAVIGATOR_NEAR, LocalNavigator
from app.business.local_compat.local_paid_booster import RESET as RESET_CREDIT_STEP, LocalPaidBooster

NAMESPACE = "local_state_debug_v1"
ADD_EXP = "debug/debugAddBuildingExp"
GRADE = "debug/debugGradeUpBuildings"
CLEAR = "debug/clearBuildings"
LEVEL = "debug/debugIncreasePlayerLevel"
DELETE_CHARACTERS = "debug/debugDeleteAllCharacter"
DELETE_EQUIPS = "debug/debugDeleteAllEquip"
RESET_QUEST = "debug/resetQuest"
COMPLETE_QUEST = "debug/forceCompleteQuest"
ENCOUNTER = "debug/debugCreateQuestEncount"
FRIEND = "debug/forceFeedbackFriendOffer"
COLLECTION = "debug/addCollections"
COLLECTION_APIS = {"artifact": "politic/mypage/getArtifactSeries", "jewel": "politic/mypage/getJewelSeries"}
COLLECTION_STATE = "localCollectionDebugV1"
QUEST_APIS = frozenset({RESET_QUEST, COMPLETE_QUEST, ENCOUNTER})
APIS = frozenset({ADD_EXP, GRADE, CLEAR, LEVEL, DELETE_CHARACTERS, DELETE_EQUIPS, FRIEND,
                  COLLECTION, CLEAR_MIGRATION, NAVIGATOR_NEAR, RESET_CREDIT_STEP}) | QUEST_APIS


def enabled(api: str) -> bool:
    return (api in APIS and environment.identity().get("environment") == "local-test"
            and (api not in QUEST_APIS or local_quest_debug.enabled()))


def slot(row: dict, key: str) -> list:
    return [True, deepcopy(row[key])] if key in row else [False, None]


def differences(before: dict, after: dict, prefix: tuple[str, ...] = ()):
    for key in sorted(before.keys() | after.keys()):
        if before.get(key) == after.get(key) and (key in before) == (key in after):
            continue
        left, right = before.get(key), after.get(key)
        path = (*prefix, key)
        if isinstance(left, dict) and isinstance(right, dict):
            yield from differences(left, right, path)
        else:
            yield {"path": list(path), "before": slot(before, key), "after": slot(after, key)}


def apply_inverse(row: dict, changes: list[dict]) -> None:
    for change in changes:
        *parents, key = change["path"]
        parent = row
        for part in parents:
            parent = parent.get(part)
            if not isinstance(parent, dict):
                raise ValueError("操作涉及的存档已改变，已保留当前存档和回退记录。")
        if slot(parent, key) != change["after"]:
            raise ValueError("操作涉及的存档已改变，已保留当前存档和回退记录。")
        present, value = change["before"]
        if present:
            parent[key] = deepcopy(value)
        else:
            parent.pop(key)


def discard_empty_patrol(player: dict) -> None:
    # Normal progress/chapter reads lazily fill these defaults after reset.
    key = local_quest_debug.PATROL_STATE
    ledger = player.get(key)
    if (isinstance(ledger, dict) and set(ledger) == {"version", "areas"} and ledger["version"] == 1
            and isinstance(ledger["areas"], dict)
            and all(area == {"step": 0, "complete": False, "receipts": {}, "battle": None}
                    for area in ledger["areas"].values())):
        player.pop(key)


class LocalStateDebug(CityServices):
    def __init__(self, gameplay, social):
        super().__init__(gameplay)
        self.social = social
        self.actions = {
            ADD_EXP: self.building_exp, GRADE: self.grade_buildings, CLEAR: self.clear_buildings,
            LEVEL: self.increase_level, DELETE_CHARACTERS: partial(self.delete_cards, kind="characters"),
            DELETE_EQUIPS: partial(self.delete_cards, kind="equips"),
            RESET_QUEST: self.reset_quest, COMPLETE_QUEST: self.complete_quest, ENCOUNTER: self.encounter,
            COLLECTION: self.add_collection,
            CLEAR_MIGRATION: LocalMigration.clear,
            NAVIGATOR_NEAR: LocalNavigator(gameplay).near,
            RESET_CREDIT_STEP: LocalPaidBooster.reset,
        }

    def arguments(self, api: str, player_id: str, params: dict) -> dict:
        if api == ADD_EXP:
            return {"buildingExp": integer(params.get("buildingExp"), 1)}
        if api == COMPLETE_QUEST:
            if params.get("questType") != "story":
                raise ValueError("当前只支持领内巡检。")
            return {"questId": integer(params.get("questId"), 1, 1)}
        if api == ENCOUNTER:
            info = params.get("info")
            if (params.get("playerId") != player_id or params.get("questType") != "story"
                    or not isinstance(info, dict) or info.get("debug", {}) != {}):
                raise ValueError("请选择当前角色的巡检首领。自定义首领属性待接入。")
            monster = info.get("monsterId")
            match = re.fullmatch(r"q_boss_0001_(0[1-9]|1[0-9]|20)", monster) if isinstance(monster, str) else None
            if not match or monster not in self.table("monster_story_1"):
                raise ValueError("请选择巡检第一或第二章的首领。")
            return {"monster": monster, "number": int(match[1])}
        if api == FRIEND:
            target = self.social.target_id({"friendPlayerId": params.get("sendPlayerId")})
            reply = params.get("reply")
            if params.get("receivePlayerId") != player_id or target == player_id or reply not in ("ok", "excuse"):
                raise ValueError("请选择当前角色收到的好友申请及处理方式。")
            return {"target": target, "reply": reply}
        if api == COLLECTION:
            kind, series, ids = params.get("type"), params.get("seriesId"), params.get("ids")
            if not isinstance(kind, str) or kind not in COLLECTION_APIS or not isinstance(series, str):
                raise ValueError("请选择宝玉或名物系列。")
            items = self.collection_table(kind).get(series, {}).get("items")
            if not items or not isinstance(ids, dict) or not ids:
                raise ValueError("请选择原表中存在的收藏和数量。")
            positions = {str(index): item for index, item in enumerate(items, 1) if self.collection_item(item)}
            if not ids.keys() <= positions.keys():
                raise ValueError("收藏件编号不属于这个系列。")
            return {"type": kind, "series": series,
                    "items": {positions[index]: integer(amount, 1) for index, amount in ids.items()}}
        return {}

    def request(self, api: str, params: dict, session: dict | None) -> dict:
        player_id = self.service._player_id(session)
        if not player_id or not enabled(api):
            return self.service._failure(api, "需要登录已启用此功能的本地测试服。")
        try:
            args = self.arguments(api, player_id, params)
            result = self.apply(api, player_id, args)
        except (ValueError, state.StateConflictError) as exc:
            return self.service._failure(api, str(exc))
        return response_shapes.success(api, result)

    def apply(self, api: str, player_id: str, args: dict) -> dict:
        key = (NAMESPACE, player_id)
        target = args.get("target")
        players = (player_id, target) if target else (player_id,)
        with state.atomic(player_ids=players, shared_keys=(key,)) as unit:
            record = unit.records[key] or {}
            if record.get("active"):
                if record["api"] == api and record["args"] == args:
                    return record["result"]
                raise ValueError("请先回退或保留当前操作，再执行下一项。")
            before = deepcopy(unit.players)
            player = unit.players[player_id]
            if not player.get("entity", {}).get("created"):
                raise ValueError("请先创建本地角色。")
            if target:
                result, summary = self.friend_reply(player_id, target, unit.players, args)
            else:
                result, summary = self.actions[api](player, args)
            changes = {pid: list(differences(before[pid], row)) for pid, row in unit.players.items()}
            unit.records[key] = {
                "_revision": record.get("_revision", 0), "active": any(changes.values()),
                "api": api, "args": args, "changes": changes, "result": result, "summary": summary,
            }
            if api == ENCOUNTER:
                number = args["number"] - 1
                area = f"{number // 10 + 1}_{number % 10 + 1}"
                # Native entry can immediately persist a battle and its retry receipt.
                # Restoring only step/current would leave that battle without its encounter.
                unit.records[key]["encounterArea"] = deepcopy(player[local_quest_debug.PATROL_STATE]["areas"][area])
        return result

    def finish(self, player_id: str, record: dict, *, restore: bool) -> None:
        key = (NAMESPACE, player_id)
        if not record.get("active") or not enabled(record["api"]):
            raise ValueError("当前没有可以结束的本地操作。")
        ids = tuple(record["changes"])
        with state.atomic(player_ids=ids, shared_keys=(key,),
                          expected_records={key: record["_revision"]}) as unit:
            if restore:
                player = unit.players[player_id]
                if record["api"] == ENCOUNTER:
                    number = record["args"]["number"] - 1
                    area = f"{number // 10 + 1}_{number % 10 + 1}"
                    actual = player.get(local_quest_debug.PATROL_STATE, {}).get("areas", {}).get(area)
                    if "encounterArea" not in record or actual != record["encounterArea"]:
                        raise ValueError("巡检首领已被客户端推进，已保留当前存档和回退记录。")
                if record["api"] == RESET_QUEST and any(
                        change["path"] == [local_quest_debug.PATROL_STATE]
                        for change in record["changes"][player_id]):
                    discard_empty_patrol(player)
                for pid, changes in record["changes"].items():
                    apply_inverse(unit.players[pid], changes)
                if record["api"] == CLEAR:
                    occupied = player["occupiedGrids"]
                    self.validate_layout(player)
                    if player["occupiedGrids"] != occupied:
                        raise ValueError("城下町布局已改变，已保留当前存档和回退记录。")
                elif record["api"] == FRIEND:
                    left, right = (unit.players[pid] for pid in (player_id, record["args"]["target"]))
                    self.social.pair_status(player_id, record["args"]["target"], left, right)
            unit.records[key] = {"_revision": record["_revision"], "active": False}

    def building_exp(self, player: dict, args: dict) -> tuple[dict, str]:
        table, levels = self.table("building"), self.table("building_level")
        count = 0
        for record in player.get("buildings", {}).values():
            row = table.get(record["buildingTypeId"], {})
            grade, level = row.get("grade"), record.get("level")
            if row.get("levelUpTypeId") is None or grade is None:
                continue
            level_key = integer(grade, 1) * 1000 + integer(level, 1)
            step = levels.get(f"{row['levelUpTypeId']}{level_key}", {})
            if not step.get("needExp"):
                continue
            before = integer(record.get("exp"))
            after = min(2147483647, before + args["buildingExp"])
            record["exp"] = after
            count += after != before
        return {}, f"{count} 座未满级建筑增加经验"

    def grade_buildings(self, player: dict, args: dict) -> tuple[dict, str]:
        table, levels = self.table("building"), self.table("building_level")
        families = {}
        for code, row in table.items():
            families.setdefault((row.get("itemId"), row.get("grade")), []).append((code, row))
        count = 0
        for key, record in player.get("buildings", {}).items():
            if record.get("deployedMapKey") != "none":
                continue
            try:
                self.idle(player, key, record)
            except ValueError:
                continue
            row = table.get(record.get("buildingTypeId"), {})
            if not row.get("itemId") or row.get("category") == "fabric" or row.get("grade") is None:
                continue
            grade = integer(row["grade"], 1) + 1
            successors = families.get((row["itemId"], grade), [])
            if len(successors) != 1:
                continue
            code, target = successors[0]
            if f"{target.get('levelUpTypeId')}{grade * 1000 + 1}" not in levels:
                continue
            record.update(buildingTypeId=code, level=1, exp=0, durability=integer(target["durability"], 1))
            remember_shop_unlocks(player, {code: target}, [record])
            count += 1
        return {}, f"{count} 座仓库建筑升一阶"

    def clear_buildings(self, player: dict, args: dict) -> tuple[dict, str]:
        table, current = self.table("building"), self.current_map(player)
        count = 0
        for key, record in list(player.get("buildings", {}).items()):
            if record.get("deployedMapKey") != current:
                continue
            row = table.get(record.get("buildingTypeId"))
            if not row or row.get("category") in (None, "castle"):
                continue
            try:
                self.idle(player, key, record)
            except ValueError:
                continue
            del player["buildings"][key]
            count += 1
        self.validate_layout(player)
        self.service._refresh_kokudaka(player)
        player["counters"]["buildingCount"] = len(player["buildings"])
        return {}, f"移除 {count} 座空闲建筑，城池及运行中的建筑保留"

    def increase_level(self, player: dict, args: dict) -> tuple[dict, str]:
        progression = ProgressionServices(self.service)
        progression.solve_cap(player, {})
        entity = player["entity"]
        old = integer(entity["level"], 1)
        if old >= entity["cap"]:
            raise ValueError("已到当前等级上限，请先完成解除上限所需的内政任务。")
        row = self.table("playerLevel").get(str(old), {})
        entity["exp"] = max(integer(entity["exp"]), integer(row.get("exp"), 1))
        result = progression.increase_level(player, {})
        # Capture newly unlocked pages in the same undo receipt instead of
        # letting a later normal read persist an untracked empty page.
        player["decks"] = decks.initialize(
            player, self.table("playerLevel").get(str(entity["level"]), {}),
            self.table("beginning_equipment").get(entity.get("country")) or {}, self.table("item01"),
        )
        return result, f"领主等级 {old} → {entity['level']}"

    @staticmethod
    def collection_item(item) -> bool:
        return isinstance(item, str) and len(item) > 8 and item[8:].isdigit()

    def collection_table(self, kind: str) -> dict:
        return self.table(f"{kind}Series")

    @staticmethod
    def add_collection(player: dict, args: dict) -> tuple[dict, str]:
        ledger = player.setdefault(COLLECTION_STATE, {}).setdefault(args["type"], {}).setdefault(args["series"], {})
        for item, count in args["items"].items():
            ledger[item] = integer(ledger.get(item, 0) + count, 1)
        distinct = len(ledger)
        return {}, f"{args['series']} 增加 {sum(args['items'].values())} 件，现已持有 {distinct} 种"

    def read_collections(self, kind: str, params: dict, session: dict | None) -> dict:
        from app.business.collection_rewards import CollectionServices

        return CollectionServices(self.service).read(kind, params, session)

    @staticmethod
    def delete_cards(player: dict, args: dict, *, kind: str) -> tuple[dict, str]:
        cards = player.get(kind, {})
        protected = CardGrowthServices.references(player, kind) | set(player.get("protectedCards", {}).get(kind, ()))
        if kind == "characters" and not protected.intersection(cards) and cards:
            raise ValueError("请先在客户端设置头像或编队，再清理未使用的武将。")
        affected = cards.keys() - protected
        for key in affected:
            del cards[key]
        if affected:
            counter = "characterCount" if kind == "characters" else "equipCount"
            player["counters"][counter] = len(cards)
        label = "武将" if kind == "characters" else "装备"
        return ({"enable": True} if kind == "characters" else {}), f"移除 {len(affected)} 个未编队、未锁定的{label}"

    @staticmethod
    def reset_quest(player: dict, args: dict) -> tuple[dict, str]:
        player.pop(local_quest_debug.PATROL_STATE, None)
        player.pop(local_quest_debug.DEBUG_FRONT, None)
        return {}, "已清除本地巡检进度和临时解锁"

    @staticmethod
    def complete_quest(player: dict, args: dict) -> tuple[dict, str]:
        ledger = player.setdefault(local_quest_debug.PATROL_STATE, {"version": 1, "areas": {}})
        for chapter in (1, 2):
            for area in range(1, 11):
                saved = ledger["areas"].setdefault(f"{chapter}_{area}", {"step": 0, "receipts": {}, "battle": None})
                saved["complete"] = True
        player.pop(local_quest_debug.DEBUG_FRONT, None)
        return {}, "巡检前两章置为通关，没有补发奖励"

    @staticmethod
    def encounter(player: dict, args: dict) -> tuple[dict, str]:
        number = args["number"]
        chapter, area = (number - 1) // 10 + 1, (number - 1) % 10 + 1
        ledger = player.setdefault(local_quest_debug.PATROL_STATE, {"version": 1, "areas": {}})
        saved = ledger["areas"].setdefault(f"{chapter}_{area}", {"complete": False, "receipts": {}, "battle": None})
        if saved["complete"] or saved.get("battle"):
            raise ValueError("该巡检战斗已经打过，请先通过物语重置清除进度。")
        saved["step"] = 15
        ledger["current"] = {"quest": 1, "chapter": chapter, "area": area, "step": 15}
        return {"encountId": float(2_000_000 + number)}, f"第 {chapter} 章第 {area} 区首领已出现"

    def friend_reply(self, actor: str, target: str, players: dict, args: dict) -> tuple[dict, str]:
        left, right = players[actor], players[target]
        if self.social.pair_status(actor, target, left, right) != "receive":
            raise ValueError("当前角色没有收到这个角色的好友申请。")
        offer = self.social.offers(left)[target]
        if self.social.clock() - offer["createdAt"] >= integer(self.table("defines")["friendoffer_expire_time"]["value"], 1):
            raise ValueError("好友申请已过期。")
        self.social.transition("feedbackFriendOffer", args, actor, target, left, right)
        label = "同意" if args["reply"] == "ok" else "拒绝"
        return {}, f"已{label} {right['entity'].get('username') or target} 的好友申请"


def register(registry, gameplay, social) -> None:
    service = LocalStateDebug(gameplay, social)
    for api in APIS:
        if enabled(api):
            # DB row locks serialize the two-party friend action and its undo.
            handler = partial(service.request, api)
            registry.register(api, handler if api == FRIEND else gameplay._guard(api, handler))
    if enabled(COLLECTION):
        from app.business.collection_rewards import CollectionServices

        CollectionServices(gameplay).register(registry)
    if enabled(CLEAR_MIGRATION):
        LocalMigration(gameplay).register(registry)
    if enabled(NAVIGATOR_NEAR):
        LocalNavigator(gameplay).register(registry)
    if enabled(RESET_CREDIT_STEP):
        LocalPaidBooster(gameplay).register(registry)
    from app.business.local_compat.local_national_power import LocalNationalPower

    LocalNationalPower(gameplay).register(registry)
    from app.business.local_compat.local_gigantic import LocalGigantic

    LocalGigantic(gameplay).register(registry)
    from app.business.local_compat.local_cog_login import LocalCogLogin

    LocalCogLogin().register(registry)
    from app.business.local_compat.local_player_reset import LocalPlayerReset

    LocalPlayerReset(gameplay).register(registry)
