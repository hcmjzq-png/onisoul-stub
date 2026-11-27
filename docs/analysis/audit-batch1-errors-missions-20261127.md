# 全服体检 Batch 1-B：错误分层、任务奖励容量与任务谓词

基线：`origin/main` / `30a37f440cee4e7d9818cf24be30b754ae905c33`。范围：S03.3 任务条件/奖励、S03.6 消耗条件、S09.2 收件箱交付；本报告承载本批验收记录，系统总台账受文件白名单约束未改。

本批只读指定反编译源码及表、修改工作树源码、运行内存/临时文件测试；未操作 GUI，未改运行客户端 DLL/unity3d、运行目录或 MySQL，未接触云端。客户端待合并后批次回归；代码接线、离线源码补丁、原客户端验收、部署分别记录。

**上线门禁尚未完成：必须先编译并安装独立客户端补丁产生的两份 C# 源码，再通过下文面板批次回归，才能上线新的服务端失败契约。PR #142 须等 #137/#138/#140 合并并同步其新增错误断言后再合并；当前 `mergeable=true` 不能代替这两项门禁。**

## 客户端先行证据与分歧

源码根记为 `<pc-source>`，即任务指定的 `country-select-20261115/pc`；表根记为 `<table-root>`，即任务指定运行资源中的 `assets/pc/tables`。下面是实际读到的文件，不以未找到的类名补造协议。

- `GameRestarter.cs:70-90`：结果不是 Hashtable 或存在 `errorReason`（除固定忽略值 `hoge`）即全局错误；不检查 `succeeded`、`errorCode` 或 `message`。`:108-114` 暂停服务、丢 RPC、清 WebApiClient、取消加载并清全局场景读取。
- `WebApiClient.cs:315-341`：解析后先执行 `errorFilter_`，之后调用 responder；responder 异常又走 `errorNotifer_`。因此仅在服务端删掉 `errorReason`，不足以保证旧消费者安全。
- 搜索指定反编译目录及其父分析目录，没有读到 `RpcBase.cs`、`ErrorWindow.cs`、`CommonDialog*` 或 `SystemError*`。实际队列是 `RpcQueue.cs:50-104,128-134`，实际错误窗口是 `ErrorDialog.cs`、`GameRestarterDialog.cs`、`MessageWindow.cs`；未把不存在的类当证据。
- `LoginEnvironment.cs:256-277` 的 **`registerName`** 才读取 `succeeded` 处理命名检查，不能把它当成建角回调的证据。`:280-300` 的 **`createNewPlayer` / `auth/createPlayer` 回调完全忽略结果，`:297` 无条件 `callback(isOK: true)`**；因此建角的所有拒绝（包括重名）必须保留 `errorReason`，先由原全局过滤器截住，绝不能静默放行未创建角色。`SessionKeeper.cs:47,70,110,130` 把 `succeeded` 用于玩家是否存在，也不能证明建角已成功。
- `UserStatus.cs:1382-1404` 改城名按容器分支读取布尔或空根映射；`DeckMake.cs:906-976` 仅认 `*DeckWarning` / `errorReason`，未知的 `succeeded/recoverable/errorCode/message` 根键会被当成无警告、保存成功。其他裸映射消费者还会把根值直接强转为记录。因此全部 `BARE_MAP` 拒绝必须保留 `{errorReason: ...}`，不能把裸元数据根当成可恢复失败契约。
- `DeckConflate_Conflate.cs:262-282,524`、`DeckConflate_Evo.cs:206-210`、`DeckEquip_Conflate.cs:261,537`、`DeckEquip_Evo.cs:202`、`DeckConflate_SkillRefresh.cs:252,438` 只按 `errorReason` 分支，直接删字段可能进入错误的成功路径或提前返回。
- `ShopItemBuild.cs:159-172`、`ShopItemSupport.cs:341-344`、`ShopItemNationalPower.cs:193-196` 有局部错误分支；`ErrorDialog.cs:49-98` / `MessageWindow.cs:265-314` 仅映射少数固定错误字符串，不能直接显示任意中文服务端诊断。`MessageWindow.cs:166-174` 的 `DirectMessage` 才是明确的直接文本消费入口。
- `InventoryEvolutionList.cs:115-122` 使用局部失败窗口；`PoliticFSMAutoHarvest.cs:89-94`、`PluginRunner_DoHarvest.cs:66-69` 读 `errorReason` 后恢复/报告失败；`mypageSelfIntroduction.cs:95-112` 在非 ymbga 分支只要没此字段就当成功。`DeckMake.cs:904-959` 按空根/警告/errorReason 判断保存结果。这些调用点需要局部兼容，而不是把普通拒绝升级为掉线。
- `PoliticMissionProgressList.cs:1237-1244` 不读 `succeeded`，直接遍历 `mission` 并把同一个顶层 `toInbox` 传给每个任务；`PoliticMissionProgressStatusBase.cs:257-265` 接收状态并清 `isFreezing_`。失败回包必须带可信旧状态才能解除任务等待；批量同奖品必须逐任务携带溢流，避免重复扣同一个整批溢流量。
- `RewardProcessor.cs:139-175`（`getGainReward` / `processAll`）对每个奖品做 `reward - toInbox`；`RewardMenu.cs:218-222,238-260` 应用该差量并按转投品类显示说明。`UserStatus.cs:973-1001` 本来就把资源变动截到 `maxAmount`，服务端不得保存超过该上限的新奖励。

