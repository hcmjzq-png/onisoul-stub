# 全服体检 Batch 3-D：主城建筑升级、进化与施工推进防重放

基线：`origin/main` / `30a37f440cee4e7d9818cf24be30b754ae905c33`。本批补全 C01 中主城写操作的可选身份收据，服务端请求重放通过，客户端待批次回归；未部署、未操作 GUI、未修改运行目录或 MySQL。

## 现象、根因与原版证据

升级与施工推进只按当前建筑状态执行：旧请求在经验/余额或剩余施工次数仍充足时重发，会再次扣费并升级/推进。进化会删除原材料建筑，因此旧同体请求原先通常因实例缺失而拒绝，但没有原成功回包收据；本批让其完整成功响应也能安全重放，不把旧进化直接认定为已实证的重复消耗。

先只读核查了 `app/business/city_services.py`、`app/business/building_evolution.py`、`app/business/player_services.py`、`app/business/gameplay.py`、`app/business/rpc_identity.py` 与既有城市/施工/进化测试，再核对本地反编译源码及 `docs/analysis/api_contract.tsv`、`docs/analysis/city-contract-20261115/README.md`。

源码根为任务指定的 `<analysis-root>/country-select-20261115/pc/`，下表路径均相对此根；不把反编译静态证据称为本批客户端运行实测。

| 证据位置 | 已核对事实与来源 |
| --- | --- |
| `WebApiClient.cs:917–970` | `progressBuildTask`、三种 `levelUpBuilding*` 请求原版没有 `operationId` 或 `expectedLevel`；参数为建筑 ID/ID 数组、升级次数数组、token。来源：bundle（反编译）。 |
| `PoliticBuilding.cs:931`；`PoliticBuildingState/StateBuilding.cs:55` | 升级、施工都进入 `RpcQueue.reliable`；施工回调读取剩余次数，重复可靠请求必须与新的点击意图区分。来源：bundle（反编译）。 |
| `WebApiClient.cs:991–998`；`InventoryEvolutionList.cs:112,175–187` | 进化请求传 first/second/token，回调读取新建筑 ID/建筑/药剂；没有原版操作身份。来源：bundle（反编译）。 |
| `WebApiClient.cs:748–754,838–847,972–989` | 收纳、开工、移动等仍按原参数执行；本批没有改客户端调用点。来源：bundle（反编译）。 |
| `tests/test_city_services.py:174–197` | 既有升级测试明确允许无身份的连续 1→2→3 级；不能按同建筑 ID 或同请求体永久去重。 |
| `rpc_identity.operation_id` | 沿用已有 32 位小写 hex 校验；字段存在但值为 null/空/大写/非 hex 时拒绝。 |

`operationId`、`expectedLevel` 和 `cityWriteOperationsV1` 都是本服兼容设计，原服支持情况标为**待验证**。没有新增原版资源、初始数值或响应业务字段。

## 修复范围

只改 `app/business/city_services.py`，新增本报告与 `tests/test_audit_batch3_city_replay.py`，没有修改任何既有测试。进化缺失收据已确认，但它继承 `CityServices.call`，现有登记也调用该继承方法，因此不需要修改 `building_evolution.py`。

| 注册 RPC | 本批保护的写入 |
| --- | --- |
| `politic/building/levelUpBuilding` | 单建筑费用、经验、内政点、等级及石高 |
| `politic/building/levelUpBuildings` | 批量升一级、整批扣费 |
| `politic/building/levelUpBuildingCollectively` | 各建筑按次数逐级升级、费用、经验与内政点 |
| `politic/building/conflateBuilding` | 两个原实例、进化药剂、新实例和计数器 |
| `politic/task/progressBuildTask` | 扣内政点、减少一次施工剩余次数 |
| `politic/task/submitBuildTask` | 图纸、资源、内政点、新建筑及占地 |
| `politic/task/submitBuildAndComplete` | 即时建造的同一组资源与状态 |
| `politic/map/relocateEnded` | 布局和占地；延迟重发不恢复旧布局 |
| `politic/building/putInBuildings` | 库存位置与自动生产状态；延迟重发不再次收纳已部署建筑 |
| `politic/building/deployBuilding` | 位置、占地与自动生产；延迟重发不再次部署已收纳建筑 |
| `politic/task/submitBulkBuildAndComplete` | 免费道路批量落地及完整回包 |
| `politic/task/submitSerialBuildAndComplete` | 免费道路连续落地及原数字行回包 |

