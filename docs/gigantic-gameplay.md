# 定时大合战：协议、排期和本服规则

本批接普通编队出击、共享首领、战况／战果读回和九档讨伐目标。原生主城活动图标按服务端排期显示；F11仍是独立的阶段／连锁调试场。客户端验收及剩余范围另记，不以路由注册替代验收。

2026-11-27现行范围：PR #143/#145已合并，新增任务准入、非物语技能槽／统计纠正及真实幸运／阶段参与额外奖。新增行为客户端待批次回归、未部署；以下按[额外战果专项](analysis/audit-batch3-gigantic-20261127.md)同步，原PC旧验收不外推到新增行为。

## 排期

用户允许本服自行排期，默认北京时间每日20:00–22:00。结束前10秒停止报名／出击，匹配`GiganticRaidBossDataCache.endRestTime_g`；结束后10秒进入战果期，战果保留1小时，随后隐藏入口。结算期未参战角色不显示领奖入口。

`ONISOUL_GIGANTIC_SCHEDULE`可提供JSON配置，例如：

```json
{"start":"20:00","end":"22:00","settlementSeconds":10,"resultSeconds":3600,"boss":"giganticRaidBoss_00016_01"}
```

`{"enabled":false}`关闭排期。仅本地验收可配置绝对Unix秒窗口：`{"windows":[{"start":<start>,"end":<end>}],"resultSeconds":180}`；它仍使用真实时间和同一个本地实例。窗口不得重叠；不修改操作系统时间。

兼容客户端每5秒读`common/getEventStatuses`，更新原生`GiganticRaidBossDataCache`及`PoliticEventGiganticRaidBossButton`；跨场清除原生图标内部的结束标记。缺少大合战场景时，点原生图标打开Unity兼容面板，出击进入原生`vsBattle`，不依赖功能键。

## 字段证据

| 接口／字段组 | 来源及使用位置 |
| --- | --- |
| 活动`status/isEntry/endTime/closeTime/resultCloseTime` | bundle：`StatusView.setupEventInformation`、`GiganticRaidBossDataCache.setup`及原生主城图标 |
| 战况`monsterId/phase/chain/chainTimeLeft/hp/damage/needPoint/attackList` | 待验证（原活动场景实测）：已有bundle静态证据`giganticRaidBossScene`、`giganticRaidBossStatus`、`giganticRaidBossInfo`；本批兼容面板读回已验 |
| 战况`punishPoint/contributePoint/contributeRank/nextLuckyCount/newestLuckyPlayer/giganticRaidBossPoint` | 待验证（原活动场景实测）：已有bundle静态证据`giganticRaidBossInfo.setUp`；本批兼容面板读回已验 |
| 出击`battleInformation.battleType/requestPhase/buildingId/difficulty` | bundle：`WebApiClient.executeBattleGiganticRaidBoss`；类型`GIGANTIC_RAIDBOSS_BATTLE` |
| `giganticResult.chain/damage/phase/winner` | bundle：`BattleLogManager.GiganticResult.setup` |
| 附加战果`chain/contributePoint/punishPoint/chainBonus/chainId/bonusContributePoint/reward/toInbox` | bundle：`BattleLogManager.Result.Addition.setup` |
| 活动战果`schedule/country/punishPoint/countryRank/gainRatio/damage/contribute/luckyCountList` | 待验证（原HTML页实测）：已有bundle静态证据`GiganticRaidBossResultRenderer`；本批兼容摘要及正常RPC已验 |
| `giganticRaidBossPoint`九档、门槛和`reward06_*`奖品 | bundle：`giganticRaidBoss_trophy`、`reward06_trophy` |
| `eventId/startTime/personalDamage/operationId/inventoryStatus` | 待验证：本服兼容扩展，不宣称原协议字段；客户端在HTTP重试循环前绑定场次和点击身份 |

## 结算规则

