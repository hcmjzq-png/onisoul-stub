# 首领 HUD 与收藏数量闭环补验

2026-11-24，`debug/debugCreateQuestEncount` 和 `debug/addCollections` 两个“部分通过”项均完成已测范围的客户端闭环。当前 33 条矩阵为 **20 条限定通过、0 条部分通过、1 条前置不足、10 条业务未实现、2 条策略关闭**。“限定通过”只指矩阵列出的本地子集，不表示全物语、收藏领奖或全部画面已完成。

仅使用既有本地客户端、80 网关、工具代理、Stub 与 MySQL；没有操作云端或创建第二实例。调试生成由验收驱动走真实 HTTP，正常探索、战斗、通关和收藏查询由原 PC 发出，分别核对。下列时间均为日志原值，日志无时区，不擅自换算。私有原档、收据和原包留在忽略目录 `work/debug-partials-20261124/`。

## 首领返回探索：已修复 C-006

旧移植器把 PC `UIManager.uiCameras` 的 `EZCameraSettings` 结构体数组改名为 `buttons_`，但没有改正数组根类型。两个 `ToggleButton`（对象 731、733）的原始数据各含两个按钮引用，离线解析可读；Unity 运行时却没有正确恢复按钮数组，`Awake → setState(0)` 越界。包本身存在且能够下发，因此属于转换代码错误，不是缺包。

`tools/port_ps3_quest_prefabs.py` 改用真实 PC `UIButton.layers` 的指针数组元数据：根 `vector`、元素 `PPtr<$UIButton>`。新增 `tools/repair_quest_hud.py` 修复既有产物，只接受已核对的旧 SHA，验证平台 7、小端 v9 和两个目标对象。重建后逐一校验 **427 个对象的原始数据、类型、ID 全部保留**，只改两处字段元数据；没有修改游戏 DLL、跳过 `Awake` 或禁用原 HUD。

| 生效资源 | SHA-256 |
| --- | --- |
| `scene/4313f662f5b84d1790d4e7f1836b45ad.unity3d` 旧产物 | `b53c8e0f57ca4cff3e0aa16af38acfe172c9d2e12db1849a0255525f63343c2a` |
| 同一资源修复后 | `1be70fcf4483cc80bc8ba32794f42a8e77553796bc396dab4153bb0b7463124f` |
| 未改变的当前 `patrol-first-two/app.unity3d` | `68a8f6be96e161360c71a8516f22a99f02f77dcfbab8489401a69780c4a6f20f` |

已安装到同一资源目录，18082 实际回包摘要与产物一致；PC 80 网关 10:54:49 获取该 HUD 包为 200。旧包另存本地备份，恢复前必须同时核对旧包和当前包摘要。

| 原 PC 闭环 | 实际结果 |
| --- | --- |
| 10:52:15 工具生成 | `debug/debugCreateQuestEncount`，`story/q_boss_0001_12`，正常入库；临时放行第二话第二章 |
| 10:54:51 正常出阵 | `quest/getQuestEncount`、`quest/executeQuestEx` 成功，原生出阵自动开始战斗 |
| 10:54:54 正常结算 | `battle/executeBattle` 成功，实际播放至胜利；`useFullDebug=false` |
| 10:55:32–33 返回探索 | 原生结果按钮返回，正常进度、章节、遭遇与首领讨伐读取继续；简易自动／完全自动 HUD 可见，捕获日志筛选无该数组异常 |
| 10:57:56 正常完成 | 点击后续七页预览文案，原 PC 发出 `quest/checkCompleteQuestEx` 成功；10:57:58 正常回选关，第二章 15/15、显示“达” |
| 差分回退 | 先匹配快照撤回本轮诱发的战斗、重试收据、完成状态和临时前沿，再由既有调试收据撤回首领；正常章节读回第二章 step0、complete0；完整玩家只剩 `_revision` 差异 |

返回探索和正常完成之间没有通过 Reload 绕过。现有预览脚本仍显示生成文案，部分人物采用透明占位；原版剧情内容与完整关卡适配不因此判为通过。原有第一话第四章进度、战斗、资源和生产任务保留。

## 收藏：区分合计与单件数量

当前实际运行 DLL 的 `mypageCollectionSeriesParam.setup` 读取 `items/payableCount/receiveCount`；`mypageCollectionSeriesDetail.update` 计算系列总量；`mypageCollectionSeriesItem.update` 对宝玉显示 `SeriesTotalNum`，对名物显示每项 `Num`。`mypageCollectionSeriesItemDetail` 的物品说明弹窗本来不画数量。以上来源为 **bundle（当前 DLL IL + 原 PC 实测）**。