三个原先自行保存的建造/施工处理器在城市登记时覆盖为草稿动作，继续复用原 `_coord`、`_build_from_draft`、鉴权、玩家锁、石高及 CAS。`gameplay.py` 的旧直接方法保留；新保护针对上表正式登记的 RPC，不宣称绕过登记直接调用这些旧方法也获得收据。

`getProductsByBuilding` 保持只读，城市子类内的生产、出售、背景等其他接口继续走原 `PlayerServices.call`，避免越过并行 PR 的文件/业务范围。`completeTasks` 没有在本批改写，其建造完成分支已有状态归零/切换保护；混合生产结算由原生产服务负责，本报告不外推为全生产生命周期防重完成。

## 原子性、FIFO 与兼容边界

- 每个玩家共享一份内部 `cityWriteOperationsV1 = {order, receipts}`，最多 **512 条**成功收据。显式顺序列表避免数据库/JSON 对象键排序改变 FIFO。
- 意图摘要绑定 API 和除 token/operationId 外的全部请求参数；JSON 对象键顺序不影响摘要，数组顺序、参数值或额外参数变化会冲突拒绝。数字/字符串等 JSON 表示变化同样按参数差异处理；token 更新不改变意图。
- 在独立草稿中执行费用、状态和石高更新，再构造包含原 `now`、原信封与完整成功 payload 的快照，将收据一起交给同一次 `_save`。CAS 失败不写资源、状态或收据，失败响应不存收据。
- 窗口内命中直接深拷贝原成功响应，动作和 `_save` 均不执行；即使 `_load` 发现派生计数/点数自然恢复待保存，也不因重放落盘。重放不会更新 FIFO 年龄，原成功响应与重放响应均不引用持久收据对象。
- 新成功操作在满 512 时淘汰最早一条，再追加自己，不因账户长期使用而锁死。**超过 512 个后续新成功操作的窗口，旧身份可能已被淘汰，再发可被当作新请求。** 这不是永久防重账本；状态资格/可选级别前置仍会另行判断。
- 旧存档完全没有该键时按空窗口处理；无 operationId 的合法请求不新增账本。已存在但损坏的账本拒绝所有本批写入口，包括无身份写请求，且不扣费、不自动清空修复。校验结构、顺序唯一性/集合一致性、身份格式、API/意图摘要、成功信封和响应摘要。响应 SHA-256 用于检测快照损坏，不作为数据库被恶意改写时的真实性证明。
- 无 operationId 的旧客户端仍可合法连续升级、连续施工。服务器无法区分旧协议下两次完全相同的请求究竟是新点击还是延迟重发，因此**旧请求仍存在重复升级/施工边界**；没有虚称已保护所有原版客户端重试。
- 三种升级支持可选正整数 `expectedLevel`，在新意图执行前比较当前级别；批量/连续升级对每个目标应用同一开始级别。省略时保持旧行为，混合级别批量请求可省略该条件；已收据成功的重放优先于级别检查。该字段不是客户端 bundle 已证实参数，也不增加响应字段。

响应仍沿用原 success/_success 组装器和现有业务键；特别是连续道路仍是 `数字行 + autoProducings + now`，不新增 succeeded、operationId 或 receipt 顶层键。契约工具仅做其原有静态结构检查，不把其 0 issues 扩大解释为原客户端已验收。

## 单条收据与空间成本

下表是新测试夹具首次成功收据的实际 UTF-8 JSON 字节数，按现有存储的 `ensure_ascii=False`、默认分隔符测量，仅计收据值（API、两个摘要、完整响应）；不是生产上限。进化药剂/下一品级采用明确的测试控制行，以验证重复扣除，未冒充原版材料费用。

