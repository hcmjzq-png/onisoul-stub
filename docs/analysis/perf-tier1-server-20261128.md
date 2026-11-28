# Tier 1 服务端性能与缺包交付

2026-11-28；基线 `e9466c977da829cb47bcfef6ecb2520dee13d9d3`。本分支只修改服务端源码、离线工具、测试与台账；未修改运行目录、启动/重启现有服务、连接客户端、修改 MySQL 数据或访问云端。

## 主线与现行功能

- 开始时 `HEAD == origin/main == e9466c97`；fetch 后相同。
- 只读比较现行安装目录的全部已跟踪 `app/` 文件及 `tools/proxy80.py`，统一 CRLF/LF 后与基线内容完全一致。体检指出的旧开发副本分歧不适用于这个工作树；没有从旧副本覆盖代码。
- 本次未新增或删除业务接口、响应字段、权限或发奖规则；所有存档历史和收据完整保留。以下缓存、池大小与时间窗均为**本服内部实现**，不是原版协议字段。

主要代码位置：`app/business/read_snapshots.py:53`、`app/business/gameplay.py:314`、`app/business/player_services.py:65`、`app/state/player.py:77`、`app/db.py:19`、`app/sessions/sessions.py:98`、`app/transport/patrol_assets.py:82`、`app/transport/static.py:160`、`app/transport/http_server.py:117`、`tools/build_tier1_web_icons.py:27`；完整改动清单以 PR Files changed 为准。

## T1-1：显式只读投影与同版本快照

`ReadSnapshots` 为每个 GameplayService 保留至多 8 个、最长 3 秒的视图，区分原始存档与准备后的存档。每次命中前都通过新的 SQL 事务读取 JSON `_revision` 与 `updated_at`，不传输或解析整份 `state_json`；角色不存在、版本改变、过期、已用配置表元数据变化均重新加载。没有可靠版本探针的注入存储默认不开缓存。

视图中的 dict/list 递归禁止普通修改；响应投影只复制实际返回的数据。纯读资格同时绑定 RPC 白名单及具体函数身份，继承同名 RPC 的候选 handler 仍保留原写入检测。任何 `_save` 或受 guard 保护的非读操作先清除本角色视图；其他事务/进程的提交由下一次持久版本探针检测。

| 路径 | 审计结论与实现 |
| --- | --- |
| `deck/getDecks`、`getDeckBonus`、`getCharacterStoreInfo`、`getProtectedCharacterIds`、`getProtectedEquipIds`、`getAvatarCharacters`、`getCharactersInStore` | 准备完成后只投影；热窗口复用，去掉 PlayerServices 的整档 before 副本 |
| `common/getCharacters`、`getSelectCharacters`、`getEquips`、`getTactics` | 只复制对应库存/卡片到响应，不复制历史子树 |
| `politic/mission/getStatesFromAllMissions`、`getMissionsInProgress` | 状态/权限投影不修改缓存；确需权限修复时复制并走原保存路径 |
| `politic/map/getMapData` | **条件写**：仍每次执行自动生产 restore；缓存命中时仅隔离 buildings、produce、自动生产计划及 AP 子树，真变化才走原 `_save`/CAS；不结算或发放额外奖励 |
| `politic/building/getBuildCounts`、`getDrafts` | 只读投影，准备状态变脏时仍按原逻辑保存 |
| `politic/errantry/getStatus3` | 当前 EconomyTrade/TravelTrade 状态函数不推进旅次、不领取；去掉额外整档副本，发送/召回/领取仍走原写逻辑 |
| `quest/getQuestProgress` 等 StoryQuest READS | 保持原始存档读取语义，复用单独 raw 视图，去掉 load 之后又 deepcopy 的副本；不引入原先没有的 AP 结算 |
| 本地教学菜单读 | 保留首次显示时在独立顶层副本构造教学投影的行为，不隐式存档 |
| `common/getEventStatuses`、`getShopsale` | 原实现本就不读取玩家存档；保持原空状态投影 |
| setter、消费、领奖、初始化/迁移、事务型战斗 | 保留完整可变存档、guard、CAS/锁、原子事务与幂等收据 |

