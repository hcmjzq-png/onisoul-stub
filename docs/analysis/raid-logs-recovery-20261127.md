# 恶鬼罗刹 R10 履历与 R08 过期恢复

基于 main `4a9ce6c`，包含 #142 的 `GameplayService._failure` 可恢复契约。服务端已修、定向回归通过；**客户端待批次回归，未部署**。仅在当前源码工作树执行内存事务测试及原 C# 消费代码离线探针；未改动运行目录、启动数据库或客户端、操作鼠标键盘或触碰云端。

## 原 PC 消费证据与字段来源

证据文件为运营者持有的 2014 PC 反编译源码，下列相对路径相对于 `<pc-source>`。`bundle` 指原码直接消费证据，原服服务端实现及本轮实机效果不据此推定。

| 接口／字段 | 来源及精确消费点 | 类型／语义 |
| --- | --- | --- |
| `getRaidBossLogs` 根键 | bundle：`mypageRasetsu.cs:142-160` | 裸映射；每个键可被 `int.Parse` 解析，每个值为 Hashtable；不能混入 succeeded/now/warning 等信封键 |
| `date` | bundle：`mypageRasetsu.cs:37-39`、`mypageRasetsuItem.cs:58` | float Unix 秒，JSON 带小数点；PC 先从 double 转 int，再按本地时区格式化 `yyyy/MM/dd HH:mm`。旧整数日志在投影时归一 |
| `action` | bundle：`mypageRasetsuItem.cs:33,38,43` | 大小写精确为 `Encount`、`ReceiveRescue`、`Result`；`SENDRESCUE` 被 resetItems 忽略 |
| `from.name` | bundle：`mypageRasetsu.cs:45-51` | 玩家显示名称字符串；遭遇为本人，收到救援为请求者，战果为攻击者 |
| `to.name` | bundle：`mypageRasetsu.cs:53-59`、`mypageRasetsuItem.cs:36,41,48,54` | 首领的消息表键，显示时再次调用 getMessage；不能返回已翻译的名字 |
| `values.damage` | bundle：`mypageRasetsu.cs:61-67` | 可被 int.Parse 解析的伤害值；战果沿用真实 HP 减少量，遭遇／救援省略 |
| `punish` | bundle：`mypageRasetsu.cs:69-72` | bool；战果是否击破，遭遇／救援省略 |
| `executeBattle.warning` | bundle：`BattleLogManager.cs:5293-5303` | 判断键是否存在；存在时不扣本地 BP、不解析战报，仍执行 trigger.callback |
| 详情恢复的 `now/ownerInfo/playersInfo/raidBossInfo` | bundle：`RaidBossBattleInfoList.cs:78-104` | ownerInfo 有原拥有者姓名，raidBossInfo 为空时显示 OWNERACCEPT，回列表重取 entries；不把另一个目标塞进旧 entry |
| `succeeded=false/recoverable=true/errorCode/message` | 待验证：本服 #142 扩展；`gameplay.py:248` 起 | 恢复失败省略 errorReason；并发版本冲突为 state_conflict，已击破／逃跑为 business_rejected。鉴权缺失仍保留原致命错误 |

原 PC **只按数字根键升序排序**，不按 date 排序；每页固定 10 条（`mypageRasetsu.cs:82,158-160`）。源码未见总记录上限或去重行为，不能把 10 条误称为总上限，也没有证据认定原服使用本服的保留策略。

## R10 实现与本服策略（待验证）

