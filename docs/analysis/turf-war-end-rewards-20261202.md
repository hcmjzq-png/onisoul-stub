# 天下割据战期末红魂与领奖（S10.3）

## 原版考据与参考图

- **原版证据（日服）**：2012 年 4 月 Capcom 制作人访谈按当时的五战场方案说明，以拿下多数战场的一方获胜，胜方参与者所得点数翻倍。同年 5 月厂商公开信息与 10 月上线报道都已改为三个战场。10 月制作人访谈也确认防守可贡献点数。[4 月访谈](https://www.4gamer.net/games/150/G015000/20120419048/) · [5 月厂商公开内容](https://game.watch.impress.co.jp/docs/news/535567.html) · [10 月访谈](https://www.4gamer.net/games/150/G015000/20121026029/)
- **原版证据（巴哈战报与公告转录）**：两条无排名加成的胜方战报可复算为 `(总战绩 + 总击退) × 4 × 2`。2013 年 6 月 13 日更新转录给出 40,000 赤魂期末上限，旧资料的 20,000 属先前版本。攻略注明排名加成另计，具体数值待验证。巴哈转录的日服公告称闭场后分批自动发放，20140712 PC 包则有独立领奖 RPC，其原服调用与落账时序待验证。[玩家战报](https://forum.gamer.com.tw/Co.php?bsn=22241&sn=3348) · [上限更新](https://forum.gamer.com.tw/Co.php?bsn=22241&sn=36765&subbsn=5) · [自动发放公告转录](https://forum.gamer.com.tw/Co.php?bsn=22241&sn=45327&subbsn=5) · [攻略](https://forum.gamer.com.tw/Co.php?bsn=22241&sn=4031)
- **参考图**：核看了 GAME Watch 上线版 `oni_30.jpg` 的三战场、东西两军和双方总榜入口，以及 `oni_29.jpg` 的川中岛双军榜、日榜和总榜。`oni_31.jpg` 上的「合戦結果」位于赛中对手选择界面。这三张图支持赛中排行及分阵营呈现。检索巴哈、日服 Wiki 与 COG 官网归档后，期末领奖页截图仍待验证。参考图保存在系统临时目录。[三战场总览](https://asset.watch.impress.co.jp/img/gmw/docs/568/916/oni_30.jpg) · [川中岛排行](https://asset.watch.impress.co.jp/img/gmw/docs/568/916/oni_29.jpg) · [赛中对手选择](https://asset.watch.impress.co.jp/img/gmw/docs/568/916/oni_31.jpg)
- **本机表与反编译（bundle）**：复核原 `defines` 的 `turf_war_reward_limit=40000`、`turf_war_reward_won_ratio=2`、`turf_war_reward_lost_ratio=1`、`turf_war_reward_adjust_ratio=2`、`turf_war_reward_event_ratio=3`、`turfwar_total_ranking_bonus_limit=100` 与 `soul_limit=60000`。`turf_war_battlefield` 三个活动槽引用原 catalogue；`rewardsN`／`bonusRewardsN` 的期末分配依据待验证。`DefinesTableAccessor.cs:275–278` 与 `TurfWarResultRenderer.cs:40–47,116–125` 证实总榜加成图标使用前 100 名阈值。`TurfWarResultRenderer.cs:62–113,116–195,197–234` 消费总榜、日榜、战场榜、赤魂与可选 `bonuses.fieldWon/teamWon`，并选择历史查询或主动领取。客户端自己生成 `names`、`victory`。`WebApiClient.cs:2834–2847` 的两个 RPC 都只传 `token`。`PoliticButton.cs:840–869` 与 `mypageBattleLog.cs:531–543` 分别是主城领奖及历史结果入口。[仓库协议索引](api_contract.tsv) · [网页桥接证据](parallel-342/f-war-campaigns/html-lifecycle.md#天下割据战)
- **本服内部设计与兼容补丁**：沿用现有每场胜利一分，以服务器已提交的攻守胜场计奖。总榜前 100 的实际加成量、战场胜利倍率用途及本地领奖窗口属于本服暂定规则。两个 RPC 共用原 PC 字段形状，只在主动领取中发放。本机资源树尚未找到原 `turfWarResult/turfWarResult.html`，原 PC 界面待批次回归。

## 服务端结算与结果衔接

1. 三个战场分别按东西两军已提交的攻守胜场比胜负。拿下两个或更多战场才算全局胜方。平场不给该场或全局胜利加成。沿用历史胜场归属，转场前的胜场留在原场。日榜继续按 UTC+8 分组，最多输出 15 日。
2. 基础赤魂为攻守总分乘 4，按原表胜方乘 2，其余乘 1。本服另为最终所在战场获胜的角色按该场已获分加发 `场分 × 4 × (adjust_ratio − 1)`，全局期末前 100 名（含并列）额外加发每分 1 赤魂。三项合计后应用 40,000 上限。`event_ratio` 的触发与日榜／战场榜的原服排名奖值待验证，本次发放覆盖总榜、胜场和阵营赤魂。
3. 正常到时或操作员提前闭场后，历史结果、上期总榜和领奖从同一闭场记录读取。主城显示 30 分钟的 `close` 图标，前提是已选战场且该角色尚无领取收据。下一期开放时优先显示当期。历史按钮按当前角色是否有最近一期结果启用。两个结果 RPC 按服务器当前最近闭场期解析，使用角色会话。旧期没有单独的指定期号接口。
4. 领取锁定角色、场次指针和场次记录，锁内重查闭场身份。赤魂 `item11_0001201` 直接入余额，容量不足时整笔转投收件箱。发奖或投递与同场同角色收据一起提交，同一闭场期的重试复用结果。零分可读并回零奖励。历史查询和排行均为只读。

## 验收

- 服务端定向 pytest 覆盖真实对战接闭场查询、上期分阵营排行、提前／自然闭场、胜败与封顶、无分和越权场景、同一期并发领八次、跨期竞态、回滚与丢响应重试、满赤魂转投及腾位后仅领取一次。并发测试使用内存事务夹具。
- 客户端待批次回归。结果页资源就绪后，从主城关闭期图标打开领奖页，从「合战履历 → 天下割据战 → 上次结果」打开只读页，核对攻／守分、胜方倍率和余额。满赤魂时到收件箱核对一件包裹，腾位后领取，重开结果页和重登再对账。此批只交付分支代码与单测。
