# 第2.4-B步：物语六档成就与可信通关只读投影

初次交付基线 `origin/main 30a37f440cee4e7d9818cf24be30b754ae905c33`，已含 PR #134/#135/#136；2026-11-27 收尾无冲突合入最新 `origin/main 5f9e5ebd33f4413dccfdf0dd971d094dd2b67f12`，已含 PR #137 的复刷第15步修复。对应系统台账 S03.5、S08；本次受并行文件边界约束，仅在此记录验收，不改 `docs/api_schema.md`、系统总台账或并行 Item 21 文件。

六档 `mypage/storyQuestClearTimes` 已接原表进度与奖励。**原版服务端源码缺失，原服务端公式未考出；主人已正式拍板采用“每章每轮正常结算计1次（含复刷）”的本服规则。** 原表及反编译PC只证明档位、文案、通信结构和章／话区别；正式确认的是本服计数规则，不把它描述成找回原服务端公式。六档仍为1／5／10／15／20／30次，各送1名原版武将。

## 原PC表预检：bundle证据

只读 `TableCatalog(<existing-assets>/tables)`，沿用生产三份manifest，未自建替代表清单或改写生产表。实际表名为 `trophy_setting`、`mypage_trophy`、`reward06_trophy`；manifest与既有目录中没有名为 `trophy`／`trophyDetail` 的独立原表，不编造这些表。

`trophy_setting.storyQuestClearTimes={id:"storyQuestClearTimes",maxLevel:6,access:"mypage"}`；每档 `mypage_trophy` 行含 `id/name/desc/category/clearAmount/clearReward/iconImage`，图标均为 `trop1_000019`。

| 档位ID后缀 | clearAmount | clearReward | 固定奖励（各1） | 原物品名 |
| --- | ---: | --- | --- | --- |
| 001 | 1 | reward06_storyQuestClearTimes_001 | item01_0162601 | 坚守的黄备兵 |
| 002 | 5 | reward06_storyQuestClearTimes_002 | item01_0163101 | 享乐的绿备兵 |
| 003 | 10 | reward06_storyQuestClearTimes_003 | item01_0162701 | 困惑的黄备兵 |
| 004 | 15 | reward06_storyQuestClearTimes_004 | item01_0162801 | 享乐的黄备兵 |
| 005 | 20 | reward06_storyQuestClearTimes_005 | item01_0162901 | 坚守的绿备兵 |
| 006 | 30 | reward06_storyQuestClearTimes_006 | item01_0163001 | 困惑的绿备兵 |

奖励表每行第1槽为 `group1=A`、`ratio1min=ratio1max=100`、`count1min=count1max=1`，第2～10槽均 `itemId=none`。物品表为 `item01`，`nameId` 经 `item01Message.json` 取名；奖励为真实武将实例，不是直接加虚构数量。沿用既有 `RewardDelivery` 做定义、容量与发放校验。

幻梦原行 `randomQuestClearTimes={id:"randomQuestClearTimes",maxLevel:0,access:"mypage"}`。本次不注册该类别、不返回它的进度、不允许领取；无启用档位与“有档位但缺计数”分开记录。其他战争成就的既有关闭理由保留。

| 生产表文件 | SHA256 |
| --- | --- |
| trophy_setting.json | fb1abc96bb59a902484e8de08a8122026e6276ac96149ab6e7528301870dfa72 |
| mypage_trophy.json | 1c5fc611a4a90509d4887463f9dfee789175a66c1067afce6e210072273aa89f |
| reward06_trophy.json | 68cf7b61a39ee535d3eea0d72962f6e9d310ce22d4987e409e751839276a1def |

另直接从既有原 `scene/1243ea6aa67634ac98d68538c84a3a84.unity3d` 解压，在内存中用现有 `extract_assets` 精确读取 `trophyMessage.json`，没有把它安装进运行表目录。bundle SHA256 `0d9b8aa529e81c157eab58d87abe6bc5c26c90476da1ba597d4ccc7a1b088511`；TextAsset名称偏移79178644、正文偏移79178668、长度17038、139行、SHA256 `61319eb0121f219a164e9e17e980623eaef51900dc34184939ac40802588589b`。

