# 工具用途与操作范围

日常使用明确的“本地测试 / 云端正式”桌面入口，各客户端的 `Start-OniSoul.cmd` 对应各自模式。
这里大部分工具服务于开发和资源恢复，
文件名带 `audit`、`smoke` 或 `repair` 不代表只读，按下面列出的操作范围选择。

## 启动和连接

| 工具 | 用途 | 影响范围 |
| --- | --- | --- |
| [game_environments.py](game_environments.py)、[install_game_environments.ps1](install_game_environments.ps1) | 双环境配置、身份核验、启动和切换 | 本地独立库/资源；游戏运行时拒绝切服，本地新启动仅刷新本地 PBM 缓存；安装器备份旧入口 |
| [local_library_overlay.py](local_library_overlay.py) | 构建截图补录图鉴；`serve-local --runtime <runtime-root> --release <release>` 对齐本地启动器 | 只在显式 local-test 入口挂载发布清单；私有 profiles 的 `local_library_release` 可选，cloud 不接入；不依赖原创事件 handler |
| [mirror_pc_assets.py](mirror_pc_assets.py) | 只读取得资源快照，按 SHA-256 复用本机素材 | 写本机新资源目录，不复制玩家数据库 |
| [install_login_memory.ps1](install_login_memory.ps1) | 给指定客户端安装保存助手和启动入口 | 写入客户端的 `OniSoul-LoginMemory` 目录及 `Start-OniSoul.cmd` |
| [install_cloud_client.ps1](install_cloud_client.ps1) | 给指定客户端安装云端启动入口 | 备份旧入口，安装必要脚本；真实地址从本机私有配置读取 |
| [start_client.ps1](start_client.ps1)、[start_login_memory.ps1](start_login_memory.ps1) | 启动本机保存助手/游戏 | 创建本机进程；助手通过 DPAPI 保存本 Windows 用户的凭据 |
| [login_memory.py](login_memory.py) | 本机登录保存服务 | 监听本机端口，保存或清除加密凭据 |
| [configure_client.ps1](configure_client.ps1) | 预览本机/局域网/云端连接配置 | 默认预览；`-Apply` 才备份并修改 config.ini/hosts，依选项决定是否写 hosts |
| [start_cloud_client.ps1](start_cloud_client.ps1) | 读取私有连接配置，创建/检查本机 80 relay，再启动游戏 | 私有日志/进程记录；支持核验后切换 relay，既有端口不匹配时拒绝继续 |
| [proxy80.py](proxy80.py) | HTTP 转发与脱敏日志 | 监听端口、访问上游、写日志 |