指定 `politicMission.json` SHA256：`1f8b764ee8d9f078d4fb4250f91d22ec055570162239b4be8613aa3c9e75863b`。全表检索三个谓词，只读到以下四项（每项条件组 1 都是 `conditionCount1=1`，`grade/level=any`，其余两组为空）：

| index / ID | 谓词 / target | 比较 / 参数 | 实读 boot |
| --- | --- | --- | --- |
| 28 / `po_mission_00028` | `checkMyTownName` / 空字符串 | `eq_greater_than` / 1 | `clear_mission`，前置 `po_mission_00125` |
| 29 / `po_mission_00029` | `checkMyProfile` / 空字符串 | `eq_greater_than` / 1 | `disable` |
| 171 / `po_mission_00146` | `checkMyProfile` / 空字符串 | `eq_greater_than` / 1 | **`disable`**；data 保留 `po_mission_00024` |
| 70 / `po_mission_06000` | `payoutResource` / `item11_0000301` | **`greater_than` / 100** | **`disable`**；data 保留 `20` |

重要分歧：本次指定文件的 #171、#70 已禁用，不能沿用审计摘要“#171 当前必卡、#70 只是等级 20 未达”的描述。代码补齐其谓词，真实表测试验证未满足/满足的测量，同时断言禁用任务始终不能被 transition 开启；未修改任何运行表。`defines.level_limit=15`、`soul_limit=60000`。

`PoliticMissionConditionOne.cs:298-311` 比较主城名和 `country_setting.defaultMapName`（`CountrySettingAccessor.cs:143-150` 返回原字符串）；服务端可信位置是 `mapNames["0"]`（`player_services.py:174-179` 的写入口）。`:314-322` 检查简介非 null/非空，可信位置是 `selfIntroduction.message`（`player_services.py:149-158`）。`:336-345` 的 `payoutResource` **读当前余额，并非累计消耗**；`:374-378` 的比较是严格大于，所以粮 100 不过、101 才过。`PoliticMissionProgressStatus.cs:551-583` 声明按参数扣款的方法；本次未发现常驻任务调用它的生产者，不伪造累计消费事实。

## 修复实现

### X01

`gameplay.py` 的统一 `_failure` 对已支持的非裸映射业务路径返回可恢复拒绝：`succeeded=false`、无 `errorReason`、`recoverable=true`、结构化 `errorCode`、中文前缀及原始诊断 `message`。资源/仓库不足、失效材料、普通参数校验、普通功能关闭及 CAS 冲突走此路径。**全部 `BARE_MAP` 拒绝直接返回 `{errorReason: ...}`，`auth/createPlayer` 的全部拒绝也强制保留 `errorReason`，即使内部显式传 `fatal=False` 也不能绕过；`deck/setDecks` 在未来接入原生 `*DeckWarning` 之前继续走原错误过滤器。** 这是原消费者不能识别新失败形状时的兼容保护，不宣称这些例外已做到局部恢复。

认证缺失/失效、缺失必要表、明确需要修复/迁移的存档和石高可信状态错误同样保留致命 `errorReason`。普通业务诊断中的 `location mismatch` 不被泛化为致命错误。二次定向测试遍历全部已登记裸映射端点，并实跑无效建角参数及模拟唯一约束冲突，确保拒绝不会被未打补丁原客户端误当成功。

