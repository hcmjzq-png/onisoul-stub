# 原 PC 武将生成、入库与回退闭环

2026-11-24，在既有本地测试端完成 `debug/debugCreateCharacter`：原生菜单生成 → MySQL 入库 → 编成页正常读取与显示 → 本地事务撤回 → 编成页重新读取。武将数量 `19 → 20 → 19`；原有武将、仓库、资源和编队不变，撤回后只保留版本递增与退休实例高水位。既有 handler 已能处理本轮请求，无需修改业务代码或重启 Stub。

## 本轮操作与证据

使用当前已登录的原 PC 客户端，F8 → City → DebugMakeCharacter → F8 隐藏控制台；保留数量 1，确认默认 ID `chara1_00001_01` 后点击「以Table作成」。生成由原生菜单发起，没有从桌面工具代发。

客户端实际业务参数（会话 token 脱敏）：

```json
{"baseId":"chara1_00001_01","status":{},"skills":{}}
```

下表时刻为本地网关日志原值，日志未附时区。

| 记录时刻或步骤 | 证据 | 实际结果 |
| --- | --- | --- |
| 08:43:15 | 客户端 80 端口网关 `debug/debugCreateCharacter` | HTTP 200，`succeeded:true`；本轮仅一条生成请求 |
| 生成后 | MySQL 玩家与同事务调试收据 | 新增实例 `21`，收据 `beforeCount:19`、`active:true`；武将计数 20 |
| 08:43:44 | 原 PC 进入编成，`common/getCharacters` | HTTP 200，裸映射含 20 名武将，与生成后存档完全一致；实例 `21` 与收据一致 |
| 编成武将页 | 原客户端画面 | `20/400`，蛎崎义广，G1、Lv.1，攻击、防御、知略均为 1250；小卡和详情立绘实际显示 |
| 撤回 | 既有 `LocalCharacterDebug.finish(player_id, remove=True)` | 仅移除本轮实例，计数恢复 19；收据 `active:false`、`lastId:21` |
| 08:47:56 | 返回主城再进入编成，`common/getCharacters` | HTTP 200，19 名武将映射与生成前完全一致；实例 `21` 消失，画面显示 `19/400` |

撤回前核对活动收据属于本轮实例且卡牌内容未变化，再调用既有事务入口，没有直接执行 SQL 改档。完整快照与脱敏 HTTP 摘要保存在忽略的 `work/character-loop-20261124/`。对照完整玩家 JSON，只有 `_revision` 与 `localCharacterDebugHighWater` 不同：高水位 `20 → 21 → 21`，防止后续入口复用已撤回的实例号；共享收据版本 `2 → 3 → 4`。原有 19 名武将、仓库、编队、保护列表、资源及计数均与生成前一致。

## 字段来源与边界

| 字段或行为 | 来源 |
| --- | --- |
| 请求 `baseId/status/skills`；表生成按钮发送两个空映射 | `bundle`：原生 `DebugMakeCharacterMenu` 实际发包；与现有端点契约一致 |
| `common/getCharacters` 的实例 ID → 武将裸映射 | `bundle`：既有 PC 投影，本轮原客户端读取和编成显示验收 |
| 武将 `baseId/grade/level/exp/atk/def/int/atkAdd/defAdd/intAdd/combinedPoint/skills/voice/purchasedVoiceId` | `bundle`：沿用既有武将投影，本轮 HTTP 与存档一致；具体初始取值来自本地策略，原服初值仍待验证 |
| G1、Lv.1、攻防知各 1250，`skills:{}`、语音字段 | 本地既有生成策略，基础属性和语音取已安装角色表；原服随机生成及默认技能规则待验证 |
| 生成确认包 `succeeded/now` | 本服实际回包；原服该调试接口的成功回包待验证 |
| `active/lastId/beforeCount/_revision`、`localCharacterDebugHighWater` | 本服内部事务记录和编号保护，不是新增游戏响应字段 |

没有发现本接口新的协议分歧。本轮仍出现其他武将资源 404，未确定其对应实例；本次生成武将的小卡与立绘已显示，不把其他卡图缺失归因于本接口，也未修改资源链路。

## 回归与提交范围

补充 [武将回归](../../tests/test_local_character_debug.py) 五项测试，使用真实注册函数、Registry、业务鉴权包装和正常武将投影，持久层使用原有内存事务替身：

- 原生表生成请求成功，确认包只含确认字段；正常库存新增一名武将，撤回后恢复原映射并保留高水位。
- 已注册接口拒绝无会话和非本地环境，不改变玩家或收据。
- 事务冲突返回失败，不留下武将、收据或已占用编号。
- 撤回保留随后对其他武将、仓库、资源、保护列表和编队的修改。
- 新 handler 使用持久高水位分配；撤回 `21` 后分配 `22`。

```powershell
python -m unittest tests.test_local_character_debug -v
```

结果：8 项通过，含原有自定义属性、三技能槽、重试和编队保护回归。MySQL 与原 PC 的实际验收见上表。本轮只修改测试和验收文档；下一接口闭环为 `debug/addItems`。
