# 全服体检 Batch 1-C：魂签技能、进化觉醒与收据滚动窗口

日期：2026-11-27。基线：`origin/main=30a37f440cee4e7d9818cf24be30b754ae905c33`。
范围：S06.5 普通魂签、S06 普通武将进化；仅修改本批五个白名单文件。
服务端行为与原表测试已补，原 PC 客户端待合并后批次回归；没有修改运行目录、数据库、GUI 或云端。

## 修改前证据与来源

只读来源：指定的反编译目录 `country-select-20261115/pc/`，以及既有本地
`assets/pc/tables/`。先读当前台账、协作约定、`ordinary-lottery-20261125.md`、
`character-evolution.md`、现行 handler、投影及相关测试，再实现本批改动。

客户端消费（**bundle**）：

| 消费点 | 实际契约 |
| --- | --- |
| `onikujiWork.cs:372-387` | 遍历 `skills` 的值，读取 `id`；遇 `empty/none/空串` 即停止；不按学习门槛筛选抽卡展示 |
| `onikujiParam.cs:80-96` | 最多显示三张技能牌，查真实技能图及类型 |
| `CharacterStatus.cs:205-223`、`Skill.cs:26-61` | 槽键可解析成整数，技能值读 `id/learning/level/exp/visible`；`learning` 为数值门槛 |
| `CharacterConflatePreviewSkill.cs:201-218` | `learning <= characterGrade` 才设为 open；未达门槛用灰色，`visible` 控制是否显示名称 |
| `CharacterConflatePreview_Character.cs:210-214,223-242` | G2/G4/G6 刷新按钮分别对应索引 0/1/2 |
| `DeckConflate_SkillRefresh.cs:513-582` | 刷新按 G2/G4/G6 生成支付 ID；响应读取 `result.character`，不是本批进化响应 |
| `DeckConflate_Evo.cs:214-257,354-375` | 消耗 `usedId/usedResources/grade/learningSkills/characterData`；`learningSkills.Count != 0` 选择觉醒效果，逐项读 `id` 显示技能名；成功音效 se063，失败 se064 |
| `decks.character_wire:12-21` | 正常武将投影固定字符串键 `0/1/2`；空位仅在响应补 `id=empty`，不入存档 |
| `quest_battle_formation.py:59-68`、`production_modifiers.py:65-72` | 实际战斗、内政用 `learning <= grade` 判断技能可用 |

指定的 `CharacterData.cs` 和 `SkillData.cs` 在该 PC 目录不存在；搜索反编译分析根目录也没有这两个精确文件名，
仅发现另一个用途的 `NineGridCharacterData.cs`。实际普通武将消费者是上述 `CharacterStatus.cs` 和 `Skill.cs`。
没有读到字符串 `status=open/locked/learning` 的武将技能协议；本批不伪造这种状态字段。

只读扫描所有文件名含 skill/character/lottery/onikuji 的原表，共 **25 张**：

- `character` 3814、`characterGrade` 10、`characterLevel` 850、`characterVoice` 338、`enlarge_character_limit` 4。
- `questCharacter` 844、`questCharacterVoice` 14、`monsterSkill` 400、`equipSkill` 117、`equipSkillMessage` 405。
- `skill` 4129、`skillLevel` 100、`skillMessage` 11760、`skill_slot_payment` 6。
- `skillRefreshG2` 200、`skillRefreshG4` 235、`skillRefreshG6` 158。
- `lottery` 7；七个奖池分别 85/44/74/137/81/202/119 行（oni/turf_war/green/blue/yellow/black/white）。

逐表解析了根键、记录字段、技能引用及限制分布；另读 `onoff_table` 确认开放紫、赤、绿、黄、黑，青、白关闭。
`character` 的所有行都没有技能列，未找到逐武将固定／固有技能映射，也没有抽卡出技概率表。
刷新三表每行**只有 `id/rate/rate_credit`**，全部 593 个引用都能命中 `skill`（不等于 593 个互异 ID）。
它们没有阵营、兵科或品阶限制列；不能把它们称为已还原的原服初始／觉醒奖池。

| 原刷新表 | 技能 type：battle/politic | inheritClass 分布 | inheritConditions 分布 | inheritGrade |
| --- | --- | --- | --- | --- |
| G2 | 178/22 | all 195；spear/bow/blade/troop/gun 各 1 | 空 195；排除 male/unknown 5 | 全部 1 |
| G4 | 213/22 | all 209；bow 7、blade 8、spear 8、troop 1、gun 2 | 空 222；排除 male/unknown 9；排除 female/unknown 4 | 全部 1 |
| G6 | 138/20 | all 154；bow 1、blade 1、spear 2 | 空 156；排除 male/unknown 2 | 全部 1 |

