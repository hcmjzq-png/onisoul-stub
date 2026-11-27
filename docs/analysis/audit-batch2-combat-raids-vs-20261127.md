# 全服体检 Batch 2：恶鬼、VS、大合战

本批修复非物语战报技能槽、恶鬼武具、玩家战后统计、首领家宝引用和三个 VS 排名摘要；基于 `origin/main` 的 `30a37f440cee4e7d9818cf24be30b754ae905c33`，提交供 owner 审核，不合并。

仅修改派工白名单中的四个业务文件、新测试、本报告，以及派工明确允许同步的一处旧 bug 测试断言。`vs_combat.py`、`gigantic_raids.py`、全部 `story_*.py`、台账导出文件和工具均未修改。没有修改运行目录、MySQL、客户端、GUI、云端或真实玩家存档。

## 动代码前的客户端和原表证据

原 PC 源码从既有反编译目录只读核对；表从既有本地安装的 `assets/pc/tables` 只读加载，没有复制或重建测试端。

| 来源 | 已核对内容 | 字段来源 |
| --- | --- | --- |
| `BattleLogManager.cs:486-493` | `Character.skills` 固定读数字键 `1/2/3`；库存仍使用 `0/1/2` | bundle |
| `BattleLogManager.cs:3721-3723,3921-3923` | Akirasetsu、Gigantic 立即退出 overkill 标记逻辑，并把负首领 HP 显示为 0 | bundle |
| `BattleEventList_RoundSkill.cs:123-136` | `execSkill` 的原生 `eskill` ID 走武具技能演出 | bundle |
| `BattleResultManager.cs:729-741` | 消费 `record.skillCount`、`record.maxAttack`，后者显示为部队最大攻击 | bundle |
| `mypageRankingWindow.cs:253,268-280,322,375,787-797` | 国家、周、日摘要读取 `brief.score/rank/lastRank`；国家摘要读取根 `timestamp`，个人摘要使用客户端当前时间 | bundle |
| `mypageRankingWindow.cs:1627-1643` | 国家摘要时间必须匹配 `yyyy-MM-ddTHH:mm:ss+0000`；不能用 Unix 秒、Z 或带冒号的时区 | bundle |
| `WebApiClient.cs:2979-2984,3005-3018`、`api_contract.tsv:304,305,308` | 精确路径为 `ranking/getBriefOfCountryBattle`、`ranking/getBriefOfBattle`、`ranking/getBriefOfBattleDaily`；请求只有已有会话 token，无新增请求参数 | bundle |
| `HTMLRewardMediator.cs:226-231,250-255,483-544` | 个人 brief 也供奖励弹窗使用；该消费者把 `unit` 覆盖为空串，并自行生成 `ranksize/isCurrent`，它们不是这三个 RPC 必需返回的排名字段 | bundle；解释静态契约抽取上下文 |
| `raidBoss.json`、`reward02_battle.json`、`item08.json` | 147 首领、403 奖励行；145 首领有非空引用，去重 99 种引用全部存在；合法家宝还须通过 item08 的 enable/category 校验 | bundle |

原表文件 SHA-256：

- `raidBoss.json`：`2b2d3dc47c66ef80484935807559397882cc05c3b33b86842e4fcae554489fb1`
- `reward02_battle.json`：`4c85eb356286ef6288dbf3372f25b7e6fe74015f4acbdc29be71ab6bea67defa`

## 修复与实际行为

1. `app/business/quest_battle_formation.py:82`：只在战报卡片投影把库存键加一并深拷贝；技能解算仍按原库存键排序，学习品级仍只作门槛，不改发动顺序。恶鬼、普通 VS、大合战共用该投影；物语已有的重投影继续从库存读取，不二次加一。
2. `app/business/quest_battle_formation.py:92`、`app/business/raid_battles.py:86`：恶鬼装载同一角色槽的真实武具，校验拥有权、重复挂装、角色 `equipGrade` 与武具技能自身学习品级，累加库存三围总值，不重复加 `*Add`；遗留空角色槽上的挂装直接忽略。大合战继续通过原有 `VsFormation` 装载武具及官位，不重复叠加。
3. `app/business/raid_battles.py:44`：独立 PvE 武具效果适配使用现有描述编译器和条件准备器，支持当前 Combat 可执行的效果及原表 3～6% 这类区间增益；原生 `eskill` ID、目标、参数变化进入战报。大合战原有 `VsFormation` 只提供技能描述，PvE 引擎在初始化时补上条件准备，并验证 eskill 实际发动一次。未知条件、技能名依赖、未支持效果整项保持不发动，不把它们改成无条件技能。本批不宣称补齐全部 117 种武具技能规则或奖励型、回复型武具效果。
4. `app/business/combat_rules.py:151`：新增分阵营 `skill_counts`，保留旧总数 `skill_count` 供现有调用者兼容；只有成功发动的 Skill（包含武具技能）计数，战术与阵营被动不计。初始值、参数改变和战报事件记录玩家全队攻击总和峰值，包含武具、官位、阵营与回合内增益，后续减益不擦除已达到的峰值。
5. `app/business/raid_battles.py:624`、`app/business/normal_vs.py:513`：三模式 `result.record.skillCount.value` 只取 attacker 阵营发动数，`maxAttack.value` 取本场全队峰值，普通 VS 补齐该字段；既有 `update` 和恶鬼历史最佳写入语义保留。
6. `app/business/raid_battles.py:423`：根据首领 `jewelReward` 查 `reward02_battle` 的 1～10 奖励槽，仅保留 `item08` 中启用且 category=jewel 的物品，去重后均匀抽一件。空引用、缺表、缺池或没有合法家宝时不额外发家宝，原积分与紫魂结算继续；删除与首领无关的固定 `series08_01001` 回退。
7. `app/business/normal_vs.py:69,301`：三个 brief 注册专用 handler，直接调用详细榜的 current/last 同一计算函数，复用锁内玩家快照、分国个人积分、并列排名、日周边界和国家当日去重胜率。国家旧榜无历史快照，沿用详细榜 `lastRank=-1`，不伪造过去名次；未入个人榜为 rank=-1、score=0。国家时间使用精确 UTC 格式，结果由现有信封包装。