`PLAYRECORD_MSG_01901..01906_NAME` 原文依次是“完成1／5／10／15／20／30次鬼物语”，DESC是对应次数“可以获得报酬”。文案没有“首通”“章”或“整话”的限定词，因此不能仅凭“次”认定重复是否累计、或认定累计单位。

## 客户端反编译依据及证据边界

只读现有PC反编译目录中的原文件，未改DLL、app包、桌面或客户端：

- `TrophySettingTableAccessor.cs:23-31`：从原表读取 `maxLevel`，缺行返回0。
- `TrophyTableAccessor.cs:37-52,65-85`：由消息表显示name/desc，从原表取 `clearAmount/clearReward`。
- `mypageTrophyUpdate.cs:75-109`：正常 `getTrophyProgress` 回包只读类别的 `level/status`，按maxLevel生成六行；119行类别优先列表确含 `storyQuestClearTimes` 与 `randomQuestClearTimes`。客户端没有在此计算服务端累计次数。
- `QuestStoryAreaSelector.cs:59-97`：`ChapterData.areaN.complete` 与顶层 `ChapterData.complete` 分开；完整收集又独立判断，4/4收集不等于通关。
- `QuestScriptCommand.cs:1023,1769-1792`：奖励分 `area/chapter/quest`，完成类型先为area、末章才为chapter、末话末章才为quest。中文映射为 `quest=篇 / chapter=话 / area=章`。
- `PoliticMissionConditionOne.cs:267-280`：`storyQuestClear` 只调用 `IsClearStoryQuestByCompleteFlags(quest,chapter)`；target虽解析成整数却未作area过滤，不能用单章或某次run触发整话任务。

以上六份来源文件SHA256（按上述顺序）为：

```text
TrophySettingTableAccessor 919d9751810bf25211424d735d90291145ca55487394f8760ab69faf4128041e
TrophyTableAccessor        82413830e859443d75604883733e6ac17303ba424d078edaaa41db1f5d71b4fc
mypageTrophyUpdate         9194d403626f3d313e879b25c34735bc37512a9008cc8d2f8944ae6a6bb10b61
QuestStoryAreaSelector     b2b18b0a40176218f74a791863c126dd3e9e6bdb017c79b27b63eae1a667ae4d
QuestScriptCommand         39c8a0a662ad34428c23d1dbb9544817836292154af28ab66adda5c91eb11466
PoliticMissionConditionOne d2cedf3cc4238b31f62de974a419580fb727dea30eb1cd9818d47c90e3ef18b0
```

**证据边界与正式决定**：要求“以原表＋客户端确凿确认累计单位”超出了这些材料实际包含的信息；客户端接受服务端资格，原服务端代码／抓包不在本次材料中。每章每轮正常结算计1次（含复刷）已由主人正式确认为本服规则，非bundle已证原版公式；未来若取得原服证据，集中修改 `story_quest_clear_times` 投影即可，旧完成账本不损失，也不需要修改 `story_quest.py`。本次没有以“首通章数”代替“次数”，没有以“整话首次完成数”替代每章每轮。

## 可信账本与老档投影

`area_clear_facts(player)` 和 `story_quest_clear_times(player)` 只读，没有迁移、补发、落新计数或读请求回写：

