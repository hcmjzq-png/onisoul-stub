"""Export a read-only route inventory; handler counts are not gameplay completion.

Requires the normal server dependencies, but opens no database connection and
dispatches no requests. Output is project metadata, never original wire data.
"""
from __future__ import annotations

import argparse
from collections import Counter
import csv
import functools
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.business import contract
from app.business.admin_debug_services import DISABLED_ENDPOINTS
from app.business.placeholders import BLOCKED_WRITES
from app.main import build_registry

SYSTEMS = {
    "S01": "接入与账号", "S02": "角色与存档", "S03": "新手任务与成长",
    "S04": "主城与建筑", "S05": "生产与收获", "S06": "武将与养成",
    "S07": "商店与交易", "S08": "物语与战斗", "S09": "好友与社区",
    "S10": "战争与领地", "S11": "排行与活动", "S12": "资源与运维",
}
PREFIXES = {
    "auth": "S01", "admin": "S12", "debug": "S12", "auction": "S07",
    "battle": "S08", "quest": "S08", "giganticRaidBoss": "S08",
    "deck": "S06", "navigator": "S06", "community": "S09",
    "friend": "S09", "inbox": "S09", "mailbox": "S09", "invitation": "S09",
    "strategy": "S10", "siege": "S10", "turfWar": "S10", "ranking": "S11",
    "plugin": "S11", "netCafe": "S11", "dailymission": "S03",
    "depletionmission": "S03", "trophy": "S03",
}
COMMON = {
    "dedicate": "S11", "getActionPoints": "S02", "getAnnouncement": "S11",
    "getBriefOfNationalPower": "S11", "getCharacters": "S06", "getEquips": "S06",
    "getEventStatuses": "S11", "getLoginStampSheet": "S11", "getPlayerCogid": "S01",
    "getPlayerEntity": "S02", "getPlayerParams": "S02", "getResources": "S02",
    "getRevisions": "S12", "getSelectCharacters": "S06", "getServerTime": "S01",
    "getShopcredit2": "S07", "getShopsale": "S07", "getTactics": "S06",
    "increasePlayerLevel": "S03", "periodicInquiry": "S01", "recordChat": "S09",
    "solvePlayerLevelCap": "S03", "stampLoginSheet": "S11",
}
POLITIC = {
    "boosterPack": "S06", "building": "S04", "edict": "S03", "errantry": "S07",
    "fixMapProduct": "S05", "kokugi": "S11", "lottery": "S06", "map": "S04",
    "mission": "S03", "shop": "S07", "support_item": "S06", "task": "S04",
    "waterborneTrade": "S07",
}
MYPAGE = {
    "getPlayerProfile": "S02", "setSelfIntroduction": "S02",
    "getLessonStates": "S03", "takeLesson": "S03",
    "getNineGridInfo": "S06", "playNineGridGacha": "S06", "claimReward": "S06",
    **dict.fromkeys(("getArtifactSeries", "getArtifactSeriesReward", "getCharacterCollection",
                     "getCredit2Logs", "getCreditLogs", "getEventcodeLogs", "getJewelSeries",
                     "getJewelSeriesReward", "getMigratePlanCountryStatus", "getMigratePlansStatus",
                     "getPlayerRecords", "migrate", "useEventcode"), "S11"),
}
NOTES = {
    "auth/createPlayer": "普通建角；携邀请码时事务内复核、写归因收据并投递双方本服兼容奖励",
    "invitation/getMyCode": "返回本人稳定且唯一的邀请码；按原PC从invitation.myCode读取",
    "invitation/getPlayer": "鉴权查询，允许待建角账号；限频，拒绝本人码，不绑定",
    "politic/mypage/useEventcode": "兼容发行批次、限额、原生结果及收件箱；演示码仅本地测试服",
    "politic/mypage/getEventcodeLogs": "本人真实兑换记录，数字序号及兼容时间筛选",
    "auction/auctionStatus": "正常资源市场状态；原拍卖场景缺包，PC以F5 COMPAT面板使用；卡牌拍卖未接",
    "auction/auctionResourceBrowse": "真实共享资源挂牌快照，原裸map、分页排序；过滤到期记录",
    "auction/auctionResourceSearch": "同源挂牌筛选与分页，原十进制字符串协议；不创建模拟商品",
    "auction/auctionResourceSale": "本人槽位／过期托管及原税参数形状；默认费率为明确本服策略",
    "auction/auctionResourceOnShelf": "持久点击身份、资源及金币费用托管，同笔市场／角色收据；资格和容量校验",
    "auction/auctionResourceBuy": "买卖双方有序事务、扣小判及交付、同笔收据；满仓／过期拒绝且不丢托管",
    "auction/auctionResourceOffShelf": "仅原主取回未成交托管；包括过期挂牌，满仓保留，重试不重复返还",
    "deck/powerUpEquip": "普通武具强化费用/经验/材料/库存同次保存；rank1，三围曲线为本服策略，原服公式待验证",
    "deck/gradeUpCharacter": "普通进化原表费用/概率、成功/失败消耗和已有技能解锁；无随机觉醒池/辅助道具/转生，重置细则待验证",
    "deck/inheritCharacterSkill": "普通对应槽技能继承、原表资格/费用/概率；成功技能回1级，点数生产细节为本服规则",
    "politic/support_item/useDopingItem": "原20种能力石整批使用；角色总值/Add和道具同次保存；超上限整批拒绝，无请求操作身份",
    "politic/support_item/useDopingRemoveItem": "原拆除铃清除Add并按原预览返单属性石；非整除拒绝，无请求操作身份",
    "politic/support_item/useSkillPotion": "原技能宝珠、下一等级经验列及演进链；支持原PC全数/大批使用，跨阶结算细节待验证",
    "deck/powerUpCharacter": "普通武将强化成功链；费用/材料/成长同次保存；随机成功与活动未接入，原服属性算法待验证",
    "battle/executeBattle": "普通恶鬼、VS、大合战及前两话20章owned遭遇；物语候选真实payment/bonus、技能经验与收据；677项图标覆盖含537项明确标注的兼容兜底",
    "quest/openQuest": "unlockQuest资格、前两话20章只读入口；活动/随机关闭态；教学bootstrap仍委派原边界",
    "quest/getQuestProgress": "真实run与教学恢复只读投影；已完成章下次从0开始付费重刷，不创建run",
    "quest/getChapterData": "前两话20章真实步数/首通及永久item1..4.open投影，旧巡检不提供资格",
    "quest/getQuestCompleteFlags": "每话十章真实完成旗标；第三话以后关闭",
    "quest/getQuestRewardOpenFlags": "前两话整话奖励永久已发账本投影bool；只读不发奖",
    "quest/getAutoStep": "本服只读能力扩展；原PC按钮以executeQuestEx逐步扣点，不在查询里推进",
    "quest/executeQuestEx": "前两话20章扣MP、原表事件/恶鬼发现/收据同事务；候选永久收集及itemComplete；可付费重通",
    "quest/getQuestEncount": "前两话owned待战恢复，默认优先未完教学；不创建遭遇",
    "quest/getQuestBossPunish": "前两话run恢复脚本；已领可付费重刷；只读不发奖，原文未恢复",
    "quest/checkCompleteQuestEx": "前两话原表首通/补欠/重通及整话奖；旧A/B/C逐组件保护，满仓转投；整篇不发，537项同类COMPAT图标不改变奖池",
    "battle/getRivals2": "普通VS按原邻国表匹配真人；本地不足3补模拟CPU，其他环境关闭CPU",
    "battle/getSelfRecord": "普通VS实际战绩、费用和目标进度；其他matchingType未扩展",
    "battle/getVsBattleLogs": "普通VS双方实际战报；其他type未扩展",
    "battle/getVsReplayData": "普通VS归属校验重放；其他type未扩展",
    "ranking/getRecordOfCountryInBattle": "普通VS当天真实战报汇总国家及邻国胜负；按战时国别去重，不受50条履历截断",
    "ranking/getRankersInBattle": "普通VS本国个人周战绩积分；与恶鬼排行独立，本服周一起算",
    "ranking/getDailyRankersInBattle": "普通VS本国个人日战绩积分；与恶鬼排行独立",
    "ranking/getRankingOfCountriesInBattle": "普通VS各国当天胜率；上期无归档返回空榜",
    "trophy/getTrophyProgress": "普通恶鬼、普通VS及大合战九档目标进度；其他access保持既有处理",
    "trophy/completeTrophy": "普通恶鬼、普通VS及大合战原表目标奖励入库与幂等；其他access保持既有处理",
    "turfWar/getWarSituation": "未参战哨兵兼容回包；不代表战争实现",
    "common/getEventStatuses": "本服定时大合战排期／参战状态；其他活动未恢复",
    "common/getLoginStampSheet": "本服每月14格签到计划与已存收据；不是原服活动恢复",
    "common/stampLoginSheet": "本服日界线、每日一次、奖励与收据同笔保存；自动签到资源截上限",
    "dailymission/getDailyMission": "4项正常结算产生的本服日常；原日常场景用本地兼容入口",
    "dailymission/getDailyMissionReward": "按余额门槛每日各档一次，奖励与领取收据同笔保存",
    "dailymission/exchangeDailyMissionItem": "本服两种回复药兑换，扣点与物品／每日收据同笔保存",
    "dailymission/getPoint": "读取本服当前日常可用点数；客户端不能上报点数",
    "common/getShopsale": "空促销状态；不代表促销实现",
    "common/getPlayerEntity": "受限消费点仅返回 playerId；不是完整玩家快照",
    "common/getPlayerCogid": "本服会话身份兼容；不是原 COG 平台接入",
    "common/getSelectCharacters": "当前编队选择投影；不代表完整筛选规则",
    "common/getServerTime": "会话确认与信封时间；不是时间玩法",
    "auth/keepAliveContainer": "会话保活确认",
    "deck/getDeckBonus": "编队引用可读；未激活限时/排行加成",
    "politic/lottery/getSouls": "读取已存七色魂余额；正常抽签见 ordinary-lottery-20261125.md",
    "politic/lottery/lot": "原表权重、扣魂和原子发奖；兼容客户端每次点击operationId防重，旧无nonce请求拒绝；初始技能/特殊规则仍缺",
    "politic/errantry/send3": "普通主城六路线原表费用/时长/门槛；可信内政队与合格武具智略，本服抽样；操作收据与出发同次CAS",
    "politic/errantry/getStatus3": "持久旅次、编队智略、到期时间；兼容入口另读原表选项，不写旅次或免费补点",
    "politic/errantry/receive3": "到期和journeyId校验、冻结结果整批入库与收据；满仓保留待领；可连续出发",
    "politic/errantry/call3": "未到期按journeyId中止；本服不退款/不发奖，收据防重；原服中止规则待验证",
    "plugin/getPluginData": "已存设置/时长可读；不生产挂机权益",
    "plugin/getPluginLog": "诊断日志；不是战果或奖励账本",
    "plugin/addPluginLog": "诊断日志；不发放奖励",
    "politic/task/completeTasks": "主城全部配方收获、特殊入账、自动续产及有限耐久；抽选/道路/技能叠加有明确兼容策略",
    "politic/task/submitProduceTask": "手动入口按建筑/配方校验；任务 5 的 10 秒田地配方仅可成功收获一次",
    "politic/building/getProductsByBuilding": "配方查询与开工共享门槛；田地、伐木所和炼铁所的 15 分钟基础配方提前开放",
    "politic/shop/buyShopItem": "普通商店整套购买接受客户端 index=-1；图纸可接续施工",
    "politic/building/conflateBuilding": "主城 488 条品级关系；原最大等级/材料资格，新实例重置采用兼容策略",
    "friend/getFriendMap": "已接受双向好友主城投影；-1 默认主城；不含私人库存",
    "friend/getFriendMapData": "已接受双向好友主城投影；-1 默认主城；不含私人库存",
    "friend/getFriendMapData2": "已接受双向好友主城投影；-1 默认主城；不含私人库存",
    "friend/visitFriendMap": "原小姓与奖励菜单字段；不虚构访问赠礼",
    "friend/findFriendsAndSend": "入门 16 好友面板兼容与持久化；当前候选为空",
    "friend/building/getFriendProductsByBuilding": "城主实际建筑配方与等级门槛",
    "friend/task/completeFriendTasks": "同事务给双方完整同额奖励、消耗一轮且续产；分配/日次数属兼容策略",
    "friend/task/accelerateFriendProduceTask": "免费按原表缩短时长；独立日次数属兼容策略",
    "politic/task/submitBulkProduceTasks": "已支持资源配方的一键开工；逐栋扣费、整批提交",
    "politic/task/cancelTasks": "手动/固定生产取消，无退款；自动计时通过收纳停止",
    "politic/task/accelerateProduceTask": "自己生产按原加速表扣朱魂币、更新 dueTime；不提前发奖",
    "politic/support_item/getPotions": "仅查询药品；使用药品另计",
    "politic/support_item/usePotions": "单瓶中回复药或全回复药；同次保存点数和扣瓶结果",
    "debug/debugLogin": "受显式调试密钥限制；不算正常玩家功能",
    "debug/devLogin": "受显式调试密钥限制；不算正常玩家功能",
}