任务拒绝与 CAS 冲突回包还返回保存中的任务状态及空奖励，使原 `callbackChangeStatus` 能解除冻结；没有提前保存失败批次中的中间状态。

范围边界：本批覆盖调用 `GameplayService._failure` 的业务路径。只读搜索还发现 `account_progress_daily.py:118`、`adventure_events.py:62`、`periodic.py:48`、`economy_services.py:68-74` 及默认占位处理器存在独立错误构造；这些不在生产文件白名单内，未改成新契约，不能据本 PR 宣称全仓每条错误路径均已迁移。

配套 `tools/patch_recoverable_error_client.py` 只生成离线 C# 源码，输入分别为 `WebApiClient.cs` 和 `PoliticMissionProgressList.cs`，输出必须是新 `.cs` 文件；拒绝覆盖、拒绝 DLL/unity3d 输入、拒绝向运行目录输出。`--revert` 精确恢复输入源码；未编译或安装到运行客户端。

传输补丁在原致命过滤器之后识别明确 `succeeded=false && recoverable=true` 的结果，克隆回调表并仅向旧回调提供局部 `errorReason` 别名，让原拒绝/清理分支执行；线上的原响应对象保持无此字段。回调解析异常及提示窗口异常仅记录局部日志，不再转成全局 `GameRestarter`；随后经原 `DirectMessage` 显示中文诊断。成功与致命回调保留原分发代码。某些原商店回调自身也开窗口，可能与兜底提示重复；具体面板恢复及提示去重留给客户端批次回归，不声称已 GUI 验收。

### M01

`_grant_items` 在玩家草稿内分别计算四资源的 `maxAmount` 余量、七魂的 `defines.soul_limit` 余量及武将/武具余位；只接收可容纳部分，剩余奖品通过既有 `SocialInboxServices.stage_parcel` 入持久收件箱。角色/武具定义校验和实例分配复用 `RewardDelivery` / `ItemDelivery`；收件箱依旧由既有 reader/resolver 验证、领取和维护 consumed tombstone，没有另造包裹格式。`grant_or_parcel` 是整批直发或整包转投的策略，不能表达本次要求的精确余量拆分，因此复用其下层交付器和包裹 API。

教程武将通过共用的严格表校验后才能直发或转投：`character.id == item.parameterId`、`voice` 必须为字符串、三围必须为整数，连同 item 启用/类别检查一起保留原校验强度。原教程卡恢复路径也复用相同校验；满仓不构成跳过校验的理由。

`missionRewards` 收据、直接入库、溢流包裹及任务关闭同一次 `_save` 提交；稳定 issuance ID 为 `politic-mission:<mission-id>`。入箱验证失败、后续批次失败、CAS 失败均不提交；发现已有 issuance 但缺对应任务收据时拒绝继续发奖，要求修复。重试关闭已领任务返回空顶层/逐任务奖励及空 `toInbox`，不会重发存档奖励，也不会重复增加客户端显示。

顶层 `toInbox` 返回真实整批 `{itemId: quantity}`，每个 `mission[id].toInbox` 同时保留自己的差量。独立离线源码补丁使原批量任务回调优先读取逐任务值；否则原回调会把整批量重复减到每个任务。单任务响应仍符合原格式。收件箱的财货/魂/角色/武具都走既有支持的类别；credit 原客户端/现存初始化用 `maxAmount=-1` 表示无上限，仍按该规则直发，未虚构 credit 包裹支持。

**存量老存档已经超上限的余额不自动回收、截断或迁移。** 本改动限制新发奖励的直接入账；旧余额超过上限时只把本次新奖转投，既有超限余额原样保留。本 PR 不新增历史余额修复或补偿流程。

### M03

`mission_validation.py` 新增三项可信测量：主城名与原国家默认名不同、已保存简介非空、当前真实资源余额。没有使用客户端 `workN` 或自报计数，也没有默认通过。

补上原 `greater_than` 比较；支付组每次重测当前余额，不能使用之前缓存的满足状态绕过扣款资格。若未来由单独授权开启原支付任务，关闭时在同一玩家事务内按原表参数扣资源一次；重复关闭不再扣。当前仅支持实读的单资源支付组，未知组合明确拒绝。当前 #70 禁用；测试仅复制一行到内存开启，验证粮 101→1、重发仍 1，以及完成后余额降到 100 时拒绝关闭。本服选择在关闭事务内扣款属于兼容结算位置，未冒充已观测到原服扣费 RPC。

