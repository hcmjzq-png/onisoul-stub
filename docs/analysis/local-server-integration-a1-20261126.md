# 本地启动工具归并 A1

基线：`origin/main` 的 `bbdfda96`（PR #122，全绿修复）。本批只在独立开发工作区整合源码；没有切换或启动运行目录，没有操作既有 MySQL、代理、客户端或云端服务。运行目录归位、部署和 PC 验收留待 PR 审查合并后的独立批次。

重新只读核对运行目录的 143 个工作区候选文件（43 个修改、100 个未跟踪）与该基线：67 个等价、23 个不同、53 个主线没有；后者包括 42 个根目录探测文件和本批列出的 11 个源码/文档/工具文件。另外核对了旧 HEAD 中主线没有的 18 个已提交实验文件。与早先盘点的 69 等价/21 不同有两项差异，来自最新主线后续修复，不能照旧清单覆盖。

23 个不同文件中，`auth.py`、`admin_debug_services.py`、`http_server.py` 和 `character_inheritance.py` 的剩余差异为旧注释/导入位置；`social_inbox_services.py` 与 `tests/test_player_services.py` 的旧版会丢失本次基线的回退/投影修复；`mission_validation.py` 的新增条件依赖实验 `quest_completion`。这些文件均保留主线。旧 `api_contract.tsv`、`server_tables.tsv`、`api_schema.md` 和系统台账遗漏主线新证据，也没有覆盖。其余差异按下表提取或明确排除；本批 13 个关键输入源码与私人备份的对应原件字节一致。

## 接入边界

| 模块 | 本批增量 | 默认行为与启用条件 |
| --- | --- | --- |
| `tools/local_library_overlay.py` | 保存截图条目构建与 `--enable-existing` 模式；重写 `serve-local` 为独立清单挂载 | 只有显式 `serve-local --runtime <runtime-root> --release <release>` 才挂载；必须具备 `local-test` 身份 |
| `tools/game_environments.py` | 恢复私有配置 `local_library_release` 对应启动分支 | 未配置时仍执行 `python -m app.main`；cloud 分支不进入本地 backend |
| `app/transport/local_library_assets.py` | 从选定 release 的 `active.json` 读取允许列表，拒绝逃逸、缺文件和无效修订号 | 不自动扫描或挑选旧原创事件发布；只改 `common/getRevisions` 的 table/root |
| `app/main.py` / `app/transport/static.py` | 可选传入 `library_overlay` / `local_patrol_assets`，默认分别为 `None` / `False` | 保留主线所有 handler 注册顺序及 `inbox_mid.html` 回退；覆盖优先级为图鉴允许列表 → 显式巡检资源 → 主线静态文件 |
| `app/business/local_card_skills.py`、`gameplay.py`、`adventure_events.py` | 初始卡、新手直领奖励赋技，旧档空技能回填；奖励池精确按来源匹配 | 同时要求 `local-test` 身份和数据目录内 `local-card-skills.enabled`；cloud 或无标记均不赋技、不迁移 |
| `app/transport/patrol_assets.py`、`config/patrol-story.json`、`tools/build_patrol_story.py`、`tools/patch_patrol_client.cs/.ps1` | 保存前两话 20 节源码/占位文案配置与构建链 | `serve-local` 只在资源目录已有 `patrol-first-two/active.json` 时传入巡检挂载开关；直接 `app.main` 默认不挂载媒体。既有巡检业务继续使用主线身份＋active 标记门禁 |
| `tools/native_story_battle.py` | 只提取主线 `PatrolStory.battle` 已调用的 `resolve_tutorial` 方法 | 供已有本地巡检 handler 生成回放；没有替换教程 `execute` / `make_feed` / 主线 `AdventureBattles` 结算 |
| `tools/audit_player_skill_rules.py` | 本地表技能解释器审计，修正脚本直接执行时的导入入口 | 读取指定表、写显式 TSV 路径；不注册 handler、不改玩家状态 |
| `tools/patch_native_story_client.cs/.ps1` | 增加 `-KeepOriginalEndpoints` 参数集 | 原 fixture 参数集仍要求 QaPort；保留 C# 五参数重载，不破坏原调用；只写新的输出文件 |
| `tools/port_ps3_battle_scene.py` | 增加显式 `raid-scene` / `raid-prefabs` 转换组、已核对布局差异和公共依赖映射 | 原 scene/prefabs 组保留；新布局适配只接受列明的字段差异，其他变化继续拒绝；不自动发布资源 |

没有新增业务 API 路径，不需要重导出默认路由快照；系统台账更新 S12 的接入范围。二进制包、运行 active 清单、私人 profiles 和根目录探测脚本均未入库。

## 桌面入口与依赖核对

只读检查私有 profiles 的键、入口参数以及现有资源清单；没有打印凭据、实例标识、地址或私人目录。

