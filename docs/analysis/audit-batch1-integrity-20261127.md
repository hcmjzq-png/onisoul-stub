# 全服体检 Batch 1-A：扣费重试、空成功与编队完整性

基线：`origin/main` = `30a37f440cee4e7d9818cf24be30b754ae905c33`。
分支：`codex/audit-batch1-integrity-20261127`。仅修 C01、C02、T01/T02 止血及 T03；未合并、未部署。

## 先行证据核对

动代码前只读核对既有 PC 反编译源码、真实 tables 和仓库业务代码；没有启动客户端、操作 GUI、改运行目录或数据库，也没有接触云端。以下源码引用均为原 PC 文件名及行号。

| 问题 | 客户端与表证据 | 本次结论 |
| --- | --- | --- |
| C01 | `WebApiClient.cs:190` 至 `213`，最多十次发送同一 `form.data`，失败间隔 3 秒；`:259` 至 `270` 仅把参数 JSON 放进 params；`:926` 至 `934` 加速请求为 token/buildingId/id/count，count 为字符串 | 原 PC 没有 operationId、任务代次或目标时间；不能凭空区分完全相同的两次点击与网络重发 |
| T01 | `DeckConflate_SkillRefresh.cs:250` 至 `277` 读取 characterIds/skillCoins 并删除材料；`:526` 至 `541` 必读 result.character/category/amount | 空成功不代表技能刷新或技能币兑换已实现，必须拒绝 |
| T02 | `DeckEquip_Evo.cs:200` 至 `227` 必读 result/usedId/usedResources/grade/learningSkills/equipData；`WebApiClient.cs:1179` 方法映射 deck/gradeUpEquip | 缺少结算时不能发空成功 |
| 其他危险占位 | `PoliticFSMChangeMap.cs:94` 成功即推进地图；`BoosterPack_Work.cs:193` 至 `243` 必读卡包内容、实例、余额并继续演出；`NineGridDataManager.cs:44` 至 `120` 抽取/领奖结果交给解析器并推进状态 | 仅封禁已核实的八条写接口，不扩展到未知读接口 |
| C02 / T03 | `DeckPostPanel.cs:375` 至 `397` 按人槽下标绑定武具；`:517` 至 `540` 序列化各武具实例槽；`CharacterConflateFablic.cs:708` 至 `730` 以 EquipGrade > 人物 Grade 标记失效；`PoliticDeckTableAccessor.cs:27` 至 `40` 累加响应 int + intAdd | 共用人槽、武具去重和佩戴门槛；总值与可移除增量不能再次叠加 |

真实表只读结果：accelerate_produce_task 五档分别为 600/1800/3600/14400/28800 秒和 1/3/6/24/48 点券；equip 72 行含 equipGrade；character 3814 行含 atk/def/int；potion 215 行；errantry 六条路线含智略门槛和时长。没有改原表或新增初始数值。

`card_growth_services.py:318` 至 `319` 同时增加 stat 与 statAdd，`:357` 至 `358` 拆除时从总值减去增量。全仓检索 intAdd/atkAdd/defAdd 后核对：`equip_powerup.py:27` 起明确用 total - Add 建成长锚点，再把 Add 加回；普通 VS 的 `vs_combat.py:49` 与物语的 `story_battle_replay.py:49` 使用保存的装备总值。atk/def 具有相同总值/可移除增量语义，本次发现的重复读取位于两个智略计算模块，无需修改其他文件。

## 修复与回放结果

### C01：付费加速

- `app/business/production_task_actions.py:43`：规范化 buildingId 和 count；显式 operationId 沿用仓库既有 32 位小写十六进制格式。收据保存请求身份和原成功业务响应，在保留窗口内换服务实例、过短窗、收获后仍可重放；同一标识换参数拒绝。
- 收据位于服务端内部 `productionAccelerationReceiptsV1`，与余额、task 和 plan 的 dueTime 通过既有玩家锁及 CAS 一次提交。保存冲突不会留下扣费或收据；八并发相同请求仅扣一次。
- 无 operationId 的原 PC 按规范化 buildingId/id/count/可选 expectedDueTime 建指纹，并记录现有 plan.generation 和加速后目标时间。120 秒滑动短窗内重发回原成功；后续操作改变目标或任务代次后，旧请求明确拒绝且零扣费，避免覆盖新任务。
- 不同档位或数量可连续加速；同档位的新 operationId 或新的 expectedDueTime 也可立即加速。旧 PC 在短窗内完全同体的再次点击会被当作重试，需换档位/数量或等待短窗；该限制是信息不足时的本服止血策略，不能宣称恢复了原服操作身份。
- 旧请求收据最多 256 条，短窗外清理；显式收据改为最近 512 条 FIFO 滚动窗口，满额淘汰最早插入项后继续正常加速。显式顺序单独持久化在 explicitOrder，重放不移动顺序，JSON 对象键重排不影响淘汰。旧存档没有顺序表时按 lastSeen 恢复顺序，同时间戳保留存档现有顺序；下一次新增成功显式操作会一并裁剪超过窗口的旧收据。新增、扣费及淘汰在同一次 CAS 中提交，失败时全部回滚。
- 同文件 cancel 只清任务和计划，不扣费、不退费、不发奖，因此没有同类重复扣费路径。它没有客户端任务身份，跨新任务的迟到取消属于后续范围，本批未改其规则。