| 示例 | 单条收据字节 |
| --- | ---: |
| 单建筑升级 | 491 |
| 两建筑批量升级 | 712 |
| 两建筑连续升级一次 | 1025 |
| 施工推进一次 | 548 |
| 两存储建筑进化 | 576 |
| 两建筑移动 | 254 |
| 普通建造开工 | 552 |

512 条上述单升级收据的值约 245.5 KiB，另有身份键和 FIFO 列表约 37 KiB；两建筑连续升级样本约 512.5 KiB 加约 37 KiB。**512 是条数上限，不是字节上限**：批量回包按建筑数量线性增大，自动生产附带数据也会增大快照；本批没有截断完整成功响应或另加可能破坏合法操作的字节拒绝门槛。

## 验证结果

环境：当前独立工作树，Python 3.15.0；注入内存存储与修订号 CAS，不连接 MySQL，不启动隔离实例或客户端。新测试只读取仓库内夹具，无本机盘符默认值。

| 命令 | 结果 |
| --- | --- |
| `python -m unittest tests.test_audit_batch3_city_replay -v` | 28 tests，0 failures / 0 errors，OK（6.960s） |
| `python -m unittest discover -s tests` | 1637 tests，0 failures / 0 errors，OK（skipped=71，175.854s），exit 0 |
| `python tools/contract_check.py` | 402 端点、392 调用边、111 批次、1167 响应键；0 issues，exit 0 |
| `python tools/check_public_config.py` | checked=1321，findings=0，exit 0（含本批新增文件） |
| `python tools/check_public_config.py --staged` | checked=3，findings=0，exit 0 |
| `git diff --check` | exit 0 |

覆盖三种升级完整回放/零连升、跨 API/目标/参数冲突、进化已消费实例重放/药剂只扣一次、施工末次点击及完成后重放、移动/部署/收纳延迟请求、道路数字根形态、513 次 FIFO、重放不刷新年龄、键排序持久化、老档/无身份连续操作、损坏账本拒绝、三种跨服务实例竞争 CAS（仅一方提交且失败方无脏收据）、单服务同身份并发、玩家隔离、token 更新及读档归一化不落盘。

71 项跳过来自原测试对可选依赖、本地二进制/原表环境变量、显式 MySQL 开关等条件，未为本批启用数据库测试；新增 28 项无跳过。全量输出中的正式服校验文字来自 fixture 测试，不代表访问了云端；既有 ResourceWarning 未形成 failures/errors。

首次定向运行发现一项新增测试图纸夹具已被前置消耗，修正新增测试的前置图纸数量后，最终 28 项全部通过；没有修改既有测试来掩盖失败。

## 后续统一同步清单

受本批白名单约束，下列文件保持原样，留给协调者在并行 PR 收拢后同步：

1. `docs/project-status/README.md` 的 S04/C01：记录“有身份窗口防重已接；原客户端待批次回归”，不写成云端已部署。
2. `docs/api_schema.md`：补本服兼容请求 operationId/expectedLevel、内部存档字段、512 窗口边界，来源标待验证；不伪造 bundle 证据或新增响应顶层键。
3. `docs/analysis/city-contract-20261115/README.md`：保留原协议无 ID 的历史事实，同时链接本批可选身份收据，更新“不能请求级去重”的现行范围说明。
4. `docs/project-status/endpoints.tsv` / `routes.json` 与 `tools/export_system_status.py` 的城市说明：统一当前防重能力描述；本批没有新增路由，不需把路由数量增长当成验收。
5. 客户端兼容补丁/验收记录：在每次用户意图产生时生成身份，并在可靠重试中复用同一值，不能在每次 HTTP 重试时重新生成；后续在既有本地测试端批次验证升级、施工、进化与原样回包。

尚未进行 GUI、运行目录、MySQL 或云端操作；本批交付为未合并 PR，合并与部署仍由 owner 决定。
