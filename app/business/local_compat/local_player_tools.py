"""Shared player shortcuts for the local desktop tool and the in-game panel."""
from __future__ import annotations

import re

from app import environment, state
from app.business.local_compat import local_quest_debug, local_state_debug
from app.business import response_shapes
from app.business.action_points import ACTION_POINT_KEYS
from app.business.card_growth_services import CardGrowthServices
from app.business.local_compat.local_gigantic import LocalGigantic
from app.business.local_compat.local_paid_booster import LocalPaidBooster, NAMESPACE as PACK_NAMESPACE
from app.business.local_compat.local_raid_debug import RaidScenario
from app.business.player_services import integer
from app.business.production_inventory import RESOURCES, SOULS
from app.business.raid_battles import PURPLE_SOUL, STARTER, RaidBattles


API = "debug/localPlayerTools"
TEST_CREDIT_TARGET = 10_000  # 小判无已知上限，这里是本地工具的补给目标。
CONFIRM_ACTIONS = frozenset({"raidRestart", "giantRestart", "storyReset"})


class LocalPlayerTools:
    def __init__(self, gameplay, social):
        self.gameplay = gameplay
        self.paid = LocalPaidBooster(gameplay)
        self.raid = RaidScenario(RaidBattles(gameplay), STARTER, PURPLE_SOUL)
        self.giant = LocalGigantic(gameplay)
        self.story = local_state_debug.LocalStateDebug(gameplay, social)

    def refill(self, pid: str) -> None:
        soul_limit = integer(self.gameplay._table("defines")["soul_limit"]["value"], 1)
        with state.atomic(player_ids=(pid,)) as unit:
            player = unit.players[pid]
            CardGrowthServices.require_player(player)
            for name in (*RESOURCES.values(), "credit"):
                box = player["resources"][name]
                limit = box["maxAmount"]
                if name == "credit" and limit <= 0:
                    limit = TEST_CREDIT_TARGET
                box["amount"] = max(box["amount"], limit)
            souls = player.setdefault("souls", {})
            for name in SOULS.values():
                souls[name] = max(souls.get(name, 0), soul_limit)
            for name in ACTION_POINT_KEYS:
                box = player["actionPoints"][name]
                box.update(point=max(box["point"], box["maxPoint"]), confirmTime=0.0)

    def request(self, params: dict, session: dict | None) -> dict:
        request_id = params.get("requestId")
        reply = {"requestId": request_id} if isinstance(request_id, str) and re.fullmatch(r"[0-9a-f]{32}", request_id) else {}
        pid = self.gameplay._player_id(session)
        if not pid or environment.identity().get("environment") != "local-test":
            return self.gameplay._failure(API, "请先登录本地测试服并进入主城。", payload=reply)
        try:
            if params.keys() - {"action", "confirmed", "token", "requestId"}:
                raise ValueError("请对当前登录角色使用这项操作。")
            action = params.get("action")
            if not isinstance(action, str):
                raise ValueError("请选择一项常用操作。")
            if action in CONFIRM_ACTIONS and params.get("confirmed") is not True:
                raise ValueError("请先确认要重开或清除的内容。")
            if action == "packStatus":
                key = (PACK_NAMESPACE, pid)
                with state.atomic(player_ids=(pid,), shared_keys=(key,)) as unit:
                    player, pack = unit.players[pid], unit.records[key] or {}
                    CardGrowthServices.require_player(player)
                    pack_name = ("经典卡包「天下布武‧壹」" if pack.get("classic") else "普通测试卡包") if pack.get("active") else ""
                    return response_shapes.success(API, {**reply, "packName": pack_name, "price": self.paid.price(player)})
            message = self.run(action, pid, session)
        except (ValueError, state.StateConflictError) as exc:
            reason = str(exc)
            if not any("\u3400" <= ch <= "\u9fff" for ch in reason):
                reason = "存档暂时无法修改。请确认角色已建好、没有战斗正在结算，再刷新重试。"
            return self.gameplay._failure(API, reason, payload=reply)
        return response_shapes.success(API, {**reply, "message": message})

    def run(self, action: str, pid: str, session: dict) -> str:
        if action == "refill":
            self.refill(pid)
            return "补给已到账。回主城看资源和行动力，重开鬼签看魂；数字没变时重新载入游戏。"
        if action in {"classicOpen", "classicClose"}:
            opened = action == "classicOpen"
            self.paid.set_classic(pid, opened=opened)
            return ("已开启天下布武‧壹。回城下町点「特典 → 购买武将」，可用测试小判单抽或十连。F9 仍可单抽。" if opened
                    else "经典卡包已关闭，已抽到的武将和扣费保留。")
        if action == "raidOpen":
            self.raid.prepare(pid)
            return "恶鬼已准备好。回主城重新打开恶鬼罗刹；打过这一轮可点「重开恶鬼」。"
        if action == "raidRestart":
            self.raid.restore(pid)
            return "已恢复到这轮战斗前。回主城重新打开恶鬼罗刹，再点出战。"
        if action in {"giantOpen", "giantRestart"}:
            self.giant.prepare(pid, restart=action == "giantRestart")
            return "巨恶测试场已就绪。回主城按 F11 报名，可以查看首领阶段和连锁。"
        if action in {"storyOpen", "storyReset"}:
            if not local_quest_debug.enabled():
                raise ValueError("当前本地测试服还没装巡检资源，请先使用已有的巡检测试版本。")
            if action == "storyReset":
                self.story.apply(local_state_debug.RESET_QUEST, pid, {})
                return "巡检进度已清除。回主城重新进物语；要撤回请用桌面工具的「存档细项」。"
            body = local_quest_debug.force_progress(self.gameplay, {
                "questType": "story", "questId": 1, "chapter": 2, "area": 10,
            }, session)
            if body.get("succeeded") is not True:
                raise ValueError(body.get("message") or body.get("errorReason") or "巡检开放失败，请确认角色已建好后重试。")
            return "巡检前两话已临时开放。回主城重新打开物语，从想测的关卡开始。"
        raise ValueError("这项操作不存在，请刷新本地工具。")


def register(registry, gameplay, social) -> None:
    if environment.identity().get("environment") == "local-test":
        registry.register(API, gameplay._guard(API, LocalPlayerTools(gameplay, social).request))
