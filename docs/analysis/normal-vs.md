# 普通合战：实现、验收和边界

范围是 `VS_BATTLE` 且 `isTurfWar=false`。使用现有本地 PC、Stub、代理和已有角色；天下割据战、城战、大合战不在此范围。操作与持久化闭环已通过，但完整玩法仍未交付：真人格差计分、每战技能经验／金钱基数及部分原始技能规则未恢复。2026-11-25 的战斗规则改动见文末，不再把旧临时比较公式当作完成依据。

## 服务端

`NormalVs` 接入对手列表、个人战绩、国家战绩、普通战斗、攻防战报、重放、目标进度和领奖。其他战斗类型委托给原处理器。

- 真人对手来自原 `country_setting.neighboringCountries` 指定邻国中，已有且创建完成、有非空防守编成的存档，最多展示八人。同国和非邻国均排除，结算前重新校验双方当前国别。取前128个存档是本服容量策略。按用户后续要求，`local-test` 不足3个对手时用虚拟CPU补齐；普通服务环境不开放本地机器人。
- 使用本人选中的进攻编成和对手当前的防守编成 0。校验实例归属、锦囊库存、对手资格、费用和请求身份。
- 出战费用按原 `battleCost` 表 category=1、武将品级及半开等级区间逐人相加，原子扣除金／粮／木／铁。不是恶鬼行动点扣费。
- 复用技能／锦囊引擎，过滤 VS 战斗类型。只扣实际发动的锦囊；同一锦囊重复布置不能扣出负库存。
- 双方战绩、积分、资源、锦囊、结算收据、战报和重放同一事务提交。重试重放原收据；换参数复用编号、已挑战的匹配条目、失效对手和他人的重放均拒绝。
- 原生 `NormRewardWindow` 读取目标进度并领奖，使用 `vsBattle_trophy`、`reward06_trophy` 和通用物品入库。每次点击的请求编号由客户端可靠队列外生成；重试不会推进到下一档。调试显式目标调用同时要求目标 ID 与周标识。
- 通过相同的有序角色锁与旧编成接口协调，再进入数据库事务，避免并行打开面板时旧 CAS 存档覆盖或失败。
- 个人日榜／周榜只统计本国玩家的合战胜场；国排名读取各国合战累计胜率。合战排行使用 `localVsV1`，不读恶鬼积分或恶鬼榜。新结算独立记录 `winsByDay`；只有旧版固定5分的历史日期沿用积分除5的迁移读法，机器人2分和官位奖励不再影响胜场数。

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

旧版攻防智求和已移除。当前逐位置比较技能结算后的攻方攻击与守方防御，智略参与技能条件和效果；装备与官位加成、原表暴击和阵营效果接入。空槽、同值守方胜、位置胜场相同守方胜、逐次百分比整数向下取整仍属于本服计算选择。机器人基础2点来自原表；真人基础仍保留旧5点，`hierarchy=near` 仍是占位，不能称格差计分完成。击败对象的 `countryRank.vsBonusPoint` 加到胜方积分。日／周边界采用 UTC+8、周一换周，目标奖品来自原表，`itemId=none` 不转移秘宝；普通战斗尚未发放每战技能经验或额外金钱。

## 问题分开记

本批接入验收发现的服务端问题2项，已修2项、当前范围未修0项；它们是在补齐普通VS时暴露的问题，不冒称原版服务端已有缺陷。原先缺handler属于一组功能缺口，不拆成八个bug。原服公式和完整官位／装备细则仍是规则恢复缺口，不算已修问题。

后续用户核对规则时又发现本PR匹配漏邻国限制1项，已修；服务端代码问题合计3项、已修3项。排行页串恶鬼属于HTML兼容问题，三个合战排行接口原先仍占位属于功能缺口，分别记录在文末。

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

## 排行类别及邻国规则核对

