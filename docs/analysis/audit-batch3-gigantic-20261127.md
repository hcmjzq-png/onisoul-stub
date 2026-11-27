# Batch 3-C：巨大恶鬼准入与幸运／参与额外战果

基线：`origin/main` `30a37f440cee4e7d9818cf24be30b754ae905c33`。本批只改 `app/business/gigantic_raids.py`、新增独立测试及本报告，既有测试和排期文件未修改。服务端定向请求重放已通过；客户端待批次回归，未操作 GUI、运行目录、MySQL 或云端。

## G01：真实账号准入与夹具边界

- **现象／根因**：原报名与出击只检查认证、建角、报名及时间，没有核对任务解锁权限。
- **原版证据（bundle）**：`mission_chain.py:37` 定义 `unlockGiganticRaidBoss = 0x08000000`；真实存档使用 `missions`，`GameplayService._unlock_bits()` 从任务状态派生权限，`unlockBits` 是缓存。`giganticRaidBossDifficulty.cs:43` 限制困难为 20 级，`Hard=0 / Normal=1 / Easy=2`。
- **修复**：报名与新出击都先验证权限；有真实任务模型时读取服务的派生权限，否则检查显式 `unlockBits`，再兼容 `unlocks` 字典。空权限字典、未解锁位和伪造请求参数都不能绕入；已提交操作仍能读取和重放，不会再次扣费发奖。
- **兼容边界**：既有 `tests/test_gigantic_raids.py` 的 `GiantTests.setUp` 使用最小实体及库存，没有 `missions/unlockBits/unlocks`；缺少整个权限模型时保留旧夹具入口。这是服务内部兼容边界，不能由请求字段开启；真实 `GameplayService._prepare_state()` 会初始化任务和权限缓存。
- **困难门槛**：保留原 19／20 级边界，未调整排期或添加额外等级规则。

## G06：原池找回，纠正“硬盘完全缺失”结论

只读递归枚举任务指定的两个目录：已安装表目录共 710 个文件，`reward15` 文件为 0；旧提取根目录共 43766 个文件，命名包含 `reward15` 的文件共 10 个。这里的 `<installed-pc-tables>`、`<extraction-root>`、`<analysis-pc-root>` 对应本次任务给定的本机路径，不把私人连接配置写入仓库。

| 原表／位置 | 行数／字节数 | SHA-256 |
| --- | --- | --- |
| `<installed-pc-tables>/giganticParticipationReward.json` | 65／6624 | `c2b2491fa29bdff748f5e77b6303bb1ffd035cda9e98a80be1d8cebb81af3bde` |
| `<installed-pc-tables>/giganticLuckyCount.json` | 4000／565777 | `621bc99d279c210c23166d54bbde915f0cf31e8286f8b84368a0f69ab807f9df` |
| `<extraction-root>/tableAssets_tables/reward15_gigantic.json` | 114／138535 | `b9de2dcb9f8829629a81366a356f0d11106df58615d8a05bed865bc9390779f7` |
| `<extraction-root>/提取_武将卡/_client_data/reward15_gigantic.json` | 114／138535 | 同上，逐字节相同 |

其余 8 个匹配位于 `assets_serve/table/json/` 和 `assets_serve/table/msgpack/`：4 个 JSON／TXT 仅 12–25 字节（例如 `reward15_gigantic.json.txt` 是空根对象），4 个 `.bytes` 各 53 字节。它们不能替代上述 138535 字节原池。

真实池分布为 `reward15_01_*` 3 行、`reward15_02_*` 65 行、`reward15_03_*` 46 行。参与表的 65 个 `rewardId` 和幸运表的 8 个去重 `reward` 引用全部能在池中找到；4000 个幸运 `count` 从 50 到 200000，每 50 一个。参与、幸运池的全部 111 行均为独立 `group=none`、`ratioMin=ratioMax=100`、固定数量槽。

