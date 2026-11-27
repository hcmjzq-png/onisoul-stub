# 主人物语试玩 A 组后端修复（2026-11-26）

服务端已修：复刷进行中进度按当前 run 投影；恶鬼遭遇通知持久保存并按获将演出／战斗优先级发布。2026-11-27 补齐 PR #137 的三项评审细节。客户端待批次回归，未部署、未操作客户端或数据库、未合并 PR。

## 范围与证据

- 基线：`origin/main` / `30a37f440cee4e7d9818cf24be30b754ae905c33`，已含 PR #133/#134/#135/#136。
- 仅修改 `app/business/story_quest.py`、`app/business/raid_encounters.py`，新增独立测试和本报告；B 组的脚本、资源、教程、战斗公式、BP 与恶鬼战斗发奖模块均未改动。
- 实机现象依据本次派单提供的归档报告摘录：复刷普通战斗后客户端用被投影成 15 的 `expectedStep` 继续探索；同格 2/3/6/7 事件覆盖新生成的恶鬼提醒。仓库 `docs/analysis` 未检索到单独命名的本次试玩原始报告或 `stale story step` 日志，未将本轮请求测试描述为新增实机抓包。
- 代码证据：基线 `getChapterData` 的 `complete` 分支覆盖 run 的真实 step；基线步进先生成恶鬼，再以 `kind not in {2,3,6,7}` 限制回包，下一步已有活跃目标时不再生成事件。
- 既有字段来源见 [API 字段记录](../api_schema.md) 和 [恶鬼玩法记录](raid-gameplay.md)。本轮不新增线上的响应键。
- 2026-11-27 续派单转述的反编译核对结论：客户端仅 `eventType == 3` 会执行 `onEventCharactor` 预载武将大立绘与原版登场语音。因此修正原提交 `169366f` 将获将格改写为 8 的兼容策略；本轮未操作客户端或新增实机抓包。

## 修复行为与字段来源

| 部位／字段 | 处理 | 来源与边界 |
| --- | --- | --- |
| `getChapterData.areaN.step/complete/maxStep` | `full_rewards` 下，未完成 run 返回真实 step；已完成或无 run 返回 0；complete 仍只代表历史通关 | 既有字段 **bundle**；复刷读投影为本服兼容修复；schemaVersion 1 保持历史投影 |
| `executeQuestEx.eventInfo.eventType/eventScript` | 可发布付费格返回 `8.0` / `stq0_800000_01`；获将 3／道路战 6／Boss 7 始终保留原事件，通知继续 pending | 既有字段 **bundle**：`QuestScriptCommand.onEventRaidBoss/onEventCharactor`；延期优先级为本服兼容策略，原服时序 **待验证** |
| `eventInfo.encountInfo.monsterId/monsterLevel/entry.owner/index` | 发出前重新读取活跃目标，不保存旧 index 作为可再次攻击的身份 | 既有字段 **bundle**；index 随攻击推进的权威状态继续由原恶鬼模块管理 |
| `rewardInfo/bonusInfo/toInbox.reward/bonus` | 2／3 格完整保留正常发奖、收集奖励和满仓转投；仅 2 格可同时将主事件发布为 8，3 格保留原演出脚本 | 既有字段 **bundle**；道具格“先播奖励再播恶鬼”交由 B 组脚本验收，获将格保留原生预载路径 |
| `localRaidV1.encounters[boss].storyNotice` | `{owner, boss, status: pending/published}` 跟随当前目标保存；发奖替换 player 后重新取引用 | 本服内部存储，不是 bundle 响应字段；通知状态策略 **待验证**，无批量迁移 |

通知直接附着在恶鬼目标对象上，而非章节 run 或攻击 index 上。普通攻击更新 index 时通知保留；删除或重新 spawn 会移除旧对象；已击破／已过期目标在下一次付费步清理通知。pending 在获将／战斗格留存，在下一非 3／6／7 付费步消费为 published，不额外扣物语点、不重复 spawn、不重置 HP。pending／published、发奖和保存的 operation 响应都在现有 story 原子事务内提交。

旧存档在探索写事务中按需读取所有 run 的 `paidSteps.raidEvent` 与对应已存 operation 响应。仅当前存活目标匹配 owner、boss、level，旧 index 不大于当前 index、`paidSteps.createdAt` 与 `limitDate - integer(limitTime, 1)` 对应的生成时刻相差不超过 1 秒，且旧 response 非 8 时，补入一次 pending。1 秒容差覆盖步骤取时与 spawn 取时跨秒；无效历史 createdAt 跳过，非法 limitTime 与原 spawn 一样转为 ValueError 业务失败，事务回滚，避免 TypeError 500。历史 paidSteps 和 response 不修改，发布用当前 index；目标上的 published 标记阻止重复补发。生成时刻校验仍排除超出容差的旧目标，未批量读写任何数据库。