若已经满足的支付组不在 `sorted(cleared)[:needClearCount]` 选中集合内，明确拒绝关闭，绝不因为其他条件组排在前面就漏掉扣款。新增纯内存组合组测试证明该情况保持任务 `finished` 且不扣余额，不会免费关闭。

## 上线与合并门禁（本轮不执行部署）

1. 发布负责人先用 `tools/patch_recoverable_error_client.py` 分别生成 `WebApiClient.cs`、`PoliticMissionProgressList.cs` 的离线改动，**编译并安装到目标客户端**，核对版本/可回滚备份，再在既有本地测试端接入本 PR 的服务端候选版本。仅生成源码或通过内存 C# probe 均不等于已编译安装完整客户端。
2. 下面面板必须按批回归通过，才能发布服务端。特别检查普通拒绝的中文提示、输入恢复、客户端预扣后的真实余额读回、重复提示与丢响应重试；不能仅凭 HTTP 200 或异常被吞掉判为通过。
3. **合并顺序：先由 owner 合并 PR #137、#138、#140，再把其最新 `main` 同步到 #142，保留并核对它们新增的 `errorReason` 断言。** 裸映射/建角/认证/严重存档错误继续要求 `errorReason`；其余明确可恢复的路径按新契约逐项同步，不能批量删除新增失败断言。冲突解决后重新跑定向、全量、契约和公开配置检查，再由 owner 合并 #142。本轮只更新 #142，未合并任何 PR。

| 待批次回归面板 | 通过标准 |
| --- | --- |
| 登录命名/建角 | `registerName` 能显示原命名拒绝；重名、非法国家/导航人的 `createPlayer` 拒绝必须被原过滤器截住，不能进入无角色主城 |
| 编成保存及武将/武具/战术库存读取 | `deck/setDecks` 非法阵容不被当成功；所有裸映射拒绝不进入根记录强转；原成功空映射及合法阵容不受影响 |
| 武将强化/进化/继承/吃石/拆铃/未开放技能入口 | 普通拒绝不清全局场景；材料、余额、预览与保护按钮不产生假成功，提示后可继续操作 |
| 武具强化/合成及建筑进化 | 失效材料/资格拒绝正确恢复面板，库数量与余额读回一致，无永久等待状态 |
| 普通商店与主城建造/升级/手动及自动收菜 | 余额不足、满仓、旧任务、CAS 拒绝有提示且不出现幽灵图纸/建筑；预扣显示与服务端读回一致 |
| 旅交易发出/领取 | 未到期、旧旅次、重复领取拒绝后仍可操作；不重复消费、发奖或增加 HUD |
| 主城任务/奖励 HUD/收件箱 | 拒绝返回旧任务状态并解除冻结；单任务及批量同奖品截顶/转投正确，满武将/武具包裹正常领取，重试零双发 |

当前状态：只完成源码与自动化验证，未编译安装完整客户端，未操作上述面板；上线门禁仍待后续独立执行。#171/#70 的禁用标志在这些门禁中也不得擅自开启。

## 字段来源

| 字段 | 来源 / 边界 |
| --- | --- |
| `succeeded`、致命 `errorReason` | `bundle`，原客户端逐行消费如上 |
| 顶层 `toInbox` / `mission[id].reward` | `bundle`，原任务回调与 RewardProcessor 消费格式 |
| `mission[id].state` 等已有任务明细 | `bundle`，失败时返回可信旧状态属于本服兼容行为 |
| `recoverable`、`errorCode`、中文诊断 `message` | **待验证**，本服可恢复错误扩展，非原服抓包字段 |
| `mission[id].toInbox` | **待验证**，解决批量差量歧义的本服扩展，需配套源码补丁 |
| `missionRewards.toInbox`、issuance 来源/收据 | 本服内部持久化设计，不是原客户端线协议 |

## 首轮验证记录（`a5e0223`，评审修订前）