原规则为本国玩家竞争本国排名，普通合战对战邻国玩家。依据为[制作人杉浦一德的直接访谈](https://game.watch.impress.co.jp/docs/interview/523851.html)及原 `country_setting.neighboringCountries` 数据；客户端 `CountryRanking.setup` 同样读取邻国表。天下分け目等活动另有跨区域规则，不由普通VS放开国别代替。

- **服务端逻辑**：之前 `rivals` 只检查建角／防守编成，`execute` 只检查匹配资格，漏了国别约束。现在列表过滤、结算再验；伪造同国／非邻国匹配条目、匹配后更换国别均整笔拒绝，不扣资源和锦囊。
- **功能补齐**：`ranking/getRankersInBattle`、`getDailyRankersInBattle`、`getRankingOfCountriesInBattle` 接入实际合战数据。个人同分并列，支持分页、本期／上期日周榜；国家按实际累计胜率同分并列。
- **HTML兼容**：原生按钮本来分别调用 `HTMLRankingMediator_Battle`、`HTMLRankingMediator_Country`；共用 `ranking_score.html` 把标题、列名及空榜文案写死成恶鬼。现在按原桥接 `unit=kachi` 或 `unit=percent` 与国家标记／标题名识别合战类别，分别显示胜场、胜率；恶鬼继续按其原始标题名识别，未知类别显示通用排行。
- **字段来源 bundle**：个人榜 `entries/myRecord/rankers` 来自 `HTMLRankingMediator.commonOutput/send`；国家榜 `entries/myRecord/countries`、记录 `countryId/rank/score` 来自 `HTMLRankingMediator_Country.send`。国家 `score` 为0…1，原客户端乘100保留两位显示。个人榜原客户端 `unit=kachi`，国家 `unit=percent`。日周榜的本国过滤与国家累计统计时段是当前本服口径，原服完整排期仍待恢复。
- **未恢复**：国家上期榜没有历史快照，返回空榜并显示“上期国家榜尚无归档”；没有把本期数据重复当上期。
- **定向验证**：新增5项业务回归，合战22项、回退4项、共用网页1项共27项通过；随后仅复跑扩展网页及两条路由总数断言，3项通过。HTTP读回个人日／周榜与实际合战进度一致，国家榜47国、胜率取值正确，上期无归档为空。
- **原PC排行复核**：用户确认继续后，原生点开国排名，显示合战47国胜率及本国50.00%；原生本周排名显示本国合战周胜场1，抓包确认请求 `ranking/getRankersInBattle`。每日／本周按钮保留原始绑定；原先错的是共用网页类别文案。
- **本机匹配数据**：当前角色纪伊的原表邻国为 `country24/27/29/39`；本机另外4个角色均属非邻国，过滤后对手为空。旧验收曾使用非邻国副角色，属于修复前的本服兼容前置；其胜败／扣费／发奖证据仍为历史记录，后续出战必须使用邻国角色。
- **空列表兼容修复**：空匹配不会调用 `StatusSprites.setAll`，导致归档场景里的 `1234567890` 测试积分残留。清空两处积分示例，在原 `TextMesh` 名称位置写“暂无邻国对手”。原PC重载后提示正常，测试数字消失，出战按钮禁用；场景包回归通过。最终场景 SHA-256：`c8cb6c6a290482d35eac4389b56e59c9101c66df019f72c8d0032078b2c93390`，旧包备份保留。

## 本地机器人补位

用户随后要求直接生成机器人供流程继续。`local-test` 真人不足3个时补至3个CPU，使用本人进攻编成0的已有卡图与武将快照、原表邻国及三个数值强度；不额外注册账号或持久化虚拟玩家。机器人本地结算同样扣费、计战绩和胜点，原服机器人的生成／奖励规则未恢复，本实现是明确的本服调试策略。

- **bundle**：`AdversaryData.IsBot` 由 `level<0` 判断；负等级名称通过文案键查询。`bots` 使用原 `item01.nameId`、等级-1和五槽编成，原客户端显示CPU。实际战斗、战报均携带 `isBot=true`。
- 对手快照存于本次匹配条目，结算使用冻结快照并重新验邻国。虚拟ID只锁本人存档，拒绝真实／机器人身份互换、伪造条目、过期条目和非本地机器人请求。费用、积分、收据和全局战报编号仍同一事务提交；重复请求重放原收据。
- 新增4项机器人回归；合战26项、回退4项，共30项通过。覆盖本地补位、普通环境关闭、虚拟ID不建SQL玩家、扣费幂等、战报标记和失败回滚。此前网页、路由计数和实际场景包回归结果继续保留。
- 原PC出现3个CPU对手并可出战，实际胜利结算扣760金，战绩1胜1败→2胜1败、胜点5→10；原生流程还领取一档目标奖，三张强化素材卡使库存20→23。相同出战请求重放，费用与战绩不再变化；数据库玩家数始终5。
- 用公共回退工具恢复本次15项变更，金额74,517→75,277、卡库存23→20及原战绩／领奖进度恢复，保留2个旧请求墓碑及实例编号高水位。旧机器人出战被拒绝；重新读取仍提供3个CPU。机器人功能和兼容包保留供后续使用。

## 履历联机中断修复

用户反馈点击合战履历断线，本次在同一PC复现。六条请求均为HTTP200，客户端却记录 `battle/getVsBattleLogs error = exception error`，不能据200判通过。

| 分类 | 根因与修复 | 验证 |
| --- | --- | --- |
| 服务端协议 H-1 | 面板预读普通VS、strategy、turfWar各自攻守六组记录。后两类原回包缺 `turfWarResultLogCount`，原回调无守卫拆箱double，空记录同样断线。补入契约，空占位返回0.0；VS分支不消费此字段，契约标为条件可选 | 原失败六请求重放；原PC履历打开并显示已有两条记录，不再断线 |
| 服务端协议 H-2 | 履历误用战斗协议：攻守类型应是attack/defense，五局结果应从查看者视角映射为win/lose，CPU名称应是文案键。修正履历投影，旧CPU收据按既有译名找回文案键，新收据保存键；不改原战报的attacker/defender胜负 | 原PC显示一胜一负及对应圆圈／叉号；回归覆盖双方视角、空槽、普通与旧版CPU收据、读操作不改战报。日期原样显示，当前按UTC+8输出年/月/日时分，格式是本服选择 |
| 兼容代码 C-H1 | 从mypage点战斗重放时，两个移植场景内嵌的三份字体／材质节点同名，Unity报another asset bundle with the same files；此时重放API尚未发出。给战斗副本独立文件名，并同步预制件外部引用，避免引用到mypage的裁剪副本 | 实际场景及预制件二进制回归检查13,315个对象内容保留、跨包引用一致、与mypage无同名节点；原PC验证另记下方 |
| 缺资源 A-004（旧项） | 城内任务图标mission_000024原为404，另用已安装mission_000013改名生成兼容图标 | 已装入本地；不是履历断线根因，不当作服务端bug；不宣称原图恢复 |

普通合战服务端问题累计 **5类，已修5类**：此前3类加本轮H-1/H-2。同根因字段映射不拆成多个bug。天攻／天防仍只有空历史占位，本轮只修其影响整个履历面板的读取协议；相关战斗玩法未实现，原服公式和官位／装备规则的恢复缺口继续保留。

字段证据均来自 **bundle**：`mypageBattleLogUpdateStrategy/<load>::<>m__82A` 与 `mypageBattleLogUpdateTurfWar/<load>::<>m__82D` 直接读取count；`mypageBattleLogItemUpdate.getResultString/resultDetail` 比较attack/defense和win，对isBot名称调用MessageTableAccessor。`botNameKey` 是本服收据元数据，日期排版为本服策略。

本轮新增5项回归：普通VS2项、空履历1项、实际战斗包2项；共52项不同的相关测试通过（28项VS、14项嵌套占位、8项契约、2项实际包），契约交叉检查无问题。未重跑无关全量回归。已有两条战报实际HTTP读回与SQL收据一致，余额、库存与VS账本未变化。

兼容包构建工具为 `namespace_bundle_dependencies`，战斗依赖主构建器已同步输出成对场景／预制件。现有包可按以下顺序生成候选，核对哈希后备份、安装并只清对应缓存；不会改写输入文件：

```powershell
python -m tools.namespace_bundle_dependencies --source <scene> --source-sha256 99b4e1029a81d75f74403c00cf32009a3e4e374fce109916a320cb84619f0c99 --namespace vs-replay-scene --output <new-scene>
python -m tools.namespace_bundle_dependencies --source <prefabs> --source-sha256 3773bd1e6a24e5301cb36b4de23bfea518ce3d783474bc2cf7975174f3fb77d6 --namespace vs-replay-prefabs --dependency-manifest <new-scene-manifest> --output <new-prefabs>
```

本机最终候选SHA-256：场景`ca0d03cc6a52f8c93f2dbe16f0af0feb2401f25f69bef3d9d18d381084c57292`，预制件`c6e6fb2f93a637927338267d4d25a32286c727ca20b4019344feb8776de29ea1`。任务图标新补1包；本轮另改已有战斗2包，不算新增缺包数。游戏包、私有存档和抓包不提交。

原PC最终验证：履历显示已有一胜一败，点击“合战再生”实际发出 `getVsReplayData(type=vs)`，正常显示战场、五局结果和败北页，结束自动返回履历；本次会话WebAPI/异常错误0。重放后再次检查数据库，余额、库存及整个VS账本与操作前一致，没有再次结算或发奖。天攻／天防没有历史仍不可用，不将其空占位当玩法已实现。

重放仍有6个非阻断原始媒体包404：`chara1_09002_01/09004_01/09006_01/09008_01/09009_01`及`mm_14`。客户端能继续播放到结果，缺图使用其现有空位效果；原媒体未恢复，不计服务端错误，也不由此扩称原美术验收通过。

## 战斗规则补齐（2026-11-25，未完成整套玩法）

旧实现把攻击、防御、智略相加决定每局胜负，装备和官位不参与计算。现在接入以下实际数据；操作闭环通过不代表下表未恢复项已完成。

| 内容 | 当前处理与来源 |
| --- | --- |
| 单局比较 | 攻方攻击比较守方防御；[制作人直接访谈](https://www.famitsu.com/news/201204/19013389.html)说明攻防智的用途。五位置胜负由原客户端消费；平局守胜及取整为本服选择 |
| 武将技能／锦囊 | `battleType` 过滤 VS；category 是效果分类，不限制发动方。条件读取实际阵营、上一局胜败与累计胜败。补吸收、互换／防互换、复制、恢复、随机范围／单选、特定技能发动次数等解释。未支持规则在扣费前报 `no stub response`，不静默略过 |
| 装备 | 同槽真实装备的基础与 Add 三围、已学且品级允许的战斗技能进入计算；拒绝非本人、重复或无武将的装备分配。不是为测试写固定加成 |
| 官位 | 已保存 `countryRankId` 对应原 `countryRank` 的攻／守三围比例、对手 `vsBonusPoint`；并返回原客户端 `information.<side>.honor`、卡片 `bonus.countryRank.{atk,def,int}`。自动授予官位规则未接入 |
| 暴击 | 原 `defines.critical_activate_ratio=0.1`、`critical_effect_ratio=1.5`；技能修正概率／倍率，结算过程返回真实 critical 标志 |
| 发动上限 | 原 defines：武将技能最低5%、最高95%，装备最高100%，正负修正各最多30个百分点；负发动率定义仍禁用 |
| 阵营 | 原 `commonEffect` 的普通攻／守阵营匹配效果：攻方攻击、守方防御各加25%；未将活动或国技行无条件套用 |
| 积分／目标奖 | 原 `battle_point_bot=2`；对手官位附加分取原表；`vsBattle_trophy`→`reward06_trophy`→真实物品发放。日胜场独立保存，不再按变化后的积分除5 |

新增响应字段来源均为 **bundle**：`BattleLogManager` 的 Honor／Character／ParamBonus、`BattleEventList_RoundSkill` 的 `eskill` 识别、`endRound` 的参数／critical；内部胜场账本、严格拒绝策略为本服设计。表的含义与原服具体运算先后仍分别标注；每个已读取数值不自动证明原服完整计算顺序。

### 这批服务端问题与未修原因

已有业务代码根因新增3类、修3类：①三围求和代替攻防比较；②编成漏装备和官位（同一投影缺口）；③排行榜把积分当固定5分胜场。加上前批5类，普通VS累计8类已修8类，仅指这些有证据的具体根因。新技能动作、官位投影和规则审计属于功能补齐，不按技能条数膨胀 bug 数。本批实现期间还修正空对手互换越界／复制归零、category 被误作攻守限制，均在提交前修复，不再另加到累计业务缺陷。

以下是尚未交付的规则／功能缺口，**不是资源包404**：

| 未完成 | 原因与当前行为 |
| --- | --- |
| 真人格差计分 | defines 只有1.1／0.9／-15阈值，缺少比较指标和各档奖励公式。保留原5点／near兼容行为，未宣称修复 |
| 每战武将／装备技能经验及金钱 | 表中只有经验升级阈值，没有战斗基础奖励；[制作人访谈](https://www.4gamer.net/games/150/G015000/20121026029/)确认攻守经验存在差异，但无数值。不编造每战收益；1条武将和4条装备的奖励倍率技能明确标为 `unimplemented_reward_base`，装备它们时整场扣费前拒绝 |
| 161条技能无描述、4条描述无法完整解释 | 原始安装表不能提供完整语义；4条为 `skill1_06403_01/08545_01/09067_01/15255_01`。不能把无方向的数值文字猜成加攻或减防；保留待恢复，实际装备遇到时拒绝 |
| 随机效果原始分布、国技来源、完整叠加优先级 | 随机范围和单选目前采用均匀分布；没有国技授予生产者时条件值为0。上述原服分布／流程未还原，编译可解释不等于完整规则一致 |
| 出战前加成预览 | 实际战斗数据含装备／官位，但旧 `getDeckBonus` 仍空占位；选择页合计暂未反映新加成，待接其原字段，不影响已验证战斗收据 |

只读审计：`python -m tools.audit_vs_rules --tables <installed-tables> --output <private-report>`。安装表本轮结果：武将3323条可解释、20条原文无效果、161条缺描述、4条未解释、1条收益未实现；装备71条可解释、4条收益未实现；正常G2／G4／G6获取池154／205／134条均可解释。此处“可解释”仅为静态动作和条件覆盖，**不等于结算／原服还原完成**。报告包含源表SHA-256，完整游戏表及私有报告不提交。

### 原PC操作、入库和回退

在既有角色上留最新快照，调试生成一件真实装备并通过正常 `deck/setDecks` 布置；临时配置20级攻击技能和原表15%官位，将周积分留在8点。原PC点击普通合战后胜利，显示7次技能发动、2点战绩；收据包含武将和装备技能发动、真实官位加成。五人战斗初始总值为攻击5452／防御3776／智略3048，选择页未补加成预览的差异单列如上。

提交前复核发现上述7次将4个阵营公共效果也计入了技能数；收据中的武将／装备技能共3次。已改为只累计 `Skill`，阵营不计数，定向计算与恶鬼关联回归通过；计数显示待下次原PC批次回归，原战斗收据不篡改。此为本批引入并修正的统计错误，不增加累计业务缺陷数。

实际扣760金（73267→72507），周积分8→10；正常读回与数据库一致。战果页点击后自动打开原生目标窗口，正常领取三种强化素材各1件（`item01_0154601/0156201/0156701`），库存新增3张武将；同一领奖意图重放不重复发放，下一档20点未达成。

封存本次实际变更后原子回退：装备、技能、官位、编成、费用、积分与奖励全部恢复；保留自然行动点恢复、版本、退休实例编号和两条操作墓碑。旧战斗／领奖 HTTP 重放均拒绝；原PC重新加载回主城，金钱73267。回退使用最新前置快照，未覆盖此前用户正常游玩。相关58项不同测试通过（VS计算16、普通结算30、回退5、恶鬼关联6、原表审计1）；不重复执行已通过的无关全量测试。

资源单列：本次新增发现技能牌2包404，分别 `skill1_01145_01`、`eskill1_01003_01`；原媒体未恢复，但原客户端仍完成战斗、结果和领奖。原有卡图、BGM等缺包不重复计新增；本批没有新增资源替换包，资源问题不计入服务端8类已修。