`inheritClass/inheritGrade/inheritConditions` 是 `skill` 的继承限制，客户端解释见
`DeckConflate_Skill.cs:476-545`；不是原表对抽卡生成技能的已证实限制。
技能发动条件里的阵营／站位等仍是发动条件，本批没有把它们误当成获得限制。

原始文件 SHA256：

| 表 | SHA256 |
| --- | --- |
| character | `811b7dc8d58563dc287cfdce07104cabf5bda49823d976e1fd9440f0f05f90c8` |
| skill | `f1fa45ed69abb41a758b30445c038c39a2d17f92e78a410fa678df82ac9d5cd3` |
| skillRefreshG2 | `ddc950f0fd8e892b12e2865458ce43b4fe411154a4f7a8a422acc3ff6395b4de` |
| skillRefreshG4 | `e3cfc41829ff8be9cedbc36ef8fb245338f4515baf4b981a9261baac23e7ea84` |
| skillRefreshG6 | `a420b5834dba41176fae7fc64aa3904af32b6c5209b4f305a291011576cfda17` |

## 修复行为与可撤回策略

### G01：新抽武将有真实技能牌，但不会在 G1 发动

`ordinary_lottery.py` 发放新武将后调用独立的 `character_skill_policy.py`，替换空技能字典，
不修改原抽签权重、开关、费用、发奖数量或原子交付路径。
新 G1 卡保存三槽：`0→learning=2`、`1→4`、`2→6`，都有真实 ID；抽卡即能展示，
未到品阶在编成界面锁定，战斗与内政不会发动。
结果仍使用原来的 `NativeMsgpackResponse`；奖品／人物／武具集合结构不变。

**SERVER_COMPAT_SKILL_POLICY=`refresh-pools-uniform-v1`（本服兼容口径／待验证）**：

- 对每个门槛从同名真实刷新池取合法 ID，不放入任何虚构技能。
- 先保守筛选技能类型 battle/politic、可用继承兵科与品阶、已知性别排除条件，再均匀抽取、跨槽 ID 去重。
- 无新增阵营权重，因为原刷新表没有阵营获得限制。继承限制用于本服保守筛选，不冒称原服抽卡规则。
- 不使用 `rate/rate_credit` 作为初始／觉醒概率；那些是原刷新权重，不能据此宣称还原抽卡概率。
- 预设三槽、均匀概率、初始 `level=1/exp=0/visible=true` 都是本服策略／待验证。
- 原表 ID、类型及约束来自 bundle；字段的名称／类型及锁定判断来自客户端 bundle。
- 旧的部分目录（测试夹具没有声明刷新表）保留空位，不回退到调试技能；生产目录已声明但缺失文件会在提交状态前失败。

原有 `test_unknown_initial_skills_do_not_import_local_test_profile` 的 `skills == {}`
意图是禁止导入调试假技能；其目录未包含刷新表，仍按原断言通过，未修改任何既有测试。
真实生产目录则由新增测试断言必须有三个合法预设技能。

### T04：成功跨门槛才填老空技槽并返回觉醒信息

成功进化时，已有预设的 `learning` 门槛保持原值，跨过门槛就进入 `learningSkills`，
客户端依新品阶认定已解锁；不需要另外写字符串状态。
老空技卡仅在**这张卡真正成功跨过 G2/G4/G6** 时，为相应空槽补一个合法、不重复技能。
不扫描其他卡，不在读取存档时补卡，也不追补这次没有跨过的历史门槛。
已有继承／旧布局不覆盖；同门槛已有技能时不额外补第二个，已有占用槽不替换。
已有 G8 等自带门槛仍按保存值觉醒；没有找到 G8 刷新表或生成规则，不捏造新 G8 技能。

进化失败不选择新技能、不保存补槽、不返回觉醒技能；原材料／锁定／退休编号／CAS／三围保留逻辑不改。
已保存技能仍在概率抽样前验证，损坏技能拒绝扣费。
数值重置、原服固定固有技、特殊觉醒门槛和原服概率仍待验证。

### G05：收据保持 2048 条，抽签不再永久停机

保留 `ordinaryLotteryReceiptsV1[operationId]={intent,response}`，新增内部状态
`ordinaryLotteryReceiptOrderV1` 显式保存 FIFO 顺序。
状态层 `app/state/transactions.py:55-56` 会 `sort_keys=True`，因此仅靠收据字典插入顺序会在重载后误删近期收据；
新增队列避免这个问题，**不需要数据库迁移**。