def system_for(api: str) -> str:
    parts = api.split("/")
    if parts[0] == "common":
        return COMMON[parts[1]]
    if parts[0] != "politic":
        return PREFIXES[parts[0]]
    if parts[1] == "mypage":
        return MYPAGE[parts[2]]
    if api == "politic/shop/sellBuildings":
        return "S04"
    if parts[-1] in {"getProductsByBuilding", "getHarvestCounts", "accelerateProduceTask",
                     "submitProduceTask", "submitBulkProduceTasks", "cancelTasks"}:
        return "S05"
    return POLITIC[parts[1]]


def export(output: Path) -> dict:
    registry = build_registry()
    if registry.known() != set(contract.endpoints()):
        raise ValueError("registered routes and original contract differ")
    rows = []
    for api, handler in sorted(registry._handlers.items()):
        module = getattr(handler, "__module__", "")
        if api in DISABLED_ENDPOINTS:
            kind, note = "disabled", "管理/调试入口刻意关闭；不以开放它减少占位数"
        elif module == "app.business.placeholders":
            kind = "explicit_failure" if api in BLOCKED_WRITES else "contract_default"
            note = ("缺少 " + BLOCKED_WRITES[api] if api in BLOCKED_WRITES
                    else "仅契约默认回包；未实现玩法")
        else:
            kind, note = "dedicated_handler", NOTES.get(api, "专用处理器；支持范围和验收见功能台账")
        target = handler.func if isinstance(handler, functools.partial) else handler
        rows.append({"system_id": system_for(api), "endpoint": api, "runtime_kind": kind,
                     "handler_module": target.__module__, "handler_name": target.__name__, "note": note})
    totals = Counter(row["runtime_kind"] for row in rows)
    summary = {
        "source_commit": subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip(),
        "source_worktree_dirty": bool(subprocess.check_output(
            ["git", "status", "--porcelain", "--untracked-files=no"], cwd=ROOT, text=True).strip()),
        "scope": "route registration only; no API dispatch, DB access or Unity acceptance",
        "registered": len(rows), "runtime_kinds": dict(sorted(totals.items())),
        "legacy_placeholder_total": sum(totals[k] for k in
                                         ("disabled", "explicit_failure", "contract_default")),
        "systems": {key: {"name": name, "registered": sum(r["system_id"] == key for r in rows),
                           "runtime_kinds": dict(sorted(Counter(r["runtime_kind"] for r in rows
                                                                 if r["system_id"] == key).items()))}
                    for key, name in SYSTEMS.items()},
    }
    output.mkdir(parents=True, exist_ok=True)
    with (output / "endpoints.tsv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]), delimiter="\t", lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    (output / "routes.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n",
                                         encoding="utf-8")
    return summary


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="directory for metadata files")
    args = parser.parse_args()
    print(json.dumps(export(args.output), ensure_ascii=False, indent=2))