`expectedStep` 严格校验、首通／重通／收集幂等键、旧 story run 的结构与恶鬼战斗逻辑均保持原有实现。

## 定向验收

`tests/test_story_playtest_a_fixes.py` 使用真实 `build_registry` 分发、内存原子提交与已归档原表 fixture；可通过私有环境变量 `ONI_PLAYTEST_A_TABLES=<original-tables>` 额外只读原始表目录，走真实默认 manifests 的 `TableCatalog`。没有启动临时服务或数据库实例，也没有复制客户端。

| 场景 | 断言 |
| --- | --- |
| 首通→领奖→复刷普通战斗→重建服务→双读接口→继续探索 | `getQuestProgress` 与 `getChapterData` 均为 4，complete 为 1；用读回的 step 成功推进到 5，伪造 expectedStep=15 仍拒绝，首通账本不变 |
| 终点／旧存档 | pending Boss=15、won_unclaimed=15、completed=0、历史完成但无 run=0；schema1 历史完成仍为 15；读接口无写入 |
| 同格 1／2 | 发 8；2 的 rewardInfo、bonusInfo、转投层与发奖收据完全一致；重试响应逐字段不变、下一步不重复通知 |
| 同格 3／连续获将 | 保留 type 3 与原演出脚本，完整 rewardInfo／bonusInfo／转投；通知跨重登及连续 3 格仍 pending，下一 2 格以最新 index 发 8；稳定操作重试不重复发奖或消费 |
| 同格 6／7 | 保留原战斗并可打完；pending 恢复不重复扣点；连续道路战继续延期，下一道具格或其他可发布格发 8；章末 Boss 领奖／重登后可在下一章发 8 |
| 引用与 index | 奖励发放后显式重建整个 player 并推进目标 index，发布使用重建后最新值；道路战后 index 更新不影响 pending，HP 不重置 |
| 原子性／幂等 | spawn 或消费时模拟 CAS 失败全部回滚；8 个并发稳定 operation 重试只扣一次 MP 并重放同响应 |
| 旧隐藏通知 | 旧 paidSteps／response 保持原样；读接口不迁移；下一可发布付费格按最新 index 补发一次；owner／boss／生成时刻／未来 index 不匹配、已经发布均不补发 |
| 旧通知取时与类型防御 | createdAt 相差 -1／0／+1 秒可补发，±2 秒不补发；补发遇 3 先保留获将事件；字符串／None／零／负数／布尔／字典／NaN 时限均返回业务错误且整个玩家不变 |
| 结束目标 | pending 及旧隐藏通知在击破／逃走／删除后均不发布，不复活旧目标 |
| 原始表协议预检 | 真实 TableCatalog＋完整 build_registry 完成首通、复刷战后读回与原表奖励格恶鬼提示、稳定操作重放 |

## 预检结果

- 2026-11-27 定向测试：15 项全部通过，6.289 秒（含真实原表 TableCatalog 的完整 registry 用例）；本次新增 3 项评审回归并调整获将场景的既有断言。
- 原提交 `169366f` 的原始表只读 `tools.story_stage22_preflight.table_check(TableCatalog(...))`：136 行奖励、103 个运行奖励引用、60 项必需区域奖励、677 项可能物品；quest/chapter 引用 8/40；unsupported=0、missingReferences=0、manifestBypassed=false；本次未变更原表。
- 原提交首轮全量发现 4 项历史测试模拟的恶鬼事件缺少 `encountInfo`；通知入口改为只绑定完整目标身份后，这 4 项失败用例定向重放全部通过；未修改历史测试文件。
- 原提交全量：1621 项，195.145 秒，**0 failures / 0 errors**，71 项条件跳过。2026-11-27 本次全量（设置上述原表预检环境变量）：**1624 项，205.725 秒，0 failures / 0 errors**，71 项条件跳过；定向 15 项全部执行。既有 ResourceWarning 不影响通过结果。
- `python tools/contract_check.py`：402 端点、392 调用边、111 批次，0 issues。
- `python tools/check_public_config.py` 与 `--staged`：均为 **0 findings**；暂存差异人工检查，只有本报告、独立测试与两份允许的后端文件；`git diff --check` 通过。

## 剩余验收与回滚

本轮只覆盖派单的问题 1 和问题 5 后端部分，两项真实业务 bug 及其评审修正。客户端脚本对道具奖励与恶鬼的播放顺序由 B 组交付，合并后在既有本地测试端做批次回归；未宣称本轮已完成原 PC 实机验收或线上部署。新增兼容策略分歧已按派单提供的客户端证据修正：获将事件必须保留 type 3 才执行原生大立绘／语音预载，恶鬼提醒顺延。新增通知状态和延期时序均按本服兼容策略标注，原服精确时序继续待验证。

交付是独立 feature 分支的未合并 PR；owner 审批。代码可用对应 commit 的 `git revert` 回滚；新增 storyNotice 是旁路内部元数据，旧版本忽略它，不需要改库恢复。
