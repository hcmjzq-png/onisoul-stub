# 连续验收发现的等级调试中断与修复

2026-11-24，连续验收剩余 `debug/*` 时，`debug/debugIncreasePlayerLevel` 的 HTTP 和存档升级成功，但原 PC 的后续流程两次暴露独立代码缺口。均按具体失败请求定位并修复，计入[问题台账](local-debug-acceptance-issues.md) C-004、C-005，不归类为缺包。

## 编队页数与回退

第一次升级 `4 → 5` 后，原 PC 在 09:38:00（日志原值）提交 `deck/setDecks`，只带缓存的 `attack.0`。服务端已按新等级补出空的 `attack.1`，严格要求两页，返回裸错误映射 `{"errorReason":"invalid attack deck indexes"}`，原 PC 显示「联机中断(1)」。HTTP 状态 200 不代表业务成功。

修复为只接受攻击编队从 `0` 开始的连续旧页前缀，并保留省略的空后缀页。有内容的页、稀疏或越界索引、其他编队组缺页仍拒绝。先前原 PC 失败载荷经真实本地 HTTP 重放返回 `{}`，保留正常 `DeckMake.deckSave` 所需的空映射形状。

升级事务还提前初始化新解锁编队页，使这些页属于同一差分收据；避免由随后普通读接口创建、回退却无法覆盖的遗留空页。原有编队不重建。客户端继续缓存等级时，桌面说明明确提示执行和回退后在页头右键 Reload 刷新。

## 五级任务的前置判定

重载原 PC 后，09:44:20（日志原值）的 `politic/mission/changeState` 请求为：

```json
{"missionIds":["po_mission_07000"],"states":["opened"]}
```

原响应 `succeeded:false`，原因是 `mission prerequisites are not satisfied or not implemented`。已安装 `politicMission` 表中，该任务索引 69，`bootCheckFunc:player_level`、`bootCheckData:["5"]`。服务端当时只识别 `none/clear_mission`。

原 PC IL 的 `PoliticMissionProgressList` 静态构造把 `player_level` 绑定到 `checkPlayerLevel`。该方法解析第一个字符串，要求阈值不大于玩家等级，且严格小于 `Defines.levelLimit`。按这个原判定接入服务端，缺失或非法阈值、未达等级和全局上限边界仍拒绝。

同一任务的已安装条件为 `getKokudaka >= 1200`。完成判定补入已计算、由服务端保存的石高，只处理原表的 `any/any/any` 变体；其余变体继续拒绝。该完成条件由回归覆盖，本次原 PC 仅观察到任务正常打开，未接受或领取任务奖励。

## 实际复测与回退

修复后原 PC 在 09:51:51（日志原值）重新读取 `common/getPlayerParams`，主城正常显示 `5/5`，没有联机中断。新任务状态为 `O`，`player_level` 的正常请求已通过。等级通过既有差分事务恢复 `4`，新增空页撤回；本轮由客户端自动打开的任务 69 使用已记录且仍匹配的差分恢复。清理后完整玩家状态只有 `_revision` 与本轮升级前不同，没有领奖或改写其他任务。

只更新现有本地 Stub，原运行端已有的技能和任务条件扩展保留，未整体覆盖这些文件；没有创建新实例或改动云端。私有回包、原档、失败与复测记录位于忽略的 `work/debug-sweep-20261124/`。

## 字段与测试

输入格式与客户端缓存行为来自原 PC 实际请求；等级阈值规则来自原 IL，任务字段及石高目标来自已安装表（`bundle`）。允许旧攻击编队页前缀是本服的兼容策略；升级回退收据为本服内部设计。没有新增游戏响应字段或放宽非空编队校验。

新增 10 项回归：旧页数保留空页、保护非空页、拒绝稀疏／越界索引及其他组缺页；升级与新页一起回退；等级和全局上限边界、非法任务定义、石高证明及未验证变体拒绝。

```powershell
python -m unittest tests.test_decks_legacy_counts tests.test_local_state_debug -v
python -m unittest tests.test_mission_level_predicates tests.test_mission_state_transitions tests.test_core_gameplay -v
```

分别 15 项、33 项通过，共 48 项。此记录只对应已定位的等级流程问题；后续 33 条入口已全部给出限定通过、部分通过或阻塞结果，见[最终批量验收](local-debug-sweep-20261124.md)，不代表 33 条玩法全部完成。
