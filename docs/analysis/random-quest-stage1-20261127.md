# 幻梦空间一期（Item #47，2026-11-27）

交付：服务端 `random → quest_2` 五路线探索、原表宝箱、周榜/累计榜接入；客户端待批次回归。基线 `71c85677`，本 PR 不部署、不操作本地运行目录/数据库、不修改客户端二进制、不合并。

## 证据与内容包

- 只读核对调度蓝图第 5 节，以及 2014 PC `QuestTypeSelector.cs`、`QuestRandomSelector.cs`、`QuestDataCache.cs`、`QuestAreaTableAccessor.cs`、`QuestScriptCommand.cs`、`PluginQuestStepHelper.cs`、`PluginRunner_DoDreamSpace.cs`、`WebApiClient.cs`。指定反编译目录没有 `QuestTreasureBox*.cs`；宝箱消费代码实际在 `QuestScriptCommand` / `PluginQuestStepHelper` / `HTMLTreasureMediator`。
- 从本地只读原始表导出目录提取，仓库内自包含 `app/business/random_quest_data/`。12 张索引/路线/奖励/宝箱文件保留原文件字节；其余为未修改字段值的原行子集，含国家分发、物品/参数依赖与原怪物。
- `manifest.json` 为每张表记录包内 SHA256、原始完整文件 SHA256、行数及 whole/subset 类型；包内 `.gitattributes` 固定字节，避免 Windows 换行转换破坏摘要。运行时先校验全部摘要再开放 handler。
- `quest_2_index` 25 行中启用 5 行：`1_1` 至 `5_1`；5 张路线各 501 section，`[9,1] × 250 + [-1]`，有效步数各 2500。难度 1..5 消耗分别为 `3/3/4/4/5`，每轮总消耗 `7500/7500/10000/10000/12500`。终止哨兵不付费、不抽事件。
- 所有正权重事件、首通/重刷奖和国家展开引用均可解析；`random` 奖励引用 0 悬空。9 组 `reward11_bronze/silver/gold_001..003` 完整保存各 10 个槽位（有效槽分别 10/8/9，空槽不改写）。不导入或改写 `quest_4` 悬空奖励。

## 路由与状态

`app/main.py` 在既有关闭模式包装器之后挂载 `RandomQuestService`。明确 `questType=story`、其他模式、非幻梦战斗的请求参数和返回对象直接交还前一 handler。原生不带模式的 `getQuestProgress` / `getQuestEncount` 保留原返回，再追加独立 `random` 投影。`random2/event/event2/event3` 的菜单关闭回包保持 `questIds={}`。

入口探测只校验会话，不加载/保存玩家。实际探索和业务读接口要求已创建角色及可信任务解锁资格。各路线 run、累计已付费步数、周回完成次数都存于独立 `randomQuest`，不写 `storyQuestMvpV1`、`storyRewardIssuancesV1` 或物语完成事实。

状态机：`in_progress → pending_battle / pending_treasure → in_progress`；第 2500 步原 Boss 胜利后为 `won_unclaimed → completed`，下一次付费探索建立新 run。败局原子结算一次，下一次探索从第 0 步建立新 run；已累计榜分保留（本服策略，待验证）。未解决遭遇或未领取终局时拒绝切换路线。未领取宝箱再次探索只回显原遭遇，不再次扣行动点。

每次付费探索要求稳定 32 位十六进制 `operationId` 及 `expectedStep`；可选 `runId` 进一步拒绝旧周回请求。`executeQuestEx2` 共用同一逻辑步/操作账本，不能跨接口双扣。同一 expectedStep 的不同操作并发仅一次成功。行动点自然恢复复用既有逻辑，费用来自当前原表路段。

玩家仅保留 32 条近期步骤回包及每路线至多一个近期战报；较早步骤永久精简记录留在 `shared_records`。已压缩操作再试返回可恢复拒绝，不能借旧 ID 发起新步骤。开箱、战斗、完成收据分别按玩家+可信实例/run 定址保存；完整旧战报不永久塞入玩家 JSON。满仓包裹及包裹来源继续由既有收件箱账本持久保存，不删未领取交付。

## 宝箱与原子性

type 9 原载荷 `[weight,9,script,rewardId,freeChance,keyItemId,keyCount]` 完整冻结在可信宝箱实例，绑定玩家、run、step、内容版本与奖池摘要。请求严格遵守 `WebApiClient.openTreasureBox`：`treasureId` 为数值；`useItem={}` 是徒手，`useItem={原钥匙ID:原需求数量}` 是用钥匙。