1. `storyCompletionFactsV1` 仅接schema1、正确eventId／proofVersion、`source=ordinary_story/unit=area` 且有runId／receiptId的显式章事实，作为后续正常生产者的中立读接口。原 `tutorial_q0` 和 `unit=episode` 不混入area统计；原 `episode_facts` 及教学生产者未改。
2. `storyQuestMvpV1` schema1／2的永久 `areaFirstClear/areaRepeatClear` 事件按runId投影；Stage1的 `story-mvp:<runId>` 与Stage2.1的 `story-complete:<runId>` 首通收据也可读。Stage2.1奖励暂欠或 `reward={}` 不代表没通关，不用发奖量判定通关。
3. Stage2.2 `completions`／`firstClear` 的 `first:1:c:a`、issued、sourceDigest保留原runId；同一run被事件、首通收据、首通补欠、新事实重复引用只计1。不同run在同章重通各计1。永久结算事件不依赖未承诺永久保留的raw-run副本；raw run若仍在，位置、runId或完成状态冲突则拒计。
4. 异常映射、未知schema、无身份事件、无结算见证的raw run／已胜待领、重复run位置冲突均不抬高资格；无效旧账本不阻止其他可信显式事实。只读内存投影不删除原始记录。
5. 完全忽略旧 `patrolStoryV1`、`adventureV1` 展示旗标、`complete=true`、4/4收集、请求count/status和客户端或顶层伪造计数。

`episode_facts` 继续只认显式整话事实，未由area累计数推造普通整话事实；本批没有补普通整话事实生产者，即使未来真实完成全部十章也需独立整话生产者接入。本次专门证明半话／同章30轮不会生成episode、不会误完成 `po_mission_00304`，不据此宣称普通整话任务已全接通。

## 协议与奖励接线

新增 `FACT_SOURCES.storyQuestClearTimes`，五类原直接计数来源原样保留；原表缺该类别的旧最小测试表仍按原支持范围返回。`trophy/getTrophyProgress(access=mypage)` 增加原 `level/status/window` 形状的类别行，`trophy/completeTrophy` 使用同一纯聚合计数校验资格，顺序推进六档，最终lock。

没有新增响应字段。`level/status/window/rewards/characters/equips/toInBox` 沿用已证bundle字段；`tierId/operationId/inventoryStatus` 沿用既有客户端兼容扩展。新增内部投影元数据、run去重属于本服设计，累计口径为主人正式确认的本服规则，不冒充原线协议或原版服务端公式。

复用现有单角色锁、复制后修改及单次CAS保存：奖励、trophyClaims和trophyOperationsV1同笔入库；容量不足整包转投到唯一发行身份的收件箱包裹。相同操作重试返回冻结奖品＋当前进度／绝对库存，换意图拒绝；不同操作并发只有一个可领取同档。没有改任何发奖／转投公共实现，也没有为物语另建一套领奖事务。

## 验收记录

生产表由环境变量指向既有本地目录；每次 `build_registry` 注入真实 `GameplayService`、生产 `TableCatalog` 与内存存档／会话，普通story结算通过内存事务适配器调用。未写运行目录、MySQL、其他账号或云端，未起第二套客户端、游戏数据库、容器或游戏运行测试端。强战力／高MP仅是一次性内存战斗夹具，不声称原新手数值平衡或自然等待恢复已验。

```powershell
$env:ONI_STORY_S24B_TABLE_DIR = '<existing-assets>/tables'
python -m unittest tests.test_story_s24b_trophies -v
```

首批12项全部通过（46.402秒）；随后新增原mission304缓存重测协议用例，单独通过（0.088秒），没有重跑30轮闭环。六项便携投影测试覆盖教学／episode隔离、Stage1／2.1、首通补欠与多源去重、重复30轮、污染／损坏／矛盾数据和只读无损；七项生产表／协议验收覆盖：

- 正常创建内存角色，经原 `executeQuestEx → battle/executeBattle → checkCompleteQuestEx` 连续30轮1-1；0→1→5→10→15→20→30逐档检查accept／complete／lock，精确发六种原武将各1。
- 每轮已胜未结算仍是前一计数，结算重放不增加次数；每档同操作重放不重发，新操作重领旧档拒绝；首档延迟重放仍显示最终lock与当前库存。
- 满仓整奖转唯一包裹，重放不增加包裹，恢复容量后经 `inbox/resolveParcels` 真正领取武将。
- 18个不同操作并发只发一档；同操作换档位冲突；注入CAS失败无奖励／收据，两个独立service竞态CAS只有一个提交。
- 生产原幻梦maxLevel0、进度不出现、领奖拒绝；原表六档奖品均经RewardDelivery解析为原武将。
- 旧巡检污染档仍accept且不发奖，重复读不改原档；同章30次不生成episode。另把 `po_mission_00304` 正常前置置为已完成的内存夹具，任务置为accepted并注入旧 `[1]` 缓存，真实 `changeState(finished)` 重新校验后拒绝，存档不变。

