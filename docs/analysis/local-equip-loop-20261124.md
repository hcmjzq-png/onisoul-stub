# 原 PC 装备生成、入库与回退闭环

2026-11-24，在既有本地测试端完成 `debug/debugCreateEquip`：原生菜单生成 → MySQL 入库 → 原客户端正常库存读取与显示 → 本地事务撤回 → 原客户端重新读取为空。装备数量 `0 → 1 → 0`，撤回后完整玩家状态只有 `_revision` 与生成前不同。handler 已能处理本轮请求，无需修改业务代码或重启 Stub。

## 本轮操作与证据

使用当前正常登录的原 PC 客户端。F8 → City → DebugMakeEquip → F8 隐藏控制台；在原生表单确认已有 ID 后点击「デフォルト作成」。本轮没有从桌面工具代发生成请求。

客户端实际请求的业务参数（会话 token 脱敏）：

```json
{"baseId":"equip_00001_01","status":{},"skills":{}}
```

| 时间（本地） | 证据 | 实际结果 |
| --- | --- | --- |
| 08:29:10 | 客户端 80 端口网关 `debug/debugCreateEquip` | HTTP 200，`succeeded:true`；本轮只有一条生成请求 |
| 生成后 | MySQL 玩家存档与同事务调试收据 | 装备实例 `3`，`beforeCount:0`，装备计数为 1，收据 `active:true` |
| 08:29:29 | 原 PC 进入编成发出 `common/getEquips` | HTTP 200，根映射只有 `3`，与存档及收据中的装备完全一致 |
| 编成 → 装备 | 原客户端画面 | `1/100`，怀中短刀【桔梗】，G1、Lv.1，攻击 180、防御 0、知略 0，无技能 |
| 撤回后 | 既有 `LocalEquipDebug.finish(player_id, remove=True)` 事务 | 仅移除本轮实例；装备计数为 0，收据 `active:false`，保留 `lastId:3` |
| 08:31:17 | 返回主城再进入编成，原 PC 发出 `common/getEquips` | HTTP 200，裸映射 `{}`；装备页显示 `0/100`，详情清空 |

撤回前核对活动收据仍属于本轮实例和同一份装备内容，再调用既有事务入口；没有直接执行 SQL 改档。生成前、生成后和撤回后的本地完整快照，以及本轮 HTTP 摘要保存在忽略的 `work/equip-loop-20261124/`。对照生成前与撤回后完整玩家 JSON，只有并发版本号 `_revision` 不同；编队、保护列表、武将、资源、计数等均恢复一致。共享调试收据的版本从 4 → 5 → 6，退休实例号保留用于下次分配。

## 字段来源与边界

| 字段或行为 | 来源 |
| --- | --- |
| `baseId/status/skills`；默认按钮发送两个空映射 | `bundle`：原生 `DebugMakeEquipMenu` 实际发包 |
| `common/getEquips` 为实例 ID → 装备的裸映射 | `bundle`：PC 库存回调与本次原客户端读取、显示一致 |
| 装备 `baseId/grade/level/exp/atk/def/int/atkAdd/defAdd/intAdd/combinedPoint/skills` | `bundle`：沿用既有装备投影；本轮存档、HTTP 与客户端读取核对 |
| G1、Lv.1、攻 180、防 0、知 0 | 本地既有生成策略，基础属性来自已安装装备表下限；不作为原服随机生成规则的证据 |
| 生成确认包的 `succeeded/now` | 本服实测信封；原服该调试接口的成功回包仍为「待验证」 |
| `active/lastId/beforeCount/_revision` | 本服内部事务收据，不是游戏响应字段 |

该装备卡图包 `/client/pc/jp/assets/equip/495eef2287eebf2710e92b3a44776711.unity3d` 返回 404，原 PC 卡面显示「读取中」。数量、名称、属性与回退已验收；本轮没有修改资源链路，不把卡图称为已恢复。

## 回归与提交范围

补充 [装备回归](../../tests/test_local_equip_debug.py) 五项测试，使用真实注册函数、Registry、业务鉴权包装与正常库存投影，持久层由原有内存事务替身承接：

- 原生默认请求生成成功，正常库存返回裸映射，撤回后为空；成功确认包不混入装备数据。
- 已注册接口仍拒绝无会话与非本地环境，玩家和收据不变。
- 事务冲突返回失败，不留下装备或收据。
- 撤回保留生成后其他请求增加的装备、资源、武将、保护列表和编队修改。
- 新 handler 实例从持久化退休号继续分配，撤回实例 `3` 后使用 `4`。

```powershell
python -m unittest tests.test_local_equip_debug -v
```

结果：9 项通过，包含原有默认/自定义属性、六技能槽、重试、容量和保护/编队拒绝回归。实际 MySQL 与 PC 验收见上表，自动测试不替代原客户端验收。本轮仅修改测试与验收文档；下一接口闭环为 `debug/debugCreateCharacter`。