- 按国家维护共享首领，是本服规则；同国成员共用血量、阶段和连锁。跨国分别计算首领，贡献／最大伤害／国家榜只读已提交战果。
- 首领使用原表的`min/max Hp/Atk/Def/Int`，各阶段线性插值是本服公式。本人讨伐编队采用真实武将、已含能力石的总值、拥有且满足品阶的武具、官位`questDeck*`加成和模式9技能；未知武具条件／未支持武具效果不发动，不宣称全部武具规则恢复。战报技能键1/2/3、库存仍0/1/2；skillCount只计玩家，maxAttack取全队攻击总和峰值。
- 报名与新出击校验真实任务派生的unlockGiganticRaidBoss；无权限模型仅保留内部最小夹具边界，请求不能开启。三档难度取原表`enemyAttack/playerAttack`作用于双方攻击，困难要求20级（bundle：`giganticRaidBossDifficulty`）。首击`firstCost`、其后`cost`按原表扣战点，零费用首击不另造费用。
- 实际计分伤害为共享血量的减少值，截去溢出伤害。讨伐点／紫魂按本阶段原表奖励池×实际伤害÷满血向下取整，非零伤害最低1，是本服公式；并非恢复原服奖励算法。
- 战况`hp`是阶段满血、`damage`是本阶段累计受伤，原生血条用二者相减。个人累计伤害放本服扩展`personalDamage`。战报使用`playerName/damage/chain/time/punish`；幸运榜为次数字符串→玩家名，不能用记录对象替代原生字符串。
- 连锁有效期取 `gigantic_chain_expire_time`。技能增加巨恶连锁时，对本次达到的 `giganticLuckyCount` 里程碑计幸运贡献点。`additionalResult.chainBonus/chainId/bonusContributePoint` 按数值字符串索引投影次数、原幸运行 ID 和贡献点，形状来源 bundle。跨里程碑逐条结算是本服策略，原服顺序待验证。幸运及参与物品使用 `reward/toInbox`，普通战利品使用 `payment`。
- 参与奖励按giganticParticipationReward的下限包含／上限不包含匹配，每活动每阶段首次有伤害攻击兑现一次；该时点为本服策略／原服待验证，零伤害不产生权益。原65个参与与8个去重幸运引用都能命中找回的114行reward15_gigantic。
- 原池可经ONISOUL_GIGANTIC_REWARD_TABLE显式只读加载，或由catalog／表目录加载；本轮文档同步未安装。缺池引用保存pending，补池后仅同活动下一次新出击兑现；旧操作重放／查询不发奖，坏表／非法奖励回滚。历史活动批量补发未接。
- 击破才推进一阶段，补下一阶段原表血量；最终阶段血量归零后停止出击。过期阶段请求返回`warning`，不扣点、不发奖。
- 扣点、战术消耗、共享血量、连锁、贡献、奖品和操作收据在同一事务提交。相同操作重发只读原收据，跨接口／参数冲突和已撤回操作均拒绝。
- 九档目标按当前场次真实讨伐点顺序领取；整包满仓转投，首次奖品和操作收据持久保存。旧收据延迟回包返回当前库存及当前场次进度，不能倒退显示。

## 已知兼容与范围

原表首档`reward06_giganticRaidBossPoint_001`中`item07_0040003`为`count2min=2/count2max=1`。仅此精确组合按展示下限2修正上限，不改原始表文件、不放宽通用奖品校验。原数据和九档实际奖品定义保存在测试样本。

大炮出击仍需建筑所有权、弹药、冷却和原始威力规则，当前明确拒绝；不把任意buildingId当普通出击。reward15_01基础战斗池、独立排行／国家期末奖及历史pending批量补发仍未接；原伤害比例紫魂／讨伐点策略保持。恶鬼／大合战击破或玩家HP耗尽即停，不借物语过量追击或跨阶段溢出伤害；不称整块大合战全部完成。