120 秒是本服兼容窗口，覆盖普通十次重试的 27 秒等待间隔；原请求单次超时上界没有直接证据，超窗后的完全同体请求不能保证永久幂等。显式 operationId 在最近 512 条窗口内不受此时间限制，已被 FIFO 淘汰的旧标识不再有收据重放保障，不能当作新点击重复使用。expectedDueTime 为本服新增可选请求字段，原 PC 未传入，客户端接线待验证。

### T01/T02：八条写接口诚实拒绝

`app/business/placeholders.py:23` 增加 deck/setSkillSlot、deck/setSkillcoins、deck/gradeUpEquip、politic/map/switchMap、politic/boosterPack/buy、politic/boosterPack/buyWithItem、politic/mypage/playNineGridGacha、politic/mypage/claimReward。

沿用既有错误信封和契约默认字段，返回 succeeded=false、errorReason 与可理解的“尚未开放、未扣费/未消耗”说明；GameRestarter 的 errorReason 检查可阻止成功消费者继续执行。真实业务 handler 仍能覆盖默认 handler。本批没有实现这些玩法或修改客户端错误提示机制，X01 恢复体验仍独立待办。

注册边界：非 local-test 的真实 build_registry 中，上述八条均为诚实拒绝。local-test 下，`app/business/local_state_debug.py:387` 会注册 LocalPaidBooster，覆盖 politic/boosterPack/buy，提供已有本地卡包测试业务；buyWithItem 等其他七条不因此开放。新增测试构建非本地注册表并逐条派发八个接口，另对数据库入口设置失败保护，不把纯默认 Registry 的结果外推到所有环境。

### C02：智略口径统一

`app/business/production_modifiers.py:58` 和 `app/business/travel_trade.py:71` 均改用 `decks.equipped_cards`：仅有效人槽的自有武具可参与，同一实例最多计一次；人物品阶不足时该武具贡献为零。读取时忽略旧存档中的空人槽挂装、重复、缺失实例/定义、非法武具 ID 或位置及损坏的武具槽容器，不修改旧编队，也不因此阻断主城生产/收菜/旅交易。生产的前置 validate_formation 同步只严格验证人物和战术，把武具读取降级交给共享函数。

重复武具按槽位 0→4 取第一个合法且达到门槛的位置，空人槽或不够品阶的位置不会抢占后续合法位置。grade/equipGrade 使用与 VS/物语一致的 integer(value, 1, 10)，不再借 character_id 解析品阶；缺省、布尔、字符串、小数及越界品阶会报告清晰的整数参数错误，这类原始人物/定义损坏仍不伪造为合法数据。

人物与武具的 int 均为已经包含 intAdd 的总值，只读取一次。能力石真实业务回放 1000 → int=1100/intAdd=100 后，两条链均为 1100；五人、满装、部分装、空装和门槛上下边界结果一致。

旅交易响应仍保留原字段 int/intAdd/baseId/grade/voice/totalIntelligence：int 放人物保存总值，intAdd 仅放合格武具总值，使原 PoliticDeckTableAccessor 的 int+intAdd 与服务端一致。字段消费来源为 bundle；这个拆分是本服兼容策略，原服务端如何拆分待验证。没有把新的收据或任务代次投影到客户端响应。

既有测试唯一例外：`tests/test_travel_trade.py:150` 的总值断言从 1011 改为 1009，仅改一条断言。该样本人物 999、装备 int=10/intAdd=2；旧断言把已含增量的 10 重算成 12，与装备成长和 VS 语义冲突。

### T03：保存前拒绝非法武具编队

`app/business/decks.py` 的 validate 保存校验：规范化武具实例 ID，拦截同一编队内重复武具，包括数值/字符串别名；空人槽或缺失人槽不能挂装。五人满装、空装、部分装均通过，多个不同编队复用同一件库存武具仍允许。

旧存档的 initialize/getDecks 读取投影未增加保存校验，也不会静默修剪玩家阵容；回归证明非法武具阵容可读回供修复、合法部分继续用于结算，重新保存非法武具阵容仍严格拒绝。实际请求回放覆盖手动生产开工、收菜、旅交易 getStatus3 及 deck/setDecks 的拒绝。