用钥匙先校验精确品类/数量和库存，100% 打开；徒手按原参数 `10/5/2` 百分比掷骰。成功或失败均消耗该遭遇，失败也写永久结果。换方法重试已消耗箱拒绝；同方法重试复用原响应。错误钥匙、钥匙不足、伪造/跨玩家/旧 run 实例、内容摘要变化均在扣费前拒绝。

库存扣钥、`grant_or_parcel` 发奖/满仓整包转投、run 状态和永久开箱收据在同一 `state.atomic` 中提交；异常和提交冲突全部回滚。奖励组和国家展开复用既有纯抽样规则，独立发奖入口不调用物语的 issuance 方法。原奖池数值不改写；命名组按相对权重抽一个槽，数量闭区间抽取是本服版本化策略，待验证。

## 排行与用魂

每个成功付费步骤在同一事务更新当前 UTC ISO 周和累计榜，各加 1 分。共享榜保存所有实际参与玩家，无 `state.player_ids()` 的 128 人枚举截断；分数降序、玩家 ID 字典序处理同分（本服策略，待验证）。旧周记录留存，可用内部 `period=YYYY-Www` 或 `lifetime` 查询；没有编造原服赛季时间或排名奖励。

`getRandomQuestRanking` 原生读取的是根 `score`、`rank`，不是 `step`；未参与为 `0/-1`。额外 `period/ranking` 是本服可检查扩展。查询只读取玩家及共享榜，SQL 仅 SELECT，不走会 INSERT 预留记录的 `state.atomic`。共享榜只读适配器放在独立排行模块，是本任务文件边界下的实现例外，未改公共状态层。

`useSoulToStep` 在 PC WebApi 中存在 `lotteryId + questType` 声明，但全目录没有调用 `getOnikujiGoStep` 的原生业务代码；找到的幻梦自动流程调用 `executeQuest`（HTTP `executeQuestEx`），`executeQuestEx2` 也仅有声明。未发现可信魂消耗依据，故 random 用魂前进保持清晰可恢复拒绝，普通探索可继续。

## 回包字段来源

| 响应字段 | 来源与边界 |
| --- | --- |
| `openQuest.questType/questIds/addWork` | bundle：既有菜单和 `QuestDataCache` 契约；5 个 ID 来自启用索引；`addWork=false` 为本服无菜单写入策略（待验证） |
| `getQuestProgress.random.last/current.{quest,chapter,area,step}` | bundle：`QuestDataCache.setQuestParameter` / `PluginRunner_DoDreamSpace.onQuestProgress`；数值为可信存档投影 |
| 完成 flags `quest_2_000N.chapterN`、`area1.step/maxStep/complete`、`complete/clearCount`、领奖 flags `chapterN` | bundle：既有 selector / `QuestDataCache` 消费结构；完成/周回语义是本服策略（待验证） |
| `executeInfo.step/missionPoint/now` | bundle：`QuestScriptCommand` / `PluginQuestStepHelper`；`executeInfo.runId` 是本服扩展（待验证） |
| `eventInfo.eventType/eventScript`、`encountInfo.monsterId/encountId` | bundle：`QuestScriptCommand.updateEvent/onEventEnemy`；事件/怪物由原表，实例 ID 由本服分配（待验证） |
| `treasureInfo.treasureId/rewardId/keyItemId/keyItemCount/haveCount` | bundle：`QuestScriptCommand.onEventTreasureBox`；实例 ID 生成规则待验证，其余是原表/库存投影 |
| `rewardInfo/bonusInfo`、探索 `toInbox.reward` | bundle：`QuestScriptCommand.processStepEvent`；本服按原引用选奖、满仓转投策略待验证 |
| 开箱 `open/reward/toInbox`、`item` | bundle：`QuestScriptCommand.openTreasureBox`、`PluginQuestStepHelper.onOpenTreasure`；`item` 按其 PotionTableAccessor 消费投影为 potion 参数 ID；掷骰算法/字段关联仍待原 PC 批次实测 |
| 战报 `log/information/process/result` | bundle：复用既有 `StoryCombat` 原生战报；HP/形象/名字来自 `monster_random_1`，缺失敌方 atk/def/int、最大回合、两倍伤害额外奖阈值是显式本服兼容配置（待验证），配置冻结到 run |
| 完成 `reward.area/chapter/quest`、`toInbox.area` | bundle：`QuestScriptCommand.processQuestResult`；首通/重刷原奖励列保持，周回发奖策略待验证 |
| `getQuestBossPunish.script` | bundle；当前无新增惩罚演出，返回 `none`（本服策略，待验证） |
| `getQuestEncountWorks.entry/random` | `entry` 复用既有结构；`random` 是本服待恢复事件扩展（待验证），不声称原客户端原生消费 |
| 排行 `score/rank` | bundle：`QuestDataCache.cacheRandomQuestInfo`；`period/ranking` 与条目 `playerId/name/score/rank` 是本服扩展（待验证） |