最终 `python -m unittest discover -s tests`：1615项，1543通过、72条件跳过、0 failures／0 errors（203.043秒，退出码0）。新增生产表类在这次不设置环境变量的便携全量中整类跳过一次，其7项已由上面的真实表定向运行逐项通过；其余跳过属于既有显式MySQL opt-in、可选依赖和本机资源等条件，不计为实库或原PC验收。原教学、AdventureEvents、其他普通及专属成就均在全量内保留；日志的既有未关闭文件ResourceWarning不构成测试失败，本批不改无关测试。

`python tools/contract_check.py`：402端点、392调用边、111批次、0 issues，退出码0。`python tools/check_public_config.py`：1321文件、0 findings；`--staged`：本批4文件、0 findings，均退出码0。本批无公开主机、凭据、个人配置或游戏资源二进制入库。暂存差异逐文件核查且 `git diff --check` 无问题。

## 2026-11-27 正式规则收尾

上述1615项与原表30轮记录是初次交付的历史验收，本轮不访问本地测试服目录、MySQL或云端，也不重复原PC／原表验收。新增便携用例复用 PR #137 的内存事务和 `build_registry` 夹具，同章连续完成5轮：每轮走15步探索、真实战斗、正常结算；待战斗／已胜未结算不计次，正常结算各加1，同轮结算重放不重复计次。每轮重建StoryQuest与registry接线模拟重登，读取章数据及物语进度均返回step=0，下一轮能从第1步开始。

五轮中runId均唯一，累计投影从1递增到5，首通收据始终保留；重复读取和结算重放均不改存档。幻梦maxLevel=0仍不暴露进度，单章复刷不产生整话事实、不满足 `po_mission_00304`。原6项便携测试继续覆盖Stage1／2.1旧收据、首通补欠、多源去重、污染隔离和只读无损承接；新用例的最小进度表仅作夹具，不替代上面的原表证据。

PR自身测试文件无硬编码盘符或原表默认路径；仅显式设置 `ONI_STORY_S24B_TABLE_DIR` 才启用原表类，未设置或目录不存在时 `SkipTest`。全量运行时将main既有两组审计测试的 `ONI_AUDIT_TABLE_DIR`／`ONI_TABLE_DIR` 显式指向本工作树内不存在的目录，并关闭三个MySQL opt-in开关，避免触发其既有本机默认目录；不改这些与 PR #142 重叠的测试文件。相对main的4个文件与 PR #142、#149 无文件交集。

本轮最终 `python -m unittest discover -s tests`：1793项，1706通过、87条件跳过、0 failures／0 errors（229.785秒，退出码0），包含新增连续复刷用例及原6项便携投影测试。原表类本轮跳过，历史原表验收未重跑；既有ResourceWarning及故障注入日志不计为测试失败。`contract_check.py`：402端点、392调用边、111批次、0 issues；公开配置全量1347文件、0 findings；提交前暂存3文件、0 findings，`git diff --check` 及暂存差异检查均通过。本轮仅正式确认规则注释、补复刷回归和更新本报告，不改变核心计次逻辑。

## 交付与后续接口

只改 `app/business/story_completion_facts.py`、`app/business/account_progress_trophies.py`，新增本独立报告与 `tests/test_story_s24b_trophies.py`；不改 `app/main.py`、`mission_validation.py` 或任何并行Item21文件。

本轮可回包接口：`trophy/getTrophyProgress`、`trophy/completeTrophy` 的物语类别。下一接口闭环是按全部章正常结算接入普通整话事实生产者；原版公式证据缺失继续诚实保留，但不阻挡已正式确认的本服计次规则。原PC客户端待批次回归；本PR未部署、未合并。