`brief.score/rank/lastRank`、`record.*.value/update` 的形状来源为 bundle；统计计算结果来源为本服真实战斗/账本。现有周一起算、国家当日胜率、历史国家榜未保存等策略沿用已有实现，原服具体排期及历史快照语义待验证。本批新增测试中的数值仅为夹具，不是原版新号初始数值。

**过量追击红线保持**：恶鬼和大合战首领 HP 降至 0 或玩家 HP 耗尽后立即结束本轮；没有借用物语五人继续攻击、overkill 标志或跨阶段溢出伤害。伤害事件与大合战实际计分的既有区别保持。

## 原表新发现的分歧

“99 个非空 jewelReward 引用全部存在”成立，但“99 个都是纯家宝池”不成立：97 个池含合法家宝（91 个五件池、6 个单件池），另 2 池不含家宝。所有 99 个引用均解析和验证，不用虚构家宝替换非家宝奖励。

| 奖池 ID | 非家宝条目 | 本批处理 |
| --- | --- | --- |
| `reward02_02_jewel_9002` | `item16_0000001/0000053/0000003/0000004/0000005` | 无合法家宝，安全不发家宝 |
| `reward02_02_jewel_9003` | `item16_0000010` | 无合法家宝，安全不发家宝 |
| `reward02_02_jewel_1039` | `item04_0200741` | 仅从同池五件合法家宝抽取 |
| `reward02_02_jewel_1046` | `item04_0200737` | 同上 |
| `reward02_02_jewel_4001` | `item04_0200745/0200746` | 同上 |
| `reward02_02_jewel_5054` | `item04_0200737` | 同上 |
| `reward02_02_jewel_5056` | `item04_0200757/0200758/0200759` | 同上 |

掉落判定沿用本服既有等级曲线与 Owner/Friend 系数；抽取是**基于真实原表奖池的本服均匀抽取，原服精确掉落分布待验证**。本批未接入这些混合池内非家宝奖励，未把它们记为已发放。

## 旧断言同步（仅一处）

`tests/test_raid_gameplay.py:292` 的 `test_compatible_jewel_drop_uses_original_rate_and_role_coefficient` 原意是验证 100% Owner 与 0% Friend 系数，但把旧 bug 的固定五件池写进断言。本批只为该用例注入明确的 `jewelReward=pool`、一个合法家宝奖励行和物品定义，并把 Owner 断言改为该池物品；Friend 的 0% 断言保留。没有删除用例、放宽掉率断言或改动其他既有测试。

## 验证结果

新增 `tests/test_audit_batch2_combat_raids_vs.py` 覆盖三模式完整技能槽投影、库存不变和顺序、恶鬼武具与原生/真实区间 eskill、门槛和非法挂装、阵营独立计数、全队峰值及减益前峰值、无 overkill、真实 147/99 奖池和合法过滤、真实击破入库及重试防重、三个摘要鉴权与详细榜一致、并列/跨日/跨周、UTC 时间解析。生产表测试使用 `ONI_TABLE_DIR` 指定目录，未设置时读既有本机安装；CI 无生产表时明确 skip，其余夹具测试继续运行。本轮生产表用例实际执行，没有 skip。

| 命令 | 结果 |
| --- | --- |
| `python -m unittest tests.test_audit_batch2_combat_raids_vs -v` | 15 项通过，0 failures / 0 errors / 0 skips；随后大合战 eskill 断言补强的 2 项定向用例通过，最终全量亦覆盖全部 15 项 |
| `python -m unittest discover -s tests` | 最终代码 1624 项通过，0 failures / 0 errors，71 skips，159.429s |
| `python tools/contract_check.py` | 402 端点、392 调用边、5 场景、111 批次；1167 响应键，其中 824 有类型；0 issues |
| `python tools/check_public_config.py` | checked=1321，findings=0；工具声明未扫描 Git 历史 |
| `python tools/check_public_config.py --staged` | checked=7，findings=0 |
| `git diff --cached --check` | 通过（新增测试结尾多余空行已清理） |

最初定向回归暴露的均为新夹具问题：巨大恶鬼夹具缺 phase、入库夹具缺 avatar，以及对混合池错误要求全部条目都是家宝；已根据源码/原表修正并保留严格合法家宝断言。随后新增技能名条件保护并定向验证，避免把已知条件依赖当无条件增益。

全量输出含既有 ResourceWarning、故障注入测试的认证错误文本、临时目录媒体验收日志及“云端正式服 已校验，版本 fixture”；这些来自测试夹具，不是实际线上联调或部署操作。跳过项按各既有用例条件处理，本批三项生产表用例均运行通过。

## 验收边界与下一项

服务端离线请求重放与单测已覆盖本批路径；客户端待合并后的批次回归。受本次任务禁止 GUI、运行目录写入和数据库修改的约束，没有执行本地 PC 实播或线上部署。下一项应在既有本地测试端核对主页面“我的排名”三窗、恶鬼武具技能演出及三种战后统计显示；不另开客户端、数据库或临时实例。

本次白名单禁止修改 `docs/project-status`，因此未重新导出其旧 contract_default 快照；该快照中三个 brief 的旧状态需在合并后由协调者统一导出更新，不能把旧快照当作当前分支的真实 handler 状态。