此前发放 `series08_01001` 却查看首屏“御守”，两者不是同一系列。御守是 `series08_01016`。本轮明确对照系列 ID，不把列表上的“已得 0 回”（领取次数）当库存，也不把宝玉总数当逐件显示证据。

| 测试 | HTTP、正常查询和可视数字 |
| --- | --- |
| 宝玉御守 `series08_01016` | 10:59:49 真实 `debug/addCollections` 首项 +3，其余四项 0；PC 11:06:06 正常 `getJewelSeries` 读到 3/0/0/0/0；御守详情显示“所持数 ×3” |
| 宝玉回退 | 11:06:38 工具正常查询全 0；切换收藏页后 PC 11:06:57 再请求，详情显示“所持数 ×0” |
| 名物纪伊农渔具 `series09_30001` | 11:07:40 真实发放第 1 项 +3、第 2 项 +7；PC 11:08:30 正常 `getArtifactSeries`，category30，读到 3/7/0/0/0/0/0/0；原生系列详情同时显示 **×3、×7** 和六个 ×0 |
| 名物回退 | 11:10:01 工具正常查询全 0；切页重新选择纪伊，PC 11:10:19 再请求，农渔具详情八项均显示 **×0** |

两次回退分别比较完整玩家，均只增加 `_revision`，调试收据均结束。无需改收藏响应或客户端显示代码。`payableCount/receiveCount` 均为 0，没有领取奖励；系列领奖业务仍未接入。宝玉和名物图标灰框另列资源，不影响本次数量核对。

## 问题分开记录

本轮 PC 请求实际出现 **46 个唯一缺包 URL**：44 item、1 bgm、1 mission，均已用当前配置 `StaticFiles.resolve` 核对无映射，见[本轮资源明细](local-debug-partials-assets-20261124.tsv)。与此前累计 25 个 URL 合并，新增 **27**、累计 **52**；新增为 25 个 `item09_*` 和 2 个 `item07_*`。同页图标、详情中的其他项和奖励预览也会发请求，不能按“发了两件”估计缺包数。重试及经过两级代理不重复计数。

代码／客户端问题单独登记：C-006 已修复；既有 10 个业务未实现入口仍为 C-008。另有一次收藏切场黑屏 C-009：11:00:38 场景 `7d12872e8946705f1442c5422e7c9664` 返回 304，随后没有收藏 HTTP，请求尚未到 Stub；当时已停止捕获，未取得异常堆栈。重载既有客户端后 11:06:06 读取及后续切页、回城成功。根因 **待验证**，不据此新增缺包、不宣称已修复，也不以重载替代上述数量与回退验证。

## 测试和最终状态

新增 **6 项测试全部通过，无跳过**：HUD 4 项覆盖指针数组结构、错误元数据拒绝、未知原包拒绝、真实旧包的 427 对象保留和两控件修复；收藏 2 项覆盖独立 3/7 数量、重试不重复发放、国家过滤、撤回保留其他收藏，以及混合无效槽整次拒绝。

```powershell
$env:ONI_QUEST_HUD_TEST_BUNDLE = 'work/debug-partials-20261124/quest-hud-before.unity3d'
& D:\onisoul\.venv\Scripts\python.exe -m unittest tests.test_quest_hud_metadata -v
& D:\OniSoul-Local\.venv\Scripts\python.exe -m unittest tests.test_local_state_debug.LocalStateDebugTest.test_artifact_counts_stay_individual_and_undo_preserves_other_collections tests.test_local_state_debug.LocalStateDebugTest.test_collection_mixed_invalid_slot_is_rejected_without_partial_grant -v
```

真实包测试执行时使用安装前的旧包；安装后复现须使用上述旧包备份，不能把修复后的生效包当成原输入。原有已通过测试未整轮重跑。

本轮最终与开始完整玩家比较只有 `_revision` 差异：等级 4、武将 19、装备 0、建筑 25，无活动调试收据、无临时前沿。原始资源、编队、物语、任务和生产不变。已恢复 F8 工具字段与日志回调并关闭控制台，PC 正常回主城。

下一条未完成的调试接口为 `debug/forceFeedbackFriendOffer` 的正向客户端验收，仍缺收到的申请前置；C-009 是独立客户端待定位项。缺包补齐、收藏领奖和 C-008 的 10 个业务入口继续按各自范围记录。