| 验证 | 实际结果 |
| --- | --- |
| 新增 `python -B -m unittest discover -s tests -p test_audit_batch1_errors_missions.py -q` | **18 tests，0 failures / 0 errors / 0 skipped** |
| 完整 unittest 发现套件（`unittest.defaultTestLoader.discover("tests")` + `TextTestRunner(verbosity=2)`） | **1627 tests，0 failures / 0 errors，71 skipped，165.472 秒** |
| `python -B tools/contract_check.py` | **402 端点，392 调用边，1167 响应键，0 issues** |
| `python -B tools/check_public_config.py` | **checked=1322，findings=0** |
| `python -B tools/check_public_config.py --staged` | **checked=51，findings=0** |
| `git diff --cached --check` / 文件范围审计 | **无空白错误；51 文件均在原白名单或追加测试授权内** |

最终完整日志写在本机 `%TEMP%/onisoul-batch1b-unittest-final.txt`，结构化结果为同名 `.json`，不提交运行日志。71 项既有跳过：显式一次性 MySQL opt-in 36、可选 portal 依赖 11、未挂载的原战斗表 7、本地兼容客户端/场景/启动脚本 15、需显式指定媒体/后续关卡资源根 2；未启用这些条件，未新建数据库或游戏实例。新增真实任务表、武具表、原 C# 源码、C# 内存编译执行检查本轮均未跳过。

18 项定向覆盖：普通/致命错误及裸映射、CAS 原子回退及旧状态恢复、字面 99/100+10→100+包裹9、四资源和七魂余量、武将部分入库/余量转投、武具满仓、入箱失败/失败批次回退、同时领奖零双发、丢响应重试零差量、包裹正常领取及重领空奖、批量同奖品逐任务差量、真实任务 28/171/70 未满足与满足、禁用保持、支付旧缓存重测及未来关闭扣款防重、原源码补丁严格基线/精确撤回和实际 emitted C# 回调执行。

为诚实保留迁移过程，完整回归中间结果分别为 1623 tests / 436 failures / 104 errors、1623 / 39 / 34、1627 / 0 / 4；前两轮收敛旧错误字段/成功计数检查，第三轮余下四项是“缺行不能误报缺文件”诊断读取仍使用旧字段，现已保留原诊断意图并迁移。没有跳过失败用例或修改测试预期为无条件通过。

## 跨模型评审修订与本轮验证

在 `a5e0223` 上处理二次评审的五项代码/测试问题；本轮只修改 `gameplay.py`、`mission_validation.py`、本批新增测试及本报告四个既有 PR 文件，没有改其他生产模块或再次迁移那 46 份测试。

| 项目 | 修订与定向证据 |
| --- | --- |
| P1-1 裸映射误成功 | `_failure` 在信封分层前处理全部 `BARE_MAP`，只回非空 `errorReason`；遍历所有登记端点（含 `deck/setDecks`）验证 `fatal=False` 也不能输出裸元数据根 |
| P1-2 建角误成功 | `auth/createPlayer` 全部拒绝保留 `errorReason`；实跑无效姓名/国家/导航人/颜色及内存模拟唯一约束冲突，存档不变，不再把 `registerName` 的消费者证据误用于建角 |
| P2-1 漏扣支付组 | 已满足支付组落在选中组之外时拒绝关闭；新组合组用例保持任务 F 和粮 101，无免费关闭 |
| P2-2 教程校验变松 | 共用严格验证同时覆盖直发、满仓转投和旧教程卡恢复；错误 id、非字符串 voice、非整数三围均在草稿变动前拒绝 |
| P3-1 本机绝对路径默认值 | 测试仅从 `ONISOUL_REAL_TABLE_DIR` / `ONISOUL_PC_SOURCE` 取路径；未配置时为 `None`，7 项外部资源用例通过 skip 条件退出；测试文件不再含盘符路径默认值 |

本机本轮通过会话环境变量注入实际只读资源根，未写入代码或运行配置；可复现命令的路径占位符沿用本报告开头定义：

```powershell
$env:ONISOUL_REAL_TABLE_DIR = "<table-root>"
$env:ONISOUL_PC_SOURCE = "<pc-source>"
python -B -m unittest discover -s tests -p test_audit_batch1_errors_missions.py -v
python -B -m unittest discover -s tests -v
```