**新发现的分歧**：体检记忆 G06 的“本次未找到 reward15 池”是当时的搜索结果；本轮已找到两份一致的真实原池。当前运行目录没有安装该池仍是事实。本批通过只读加载接口接入原文件，没有复制或修改运行目录。`reward15_01_*` 是基础战斗奖励池，不在本次幸运／参与额外奖励改动范围；原伤害比例紫魂与讨伐点计分策略保留。

## 客户端字段来源与结算行为

`<analysis-pc-root>/BattleLogManager.cs:885–950` 的 `Addition.setup` 消费下列结构；`BattleResultManager.cs:654–684` 使用索引 0–2 展示连携次数与贡献加成。`giganticRaidBossScene.cs:388,407` 分别打开幸运次数和阶段参与报酬；`:128,207` 从信息响应的 `phase` 取得参与报酬当前位置。

| 字段 | 来源 | 本批投影 |
| --- | --- | --- |
| `additionalResult.chain` | bundle：`Addition.setup` | 本次连携次数 |
| `chainBonus` | bundle：数值字符串索引字典；数量必须小于 4 | 幸运命中时 `{"0": count}`，未命中 `{}` |
| `chainId` | bundle：字符串索引／ID；缺省 `none` | 幸运命中时 `{"0": luckyRow.id}`；没有命中不填槽 |
| `bonusContributePoint` | bundle：数值字符串索引字典；原表 `contributePoint` | 命中时 `{"0": contributePoint}` |
| `contributePoint / punishPoint` | bundle：客户端整数消费 | 保留实际伤害计分；前者额外包含原表幸运贡献点 |
| `reward` | bundle：`itemId -> count`，额外奖单独展示 | 真实幸运／参与原池物品聚合，不重复基础紫魂 |
| `toInbox` | bundle：额外奖励独立转投字典 | 满仓时整份来源奖励转投持久包裹 |
| `giganticRaidsV1.events[event].extraRewards` | 本服内部存档 | 原表档位 ID、原行快照、奖励引用、发起及结算操作、状态、实际物品和转投快照 |

`chainId` 具体选择幸运表行 ID、单槽映射及 `isRecord` 控制履历的使用属于依据字段和 UI 消费实现的兼容策略；未发现原服执行代码，原服完全一致性仍标 **待验证**。不向响应增加内部收据字段。

参与档位按原 accessor 的下限包含、上限不包含匹配，`-1` 表示无界：1–10 进入 `range_001`，11–20 进入 `range_002`，3001 及以上进入最后档。

**参与发奖时点为本服策略／原服待验证**：每个角色在活动内每个阶段的首次有伤害攻击兑现一次该阶段档位，键为 `participation:<phase>`；同一阶段后续攻击不重发，即便两个阶段命中同一个原表范围也分别记录。客户端证明按当前 `phase` 浏览范围，没有证明原服究竟在首次攻击、击破或活动结束发奖；本批不把采用的时点写成恢复原服事实。零伤害不建立参与奖励权益。

幸运收据键为 `lucky:<operationId>`，记录精确 `count_*` 原行。`isRecord=0` 仍发奖励和贡献加成，只不写幸运履历。正常计分、战斗点、战术消耗、同国首领 HP、原表奖励／转投、额外收据和操作收据仍共用既有玩家＋共享记录原子事务；提交 CAS 冲突时整体失败，由相同操作重试读取已有收据或重新结算，不能单独提交物品。

## 原池加载与可撤回缺池边界