- 本地桌面入口：`Start-OniSoul.cmd` → `game_environments.py --config <private-profiles> --action select --profile local-test --launch` → backend → `local_library_overlay.py serve-local --runtime <runtime-root> --release local-library-captured-r25-20261123 --init-schema`。入口、参数与主线新工具签名已全部对齐。
- 云端桌面入口：同一选择器的 `--profile cloud --launch`，现有私有配置使用 SSH transport；云端路径仍执行原身份核验、tunnel 和 gateway 逻辑，不启动本地 backend 或图鉴工具。未实际切服或建立连接。
- 现有 r25 清单包含 1,597 个允许列表包，全部存在；用本批加载器在内存中逐个解析 URL，均指向选定 release。巡检 app 主包也选中既有 stage。此检查没有启动 HTTP 服务或游戏。
- r25 清单沿用的 `rootRevision` 为 5，而旧 `main.py` 最后强制覆盖 root 为 25。本批明确保留最终线上客户端可见值 `table=25/root=25`，按 release 的 r 编号保持缓存失效语义，不把 5 当成实际最终回包。
- 原 `serve-local` **确实硬导入** `local_original_event` 并改写其 `RELEASES`，旧 `main.py` 又通过该模块加载清单并挂载业务。该耦合只为复用资源/修订号，不是图鉴启动的必要玩法依赖；本批以独立清单加载替代，因此不再硬依赖该模块、`local_quest_access` 或 `quest_completion`。
- 原 r25 目录中继承的 stq、eventBanner 等资源仍按清单可读，但没有因此注册幻梦或原创事件 handler；资源可读不代表对应实验玩法已启用。

源码入口对齐已完成；本阶段禁止切换运行目录，故不能将上述只读检查写成“两个桌面启动器已经实机重启验收”。客户端待后续批次回归。

## 保留在私人备份、没有合入的项目

| 文件/组 | 原因 |
| --- | --- |
| `app/business/local_original_event.py`、`app/transport/local_original_event_assets.py`、`config/local-original-event.json`、`tools/build_local_original_event.py` | 原创事件/长线探索实验；启动所需的资源清单职责已单独抽出，业务不再是硬依赖 |
| `app/business/local_quest_access.py`、`app/business/quest_completion.py`、`tools/complete_local_tutorial.py` | 18 个幻梦入口及章节完成覆盖，不属于本批已验证正常玩法 |
| `docs/analysis/local-original-event-20261119.md`、`long-exploration-client-20261120.md`、`phantom-unlock-20261120.md`；`docs/project-status/phantom-unlock-20261120/` 的三份快照 | 随实验线保存在备份和旧分支，避免当作当前主线台账 |
| `docs/story-authoring/long-exploration-template.md`、`tools/long_exploration_template.py`、`tests/fixtures/phantom-unlock/politicMission.json`、`tests/test_local_original_event.py`、`tests/test_local_quest_access.py` | 同组实验模板/夹具/测试。以上合计 18 个旧分支独有已提交文件，留待独立 PR 决策 |
| `app/business/adventure_battles.py`、`app/business/production_modifiers.py` 的本地差异 | 会改变主线战斗/生产规则，本批不导入 |
| `tools/native_story_battle.py` 中旧版教程注册、步骤恢复、重放入口及替代结算 | 本批仅提取巡检需要的独立回放方法，不覆盖主线教程流程 |
| `tools/build_native_story_qa.py` 的预览＋教程战组合模式 | 依赖上述旧版教程步骤恢复语义；仅复制生成器不能形成闭环，因此本批保持主线版本 |
| 根目录 42 个 `_*.py` / `_*.json` | 临时探测脚本与索引，已由私人备份保存，不进入 PR |

`tests/test_raid_battles.py` 的 11 项也未整体复制：前 6 项与主线 `test_raid_combat.py` AST 完全相同；余下 5 项只读加载后实际执行，1 项通过、1 项失败、3 项错误。旧夹具缺 `maxHp` / `losePoint`、过时的锁定成就面板断言和不具备 catalog 的空 service，均对应当前主线已有实现变化；唯一通过的跨战斗模式委派已由 `test_raid_gameplay.py::test_routing_preserves_other_battle_and_trophy_handlers` 覆盖。保留当前新版测试，避免重复或退回旧接口。

## 验证记录

技能字段来源与待验证初值沿用 [赋技记录](local-card-skills-20261119.md)；巡检 15 步、不扣点不发奖、缺图占位均是本地模拟，配置已明确标注待验证。没有声称恢复原版规则。

- 新增/扩展离线用例覆盖：图鉴构建编辑器、发布允许列表、默认不挂载、cloud 拒绝、路径逃逸/缺资源、r25 修订号、完整主线 handler 顺序、收件箱回退、两个 launcher 分支、赋技持久化/重试/来源限制/双重门禁、20 节巡检 XML、无发奖回放与已知布局适配。
- 技能审计工具已对现有表只读运行：4,129 个定义，TSV 仅输出到系统临时目录；未改资源表或玩家状态。
- `D:/onisoul/.venv/Scripts/python.exe tools/check_public_config.py`：1,177 个跟踪文件，0 发现。
- `D:/onisoul/.venv/Scripts/python.exe tools/contract_check.py`：402 端点，0 问题。
- 所有新增/改动 Python 的 `py_compile`：17 个文件全部通过。
- `D:/onisoul/.venv/Scripts/python.exe -m unittest discover -s tests`：1,367 项，42.359 秒，0 failures、0 errors，58 项依既有开关/依赖条件跳过；未启用独立 MySQL 测试开关。图鉴/赋技/启动器/巡检工具的 26 项相关测试均实际执行通过，其中 22 项为本批新增。
- `tools/check_public_config.py --staged`：26 个文件，0 发现；完整 PR diff 的私人用户路径与公网地址/凭据材料扫描均 0 发现；`git diff --check` 通过。人工检查未包含私人配置或游戏二进制。

没有重建或加载 C# 客户端二进制、没有实际转换/发布 PS3 包；新增构建能力的原PC运行效果仍需合并后按批验收。
