# 普通合战：实现、验收和边界

范围是 `VS_BATTLE` 且 `isTurfWar=false`。使用现有本地 PC、Stub、代理和已有角色；天下割据战、城战、大合战不在此范围。本批原生操作、胜败结算、目标奖励入库、读回、重试和回退闭环通过。原服数值公式与本服兼容规则仍分别标注。

## 服务端

`NormalVs` 接入对手列表、个人战绩、国家战绩、普通战斗、攻防战报、重放、目标进度和领奖。其他战斗类型委托给原处理器。

- 对手来自已有且创建完成、有非空防守编成的存档，最多展示八人；不制造机器人。取前 128 个存档用于本地匹配是本服容量策略。
- 使用本人选中的进攻编成和对手当前的防守编成 0。校验实例归属、锦囊库存、对手资格、费用和请求身份。
- 出战费用按原 `battleCost` 表 category=1、武将品级及半开等级区间逐人相加，原子扣除金／粮／木／铁。不是恶鬼行动点扣费。
- 复用技能／锦囊引擎，过滤 VS 战斗类型。只扣实际发动的锦囊；同一锦囊重复布置不能扣出负库存。
- 双方战绩、积分、资源、锦囊、结算收据、战报和重放同一事务提交。重试重放原收据；换参数复用编号、已挑战的匹配条目、失效对手和他人的重放均拒绝。
- 原生 `NormRewardWindow` 读取目标进度并领奖，使用 `vsBattle_trophy`、`reward06_trophy` 和通用物品入库。每次点击的请求编号由客户端可靠队列外生成；重试不会推进到下一档。调试显式目标调用同时要求目标 ID 与周标识。
- 通过相同的有序角色锁与旧编成接口协调，再进入数据库事务，避免并行打开面板时旧 CAS 存档覆盖或失败。

## 字段来源

下面标为 **bundle** 的是字段及消费方式；不表示原服数值算法已经恢复。

| 字段 | 来源／消费者 |
| --- | --- |
| `battleInformation.battleType/rivalId/itemId/isTurfWar/isBot/deckIndex` | **bundle**：`WebApiClient.executeBattle`、`BattleLogManager.setParameter_as_VS`、`vsSetting.executeSkipBattle` |
| `rivals/bots/updateTime`；对手 `username/country/level/countryRank/record.dailyPoint/gainPoint/deck` | **bundle**：`vsSettingCache.getAdversary`、`AdversaryData` |
| `deck.0…4.baseId/grade`，空槽 `baseId=empty` | **bundle**：`CardSet.setAdversaryCard`、`SettingCardObj.setCardCharacter`；空槽必须显式清除上一对手预览 |
| `open/verificationCode/costs/record.won/lost/dailyPoint/weeklyPoint/vsBattlePoint.level/status` | **bundle**：`CountryRanking.setup`、`setupForSkipBattle`、`NormRewardButtons` |
| 国家 `won/lost/rank/timestamp/neighboring` 及邻国 `countryId/won/lost/rank` | **bundle**：`CountryRanking.setup`，走 `ranking/getRecordOfCountryInBattle` |
| `log/information/process/result`，逐位置 `roundDecision`，`beginBattle/beginRound/endRound/endBattle`，`attackerParam/defenderParam` | **bundle**：`BattleLogManager` 原普通战斗解析器 |
| `result.points.attacker/defender` | **bundle**：`BattleLogManager.Result.setup` 与原生结算点数显示 |
| `information.attacker.resources` 的四资源 `amount/maxAmount` | **bundle**：`ConsumptionResources.setup`、`BattleResultManager`；回传实际扣费后的余额，覆盖本地预扣缓存 |
| `logs/details`、数字战报 ID、战报 `battleType/type/date/winner/rival/rivalId/country/isBot/decision` | **bundle**：`mypageBattleLogUpdateVs`、`mypageBattleLogObj`、`getVsReplayData(int,…)` |
| 领奖 `progress/rewards/toInbox/characters/equips` | **bundle**：`NormRewardWindow.recieve`、`RewardProcessor` |
| `operationId`、调试 `id/week`、匹配有效期／消费标记、内部收据和撤回墓碑 | 本服扩展；不是原服字段证据 |

## 明确的本地规则（原服算法待验证）

逐位置比较技能结算后的攻、防、智之和；同值守方胜，位置胜场较多者胜，胜场相同守方胜。没有把恶鬼 HP 循环套给普通合战。胜方获得 5 合战点、败方 0，日／周积分按 UTC+8、周一换周；目标奖品来自原表。普通战斗不编造额外掉落。`countryRank=none`、排名加分 0、`hierarchy=near` 是兼容占位，不参与胜负或发奖；原服匹配排序、爵位倍率、暴击及完整官位／装备效果尚无恢复证据。`itemId=none`，本批不转移秘宝。

## 问题分开记

本批接入验收发现的服务端问题2项，已修2项、当前范围未修0项；它们是在补齐普通VS时暴露的问题，不冒称原版服务端已有缺陷。原先缺handler属于一组功能缺口，不拆成八个bug。原服公式和完整官位／装备细则仍是规则恢复缺口，不算已修问题。