- `RaidBattles.spawn` 在遭遇保存的同一事务追加一次 Encount；正常物语经 RaidEncounters.advance 调用该入口，步进收据重放不再次调用 spawn。
- sendRescueRequest 锁定当前双方接受的好友，在设置 rescue 的同一事务向每个收件人追加 ReceiveRescue。发送者仍返回原 PC 统计收件人数的裸好友映射，不添加 SendRescue 或额外信封字段。
- 去重键为当前遭遇对象＋收件玩家 ID，保存在 `rescueRecipients`。攻击改变 entry.index 不清该标记；重复请求、HTTP 重试以及履历被裁剪后重发均不重复通知。新遭遇和后来新加入的收件人分别通知。
- `localRaidV1.logs` 保存最多 **100 条混合事件**；线上的数字键从 0 开始，0 为最新，按日期倒序、同秒按提交顺序倒序。保存列表顺序不受 JSON 对象排序影响。上限、顺序和通知去重为本服策略，不冒称原服规则。
- 首次使用履历账本时，只从旧攻击收据补 Result，不捏造旧遭遇／旧救援日期。旧收据按时间排序，同秒缺少提交序号时按 owner／数值 entry 稳定排序；数据库按字典键排序不再导致 10 排在 2 前面而误选最近记录。
- 历史迁移逐条跳过未知首领／损坏收据，保留其原收据；不会因一条旧数据阻断新遭遇、发救援或读履历。事务读取遇到缺失的可选好友行时，只在事务尚未 yield 且明确报告 missing player 的情况下排除该行后重试；必需的本人／显式目标缺失仍致命拒绝，不吞动作异常、损坏存档或提交失败。
- 履历裁剪不删除攻击收据。读日志时重新锁定并检查当前双向好友关系，解除任一侧关系就过滤该请求者的 ReceiveRescue 并重新编号。内部 owner 仅用于鉴权，不进入回包；自己的历史 Result 不含好友身份，仍保留。旧 entries／detail／execute 票据也继续检查双向关系，不能借成功收据绕过解绑。
- 不新增未读红点，不把原始 ReceiveRescue 的文案擅自改成另一套通知；该 PC 对它与 Encount 使用同一模板。

## R08 恢复与防双扣

- 无该版本 entry、好友抢先推进／击破、目标已确认移除、当前 HP=0、`now >= limitDate` 均在解算／扣点／发奖前拒绝。战斗返回 #142 恢复信封，并附原 PC 能识别的 warning；事务冲突回滚也走该契约。
- `BattleManager.cs:71-74` 将 warning 切到 WarningPrefab，`BattleWarning.cs:17-21` 点击走原结束按钮，`BattleSkipBtn.cs:60-62` 选择 raidBoss 场景；该场景重新拉 entries。提示文案由原客户端 `BATTLE_VIEWER_MSG_WARNING` 提供，不宣称服务端 warning 字符串会被原 PC 直接显示。
- 旧详情的恢复响应只给该已鉴权拥有者的 ownerInfo 和空 raidBossInfo，原有 OWNERACCEPT 回调回列表。当前版本的已击破／逃跑详情继续给真实 punish／escape 状态。
- #142 兼容分发在原 GameRestarter 过滤之后给回调克隆表添加本地 errorReason 别名；原恶鬼 callback 只检查 warning，仍能跳过解析。可恢复状态的 wire 上不出现 errorReason。该补丁脚本没有改动，原 PC 未安装补丁时也能认 warning。
- 好友权限属于安全边界：解除任一侧关系／非好友、未获救援许可的攻击、缺失显式目标拥有者均返回 fatal errorReason，由原 GameRestarter 在详情／战斗回调前阻断；不走 recoverable，也不附 warning。先校验权限再回放收据，不能因曾经成功攻击而绕过解绑。
- 已提交同 entry 的攻击**先回放原收据**，即使随后 HP 已归零、已过期或已确认移除也不再扣费／发奖／写 Result；鉴权及双向好友校验仍在回放前执行。
- 可选顶层 `operationId` 为待验证／本服扩展：16–128 位字母、数字、下划线、连字符，绑定角色、owner、entry、双方固定 deck 0；同 ID 换 entry／owner 拒绝，同 entry 的另一 ID 绑定同一收据。失败不占用 ID；旧 PC 无 ID 继续按 entry 防重。
- operation 身份和旧收据均保留，分别到 10000 条时明确拒绝新身份／新结算；新身份上限对齐既有收据上限，不是新增归档策略。鉴权错误不转成 warning。
- 恶鬼本地回退辅助器同步重建预期的履历和操作身份，保留“其他操作介入则拒绝撤回”的保护。

