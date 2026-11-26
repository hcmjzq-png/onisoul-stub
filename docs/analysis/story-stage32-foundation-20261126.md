# S08 / S12 第3.2步内容驱动底座验收记录

本批只新增独立文件：覆盖8篇40话400章6000 section，生成400份章节模板与真图替补映射；业务路由未挂载、客户端补丁仅有精确规格、未合并、未部署、客户端待批次回归。依照本任务的零冲突约束，本记录作为S08.1/2/3/4与S12.2/3的独立增量台账，不修改公共系统台账或已有源码。

## 数据来源与可重现入口

`config/story-campaign-manifest-s32.json` 由原始 `quest_1_index`、`quest_1_0001..0008`及对应reward表、`quest_1_indexMessage`、`monster_story_1`、`monsterMessage`直接生成。sourceFiles只含表文件名和SHA256，不含机器目录；不改server_tables.tsv、不注册生产加载器。

```text
python tools/story_campaign_manifest_gen_s32.py --tables <tables> --output <new-manifest.json>
python tools/story_campaign_template_gen.py --manifest config/story-campaign-manifest-s32.json --tables <tables> --art <existing-original-raster-root> --output <new-templates.json>
```

两个工具均只读来源，以exclusive创建新输出，拒绝覆盖既有文件。模板生成前比对所有真表SHA；真表改动后应先重生成总清单。Pillow仅属于已有离线媒体工具依赖，不是服务端运行依赖。输出无Unity资源包或客户端DLL，后续仍须独立编译及实机播放验收。

清单里 sectionColumns 明确压缩行的列序；eventSets去重保存**原正权重事件的完整七元数组与槽号**，不复制成6000份重复事件。`expand_sections`与`manifest_layout`为离线夹具/未来适配器恢复可用布局；完整原表布局SHA保留在每章中，热更新不能改变旧run的版本依据。

| 字段 | 来源/含义 |
| --- | --- |
| 篇/话/章键、steps、原cost、section nextId、chapterReward/questReward、怪名/HP/images、背景/脚本 | bundle；cost空串按同章前section继承，终section的-1只表示末步 |
| terminalMode/bossSteps | 从bundle正权重事件推导，不以最后section或怪物ID名称猜Boss |
| enabledNextKey、prerequisite、batchId、状态/压缩结构 | local_policy，本服内部契约；非原服存储/解锁规则考古结论 |
| 龙虎缺失15个简介 | source_status=author_completed，明确加“本服补全文案”，不冒充原文 |
| 章节对白/视觉替补 | source_status=template_generated，未恢复原对白；逐章覆盖后为author_completed |
| 响应字段、初始资源与数值 | 本PR未增加HTTP响应或玩家初始化字段，不需要猜初始资源/建筑/武将 |

## 布局、顺序与七批

| 批次 | 范围 | 章数 |
| --- | --- | --- |
| 1 | 巡检前两话 | 20 |
| 2 | 巡检第3～5话 | 30 |
| 3 | 京都美妃 | 50 |
| 4 | 近畿神剑壹 | 50 |
| 5 | 近畿神剑贰/参 | 100 |
| 6 | 龙虎冲突壹/贰 | 100 |
| 7 | 龙虎冲突参 | 50 |

批次仅为推荐放行组，manifest.runtimeEnabled=false。is_unlocked要求目标之前的永久首通全部存在并且批次已开放；collection从不作为前置。跨篇由 `1_5 -> 2_1 -> ... -> 8_5`，第8篇原始nextId=`9_1`保留为证据，有效后继为空，绝不启用第9篇。

| 终点模式 | 章数 | 条件 |
| --- | --- | --- |
| terminal_boss | 396 | 全15个付费步解析且末格Boss胜利 |
| mid_boss_then_finish | 3 | 3/4/10和7/5/9第10格Boss、8/1/7第14格Boss胜利后，继续完成余下步数 |
| no_boss_all_steps | 1 | 3/5/3无正权重Boss，仍可能遇途中/末格普通敌人；所有付费步及战斗解决后完成 |

状态合同：`in_progress -> pending_battle -> in_progress/won_unclaimed/defeated -> completed`。每次advance恰好增加一位paidMask；非战斗当步置resolvedMask，战斗仅胜利置位，Boss额外记wonBossSteps；defeated保持失败来源证据且不可继续，另建新run重试。中途Boss胜利不会产生won_unclaimed。complete_run只在步数、掩码、Boss胜利集合及布局版本一致时成功，不发任何奖励。

接入2.2后的适配器必须在同一玩家事务内：加载原版本布局→严格会话/前置/expectedStep/operationId检查→扣点→持久新状态与响应收据；战斗结算同理绑定本人encounterId。抽样仍由原权重选择器处理，不把权重大于100当百分比；本模块advance只接受本section正权重槽。奖励与满仓转投沿用2.2的原子收据实现，不在纯模块内复制一份。