## 验证与未验项

- 独立测试覆盖：五难度全表/路段/消耗、0 悬空引用、真实原怪物战报、暂停恢复、原表 2500 步终局及新周回、重刷奖池、100 次同/不同操作并发；9 组奖池全部槽位与摘要、用钥/徒手成功失败、缺钥/伪造/过期拒绝、100 次并发无双扣双发、容量不足转投、事务回滚；多玩家分期/累计榜、同分顺序、180 人无截断和纯 SELECT 查询。
- 既有 `tests/test_local_quest_menu.py` 仅一个过期断言由协调器追加授权更新：`random` 期待 5 个启用 ID，其余四类继续空表。没有改其他并行任务文件或主线实现。
- 原版 WebApi 探索请求没有 `operationId/expectedStep`；仓库旧 `OniNativeStory.CurrentStep` 兼容源码仅处理教学物语，不足以证明当前幻梦客户端已注入正确意图。必须由后续客户端兼容/批次回归验证这些字段；本 PR 遵守禁止修改客户端二进制和本地运行目录的边界，旧请求安全拒绝，不伪造 nonce。演出、图标、原脚本/怪物资源的原 PC 可达性也未据此宣称完成。
- 此处测试使用既有单测内存存储，不启动客户端、MySQL 实例、容器或临时游戏服务。没有真实数据库大小/读写耗时测量，也没有云端部署/健康检查。
- 测试统计：新增 33 项（探索/排行 20、宝箱 13）；既有菜单 8、物语 MVP 47、Stage 2.1 8、Stage 2.2 14、响应形状 8，共 118 项。联合运行 159.163 秒，117 通过，唯一失败是新增周回测试误把中途 `checkCompleteQuestEx` 的空奖励回包断言为拒绝；按既有原生契约修正该测试后，失败项与扩充的 story 透传项定向重放 2/2 通过（0.172 秒）。当前全部 118 项的最近执行结果通过，0 未解决失败、0 错误；遵守小修不重跑已通过无关检查的规则，未再次整轮执行。
- 联合回归命令：`python -m unittest tests.test_random_quest tests.test_treasure_box tests.test_local_quest_menu tests.test_story_quest_mvp tests.test_story_stage21 tests.test_story_stage22 tests.test_response_shapes`；定向重放：`python -m unittest tests.test_random_quest.RandomExplorationTests.test_repeat_clear_pool_and_per_run_completion_receipt tests.test_random_quest.RandomExplorationTests.test_story_routes_and_other_modes_delegate_same_request_and_response -v`。
- 内容实证：包内 25 张表、5323 行逐行与只读原始表比对完全一致；暂存 Git blob 的全部 SHA256 与 manifest 相符。契约检查：402 端点、392 调用边、111 批次、0 问题；公开配置检查 0 findings；编译检查通过。
- 内存存档采样：第 500/1000/1500/2000/2500 步 `randomQuest` UTF-8 JSON 分别为 `12443/12473/12507/12507/12418` 字节；近期步骤收据固定 32 条。领取并开始新周回后，永久步骤收据共 2501 条（共享表精简记录），玩家无旧战报副本。此样本用可控真实原表事件与测试战报完成长程测试，独立测试另覆盖真实战斗；不外推为实际 MySQL 延迟或全量账号大小。

下一批接口：在取得魂消耗与业务调用依据后恢复 `quest/useSoulToStep`；当前客户端优先验证 `quest/executeQuestEx → battle/executeBattle / quest/openTreasureBox → checkCompleteQuestEx`。`random2` 与历史活动继续关闭。