## 跨模型审阅后的修正验证

初版 `07cf2fca` 的好友权限失败只带 recoverable，原 PC 战斗回调仍会扣本地 BP，详情回调可能对空 ownerInfo 取 Count；#142 只吞异常并不能修复错扣。该 P1 已改为上面的 fatal 路径，保留正常共享进度变更的 warning 恢复。

初版探针把所有数值写成 C# double 字面量，掩盖了 date 的拆箱风险；本次移除该构造，改为实际序列化 handler 回包，再用 .NET JSON reader 解码并区分整数／浮点 token。编译执行的原 mypageRasetsuLog／resetItems、GameRestarter.isError、Akirasetsu callback 及详情 ownerInfo 读取条件不变；同时执行未装／已装 #142 的分发路径。整数 date 负对照确实触发 InvalidCastException；浮点 date 正常，4 类权限拒绝 × 2 种分发均在原过滤器拦截，详情／战斗回调 0 次、本地 BP 0 错扣。

- 设置 `ONISOUL_PC_SOURCE` 后，`unittest discover -s tests -p 'test_raid*.py' -v`：**62 项全部通过、0 跳过**；专属文件共32项，较初版新增6项，包含缺失好友、显式目标缺失仍拒绝、动作异常不被重试、未知旧首领单条跳过及 float 日期真实 JSON 检查。
- `tools/contract_check.py`：402端点、392边、111批次，0问题；本轮仅改恶鬼生产模块、专属测试及字段／验收文档，未改禁改文件或客户端补丁。
- 恶鬼回退辅助器 `tests.test_local_raid_debug`：4项通过；公开配置／暂存检查见本轮提交及PR。
- 本轮不重复无关全量测试，未操作既有服务／客户端／数据库或云端；**客户端待批次回归，未部署**。

## 初版验证记录（历史）

| 验证 | 结果 |
| --- | --- |
| `unittest discover -s tests -p 'test_raid_*.py' -v`，设置 ONISOUL_PC_SOURCE | 56 项最终全部通过，含新增专属 26 项；首次 1 处旧 fixture 缺少新好友读桩、1 处 C# 探针拼接失败，定位修正后仅重跑失败项 |
| 原 C# 离线探针 | 直接提取 mypageRasetsuLog、resetItems、Akirasetsu callback 编译执行，实际回包三种履历解析／10 条分页、原生 warning 不扣本地 BP、不解析战报，以及 #142 分发均通过；未操作 Unity 界面 |
| `tests.test_local_raid_debug tests.test_audit_batch2_combat_raids_vs` | 16 项：15 通过、1 个原表测试类因未设置 ONI_TABLE_DIR 跳过 |
| `tests.test_gigantic_raids tests.test_audit_batch1_errors_missions` | 43 项：36 通过、7 跳过（5 项额外原表测试、2 项额外原码测试未设置相应环境变量）；已通过项未重复执行 |
| `tools/contract_check.py` | 402 端点、392 边、111 批次，0 问题 |
| `tools/check_public_config.py --staged`、暂存差异 | 8 个文件、0 发现；暂存差异及空白检查通过 |

并发测试使用串行化内存事务桩验证两名攻击者同 entry 的唯一结算和同角色重发；不冒称真实 MySQL 竞态实机验收。未跑全量测试，未修改已知 #25 的 story 断言文件。

新发现的证据分歧：旧 api_contract.tsv 的 getRaidBossLogs 自动摘要只有 `<id>.amount`，与上述原 PC 直接消费不符；本轮精确字段以本表及 api_schema 为准，未批量改写历史自动提取文件。业务数值、奖励公式及其余 R01–R13 缺口不在本次交付范围。