1. 优先读取显式 `ONISOUL_GIGANTIC_REWARD_TABLE=<original-reward-file>`；未配置时先用 catalog，未登记则只读其 overlay／table 目录下 `reward15_gigantic.json`。不修改共享 manifest，也不依赖本机路径默认值。
2. 没有原池或单个原引用缺失时，照常提交真实贡献点和连携投影，物品保持空，原表引用和快照留在 `status=pending` 收据中；绝不造替代道具。
3. 原池补回后，同活动下一次**新出击**自动接管待兑现引用，使用稳定来源发奖键；旧 `operationId`、战果查询和信息读取始终不发奖。历史活动没有新出击机会时的批量补发不在本批范围。
4. 显式配置文件不存在、已安装文件损坏、未知概率或物品定义非法时清晰失败并回滚，不把坏数据当缺池、也不把非法奖励塞入信箱。
5. 使用既有 `grant_or_parcel` 发奖链，容量不足才转投；保存后的物品与转投快照供额外战果重放，重复发包不重发。奖励解析后重新获取玩家账本引用，避免库存函数替换字典导致收据写入脱离存档。

## 验证记录

- 定向首轮：新增用例中 2 个比较受既有 `inventoryStatus.confirmTime` 同步行为影响，既有 26 个大合战用例全部通过；修正新测试为比较不可变战果并独立核对持久状态，没有修改业务计时逻辑或既有测试。
- 新增最终定向：`python -m unittest tests.test_audit_batch3_gigantic -q`，**17 tests，OK**，真实原表两项已通过环境变量启用、未跳过。覆盖任务／字典／位权限与最小夹具，19／20 级，原表范围，索引投影，JSON 读回，100 次重发，缺池接管，履历标记，零伤害，损坏原表，交付回滚，真实满仓转投，同操作／不同操作 CAS 冲突和重试。
- 真实原表通过 `ONISOUL_AUDIT_PC_TABLES`、`ONISOUL_AUDIT_GIGANTIC_REWARD_TABLE` 指定；未设置任一变量时，两项原表用例 `skipTest`。测试没有写死驱动器路径。真实原池例首次攻击令连携达到 50，额外奖精确为黑魂 4000、`item07_0080001` 20、`item04_0200674` 1、`item07_0070001` 500；黑魂已满时形成两份整包收件箱记录，重发零双发。
- 并发用例使用内存事务替身制造共享版本竞争，不连接 MySQL；只允许一个快照提交，冲突返回失败，重试后攻击次数和来源收据没有重复。
- 全量首轮 `python -m unittest discover -s tests -q`：1625 tests，177.434s，1 failure、0 errors、71 skipped。唯一失败在既有 `test_mission_state_transitions.py:273`，比较完整存档时动作点时间字段相差 1 秒；该模块没有调用巨大恶鬼路径，当前夹具使用真实时钟。单独重放此失败用例 **1 test，OK（0.021s）**；没有修改白名单外文件。
- 补入原表异常用例后的**最终全量**：同一命令，**1626 tests，178.011s，OK（0 failures／0 errors，71 skipped）**。两项新增真实原表用例已运行，未计入跳过；既有大合战用例全部原样通过。
- `python tools/contract_check.py`：**0 issues**（402 端点，392 调用边，111 批次）。
- `python tools/check_public_config.py`：**0 findings**（首次检查 1319 个已跟踪文件）；本批 3 份变更另外纳入提交前 `--staged` 检查。
- `git diff --check`：通过。

## 范围与后续

`giganticRaidBoss/entryGiganticRaidBoss` 和 `battle/executeBattle` 的巨大恶鬼分支增加准入检查；`additionalResult` 和 `giganticRaidBoss/getGiganticRaidBossBattleResult` 现在能投影真实幸运／参与奖励及原收据。未改 `gigantic_schedule.py`，没有修改既有测试、创建额外测试实例或启动本机／云端服务。

严格保留 `BattleLogManager.cs:3721,3921` 的巨大恶鬼无物语过量追击语义：伤害计分截断到本阶段剩余 HP，阶段击破后不把溢出伤害带入下一阶段。下一批接口仍是大炮出击／独立活动期末奖励等既有缺口，本批未冒充已补齐；原 PC 客户端代表流程和参与奖励时点仍待批次验收。