## 模板、覆盖与视觉边界

已生成 `config/story-campaign-templates-s32.json`：400章2000页，每章arrival/resolve/encounter/terminal/return五页，采用篇主题、话目标、章阶段、真实怪名与终点模式。没有“剧情生成中”文案。结构化模板为后续编译器输入，并非原PC已播放的脚本；已精修巡检不能被模板覆盖。

`--overrides <json>` 按 `story/q/c/a` 提供pages与可选authorNote，只覆盖指定章；未知章键、空文本、重复page id、缺before/after阶段及占位文案均拒绝。例如：

```json
{"story/8/5/10":{"pages":[{"id":"before","stage":"before","speaker":"玩家","text":"前方就是归途。"},{"id":"after","stage":"after","speaker":"玩家","text":"同伴都已平安归来。"}],"authorNote":"人工精修"}}
```

视觉读取既有美术源的真PNG/TGA/JPEG，不修改来源。所有574个目标均映射到已解码验证的真图，11项名称精确命中，563项为**明确标记的视觉替补**；不声称这些563项已恢复原怪物立绘/原背景。优先同系列前缀，再使用同类qbg/cch真图；输出逐项保存来源文件名、SHA、尺寸、可见像素数和alpha极值。全透明、少于1%可见、过小或纯色图拒绝，不创建透明图片。人物正常镂空alpha允许；“零透明占位”不是把人物强制铺不透明底。未验证纹理打包、原引擎材质和实机显示。

## 永久账本与历史归档

新增archive_history只接收**显式schemaVersion=32**的内容状态信封，拒绝自动处理现有schema1/2。永久 `permanent.{firstClear,collection,episodeRewards,questRewards,claims}` 五个dict及其他未知顶层字段全部深拷贝保留，内容不被摘要替换；首通/收集/整话/整篇/防重收据必须在进入completed且rewardsSettled=true之前提交到这些账本。不是把整个玩家JSON删字段，也不裁其他玩法。

```text
schemaVersion:32
permanent: {firstClear:{chapterKey:receipt}, collection:{chapterKey:itemsAndReceipt},
            episodeRewards:{episodeKey:receipt}, questRewards:{questKey:receipt}, claims:{stableClaimKey:receipt}}
runs: {runId:{key,sequence,status,rewardsSettled,...}}
runSummaries: {chapterKey:{runs,wins,losses,lastRunId,lastSequence,lastStatus,digest}}
battleReports: {encounterId:{sequence,runId,winner,clientFeed,...}}
nextEncounterSequence: monotonic
retiredEncounterThrough: monotonic
```

每次写入后归档：默认保留最近2个已完成/失败run与8份不被保留run引用的旧战报。in_progress/pending_battle/won_unclaimed及其战报全部钉住；仅当前2个run每章最多15份战报时，完整战报上界为38份。生产准入须继续限制同时活动run数，不允许创建无限未完成run；本辅助函数不会为追求体积而删除待结算状态。若战报大于本次模拟，保留窗口需按实测调整。

每章runSummary累计次数，最多400项；反复刷章只增加计数，不追加全历史列表。永久收据不进此裁剪窗口。所有已退休encounterId来自不可复用的全局单调sequence；report_lookup先命中保留战报，再对低于退休高水位的已移除记录返回 `archived/replayable=false`，不重战、不重发奖。下一阶段HTTP适配须对archived回明确历史已归档语义，不能返回原完整战报，也不能当不存在而新开战斗。operationId收据裁剪与客户端离线重试窗口仍由2.2适配器负责，本PR不假称已实现迁移。

## 新发现的证据分歧

1. 46514次引用、1800个唯一奖励键确实可复现。其中46466次/1752个section奖励100%命中；另48次/48个整话整篇键存在于quest_1_index，但当前来源目录无reward03内容表，跨本地表检索对应键只命中索引。因此将这48项payload标待验证，不复述“1800个奖励内容100%齐全”，不因此阻止生成布局/模板。
2. `story/7/5/9` 第10 section 的event1为 `[100,7,"stq7_100758_98","q_boss_0007_49","quest_1_0007_07_1001","stq7_100758_03","quest_1_0007_06_9101"]`；名为battleFaildRewardId的槽位是失败脚本字符串。不得将其送入奖励表或当作可发奖项。全部此类引用记录在sourceDisagreements中。
3. 当前巡检DLL与仓库helper不同，精确指纹、IL与后续验证见[客户端规格](story-stage32-client-unlock-spec-20261126.md)。UI解锁/自动探索能力与服务端启用必须分别验收。

全量离线检查结果、存档字节模拟与边界见[本批验证数据](story-stage32-validation-20261126.json)。不操作MySQL、云端、GUI、代理或既有stub；当前没有新增能回包的接口，下一阶段是2.2合并后挂载全篇布局/奖励适配，按批次从巡检第3话进入主线。
