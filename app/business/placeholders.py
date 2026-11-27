"""占位响应：按契约里的类型给出「形状正确、语义为空」的响应体。

目的只有一个：客户端拿到 200 + 结构合法的 JSON，而不是 404，从而能继续走流程去
请求下一批接口；等某个端点被真正实现时，用业务 handler 覆盖同名注册项即可。

只填**源码里取到类型**的键（584 个 / 1068 键中的一部分；点号表示嵌套路径，客户端按 `hash["a"]["b"]` 分两层读的情形也靠它还原）；没有类型的键不猜，避免给错类型
让客户端 `(int)hash["x"]` 直接抛异常。根响应形态由 response_shapes 决定：普通接口
使用 envelope，已验证会遍历根表的接口返回裸映射。
"""
from __future__ import annotations

from typing import Any, Callable

from app.business import contract
from app.business import response_shapes
from app.protocol import envelope

RESERVED = {"succeeded", "now"}

# Keep these in the placeholder count. Their callbacks advance client state on
# success, so a fabricated dueTime/empty map is not a harmless discovery reply.
BLOCKED_WRITES = {
    # Original callbacks consume committed cards, balances, maps or reward data.
    "deck/setSkillSlot": "技能刷新尚未开放，未扣除技能币或点券",
    "deck/setSkillcoins": "技能币兑换尚未开放，未消耗武将",
    "deck/gradeUpEquip": "武具进化尚未开放，未消耗武具或资源",
    "politic/map/switchMap": "地图切换尚未开放，当前地图未改变",
    "politic/boosterPack/buy": "卡包购买尚未开放，未扣除点券",
    "politic/boosterPack/buyWithItem": "道具卡包购买尚未开放，未消耗道具",
    "politic/mypage/playNineGridGacha": "九宫格抽取尚未开放，未扣除资源",
    "politic/mypage/claimReward": "九宫格领奖尚未开放，未发放或消耗奖励资格",
    "deck/transferStoreCharacters": "武将仓库转移尚未开放，武将位置未改变",
    "deck/extendCharacterStore": "武将仓库扩容尚未开放，未扣除资源或道具",
    # Research331 B: placeholder success must not advance quest/combat UI.
    # These stay placeholders; the bounded producer needs a stable step intent.
    "battle/captchaVsBattle": "challenge validation and battle admission",
    "battle/executeBattle": "authoritative battle resolution and settlement",
    "battle/removeRaidBossWork": "owned raid lifecycle and reward receipt",
    "battle/sendRescueRequest": "raid ownership and shared rescue delivery",
    "giganticRaidBoss/entryGiganticRaidBoss": "verified event schedule and admission",
    "giganticRaidBoss/getGiganticRaidBossBattleResult": "committed shared battle result",
    "quest/checkCompleteQuestEx": "resolved encounters and completion reward ledger",
    "quest/clearObstacle": "authorized obstacle producer and settlement",
    "quest/executeQuestEx": "stable logical step identity",
    "quest/executeQuestEx2": "verified caller and stable logical step identity",
    "quest/openQuest": "explicit story bootstrap or verified event schedule",
    "quest/openTreasureBox": "owned treasure encounter and verified reward selection",
    "quest/useSoulToStep": "verified soul cost and stable logical step identity",
    "politic/task/submitProduceTask": "production settlement and road bonuses",
    "politic/task/submitBulkProduceTasks": "production settlement and road bonuses",
    "politic/task/cancelTasks": "cancellation and refund rules",
    "politic/task/accelerateProduceTask": "production timing and acceleration rules",
    "politic/building/conflateBuilding": "building confluence validation and settlement",
}

# Only unsafe UNIMPLEMENTED envelope writes use this compatibility refusal.
# Real handlers replace placeholders in Registry; read/menu probes stay readable.
# bundle consumers: PoliticFSMChangeMap.cs:94, BoosterPack_Work.cs:219,
# NineGridDataManager.cs:79-110, DeckStorage.endCall, DeckAddMaxCharacter.
# errorCode/recoverable are the existing local PC dispatcher extension.
RECOVERABLE_WRITES = {
    api: BLOCKED_WRITES[api] for api in (
        "politic/map/switchMap", "politic/boosterPack/buy", "politic/boosterPack/buyWithItem",
        "politic/mypage/playNineGridGacha", "politic/mypage/claimReward",
        "deck/transferStoreCharacters", "deck/extendCharacterStore")
}

_DEFAULT: dict[str, Any] = {
    "int": 0,
    "long": 0,
    "double": 0.0,
    "bool": False,
    "string": "",
}


def _default_for(typ: str) -> Any:
    """每个键单独造默认值：Hashtable 不能共用同一个 dict 对象，否则嵌套写会串。"""
    if typ == "Hashtable":
        return {}
    return _DEFAULT.get(typ, {})


def _assign(body: dict[str, Any], dotted: str, value: Any) -> None:
    """把 `a.b.c` 写进嵌套字典；中间层若已存在标量则替换成字典。"""
    parts = dotted.split(".")
    box = body
    for part in parts[:-1]:
        child = box.get(part)
        if not isinstance(child, dict):
            child = {}
            box[part] = child
        box = child
    if isinstance(value, dict) and isinstance(box.get(parts[-1]), dict):
        # 父键（`needPoint:Hashtable`）与子键（`needPoint.0`）同在契约里时，
        # 谁先谁后都不该把对方清空。
        return
    box[parts[-1]] = value


def payload(api: str) -> dict[str, Any]:
    if response_shapes.shape_for(api) is response_shapes.ResponseShape.BARE_MAP:
        # 这些契约键实际是“每条记录内部”的字段，不能平铺成根表上的标量。
        return {}
    body: dict[str, Any] = {}
    for field in contract.response(api):
        key, typ = field["key"], field["type"]
        if not typ or key in RESERVED:
            continue
        if "<" in key or ">" in key:  # 动态键（<id>.field 之类），无法静态展开
            continue
        # 带点号的键表示嵌套路径（`schedule.open` 之类），契约表用点号还原层级。
        _assign(body, key, _default_for(typ))
    return body


def make_handler(api: str) -> Callable[[dict[str, Any], dict[str, Any] | None], dict[str, Any]]:
    def handler(params: dict[str, Any], session: dict[str, Any] | None) -> dict[str, Any]:
        if api in RECOVERABLE_WRITES:
            if not (session or {}).get("playerId"):
                return envelope.error(envelope.ERR_UNAUTHORIZED, "authentication required",
                                      {"errorReason": "authentication required"})
            return envelope.error("NOT_IMPLEMENTED", RECOVERABLE_WRITES[api],
                                  {"recoverable": True, "errorCode": "feature_unavailable"})
        if api in BLOCKED_WRITES:
            message = f"no stub response: {api}; unimplemented {BLOCKED_WRITES[api]}"
            # GameRestarter.isError checks errorReason, not succeeded. Without
            # this key WebApiClient still invokes the success callback.
            return envelope.error(envelope.ERR_INTERNAL, message,
                                  {**payload(api), "errorReason": message})
        return response_shapes.success(api, payload(api))

    handler.__name__ = f"placeholder_{api.replace('/', '_')}"
    return handler
