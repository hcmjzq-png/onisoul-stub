# C02 / C05 / C07 / M08 城下町边界收尾

基线：`origin/main` = `71c85677ea28673505dc05956ff370c3f1821d66`；关联 Item #50。
本 PR 只改任务白名单内六个业务模块、直接对应测试与本记录；未部署、未操作本地运行目录或数据库。

## C07：显式部分收菜已实现，原 PC 入口保持整批事务

原批量收菜遇一栋资源满仓就整批回滚。不能直接改成只返回成功项：只读核对 2014 PC 发现
`PoliticFSMAutoHarvest.cs:86-111` 在没有 `errorReason` 时对**所有请求建筑**执行
`endAutoHarvest`，并按请求数量扣显示 PP；`PoliticBuildingState/StateManualProduce.cs:73-79`
随后无条件 `clearProduce`。漏回满仓栋并不能保留其客户端任务，会造成显示误清。

协调方据此明确缩小本 PR 交付：不改 `gameplay.py`，不新增客户端补丁或生成器；保留默认
整批服务端事务，交付可独立复用的显式部分收菜能力，后续统一接线。

- 默认 `ProductionBatch.harvest` 保持整批成功或整批不写；容量拒绝明确说明建筑 ID、未扣 PP、
  全部产量保留，以及腾仓/单收其他建筑的恢复方法。现有 `_failure` 生成 `succeeded=false`、
  `recoverable=true`、`message`，不发触发全局断线过滤的 `errorReason`。
- **兼容限制仍存在**：完全未适配的原 PC 也不检查 `succeeded/recoverable`，失败回调仍可能
  清本地任务显示；已有离线 `patch_recoverable_error_client.py` 的回调适配是可恢复拒绝的
  客户端前提，本 PR 没有安装它，也没有验证运行中客户端版本。只能保证本 PR 不启用不兼容的
  部分成功回包、服务端不扣点/不丢产量，不能宣称完全未打补丁 PC 的界面已安全验收。
- 新增 `harvest_partial(player, keys) -> PartialHarvest`，**不注册 RPC、不自行保存**。
  调用方须提供玩家锁与单次 CAS；每栋在独立草稿上结算，仅吞资源容量异常，能入仓的整栋奖励
  才落袋。被跳过栋的原任务、抽样代次、自动计时、耐久及建筑经验保留；坏状态、未到时、数值
  溢出等其他异常仍回滚整批。满仓不是奖励截断或丢弃，也不另建包裹。
- 资源容量异常用 `HarvestCapacityError` 区分；教学/餐馆旧引擎在库存前置检查抛出的四种
  精确容量消息兼容识别。资源余额在整数上限时，先判断容量再作整数范围检查，避免误分类。
- PP 沿用原**请求批次**价格：单栋 1、多栋取 defines 中原批量值；至少一栋成功才扣一次。
  全满仓明确拒绝，整批保留、零扣点。部分成功后重发含已收栋的旧批次会拒绝而不会重发奖励；
  调用方应刷新后仅提交待收栋。本接口没有新增操作身份收据，不声称旧请求可永久精确回放。
- `PartialHarvest.payload(player)` 是无写入、深复制的响应辅助函数，正确区分成功建筑与留存
  任务，`completeCount` 仅计算成功栋，`autoProducings` 仅返回成功后续产的建筑。

字段来源：

| 字段 | 来源/含义 |
| --- | --- |
| `producings.<id>.reward/building/collaborator`、`autoProducings` | bundle：`StateAutoProduce.cs:401-438,477-496`；沿用现有结构 |
| `buildings`、`completeCount` | 沿用现行 completeTasks 返回结构；此辅助函数只计算成功项 |
| `retainedProducings.<id>.producing/reason` | 本服显式部分收菜扩展，待验证；原计时快照与容量原因 |
| `usedPoint`、部分成功 `message` | 本服扩展，待验证；实际单次 PP 扣费与中文说明 |

下一步必须共同接线：公共 completeTasks 入口输出上述结果，PC 只对成功 ID 完成收获、对留存
ID 取消等待图标并保留原任务，正确处理批量 PP 和部分成功提示；未完成前不要把此方法直接
替换默认 harvest。本 PR 的“混合资源部分成功”是**服务端显式方法已验，原客户端待批次回归**。

## C02：装备/智略使用同一个投影

