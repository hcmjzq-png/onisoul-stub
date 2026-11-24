# 原 PC 生产加速、读回与回退闭环

2026-11-24，在既有本地测试端完成 `debug/debugAccelerateProduceTask` 的手动生产闭环：原 PC 正常开工 → 桌面按钮经鉴权 HTTP 加速 → 原 PC 回城正常读回并显示收获图标 → 桌面恢复原计时 → 原 PC 回城读回原到期时间、收获图标消失。问题继续按资源与代码分开进入[验收问题台账](local-debug-acceptance-issues.md)。

## 修复与实际操作

生产页原「当前生产立即到期」按钮直接调用 `LocalProductionDebug.apply` 写库。本轮改为调用已有 `RaidDebug.local_request("debug/debugAccelerateProduceTask", player_id, {})`；成功后读取活动收据显示实际变更，没有倒计时任务时继续提示无可加速项。恢复按钮沿用已有原子差分回退。重开同一个桌面工具加载修复，Stub 和客户端包保持本轮开始时版本。

原 PC 选择植林地实例 `15`，位置 `(22,17)`，开工 15 分钟配方 `product060_012_01_01_1_1`。界面显示生产 62 木材、价格 10 金；正常开工扣 10 金和 1 内政点。开工后的任务与结算计划保存为本次加速回退基线。

调试请求业务参数为空映射，仅由既有 HTTP 工具入口附加当前会话 token；成功确认包为 `succeeded/now`。下表时刻均为本地日志原值，未携带时区。

| 记录时刻或步骤 | 链路与证据 | 结果 |
| --- | --- | --- |
| 09:14:34 | 原 PC `politic/task/submitProduceTask`，`buildingId:15`、上述 `productId` | HTTP 200，`createdTime:1795482874.0`，`dueTime:1795483774.0`；正常到期为 09:29:34 |
| 开工后 | MySQL 玩家与内部 `fixedResourceProductionV1` | 建筑状态 `producing`，任务与结算计划到期时间一致，保留同一 `generation`；原有实例 `1` 的已到期任务保留 |
| 09:15:31 | 桌面加速按钮 → 工具代理 `debug/debugAccelerateProduceTask` | HTTP 200，`{"succeeded":true,"now":1795482931.0}`；本轮仅一条加速请求 |
| 加速后 | MySQL 与工具界面 | 只加速实例 `15`，任务与结算计划同时变为 `1795482931.0`；收据 `active:true`、版本 3，资源与行动点完全不变 |
| 09:16:17 | 原 PC 经编成返回主城，`politic/map/getMapData` | HTTP 200，根 `producings.15` 与 `tasks.producings.15` 都读到加速后到期时间，早于响应 `now:1795482977.0`；植林地显示木材收获图标 |
| 恢复按钮 | 桌面「恢复原计时」 → `LocalProductionDebug.finish(..., restore=True)` | 工具提示恢复成功；任务及结算计划恢复 `1795483774.0`，同一批次不变，收据 `active:false`、版本 4 |
| 09:17:59 | 原 PC 再经编成回城，正常 `getMapData` | 两处生产投影均恢复原任务，与开工后快照一致；原到期时间晚于响应 `now:1795483079.0`，植林地收获图标消失 |

本轮未调用生产收获接口，未发放木材、经验或建筑经验。加速不另扣资源、内政点或朱魂币。撤回瞬间完整玩家状态与开工后、加速前相比只有 `_revision` 不同；随后正常客户端读回将内政点按既有计时自然恢复 `39 → 40`，并将 `confirmTime` 清零，此时完整状态差异为版本号和行动点计时。自然恢复不算加速奖励。

回退恢复的是加速前正常生产任务。正常开工的 10 金成本保留，生产继续使用原到期时间 09:29:34。完整快照、脱敏 HTTP 摘要、两份代理记录及资源对应关系保存在忽略的 `work/production-loop-20261124/`。

## 问题与支持边界

- 代码问题 C-003：生产按钮绕过 HTTP，已修复并以实际按钮发包、MySQL 和原 PC 读回验收；服务端 handler 本已存在。
- 资源问题 A-003：编成中技能继承祭品【飞脚】`chara1_02094_01` 的卡图包 404，仍显示读取中。
- 资源问题 A-004：回城加载任务图标 `mission_000024` 的包 404；已安装任务表的 `iconFileName` 与请求摘要对应。
- 本轮网关内上述两条资源 URL 各有 10 次 404，包含客户端自动重试；同一请求也经过上游工具代理，只按客户端 80 网关记录计数。配置的 bundles/cache 六个静态候选位置均缺对应文件。
- 开工、加速和地图读回均成功，没有新增生产协议不兼容或 501。当前验收为主城手动配方；自动生产、好友生产、餐馆等其他引擎继续标为待验收，不能外推。

## 字段来源

| 字段或行为 | 来源 |
| --- | --- |
| 调试请求仅携带 `token`，回调不读取业务字段 | `bundle`：现有端点契约与 `PoliticDebugMenu.OnGUI` 的 `AccelerateProduce` 调用；本轮 HTTP 一致 |
| 普通开工 `buildingId/productId`，任务 `productId/createdTime/dueTime` | `bundle`：既有生产回调与本轮原 PC 正常开工、地图读回；15 分钟来自已安装配方及原 PC 详情 |
| 地图根 `producings` 与 `tasks.producings` | `bundle`：沿用正常地图投影，两次原 PC 读回与实际图标状态一致 |
| 调试确认包 `succeeded/now` | 本服实测信封；原服该调试接口具体成功回包仍待验证 |
| 当前主城全部未到期且有可信计划的任务立即到期 | 本地既有策略；原服加速范围与秒数仍待验证 |
| `fixedResourceProductionV1`、`generation`、调试收据 `active/changes/before/after/label/x/y/_revision` | 本服内部持久化与工具显示字段，不是新增游戏响应字段 |

## 回归与提交范围

新增六项回归，使用真实注册函数、Registry、鉴权包装和正常地图的两处生产投影；底层生产时钟与持久事务使用原有替身：

- 无业务参数的请求成功，正常读回两个投影一致，重试沿用活动收据，撤回恢复原任务和计划。
- 无会话或非本地环境被拒绝，状态和收据不变。
- 事务提交冲突返回失败，不留下部分加速或收据。
- 无未到期主城任务时成功但不创建活动收据，跳过其他地图、非生产状态与已到期任务。
- 后一个任务缺可信结算计划时整批失败，不留下前一个任务的加速。
- 恢复只修改本批计时，保留随后发生的资源、行动点和其他生产修改。

```powershell
python -m unittest tests.test_local_production_debug -v
```

9 项通过，含原有收获／新批次后拒绝回退、保留状态结束等回归。真实 HTTP、MySQL 与原 PC 证据见上表。本轮改动为桌面调用链、回归和验收文档；下一接口为 `debug/debugGetQuestCompleteFlags`。
