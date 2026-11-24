# 本地物品补发、原 PC 读回与回退闭环

2026-11-24，在既有本地测试端完成药品子集的 `debug/addItems` 验收：桌面按钮发 HTTP → MySQL 入库 → 原 PC 仓库正常读取 → 本地事务撤回 → 原 PC 重新读取。恶鬼中回复药 `7 → 8 → 7`；完整玩家状态仅 `_revision` 与补发前不同。问题按资源与代码分别进入[验收问题台账](local-debug-acceptance-issues.md)。

## 修复与实际验收

发现桌面「补发选中物品」原先直接调用 `LocalInventoryDebug.apply`。本轮将它接到已有 `RaidDebug.local_request`，由真实 HTTP handler 校验会话、写库和确认；工具仍使用原有事务撤回入口。重新打开同一个桌面工具加载修复，复用原客户端、Stub、代理与 MySQL。

选择恶鬼中回复药、数量 1，点击补发。实际业务参数（会话 token 脱敏）：

```json
{"ids":{"item07_0010003":1}}
```

下表时刻为本地日志原值，未携带时区。桌面补发走 18082 本地工具代理；原 PC 仓库走 80 网关，两份记录分别核对。

| 记录时刻或步骤 | 链路与证据 | 结果 |
| --- | --- | --- |
| 补发前 | MySQL 原始玩家与 `local_inventory_debug_v1` | 药品 7，收据 `active:false`、版本 2 |
| 08:58:53 | 桌面按钮 → 本地工具代理 `debug/addItems` | HTTP 200，`{"succeeded":true,"now":1795481933.0}` |
| 补发后 | MySQL 与工具界面 | 药品 8；收据 `quantities:{item07_0010003:1}`，`changes` 为 7→8，版本 3 |
| 08:59:17 | 原 PC「仓库 → 道具 → 回复」，`politic/support_item/getPotions` | HTTP 200，`potions.potion0000103.amount:8.0`；画面名称、图标正常，持有数 8 |
| 撤回 | 核对活动收据后调用既有 `LocalInventoryDebug.restore` | 恢复 7，收据 `active:false`、版本 4；所有原有物品与其他玩家字段恢复一致，只有玩家版本号递增 |
| 09:00:17 | 关闭并重开原 PC 仓库，正常 `getPotions` | HTTP 200，`potions.potion0000103.amount:7.0`；画面持有数 7 |

本轮没有消费药品。快照、脱敏补发 HTTP 和原 PC 网关记录保存在忽略的 `work/item-loop-20261124/`。发放来自桌面工具，原 PC 完成正常读回与回退验收；原生整类补发按钮另待验收。

## 问题分类

- 缺资源包：秘丹中回复药 `item07_0010007` 的图标包 404、画面空白，见台账 A-001；本次发放的恶鬼中回复药图标可见。数量接口成功不能代替缺图验收。
- 代码调用链：桌面按钮绕过 HTTP，已修复并通过实际按钮发包验收，见 C-001。
- 业务支持范围：图纸等其他类别未接入通用补发，当前整体拒绝；见 C-002。本轮药品成功不能外推到全部物品。
- 客户端用途：F8 的 Inventory 为建筑选择器，其 `No Items!` 不代表道具库存为空。

## 字段来源

| 字段或行为 | 来源 |
| --- | --- |
| `ids` 为物品 ID → 数量映射 | `bundle`：既有端点契约和原 `PoliticDebugMenu.debug_ItemsAdd` 的 Hashtable 组装；本轮桌面发包一致 |
| `potions.<potionId>.amount` | `bundle`：`PoliticItemInventory.setup` 等既有消费者与本轮原 PC 仓库显示；`item07_0010003.parameterId=potion0000103` 来自已安装表 |
| 普通查询及调试确认包 `succeeded/now` | 本服实测信封；原服该调试接口的具体确认包仍待验证 |
| 收据 `active/quantities/changes/_revision` | 本服内部事务设计，不是新增游戏响应字段 |

## 回归

新增五项回归，使用真实注册、Registry、业务包装和普通药品投影，事务存储使用既有内存替身：HTTP handler 的补发、幂等重试和正常读回／撤回；无会话及非本地拒绝；事务冲突不落库存或收据；不支持类别和非法数量整批拒绝；资源容量失败不留下部分药品。

```powershell
python -m unittest tests.test_local_inventory_debug -v
```

8 项全部通过，包含原有差分撤回及物品已使用时拒绝回退。桌面按钮实际 HTTP、MySQL 与原 PC 证据见上表。下一接口闭环为 `debug/debugAccelerateProduceTask`；秘丹中回复药缺图保留为独立资源待办。