审计基线落后于本次主干：Batch 1-A 已让两个模块使用 `decks.equipped_cards`，已处理空人槽、
重复武具、equipGrade 以及 intAdd 双计，本轮不把这些已有修复重复计为新 bug。

本 PR 再将两处人物/武具智略拆分统一到 `ProductionModifiers.intelligence`，生产与旅交易
使用同一返回值。自有、有人槽、品阶合格的武具才计入，同一实例按首个合格槽计一次；
严格品阶解析继续使用共享 helper。人物与武具保存的 int 均已包含 intAdd，绝不再相加。
新增每人合计与队伍合计的整数边界校验，避免生产允许的过大智略与旅交易拒绝范围不一致。

客户端依据：`CharacterConflateFablic.cs:722` 判断武具佩戴门槛；
`PoliticDeckTableAccessor.cs:27-40` 将响应 int 与 intAdd 相加。旅交易仍把人物总值投影为 int、
合格武具总值投影为 intAdd；这是既有兼容拆分，不新增字段，不改旧编队。
道路、技能正则、智略百分比、协作房加成仍是既有本服规则，未声称恢复原服叠加公式。

## C05：基础石高与布局容错

保留主城已完工建筑基础和、生产中/耗尽状态计入、施工/收纳/其他地图不计的现行策略。
`BuildingsTableAccessor.cs:617-644` 原插值仍由 `preview_amount` 实现；空城为 0，满级取原表
上限，多类型累加，旧缓存不参与。新增集合/记录/引用结构校验，统一抛 `KokudakaError`，
避免坏存档触发 AttributeError/TypeError。基础石高不依赖 x/y，非法坐标不会使资料读回崩溃，
也不会生成道路加成；几何修复仍由布局写入负责。官职/技能/支城继续保留独立扩展接缝，
没有新增任何未验证官职公式。

## M08：既有保护由边界回归固定

未发现需要更改的发奖规则，本次仅补事务约定注释和测试，保持上限 500、逐封草稿、
整封失败保留 pending、奖励与永久 tombstone 同次保存。原 `InboxResolveWorker.cs:11-31,52-82`
读取 successful/failed/rewards，并每 30 封发送；大于 30 的本服 500 上限不是原服规则。

新增验证：501 拒绝且不领任何一封；500 正常领取后全量重放只回空 rewards；重叠的 500 封
并发批次每 ID 仅发一次；混合满仓并发跳过后腾仓再领；inventoryStatus 校准且为脱离存档的
快照；同展示名不同道具 ID 独立、同 ID 叠加、不同 ID 指向同一兵法叠加；堆叠到 32 位整数
上限不截断、超限整封回滚而其他封正常入库。
历史 InboxReader 重名展示冲突已由既有补丁修复，本 PR 不修改/重装客户端，不重计该问题。

## 验证结果

使用现有纯内存存储和 fixture；只读使用原表/反编译源码补跑可选校验，未启动客户端、服务、
数据库或隔离实例，未写入本地运行目录或数据库。

1. `python -B -m unittest tests.test_production_batch_partial tests.test_production_modifiers tests.test_city_kokudaka tests.test_inbox_delivery -q`
   ：45 项通过（其中本轮新增 30 项），0 失败、0 错误。
2. `python -B -m unittest tests.test_city_services tests.test_city_production_rules tests.test_city_production_services tests.test_production_batch tests.test_production_completion tests.test_production_contract tests.test_production_lifecycle tests.test_fixed_resource_production tests.test_restaurant_production tests.test_tutorial_production tests.test_friend_production tests.test_local_production_debug tests.test_travel_trade tests.test_research331_d_trade tests.test_social_services tests.test_audit_batch1_integrity tests.test_audit_batch1_errors_missions tests.test_audit_batch3_city_replay tests.test_economy_services -q`
   ：283 项，276 通过、7 项缺可选来源跳过，0 失败、0 错误。
3. 设置 `ONISOUL_REAL_TABLE_DIR=<pc-tables>` / `ONISOUL_PC_SOURCE=<pc-source>`，仅补跑上述
   7 项（武具满仓转投 1、原任务条件 4、原客户端源码转换可逆 2）：7 项全部通过。

合计覆盖 **328 项，最终 328 通过、0 失败、0 错误、无未补跑跳过项**；没有重复执行已经
通过的整套无关回归。源码消费者检查与内存并发不能冒充实际 PC 联调/SQL 并发验收。
公开配置暂存检查与 diff 检查随提交执行；客户端待批次回归，C07 接线待后续协同 PR。