| 类别 | 现象／根因 | 处理及验证 |
| --- | --- | --- |
| 功能缺口 | 普通合战原先没有结算、匹配和战绩 handler | 补齐上述流程；不计为修了多个已有业务 bug |
| 服务端协议 | 稀疏防守编成只返回有人的位置，客户端保留上一对手卡图 | 明确返回五槽，缺位为 empty；原生切换对手已观察到四个空槽清除；回归覆盖 |
| 服务端并发 | 原生并行请求 `deck/getDecks` 与合战读取，前者报 `state changed concurrently; retry` 并断线 | 共用有序角色锁；原三条并发读请求重放通过，线程回归覆盖双方锁 |
| 客户端补丁 | 可靠请求包装器不能访问 nested-private 闭包，旧 Mono 报 `MethodAccessException` | 仅涉及的四个编译器闭包改为程序集内可见；新增程序集检查；原生出战和领奖均通过 |
| 兼容资源 | `vsSetting`、`vsSettingAssets` 404 | 从固定哈希的归档场景转换；保留原生操作组件；与战斗包共享文件改独立内部名称 |
| 兼容资源 | `mm_17` 及五组对手卡图 404 | 复制已有 PC 音乐／卡图并重命名，保持各品级资源名，标记 `restored_original=false`；不计为原图恢复 |

资源转换／媒体补丁在 `port_ps3_vs_setting`、`build_vs_compat_media`；请求身份补丁在 `build_vs_client`。主包补丁保留其他 26,752 个方法体及 24 个非目标资源条目，安装器以哈希校验和备份支持回退。选择页重叠已按下方记录修正，兼容图标仍不能据此宣称原版美术完整恢复。

## 本地验收记录

1. 从主城进入原生合战选择页。原生并行读编成、费用与战绩通过；对手切换时四个空槽清除上一对手图片。
2. 使用原有进攻编成和已留快照的既有副角色。第一场原生显示胜利，金钱 76,137→76,037，战绩 1胜0败，日／周积分5。并发重放两次同一请求，费用、积分和库存没有重复变化。
3. 战后返回原生目标窗口，显示“防石（大）×1”，点击领取。`item07_0040008` 从0→1，正常 `politic/support_item/getPotions` 读回 `potion0000408.amount=1`。同领奖请求重放不再发奖，下一档保持未达成。
4. 同一副角色调强用于失败前置。第二场原生显示败北，金钱76,037→75,937，本人1胜1败，周积分仍5；守方获得5点。按最新数字战报ID读回该次败北，重放不重复扣费、改战绩或发奖。正常行动点随时间恢复单独保留，不当作重复结算。
5. 回退前封存双方实际快照，用 `python -m tools.local_vs_rollback --checkpoint <private-checkpoint>` 原子逆转12项变更；角色数据冲突时整体拒绝覆盖。金额恢复76,137、奖励0、双方测试战绩和副角色编成／属性恢复；保留3个请求墓碑和全局战报编号高水位。旧出战与领奖请求均被拒绝，正常药品和战绩接口读回一致，重载原PC回到原城。
6. 新增22项测试；58项定向回归通过。全量1090项中1029通过、59跳过，仅2条旧占位总数断言因新接5个原占位接口需更新；更新后只重跑对应两项，均通过。最终覆盖1031项通过、59项原有跳过，没有重跑其余已通过项，跳过不计通过。

主包兼容补丁的哈希回退／重装也已在同一客户端验证。兼容包保留供本机继续操作，不把灰框图标或移植布局记为原美术恢复。私有抓包、存档与角色标识保留在本机，不提交。

## 截图反馈追加：选择页重叠

用户反馈的邻国信息、个人战绩与目标控件压住卡牌，属于兼容场景转换代码问题，单列于上述服务端2项之外；资源包数量仍为8包。

- 根因：`vsSetting.panelPosition_` 仍输出 PS3 的 `Vector3` 类型树。UnityPy 可以回读数值，但 PC Unity 不按该类型恢复字段，运行时使用零向量，整个国家面板及随其重新挂载的目标控件移到中央。改为 PC 的 `Vector3f` 类型树，保留原定位 `(-320,-160,-0.5)`。
- 局部布局：PC `CountryRanking.setSelfRecord` 写胜场数，归档布局的右对齐数值与积分标题相距过近。仅将 `root/countryRanking/myRecord/recordText` 的横向偏移从213调为150，保留文字、绑定和交互。
- 共用网页：普通合战也使用 `reward/reward.html`；原来写死恶鬼讨伐标题。改为共用“目标报酬”文案，保留原桥接和实际目标奖品。
- 原PC验证：邻国区回到左下、个人战绩与积分分开、排行按钮回到右上、卡牌／对手列表不再被覆盖；切换对手仍可操作，目标页打开／返回及共用标题通过。最终客户端留在修复后的合战选择页。
- 验证：新增 `test_vs_scene_binary`，检查实际生成包的PC字段类型、定位、绑定及数值与标签间距；扩展共用网页回归，共2项定向验证通过。本批仅复核受影响界面，沿用先前战斗／发奖验收结果。
- 本地替换前保留场景和网页备份，只清理对应场景旧缓存；抓包确认原PC重新取得200新包。最终场景 SHA-256：`9f0dcc7629fdb32e6f5df5a0425eaf7fbf9e541d37a944958a862a408cc4e508`。替代卡图与灰框图标仍是资源兼容项。
