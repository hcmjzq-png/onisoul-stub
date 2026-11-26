# 定时大合战：协议、排期和本服规则

本批接普通编队出击、共享首领、战况／战果读回和九档讨伐目标。原生主城活动图标按服务端排期显示；F11仍是独立的阶段／连锁调试场。客户端验收及剩余范围另记，不以路由注册替代验收。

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
- 首领使用原表的`min/max Hp/Atk/Def/Int`，各阶段线性插值是本服公式。本人讨伐编队采用真实武将、能力石已计入数值、已拥有且满足品阶的武具、官位`questDeck*`加成和模式9技能；沿用共同PvE战斗过程及支持范围，未支持技能拒绝结算。
- 三档难度取原表`enemyAttack/playerAttack`作用于双方攻击，困难档要求20级（bundle：`giganticRaidBossDifficulty`）。首击`firstCost`、其后`cost`按原表扣战点，零费用首击不另造费用。
- 实际计分伤害为共享血量的减少值，截去溢出伤害。讨伐点／紫魂按本阶段原表奖励池×实际伤害÷满血向下取整，非零伤害最低1，是本服公式；并非恢复原服奖励算法。
- 战况`hp`是阶段满血、`damage`是本阶段累计受伤，原生血条用二者相减。个人累计伤害放本服扩展`personalDamage`。战报使用`playerName/damage/chain/time/punish`；幸运榜为次数字符串→玩家名，不能用记录对象替代原生字符串。
- 连锁有效期取`gigantic_chain_expire_time`。到原表幸运次数时计入该行`contributePoint`；幸运`reward15`奖池和参与／排行奖未由空表假装发出。
- 击破才推进一阶段，补下一阶段原表血量；最终阶段血量归零后停止出击。过期阶段请求返回`warning`，不扣点、不发奖。
- 扣点、战术消耗、共享血量、连锁、贡献、奖品和操作收据在同一事务提交。相同操作重发只读原收据，跨接口／参数冲突和已撤回操作均拒绝。
- 九档目标按当前场次真实讨伐点顺序领取；整包满仓转投，首次奖品和操作收据持久保存。旧收据延迟回包返回当前库存及当前场次进度，不能倒退显示。

## 已知兼容与范围

原表首档`reward06_giganticRaidBossPoint_001`中`item07_0040003`为`count2min=2/count2max=1`。仅此精确组合按展示下限2修正上限，不改原始表文件、不放宽通用奖品校验。原数据和九档实际奖品定义保存在测试样本。

大炮出击仍需建筑所有权、弹药、冷却和原始威力规则，当前明确拒绝；不把任意`buildingId`当普通出击。`reward15`奖池、独立活动参与奖和排行奖仍需后续接入，当前不称整块大合战已全部完成。