准备态 AP 在每次命中前检查原三个点数的 120 秒恢复边界。首次迁移/技能补齐/恢复导致 dirty 时不发布缓存，仍由原 handler 保存；到恢复边界立即重新准备并保存一次。SQL 版本探针是读操作的线性化检查点；并发提交之后的新探针不会复用旧版本，尚未提交的状态不会进入缓存。

## T1-2：连接与会话

- MySQL 连接池默认最大 16 个（`ONI_DB_POOL_SIZE`），独占借用、有界等待；配置或连接器变化不会复用旧配置的空闲连接。
- 空闲连接借出前 `ping(reconnect=False)`；断线仅在业务事务开始前丢弃并重建。SQL/COMMIT 错误不透明重放；失败回滚并丢弃连接。
- 成功提交后结束残余事务、恢复 autocommit=False 和配置数据库，随后归还；bootstrap/DDL 连接不入池。原嵌套事务保护保留。未修改任何 MySQL 持久性参数。
- 每次 `sessions.resolve` 都 SELECT 当前有效 token，撤销、强制登出、过期始终由 SQL 校验。最近 30 秒已 touch 且不临近过期时不锁行、不 UPDATE；到窗口或接近过期则 `FOR UPDATE` 重新验证 token/账号，随后更新。竞争请求已经 touch、撤销或重绑 token 时按锁定读结果处理，不能复活已删除会话。
- 返回的 lastSeen/expiresAt 是实际持久化值；活跃续期最多按 30 秒粒度落盘，剩余不足 30 秒时立即续期。没有 token 鉴权内存缓存。

## T1-3/T1-4：完整门禁与 HTTP 缓存

presentation 的 manifest 校验和完整交付门禁仍覆盖全部声明文件（实盘 124 个），每请求 lstat 所有文件及父目录。相对路径索引按 manifest 构建；普通热文件不再逐个 resolve，目录/链接变化按元数据重新做 containment 校验，内容元数据变化重新 SHA256。缺 app、其他任一文件缺失、尺寸或 SHA 不符仍撤回整组；没有时间窗放宽完整性。

带非空 `r=`/`rootRevision=` 的 library/presentation bundle 使用 `public, max-age=0, must-revalidate`：允许缓存实体，通过 ETag/Last-Modified 返回 304，避免同曲重复传输完整响应体。选择零 freshness 是为了**同 release 紧急替换也即时可见**，不使用 immutable；无版本 overlay 保持 no-store。app.html/css/js/unity3d 与动态 API 的即时更新语义保留。

ETag 包含 URL 版本、文件纳秒 mtime/ctime、inode 和长度；If-None-Match 优先于秒级 If-Modified-Since，所以同秒修改及版本升级可靠刷新。现有 Last-Modified、Range、HEAD 与 304 路径保留。原 PC 的实际 WWW/浏览器缓存命中仍待合并后的客户端批次回归，未以离线头部测试冒充实机结果。

## 离线基准

命令：`python tools/benchmark_tier1.py --baseline e9466c977da829cb47bcfef6ecb2520dee13d9d3 --samples 15 --output <report.json>`。

工具在内存动态加载该 Git 提交的原 gameplay/player_services/presentation 实现，与当前实现对照；不创建第二份工作树或客户端。夹具为 2,155,350 B、182 张武将的合成存档，含四类大历史、嵌套收据和其他历史，完全不读取账号/玩家存档。每接口逐字段比较响应，存档原文无变化。原版 80 次 full load 对应优化后 1 次；两边写入均为 0。

| 热调用，15 次中位数 | 改造前 ms | 改造后 ms | 离线倍率 |
| --- | ---: | ---: | ---: |
| deck/getDecks | 144.1347 | 0.1646 | 875.67× |
| deck/getCharacterStoreInfo | 277.1625 | 0.1810 | 1531.28× |
| deck/getProtectedCharacterIds | 279.1149 | 0.1118 | 2496.56× |
| common/getCharacters（182 张） | 136.4461 | 0.7941 | 171.82× |
| politic/mission/getStatesFromAllMissions | 130.8214 | 0.2134 | 613.03× |
| presentation_file（124 文件） | 24.4051 | 1.1175 | 21.84× |