| 本轮检查 | 实际结果 |
| --- | --- |
| 两个路径环境变量均未配置时的本批定向测试 | **22 tests，0 failures / 0 errors，7 skipped**；其余 15 项执行通过 |
| 配置实际表/反编译目录后的本批定向测试 | **22 tests，0 failures / 0 errors / 0 skipped**；真实任务表、武具表和反编译检查全部执行 |
| 同样配置下的完整 unittest 发现套件 | **1631 tests，0 failures / 0 errors，71 既有环境条件 skipped，174.879 秒** |
| `python -B tools/contract_check.py` | **402 端点，392 调用边，1167 响应键，0 issues** |
| `python -B tools/check_public_config.py` | **checked=1322，findings=0** |
| `git diff --check` / 本轮文件范围审计 | **无空白错误；仅上述四文件** |

本轮完整日志为 `%TEMP%/onisoul-batch1b-review-unittest.txt`，结构化结果为同名 `.json`；71 项既有跳过原因与首轮一致。P1-3/P1-4/P2-3 已在“上线与合并门禁”和 M01 余额边界中明确记录；源码与测试修订通过不表示客户端已编译安装、依赖 PR 已合并或上线门禁已完成。

## 既有测试迁移授权与清单

协调者明确追加授权：仅迁移受 X01 新契约影响的旧 `errorReason` 失败检查及并发成功计数，保留业务拒绝、余额、库存、事务和防重意图；致命/会话错误仍断言 `errorReason`。统一断言助手放在本批新测试文件中，恢复型失败必须为布尔 False、无 `errorReason` 且具备诊断；致命响应仍要求非空 `errorReason`。

协调者另行明确授权迁移一条 M01 旧预期：`test_core_gameplay.py` 的“教程武将满仓则领奖失败”改为“任务正常关闭、武将库不越限、全量溢流进一个持久包裹、返回真实 toInbox、重试零双发”。这是需求指定行为变化，不是删掉容量/防重验证。

共 46 个既有测试文件，均为失败契约/诊断读取/并发计数迁移（上文单独授权的 M01 一条例外已列明）：

```text
tests/test_account_progress_services.py
tests/test_adventure_obstacle_services.py
tests/test_adventure_services.py
tests/test_card_growth_services.py
tests/test_character_evolution.py
tests/test_character_inheritance.py
tests/test_character_items.py
tests/test_character_powerup.py
tests/test_character_skill_items.py
tests/test_city_production_services.py
tests/test_contract_batches.py
tests/test_core_gameplay.py
tests/test_cumulative_trophies.py
tests/test_daily_missions.py
tests/test_economy_services.py
tests/test_equip_powerup.py
tests/test_fixed_resource_production.py
tests/test_gameplay.py
tests/test_local_character_debug.py
tests/test_local_equip_debug.py
tests/test_local_inventory_debug.py
tests/test_local_production_debug.py
tests/test_local_quest_menu.py
tests/test_mission_state_transitions.py
tests/test_new_player_tutorial.py
tests/test_parallel_342_integration.py
tests/test_player_services.py
tests/test_production_contract.py
tests/test_rankings_services.py
tests/test_research331_a_city.py
tests/test_research331_c_items.py
tests/test_research331_d_trade.py
tests/test_research331_e_lifecycle.py
tests/test_research331_f_enrollment.py
tests/test_research331_g_rankings.py
tests/test_research331_h_login_stamp.py
tests/test_restaurant_production.py
tests/test_social_services.py
tests/test_story_quest_mvp.py
tests/test_story_review_fixes.py
tests/test_story_stage21.py
tests/test_story_stage22.py
tests/test_story_tutorial.py
tests/test_travel_trade.py
tests/test_tutorial_production.py
tests/test_war_campaigns_services.py
```

## 交付与回滚

