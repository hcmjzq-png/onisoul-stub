# S06.2 战术出售与 S06.3 武将仓库转移

2026-11-30。正常服务注册已接入两条写路由。以原表、原 PC 静态证据、内存请求重放和客户端身份钩子测试验收。客户端待批次回归，未部署。

## 原表与协议

本地 PC 表和 2026-11-15 归档导出的 `tactics.json`、`defines.json`、`playerLevel.json` SHA-256 分别一致。反编译链对应[静态审阅记录](static-review-20261115/README.md)所列 `Assembly-CSharp.dll`。

| 证据 | 核对结果 |
| --- | --- |
| `tactics.sellPrice`、`WebApiClient.cs:1305–1311`、`DeckSale_Tactics.cs:307–368` | 原表 595 行，售价 10／20／30／40／50。请求 `token`、`tactics.<baseId>`，每种任选数量，出售面板最多八种。回包 `sellPrice` 和 `tactics.<baseId>` 由回调分别加到金币、从库存减去，均为数值增量。 |
| `WebApiClient.cs:1358–1366`、`DeckStorage.cs:138–192,218–365`、`DeckScene.cs:66–74,132–148` | `toStoreIds` 和 `toCharacterIds` 是本次会话累计的两个武将实例 ID 数组。八张限制在每次面板放卡，确认时可提交累计移动。回包作为整个 `StorageInfoHash` 使用，读取 `characterCount`、`extendSlot`、`extendLimit`、`lastOpenDate`、`nextOpenLimit`、`now`。 |
| `DefinesTableAccessor.cs:355–362`、`DeckMode.cs:360–391`、`playerLevel.maxCharacter` | 仓库基本上限 `default_extend_character_store=100`；已保存扩仓位在 `extendLimit >= now` 时计入。携带上限取等级表，原表 1 级 400 张、100 级 600 张。客户端移动门槛为 `now - lastOpenDate > nextOpenLimit`。 |
| `WebApiClient.cs:190–217,247–273,324–337`、`GameRestarter.cs:70–95` | 旧 PC 的网络重试复用同一表单，`httpCallId` 留在本地。`errorReason` 触发原端错误过滤，阻止进入出售增量或仓库提交回调。 |

上表的客户端字段为 `bundle`，`succeeded/now` 沿用现有信封。兼容请求 `operationId`、拒绝提示 `message` 和以下服务端规则属于本服约定，原服对应行为待验证。字段索引见[协议表](../api_schema.md)。

## 结算与重试边界

- 战术出售校验 1～8 种、正整数数量、所有权、六类编队引用、原行售价和金币上限。售出数量、金币与 `cardGrowthTacticSales` 收据在同一次玩家 CAS 保存。售空保留原库存行的零数量。
- 双向转移同时核对来源归属、重复／交叉 ID、保护状态、头像和六类编队引用。按两个方向的净变化检查最终容量，双满仓仍可等量交换，任一侧超限整批拒绝。移动完整武将记录，仓库信息、携带计数和显式操作收据同次保存。
- 旧候选允许保护武将移动。原 PC 仓库读取会显示保护状态（`DeckConflateCards_StrageCharacter.cs:32–37`），原服是否在仓库写入时拦截保护武将待验证。本批按要求在转入、转出两侧拦截。
- 仓库保留存档中正值 `nextOpenLimit`。缺省或 0 时取原表 `character_storage_open_interval=3600` 作为本服默认，读写一致。成功时以结算秒记录 `lastOpenDate`。读路径继续投影已有扩仓字段。付费扩仓和过期超限裁切仍待接入。
- 兼容 PC 的 `httpCall` 钩子在网络重试前补入 32 位小写十六进制 `operationId`。出售必传，仓库可选。已提交的同 ID 请求走 `errorReason`，令 PC 重新读取权威状态。新 ID 可发起同参新意图。同 ID 改数量或仓库参数拒绝。
- 出售沿用独立历史收据，显式仓库操作复用 `cardGrowthOperations`。两本账各保留 1024 条，到限拒绝新 ID 并需归档，旧收据继续拦截重试。原 PC 仓库请求靠来源变化和持久冷却挡直接重试，反向移动并过冷却后，迟到的无 ID 请求可再次符合条件。
- 进程内同玩家锁和存档 revision CAS 共用现有保存边界。跨实例竞争只有一个相同 revision 能提交。校验拒绝和提交前保存失败不保留金币、库存、时间戳或收据修改。

## 验收范围

定向用例从正常路由重放 `params` 表单和仓库写入，检查售出增量、读回、重登、同身份并发、双实例 CAS、保护与编队拦截、双满仓交换、扩仓有效期、整批拒绝及故障注入回滚。C# 测试编译并执行实际身份钩子，核对重发稳定与新点击换 ID。

使用既有本地测试 venv 运行全量 `python -m pytest -q`，2389 项和 4170 个子用例通过，171 项按既有条件跳过，0 失败。数据库 opt-in 保持关闭。

下一批原 PC 验收依次确认战术出售与重连读回、仓库转入／转出和拒绝后的界面恢复。动态客户端操作、本地运行目录同步、数据库与正式服务均留待独立验收。