首次冷 getDecks 为 234.4928 ms；不能把热缓存数值宣传为首次读取或整体交互耗时。

数值见 [机器可读基准](perf-tier1-benchmark-20261128.json)。这里的版本探针使用内存实现，**不含实际 SQL、网络、锁队列或客户端耗时，不能把离线倍率当作线上端到端倍率**。首次冷查询仍需加载、准备和冻结整档；这是针对同版本十余次查询的摊销优化。124 文件索引的对照也使用全新的合成交付目录。

## T1-5：13 个 404 路径逐项结论

已只读盘点现行 assets、开发仓 assets、既有分析/离线交付树，并交叉现有 original-PC 文件清单、原表 UTF-16LE MD5 与客户端 C# 字符串。未发现下面 bundle 的路由查找遗漏：规范 category/hash 路由已能解析同目录其他包；未新增猜测别名或空成功包。

| bundle 相对路径（均 .unity3d） | 原表身份 | 结论 |
| --- | --- | --- |
| mission/b0ed2f3cab3b0de0260a79b247b1cffa | mission_000025 | 已查目录及原 PC 清单缺包；保留 404 |
| chara/9b4ae6d7beaf9908965db49b46b5af85 | chara1_01566_01 | 当前 assets 缺；既有媒体交付有 32,487 B **visual_fallback**，并非抢救原画；未静默冒充原版或安装 |
| card/5af3c2fdafa14364e16bfbdeda00b1ea | card1_00001 | 已查目录及原 PC 清单缺包；保留 404 |
| card/3dacf674f19cde32e286c1aa03403f77 | card1_00100 | 同上 |
| scr/cfa0b1df860d1ed4e0b69ecfdc4201cf | 待验证 | 已查目录、原表、客户端具名字符串未找到请求名/包；保留 404，不编造脚本 |
| card/ad573b38ca25cff20a98b03e2c012a56 | card1_00105 | 已查目录及原 PC 清单缺包；保留 404 |
| chara/bf22e0fd9cc489eebe36911e9164669f | chara1_01545_01 | 当前 assets 缺；既有交付有 32,794 B **visual_fallback**；未冒充原图或安装 |
| card/673fe70f2a26d2ec799c61b39a0a4f5e | card1_00027 | 已查目录及原 PC 清单缺包；保留 404 |
| skillplate/260b4e6365c443afcf0702353223a3d6 | skill1_09365_01 | 已查目录及原 PC 清单缺包；保留 404 |
| mskillplate/f48d39f8f7868f6553609e5ca00f2fc4 | mskill1_00084_01 | 已查目录及原 PC 清单缺包；保留 404 |

“已查清单缺包”不等于证明所有原盘绝对没有该文件；完整原盘未找到直接证据的项仍标待验证。后续 Tier 3 可对这些永久缺失请求做有界失败/回调收口；不能把 389 次 bundle 404 宣称已经归零。两个 COMPAT 包沿用既有媒体 PR 的独立部署/验收流程，本轮没有重复造替补。

InboxReader.cs 的 rewards 路径由 ItemsTableAccessor.getWebIconPath 生成：目录为 CRC32(iconName)，文件为 CRC32(iconName+"_01")，不是 bundle MD5。三个地址的查证结果：

| PNG 请求（前缀 /client/assets/item/） | 精确身份与处理 |
| --- | --- |
| 7b602930/3ba69d0e.png | item11_0001601；从现有 item/11f0354b4bd5c7271806eb1d1010d699.unity3d 的精确纹理 item11_0001601_01 导出，64×64，RGBA 像素一致 |
| 91f164c0/4cbd7cae.png | item01_0204001 → iconName=item01_0002040；从 item/980e7f109a0dff2a44468afe9da13285.unity3d 的 item01_0002040_01 导出，64×64，RGBA 像素一致 |
| 7892c1f5/69d62372.png | item01_0204601 → iconName=item01_0002046；源 bundle item/6526781d2b29f4ce30349cee7cadd051.unity3d 也缺失，保留缺失，不造图 |