交付分支：`codex/audit-batch1-b-errors-missions-20261127`，未合并 PR 为 [#142](https://github.com/hcmjzq-png/onisoul-stub/pull/142)，目标 `main`，由 owner 按上述依赖顺序评审合并；本轮提交号及远端 mergeable 检查由最终交付回执提供。生产源码仍只修改 `app/business/gameplay.py`（错误分层 :248、任务状态/奖励 :1080、教程严格校验 :1211、交付 :1290）、`app/business/mission_validation.py`（测量 :62、比较 :161、支付 :193）；独立补丁（`transform` :56）本轮未改，未安装。

客户端源码输出和运行程序集均未部署；回滚服务端提交即可回到本批前逻辑，离线源码输出可用 `--revert` 精确还原。新增包裹/收据属于受现有版本化 reader 支持的正常账本，不自动删玩家已得奖励。下一个验收闭环是合并后在既有 PC 测试端批次回归可恢复错误窗口、任务领奖/HUD 与收件箱；本批不新增业务路由。

## 2026-11-27 最新 main 同步

本轮从 #142 头 `95af386` 合入 `origin/main` 的 `5f9e5eb`，包含已合并的 #137、#139、#140、#141、#143、#144、#145、#146、#147、#148；采用保留历史的 merge，没有文本冲突。`tests/test_travel_trade.py` 自动合并同时保留 #140 的总智略预期修正和 #142 的失败契约检查。本轮额外修改仅为测试与本记录，没有改变已经批准的两份生产文件或离线补丁工具。

逐项检查新增测试的 X01 断言：

| 来源 PR / 测试文件 | 对齐结果 |
| --- | --- |
| #137 / `test_story_playtest_a_fixes.py` | 旧步数、两次 CAS、非法恶鬼时限共四处改用 `failure_message`；仍验证原诊断、`succeeded=false`、可恢复拒绝无 `errorReason` 且有 `errorCode`，保留全部存档回滚检查 |
| #140 / `test_audit_batch1_integrity.py` | 未开放占位写入口的独立错误构造、`deck/setDecks` 裸映射错误仍断言 `errorReason`；成功回包的无 `errorReason` 断言保留 |
| #141 / `test_audit_batch1_gacha_evo.py` | `_failure` 是隔离的测试替身，没有受影响的线协议失败断言；原表门禁改为仅 `ONI_AUDIT_TABLE_DIR`，未配置或目录不存在时跳过 |
| #143 / `test_audit_batch2_combat_raids_vs.py` | 未认证请求继续断言 `errorReason`；原表门禁改为仅 `ONI_TABLE_DIR`，未配置或缺 `raidBoss.json` 时跳过 |
| #144 / `test_audit_batch3_items_daily.py` | 已验证布尔失败与诊断，兼容可恢复拒绝和独立日常错误构造，无需迁移 |
| #145 / `test_audit_batch3_gigantic.py` | 已验证布尔失败与诊断，无需迁移 |
| #147 / `test_audit_batch3_city_replay.py` | 已验证布尔失败、诊断及无写入／防重，无需迁移；未认证错误保留 |

安全回归继续遍历全部裸映射端点，并新增精确 **31** 个的计数断言；`auth/createPlayer` 校验与重名拒绝继续强制保留 `errorReason`。其他非裸映射的可恢复拒绝仍与全局联机中断分离。

离线补丁新增不依赖原客户端目录的 CLI 检查：两种回调的最小源码 fixture 分别以 LF、CRLF 输入，生成新源码、`--revert` 字节级还原，确认输入未动、已有输出不能覆盖、重复打补丁被拒绝；既有内存 C# probe 继续验证回调清理、无全局错误通知和无线上响应对象改写。本轮仅验证源码 fixture 与内存 probe，原客户端源码和原表未配置，相关用例按门禁跳过；未编译安装完整客户端，客户端仍待后续批次回归。

验证时清除进程级 `ONI_*`、`ONISOUL_*`、`STUB_*` 外部配置，使原表、原源码和 MySQL 用例只按显式环境门禁跳过，没有读取本机运行配置。

| 本轮验证 | 结果 |
| --- | --- |
| `python -m unittest discover -s tests -q`（Python 3.15.0） | **1809 tests，0 failures / 0 errors，93 skipped，275.702 秒**；完整日志保留在工作树忽略目录 `logs/pr142-sync-unittest.log` |
| `python tools/contract_check.py` | **402 端点、392 调用边、111 批次、0 issues** |
| 对 PR 差异中全部 50 份测试文件做 AST 字符串扫描 | **0 个盘符绝对路径字面量** |
| 对已批准头 `95af386` 比较两份生产文件和离线补丁工具 | **无差异** |
| 离线补丁 CLI 双回调／双换行往返、拒绝覆盖与重复补丁、内存 C# probe | **通过**；未配置原客户端目录的实源测试保持跳过 |

公开配置检查、最新提交号及推送后的远端状态由本轮最终交付回执记录。PR #142 只推送原远端分支，保持未合并，等待 DeepSeek 复核及 owner 批准；本轮没有访问或操作运行目录、MySQL、客户端进程或云端服务。
