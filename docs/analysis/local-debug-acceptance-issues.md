# 本地调试工具验收问题台账

持续记录原 PC、本地代理和 Stub 验收中的问题。资源包缺失与代码／协议支持缺口分别登记；接口返回成功、库存正确和画面完整分别验收。时间使用引用日志原值，未携带时区。

## 缺资源包：stub has no assets

| 编号 | 现象与影响 | 资源证据 | 状态与下一步 |
| --- | --- | --- | --- |
| A-001 | 仓库「道具 → 回复」的秘丹中回复药图标空白，名称和持有数 1 正常；恶鬼中回复药图标正常 | 2026-11-24 08:59:23–24，GET `/client/pc/jp/assets/item/9d5abdd58c13942025805da2713077da.unity3d` 连续 5 次 404。`item07_0010007.iconName` 为 `item07_0010007`，其 UTF-16LE MD5 与请求文件名一致；配置的 bundles/cache 六个静态候选位置均无该文件 | 未修复；补齐该原 PC 图标包或核对已存包映射后，单独验收图标。物品发放、数量和回退已通过，见[物品闭环](local-items-loop-20261124.md) |
| A-002 | 怀中短刀【桔梗】卡图「读取中」，数量、名称、三维和回退正常 | 装备包 `/client/pc/jp/assets/equip/495eef2287eebf2710e92b3a44776711.unity3d` 404，证据来自[装备闭环](local-equip-loop-20261124.md) | 未修复；补齐原 PC 装备包并单独验收卡面。本轮未重复生成装备 |
| A-003 | 编成页技能继承祭品【飞脚】卡图持续「读取中」；与生产计时无关 | 本轮客户端网关 GET `/client/pc/jp/assets/chara/1f96e90d2b893fd9b003c387f55fac5e.unity3d` 共 10 次 404。已有武将 `chara1_02094_01` 的 UTF-16LE MD5 与文件名一致，名称取安装表；六个静态候选位置无文件 | 未修复；补齐原 PC 武将卡图。该 URL 此前已有记录，本轮补足逻辑 ID 与名称对应；见[生产闭环](local-production-loop-20261124.md) |
| A-004 | 回城加载任务图标资源失败；生产任务仍正常读回 | GET `/client/pc/jp/assets/mission/9c9ac7d3dee3977e3124be60da89740d.unity3d` 共 10 次 404，六个静态候选位置无文件。`politicMission` 表任务 `po_mission_00144/00147/00148` 的 `iconFileName` 都为 `mission_000024`，其 UTF-16LE MD5 匹配 | 未修复；补齐该任务图标。表内多个任务共用图标，本轮没有据此认定具体哪个任务触发请求；见[生产闭环](local-production-loop-20261124.md) |

## 代码／协议支持缺口：no stub response

| 编号 | 问题与定位 | 处理和验收 | 状态 |
| --- | --- | --- | --- |
| C-001 | 桌面「补发选中物品」直接调用 `LocalInventoryDebug.apply` 写库，绕过 HTTP、会话鉴权和服务端路由；成功写库不能证明 `debug/addItems` 已发包 | 改为既有 `RaidDebug.local_request("debug/addItems", ...)`。原按钮实测产生 HTTP 200、`succeeded:true`，MySQL 与原 PC 药品数 `7 → 8 → 7`，撤回后玩家仅版本号变化 | 已修复并验收；这是工具调用链问题，服务端 handler 已存在 |
| C-002 | `debug/addItems` 只支持四种主城资源、七色魂和已映射且有名称的药品。图纸、武将物品、战术等通用物品类别尚未接入此发放入口；不能把该接口称为全类别完成 | 来源为 `LocalInventoryDebug.targets/apply` 的允许列表；回归验证药品与 `item04_0200002` 混合请求被整体拒绝，`succeeded:false`，药品和收据均不变。原生批量图纸按钮尚待实测 | 部分实现；后续按类别接入可信库存投影和差分回退。此项是业务支持范围，不能记作缺包 |
| C-003 | 桌面「当前生产立即到期」直接调用 `LocalProductionDebug.apply` 写库，绕过调试 HTTP、会话鉴权与路由 | 改为既有 `RaidDebug.local_request("debug/debugAccelerateProduceTask", ...)`，成功后按活动收据显示实际变更。本轮真实按钮 HTTP 200、原 PC 正常开工及地图读回、恢复按钮撤回全部通过；9 项生产计时回归通过 | 已修复并验收；服务端 handler 本已存在。本轮没有新增生产回包不兼容，其他生产引擎继续待验收 |
| C-004 | 调试升级解锁空攻击编队页，旧客户端仍提交缓存页数，`deck/setDecks` 返回 `invalid attack deck indexes`；随后读接口补出的空页也未被原回退收据覆盖 | 兼容连续旧页前缀时仅保留空后缀，非空、稀疏和越界仍拒绝；升级事务提前纳入新页。原失败载荷重放成功，等级及新页回退通过 | 已修复；见[等级中断修复](local-debug-level-fix-20261124.md) |
| C-005 | 升级到 5 级重载时，原 PC 请求打开 `po_mission_07000`，服务端缺少 `player_level` 前置判定，返回 `mission prerequisites are not satisfied or not implemented` | 按原 IL 补入等级阈值和全局上限检查；该任务的已安装 `getKokudaka` 条件用服务端石高核对。原 PC 重载进入 5/5 主城，任务正常打开；临时状态已恢复 | 已修复；等级相关 48 项回归通过。未接受或领取该任务奖励，见[本轮证据](local-debug-level-fix-20261124.md) |

## 客户端窗口用途边界

F8 的 `PoliticDebugInventoryMenu` 是建筑库存选择器。原 PC IL 显示 `setup(PoliticMap)` 绑定 `map.Inventory`，窗口文本为 `Select Building`；本轮打开显示 `No Items!`，没有发出物品补发请求。它不是药品补发入口，该文本不能用于判断玩家道具库存为空，也不据此登记服务端未实现。药品补发使用桌面「单项工具 → 补发物品」，原 PC 仓库负责正常读回。

同一观察若尚不能定位，先保留请求、响应与客户端表现，注明待验证；不把所有灰图或空列表统称为缺资源，也不把有 JSON 回包统称为玩法完成。