两张 PNG 已放入**本工作树** `work/tier1-web-icons/`，离线 ZIP 为 `work/tier1-web-icons.zip`（11,450 B），不入 Git，不写运行 assets。标准 web/client/assets 路由可直接提供，离线路由与逐像素回读已通过；合并部署时按清单复制到既有 web 根。来源只声明“现有 bundle 纹理”，不额外断言原盘来源。可重建工具及 [SHA/像素交付清单](perf-tier1-web-icons-20261128.json) 已入库。

## 验证与交接

- 定向覆盖：大存档逐字段一致、纯读零写、响应不可污染缓存、同名候选写保留、跨服务版本失效、读写并发、CAS/回滚、120 秒恢复一次、主城自动生产恢复/失败回滚/不重复恢复；池上限/断线/失败连接回收；会话撤销/竞态重绑/临期；124 文件缺失/篡改与缓存 validator；CRC 路径及 PNG 无损回读。
- 生产 TableCatalog：710 个声明，708 个实存表均可读取且 root 类型有效；仅既有 combo.json 与 strategy_battlefield.json 缺失，无伪造表。
- 协议契约：402 端点、392 边、5 场景、111 批次、1,167 响应键，问题 0。
- 首次全量 2,320 项发现 8 个失败，已定位修正：离线调试夹具明确注入存储、旧随机物语挂载/鉴权预期更新、保留历史候选 patch 的构造器上下文、历史收据断言固定外层信封时钟。没有通过修改业务行为迎合旧测试。
- 最终全量 unittest：**2,329 项，0 失败/错误，126 项按环境或资源条件跳过，463.772 秒**；更改后的 182 卡片夹具读取专项另 9 项通过，Windows junction 门禁与 presentation 相关 23 项通过（5 项既有资源条件跳过）。防泄露全仓扫描 1,534 文件 / 0 发现，最终暂存扫描见 PR；机器可读 [门禁记录](perf-tier1-validation-20261128.json)。仓库未配置 GitHub Actions workflow，不把无远端检查虚称 CI 全绿。
- 客户端待批次回归；本轮禁止部署，PR 不自行合并，跨模型评审由协调者安排。

回滚：回退本分支提交可恢复旧服务端读取/连接/缓存行为；两张 PNG 是独立未安装交付，部署时按 manifest 删除即可撤回。没有数据库 schema 或数据迁移，也没有新增持久业务状态。

## DeepSeek 评审后的 P2 收口

- 媒体测试按 `find_spec("PIL")` / `find_spec("UnityPy")` 决定跳过，并将 Pillow 导入移到测试体。模拟任一依赖缺失且禁止该模块导入时，模块可正常加载、CRC 路径测试仍可运行、媒体用例正常跳过；没有另建 venv 或安装依赖。
- 池获取/重连等待超时改为专用 `ConnectionPoolTimeout`；业务分发、会话解析以及直接 gameLogin/refreshToken 均保留其类型并返回可重试 503 与 `Retry-After: 1`，不误报无效 token，也不携带 fatal 的 errorReason。未知 TimeoutError/提交结果未知保持原处理，不透明重试。`ONI_DB_POOL_SIZE` 只接受 1–128；非法、空串、非正数或过大值回退默认 16。
- 新增白名单仅三个已核实实现：`common/getPlayerParams`（准备后 HUD/限制值/只读签到日期投影）、`common/getPlayerEntity`（角色 ID）、`common/getPlayerCogid`（会话 ID 投影）。前两者显式复用准备态快照，后者不读存档；缓存命中时 HUD 跳过已经执行过的 limits 原地赋值。dirty 迁移/恢复继续保存并失效。`getServerTime`/keepAlive 原本就不走 `_guard`，不需要新增白名单；签到、成就及任何可能初始化/修复 ledger 的 GET 未加入。
- **相关 unittest 97 项，0 失败/错误**：媒体缺依赖模拟、池耗尽/重连超时、环境变量回退、会话/业务/直接登录 503、未知超时不误重试、连续 HUD/身份/编成查询同快照、自然恢复一次及原有相关业务回归通过。按任务要求未重复 463 秒全量测试；契约与最终防泄露检查在本次提交前执行，未部署或合并 PR。