已有收据重放与意图比较先执行；新抽签成功后才加收据和淘汰队首，失败不淘汰。
窗口内同 ID 精确重放原结果，意图改变仍拒绝，不再扣魂；并发仍通过既有原子事务和角色锁。
老存档无队列时，首次成功请求按已存储顺序建立队列；老结构没有时间戳，无法声称恢复其真实历史先后。
从新队列建立起，FIFO 跨 JSON 排序／重载保持准确；旧存档即使已有超过 2048 条也能继续并收敛到窗口上限。
**窗口外已淘汰 ID 不再提供无限期幂等保证**，客户端每次新操作须继续生成新 ID；这是明确的滚动窗口边界。

## 验证记录

环境：既有本机 Python 3.15.0，所有命令加 `-B`，没有新增隔离环境。
生产用例直接读取既有表，四项生产测试实际执行，未 skip；MySQL 三类 opt-in 环境变量显式设为 0。

| 验证 | 结果 |
| --- | --- |
| 原有普通抽签＋进化定向测试 | 首轮 23 项，0 failures / 0 errors |
| 新增用例首次执行 | 15 项；5 个 errors 均为旧测试夹具缺少 G4 以上等级行（如 `4_80/7_100`），生产用例和 2055 连抽已通过；只在本批新增测试补行存在性夹具 |
| 修正后失败项＋缺表拒绝用例 | 5 项，0 failures / 0 errors |
| 全量 `python -B -m unittest discover -s tests -q` | 1624 项，198.209 秒，0 failures / 0 errors；OK (skipped=71)，含新增 15 项与四项生产表用例 |
| `python -B tools/contract_check.py` | 402 端点、392 调用边、111 批次、1167 响应键；0 issues |
| `python -B tools/check_public_config.py` | 最终 checked=1322，0 findings |
| `python -B tools/check_public_config.py --staged` | 五个白名单文件，checked=5，0 findings |
| `git diff --check` | 通过 |

新增用例覆盖：

- 五池全部 **233 个武将奖位**逐一强制命中生产权重区间，验证真实技能池／三槽／G1 锁定态／原生 MessagePack 反读。
- 原表计数与引用、保守兵科／性别／品阶过滤、去重、缺文件／坏引用拒绝。
- 新预设卡及老空技卡依次成功到 G2/G4/G6，正常中间品阶无觉醒、不提前解锁；不改其他老卡，三围保持。
- 旧布局／继承技能和已有 G8 预设保留；失败不生成技能；生产满仓整笔回滚。
- **2055 次**不同 operationId 的真实 `settle_request→settle` 抽签，继续第 2056 次，余额／发奖／累计次数一致。
- JSON 排序重载后窗口头、中、尾收据精确重放、意图改变拒绝、FIFO 淘汰准确；2050 条无队列老收据兼容。
- 同一操作 16 个请求、8 个线程只扣魂发奖一次；模拟 CAS 失败不提交扣费、收据或淘汰。

全量输出的鉴权模拟日志、旧测试 ResourceWarning 不构成失败；“云端正式服 已校验，版本 fixture”
来自既有部署脚本的 fixture 测试输出，不是本批连接或部署云端。71 项为既有条件跳过，未启用数据库 opt-in；
四项生产表用例均执行，未跳过。首次夹具失败已如上保留，不把失败尝试抹去或写作通过。

## 交付边界、分歧与下一步

本批修复 G01/T04/G05 的服务端缺口；不是原服固定固有技或原服抽卡概率还原。
与旧 `character-evolution.md` 的分歧：旧实现仅回已有预设；本批增加明确标注的本服生成兜底，原文在白名单外未改。
与旧普通魂签报告的分歧：生产新卡从空技能变为三个待觉醒预设；来源仍区分 bundle 和本服策略。
系统总台账、`docs/api_schema.md` 均在本批严格白名单外，相关字段来源在本报告列明，由集成方后续同步。

现可回包接口：`politic/lottery/lot`、`deck/gradeUpCharacter`。
下一接口：`deck/setSkillSlot` 刷新执行闭环，属于后续独立任务，本批不越界实现。
PR 保持未合并；可通过撤回本批提交回滚，技能选择策略可单独替换。
原 PC 演出、音效及资源加载仍标记**客户端待批次回归**，本批没有声称做过 GUI 验收。