本机、局域网和云端的说明见 [中文导航](../docs/README.md#客户端启动与连接)。

## 检查和进度

| 工具 | 用途 | 影响范围 |
| --- | --- | --- |
| [contract_check.py](contract_check.py) | 契约、调用图和批次结构校验 | 只读仓库输入 |
| [audit_player_skill_rules.py](audit_player_skill_rules.py) | 对指定 PC 表报告各技能的解释器覆盖与适用战斗模式 | 读 `--tables`，写必须指定的 `--output` TSV；不改玩家或规则 |
| [test_local.ps1](test_local.ps1) | 一条命令执行本机完整 SQL 回归 | 读取私有 development.local.json，调用隔离实例工具并保留本次日志 |
| [check_public_config.py](check_public_config.py) | 提交前检查公网地址/凭据标记/私有文件 | --staged 检查实际暂存内容，不打印匹配值；不扫描 Git 历史 |
| [build_inbox_client.py](build_inbox_client.py) | 构建本地 PC 收件箱领取桥接包 | 核对输入主包指纹，使用现有 Mono.Cecil 和原客户端引用，输出独立候选包 |
| [build_item25_client.py](build_item25_client.py) | Item25 X01/M01 离线编包、结构/IL校验、字节回滚 | 输入 SHA256 门禁，只写新目录；可用原PC Mono只读加载/JIT，不安装或启动客户端；见 [实测与同步门禁](../docs/analysis/item25-client-build-20261127.md) |
| [build_widescreen_client.py](build_widescreen_client.py)、[build_pc_shell.py](build_pc_shell.py) | Item52 混合 1080P、六处输入框、F9 聊天及三模式 Qt 壳离线构建 | 原件指纹和旧补丁保留门禁，只写新离线目录；不安装、启动游戏或修改桌面；见 [构建与上线清单](../docs/analysis/item52-pc-widescreen-20261128.md) |
| [check_widescreen_web.py](check_widescreen_web.py) | 通过 Orca 后台浏览器核对三尺寸画布与全部 iframe 盒模型 | 生成离线网页夹具，后台开关自己创建的标签，不启动 Unity、不改运行端；以 `python -m tools.check_widescreen_web` 调用 |
| [run_isolated_mysql_tests.py](run_isolated_mysql_tests.py) | Windows/Linux 全量回归及真实 SQL 测试 | 用 --mysqld 指定本机程序；启停一次性 MySQL、写日志并清理临时实例，不使用系统库 |
| [export_system_status.py](export_system_status.py) | 按系统导出全部路由状态 | 写指定输出目录；不调用接口、不连接 DB |
| [endpoint_progress.py](endpoint_progress.py)、[index_remaining_endpoints.py](index_remaining_endpoints.py) | 旧接口研究快照/索引 | 会写报告；旧默认目录可能是历史研究目录，先检查参数和目标 |
| [gameplay_smoke.py](gameplay_smoke.py)、[progression_smoke.py](progression_smoke.py)、[trophy_smoke.py](trophy_smoke.py) | 使用表数据做内存玩法检查 | 隔离内存状态；不等于自然通关或 Unity 验收 |
| [http_smoke.py](http_smoke.py)、[social_http_smoke.py](social_http_smoke.py) | 对目标服务做 HTTP 验收 | 创建、操作和清理临时账号/存档，需要目标环境配置 |

## 原版程序与表分析

| 类别 | 入口 | 操作范围 |
| --- | --- | --- |
| 程序集检查与反编译 | [check_pc_assembly.py](check_pc_assembly.py)、[decompile_pc_assembly.py](decompile_pc_assembly.py) | 读取原程序集，反编译写指定目录；指南见 [PC 程序集](../docs/analysis/pc-assembly.md) |
| IL、字段与响应分析 | `oni_il.py`、`verify_il_bodies.py`、`extract_key_types.py`、`extract_read_context.py`、`extract_response_shapes.py`、`verify_response_shape_evidence.py`、`classify_http_methods.py`、`analyze_callbacks.py`、`il_unguarded_reads.py`、`unguarded_reads.py` | 分析与报告；命令顺序见 [IL 分析](../docs/analysis/il-static-analysis.md) |
| 接口及城市/关卡证据 | `audit_client_endpoints.py`、`audit_city_tables.py`、`audit_quest_tables.py` | 读取指定代码/表，生成证据报告；不自动开放玩法 |
| 表与缓存提取 | `extract_tables_from_bundle.py`、`extract_cached_bundles.py` | 写提取产物，不代表已经发布 |
| 安装包填充验证 | [verify_pc_data_bin.ps1](verify_pc_data_bin.ps1) | 读取验证；结论见 [证据](../docs/analysis/data-bin-verification.md) |

## 媒体转换与客户端诊断

| 类别 | 入口 | 操作范围 |
| --- | --- | --- |
| Tier 2 音画候选瘦身 | [optimize_pc_media.py](optimize_pc_media.py)、[report_pc_media.py](report_pc_media.py) | 原包只读；BGM 192k Vorbis + UnityRaw / LZMA 回退，RGBA32 白名单 BC3；输出离线候选、SHA256 回滚副本、完整音频及视觉 QA；restore 仅导出到新离线目录，不能安装 |
| 国家资源审计 | [audit_country_assets.py](audit_country_assets.py) | 读表、包及可选线上资源状态，写报告 |
| 初始主城背景 | `build_country_backgrounds.py`、`background_atlas_layout.py`、`render_country_backgrounds.py` | 编译独立画稿、原版草地块及连续远景，写隔离资源/预览目录；不自动发布 |
| 三族城堡 | `port_building_bundle.py`、`build_castle_preview_set.py`、`render_castle_gallery.py` | 转换建筑包与离线预览，和国家背景分开；原生探针需要另行隔离运行 |
| 批量扫描与媒体转换 | `audit_legacy_media.py`、`port_legacy_media.py`、`port_ps3_movie.py` | 依子命令读取来源、调用转换依赖并写产物；不等于只读扫描 |
| 包长度修复 | [repair_unityweb_lzma.py](repair_unityweb_lzma.py) | 默认检查；明确输出路径时生成修复副本 |
| 原生加载/内存探针 | `probe_legacy_media.py/.js`、`probe_country_bundles.py`、`probe_unity_lzma_size.py` | 连接指定客户端进程做诊断；需匹配引擎与隔离验收环境 |
| 国家选择兼容补丁 | `client_country_fix.cs`、`patch_country_client.cs/.ps1`、`build_country_fix.py` | 构建新程序集/包，须匹配原输入指纹；详见 [#76 记录](../docs/analysis/country-select-20261116/README.md) |
| 下载公共组件 | `media_http.py` | 供媒体工具调用的 HTTP 功能；不是独立玩法服务 |
| 本地前两话巡检 | `build_patrol_story.py`、`patch_patrol_client.cs/.ps1`、`config/patrol-story.json` | 显式输入/输出的源码构建链；不覆盖原资源。`serve-local` 检测本地 `patrol-first-two/active.json` 后才启用媒体挂载；占位台词与规则见 [A1 记录](../docs/analysis/local-server-integration-a1-20261126.md) |
| 原生剧情及恶鬼媒体适配 | `patch_native_story_client.cs/.ps1`、`port_ps3_battle_scene.py` | 客户端补丁可选 `-KeepOriginalEndpoints`；显式 `raid-scene` / `raid-prefabs` 转换组保留旧组行为；只生成候选产物，不发布或切服 |

媒体工具依赖见 [requirements-media.txt](../requirements-media.txt)，当前转换与原生验证边界见
[媒体记录](../docs/analysis/media-network-20261115/README.md)。

## 发布和存档修复

| 工具 | 影响范围 |
| --- | --- |
| `publish_country_backgrounds.py` | 47 国清单；默认只增不改，显式 baseline 允许已知旧自制包更新；支持不保留永久备份的临时恢复与失败清理 |
| `publish_castle_assets.py` | 按城堡清单新增缺包并保留既有包；当前要求恢复目录，以该脚本实际参数为准，不套用背景工具的参数 |
| `import_tables.py`、`publish_verified_tables.py` | 向指定运行表目录写入/发布表文件；读取清单与来源证明 |
| `publish_converted_media.py`、`publish_country_fix.py` | 根据计划写资源目录并备份；不能只因文件已转换就直接覆盖上线 |
| `repair_initial_mission.py`、`repair_starter_rosters.py` | 审核/修复特定旧存档；执行模式与前置条件以各脚本参数为准 |
| `cleanup_duplicate_players.py` | 重名预览与按计划清理存档；会涉及删除，先核对具体计划及备份 |

这些工具必须和相应 PR 的输入指纹、目标环境、备份及验收记录一起使用。
代码合并不会自动执行 SQL 迁移、上传资源或安装本机助手。