## 验证

`tests/test_audit_batch1_integrity.py` 首轮 17 项、评审修补后共 25 项回归，使用现有内存状态、小表 fixture 与注册表构建检查，不连接实际数据库。

首轮提交 c521616 的验证记录：

| 命令 | 结果 |
| --- | --- |
| `python -B -m unittest tests.test_audit_batch1_integrity tests.test_production_lifecycle tests.test_travel_trade tests.test_decks_legacy_counts tests.test_production_completion tests.test_response_shapes` | 69 tests / 0 failures / 0 errors，OK，0.972 秒 |
| `python -B -m unittest discover -s tests` | 1626 tests / 0 failures / 0 errors，OK (skipped=71)，183.225 秒 |
| `python -B tools/contract_check.py` | 402 端点 / 392 调用边 / 111 批次 / 1167 响应键，0 issues |
| `python -B tools/check_public_config.py` | 新增文件入暂存后 checked=1321 / findings=0 |
| `python -B tools/check_public_config.py --staged` | checked=8 / findings=0 |
| `git diff --check` | 通过 |

全量测试的可选 MySQL / 本地二进制 / 未安装依赖分支按仓库现有 skip 条件处理；没有为跑测试开启隔离数据库或实例。输出中的“云端正式服 已校验，版本 fixture”来自既有运维工具测试替身，没有连接正式服务器；ResourceWarning 为既有测试文件/HTTP 替身清理提示，没有 failure/error。原 PC 客户端待合并后批次回归；本次只做源码/原表核对及内存请求回放，不把这些结果记成原 PC 已验或线上已部署。

## 跨模型评审跟进：F1 / F2 / F4

本轮以 c521616 为修补起点，仍限制在原八文件白名单内；只改 decks.py、production_modifiers.py、production_task_actions.py、本测试和本报告，未修改其他并行批次文件。

| 项目 | 修补与证据 |
| --- | --- |
| F1 | 读取侧安全忽略非法武具，保存侧原 T03 保护不变；回放证明非法阵容不能重新保存，但生产开工、收菜及旅交易读取通过，合法武具不重复计入，原存档阵容不被静默改写 |
| F2 | 显式收据从 4096 条满额拒绝改为 512 条 FIFO；覆盖最旧项淘汰、连续新加速、窗口内重放和意图冲突、无顺序表旧结构迁移、JSON 键排序、重放不变为 LRU、淘汰与扣费 CAS 回滚 |
| F4 | 人物与武具门槛用共享整数解析的 1..10 范围，整数浮点有效，缺省/布尔/字符串/小数/越界按整数参数错误拒绝；新增非 local-test 真实 build_registry 的八条拒绝断言，禁止测试访问实际数据库 |

**F3 已知限制保留**：旧 PC 无 operationId、任务代次或目标时间，120 秒滑动窗内完全相同的新点击与重发不可区分；需要换档位/数量或等待短窗，显式新 operationId/expectedDueTime 可区分新操作。不能把这个止血策略宣称为旧 PC 永久幂等；本轮没有修改客户端或扩大原操作身份范围。

本轮验证：

| 命令 | 结果 |
| --- | --- |
| `python -B -m unittest tests.test_audit_batch1_integrity` | 25 tests / 0 failures / 0 errors，OK，0.305 秒 |
| `python -B -m unittest discover -s tests` | 1634 tests / 0 failures / 0 errors，OK (skipped=71)，155.715 秒 |
| `python -B tools/contract_check.py` | 402 端点 / 392 调用边 / 111 批次 / 1167 响应键，0 issues |
| `python -B tools/check_public_config.py` | checked=1321 / findings=0 |
| `python -B tools/check_public_config.py --staged` | checked=5 / findings=0 |
| `git diff --check` | 通过 |

首次扩大定向测试时，新增保存用例错误假定 deck/setDecks 失败也有 succeeded 字段；真实接口为裸映射错误信封，已改为断言具体 errorReason，25 项定向回归随后通过。这是新增测试断言修正，保存侧没有放松校验。

## 交付范围与后续

严格修改五个白名单业务文件、新测试、本报告，另使用任务明确允许的既有测试单断言例外；没有修改工具、HTTP 层或其他并行批次文件。系统台账同步涉及白名单外文件，留给合体批次处理。

下一接口闭环为 deck/setSkillSlot 的真实技能刷新结算；当前明确未开放。新分歧：旧旅交易断言认可重复 intAdd，本批按成长/战斗保存语义纠正；旧 PC 缺操作身份导致同体点击与重试不可区分，短窗防重与原服永久幂等需要分开记录。
