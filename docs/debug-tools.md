# 本地客户端调试工具

后续按[调试找bug与验收规则](debug-acceptance.md)执行：一轮收集多个错误，小修用原失败请求及相关测试验证，客户端代表流程按批回归；扣费发奖、鉴权、并发及跨角色影响做专项验证。以下是历史实测记录，不要求照其逐接口完整验收节奏重复执行。

**统计更正**：下方阶段记录的“13类全修、剩余0”不再作为当前结论。实际为4类正常业务故障有修复证据、1类调试回退缺陷已修，另8类是功能补齐或本地兼容，正常业务完成程度不一。31条调试场景能跑通不代表正式业务无bug。见[按用户目标重新核对](analysis/local-debug-bug-triage-20261124.md)。

2026-11-24，好友反馈正向闭环补完：两个既有本地角色正常申请、原PC显示、桌面同意后好友1/53、撤回并取消前置后0/53，双方恢复且临时会话吊销。新增2项回归通过。最终33入口31条限定通过、0条前置不足、0条业务未实现、2条独立登录密钥策略关闭；服务端13类本地闭环已修13／待修0，历史资源URL61另计。[证据](analysis/local-friend-feedback-20261124.md)。

2026-11-24，新增「角色重置」：原客户端true分支按现有创建工厂重建，原PC编成7张读回，撤回后19张／25建筑和共享引用恢复，重载原城通过。活动需先撤回，旧请求与奖励墓碑保留，实例编号不复用。新增8项及19项关联测试通过。服务端13类本地闭环已修13／待修0；30条限定通过、1条好友前置不足、2条登录策略关闭。资源独立61。[范围](analysis/local-player-reset-20261124.md)。

2026-11-24，新增Cog本地票据适配和F12入口：原SessionKeeper/WebApiClient包装兑换真实会话，正常读回并吊销新会话，原Token和Cookie恢复。新增10项及22项关联测试通过。服务端13类已修12／待修1（resetPlayer）；29条限定通过、1条未实现、1条前置不足、2条策略关闭。资源61，外部Cog认证未接入。客户端回退须先Cog，再大合战→国力→付费→收藏→F8。[证据](analysis/local-cog-login-20261124.md)。

2026-11-24，新增「大合战」和原PC F11兼容报名／读回。阶段1→2与连锁0→1真实入库，正常API读回、逆序撤回及玩家基线恢复通过。服务端13类已修11／待修2；28条限定通过、2条未实现、1条前置不足、2条策略关闭。资源仍61。客户端回退顺序：大合战→国力→付费→收藏→F8。[范围与证据](analysis/local-gigantic-progress-20261124.md)。

2026-11-24，更多调试新增「国力供纳」，开启本地测试期后原PC按F10正常供纳和查询；桌面执行加7、清零及排名计分开关。逐次撤回全部操作后结束期次；金钱和共享账本恢复。服务端13类已修10／待修3，余4条debug待实现，资源独立61。当前兼容包撤回顺序：国力→付费→收藏→F8。[闭环与范围](analysis/local-national-power-20261124.md)。

2026-11-24，新增「付费阶次」测试开关和回退，以及「付费卡包 · 重置购买阶次」。原PC按F9打开本地兼容单抽面板，正常HTTP扣费发卡、同请求重试、读回阶次。回退顺序：调试重置→购买→测试小判。23条限定通过、7条业务未实现、1条前置不足、2条策略关闭；服务端13类已修9／待修4。客户端扩展须先撤回付费层，再收藏层，再F8；[证据及原规则限制](analysis/local-paid-pack-steps-20261124.md)。

2026-11-24，更多调试新增「军师租约」正常租用／启用／恢复按钮及「军师 · 租用将过期」。回退顺序：临近到期→租用前→测试小判。已验证原PC到期提示、自动切回和分层撤回，原选择场景及战斗减免未验收。当前22条限定通过、8条业务未实现、1条前置不足、2条策略关闭；服务端12类已修7／待修5，资源单列累计61（已纠正旧累计多算1）。见[军师闭环](analysis/local-navigator-expiry-20261124.md)。

2026-11-24，更多调试新增“领主 · 清除移籍冷却”和“恢复移籍前／保留移籍”。先撤回清冷却，再恢复普通移籍，最后撤回测试小判。原PC日期限制有→无→恢复，国家与费用恢复；仅本地普通小判方案，不宣称原服排名准入、密钥支付或原生最终迁居按钮全流程。兼容包、测试及缓存注意事项见[移籍闭环](analysis/local-migration-cooldown-20261124.md)。当前33条为21条限定通过、9条业务未实现、1条前置不足、2条策略关闭；服务端按根因12类已修6／待修6，资源累计61单列。

2026-11-24，收藏领奖已接入：在游戏收藏页点击领奖，工具「单项工具 → 更多调试 → 收藏领奖回退」可撤回本轮所有领奖，然后撤回藏品补发。原 PC 两类各领取两次、入库读回与回退通过。客户端需安装每次点击请求编号扩展；先撤回此扩展才能撤回原 F8 包，构建与安装命令见[领奖闭环](analysis/local-collection-rewards-20261124.md)。服务端问题 12 类、已修 5 类、未修 7 类；资源独立记录，当前累计 60 URL。

入口是仓库根目录的 `启动调试工具.cmd`，或 `powershell -File tools/start_debug_tools.ps1`。复用已经配置的本地测试服、MySQL、代理和客户端；私有配置取 `%LOCALAPPDATA%/OniSoul/environments/profiles.local.json`。桌面工具保留已有工作台和单项工具，新增「客户端 F8」页，显示安装状态与客户端包回退按钮。

2026-11-24 补验后，33 条 `debug/*` 为 20 条限定通过、0 条部分通过、1 条前置不足、10 条业务未实现、2 条登录策略关闭。首领返回探索 HUD 已修复并跑完正常通关、回退；收藏合计和逐件数量显示已确认。见[两项补验](analysis/local-debug-partials-20261124.md)、[逐项矩阵](analysis/local-debug-sweep-20261124.tsv)及分开的[缺包与代码问题台账](analysis/local-debug-acceptance-issues.md)。累计 52 个唯一缺包 URL，另有一次收藏切场黑屏根因待定位。这些结果不代表全部玩法完成。物语从城下町重新进入才能刷新章节缓存；首领生成后原生出阵会写入战斗和重试收据，之后普通回退拒绝覆盖已推进区域，可保留修改并结束。

## 游戏内 F8

点一下游戏画面交出键盘焦点，按 `F8` 显隐。原来的 `D` / `R` 热键继续使用。控制台每五秒核对 `127.0.0.1:18082/client/status`，要求服务名、健康状态、`local-test` 和构建时绑定的实例 ID 全部匹配。身份校验失败时禁用操作，并还原本工具已修改的运行期字段。

| 页面 | 操作 | 来源与边界 |
| --- | --- | --- |
| Battle | 动态编辑 `BattleEnvironment`、幻魔、bot 的公开布尔、整数、浮点、字符串、枚举字段，以及幻魔 ID 枚举属性 | 字段名与当前值取运行客户端反射，`bundle`；不存在的字段不补造 |
| Battle | 把环境字段带入下一场；清除预设 | 本工具设计；在原 `BattleEnvironment.Start` 前应用，默认无预设 |
| Battle | 原生战斗按钮、日志、慢放、恢复速度 | 使用原组件；回放沿用原按钮，不重新请求战斗结算 |
| Battle | `BattleFullTest.createFeed(isBoss)` 和幻魔 `create` | 使用实际 PC 签名；普通 FullTest 数据生成已实测，Boss 分支待验证 |
| City | 建筑、生产、农地、物品、编成、错误窗口、造装备、找物品、造武将 | 原生类型存在且主城宿主存在时开放；适配可接受 `PoliticMap` 的 `setup`；玩法写入仍受原接口校验 |
| Test windows | 脚本、导航、音效、BGM、资源、棋盘、我的页、输入、战斗选择；三个 BattleSandbox 方法 | 只挂载真实存在的 Component 类型；原组件缺场景依赖时仍需补依赖，不能据此称玩法已完成 |
| Logs | 128 条环形缓冲，关键字与警告/错误筛选 | 构建时检查原包全部 DLL；存在日志回调注册引用则不覆盖，未存在时用公开接口注册，停止后恢复默认 |

`useFullDebug` 绕过战斗 HTTP，原生结算也不发奖励。须在进入战斗前设置，不能拿这场当服务端玩法验收。`Restore tools` 恢复字段原值、移除本工具挂载的组件、还原播放速度和日志回调；关闭 F8 窗口仅隐藏窗口。离开战斗自动恢复本工具改变的播放速度。

造物宿主在 `Awake` 创建的额外 Menu 会纳入同一对象树，Close 与 Restore 一起回收。已有场景自身拥有的组件不销毁。服务端存档变化仍由已有桌面单项工具的差分回退完成；F8 的 Restore 不冒充存档回滚。

F8 或其挂载窗口可见时，复用原 `UIManager.blockInput` 阻断底层游戏按钮与主城拾取，关闭后恢复原值，防止点调试标签时误触下方鬼签等入口。窗口使用独立实色背景并恢复调用前的 GUI 皮肤和绘制深度。

## 构建、安装、回退

构建依赖已有 Python 分析环境、PowerShell 7、.NET 3.5 C# 编译器、同版本客户端 `UnityEngine.dll` / `mscorlib.dll` 和 Mono.Cecil 0.11.6。二进制依赖和构建产物留在忽略的 `work/`，不入仓。Mono.Cecil 从官方 NuGet 固定版本获取。

先确认当前本地代理实际下发的包。存在 `patrol-first-two/active.json` 时，巡检资源覆盖层优先于普通 `web/client/app.unity3d`，不能直接把 web 目录当作生效目录。安装器会再次比对代理完整回包摘要，目标不符就停止。

```powershell
python -m tools.build_debug_surface --source <实际原包> --source-sha256 <原包摘要> --output <新包路径> --instance <私有配置的local_instance> --csc <csc.exe> --unity <UnityEngine.dll> --mscorlib <mscorlib.dll> --cecil <Mono.Cecil.dll>
python -m tools.local_debug_surface install --bundle <新包路径>
python -m tools.local_debug_surface status
python -m tools.local_debug_surface rollback
```

新包增加 `OniDebugSurface` 类型，在 `ClockTimer.OnGUI` 与 `BattleEnvironment.Start` 接入。三个造物菜单 OnGUI 的六个原显示判断保留原结果，再检查组件是否由本工具挂载且本地身份已验证；`Configs.IsDebugMode` 本体与其他分支不改。构建器逐个对照其余原指令、局部变量、异常处理边界，校验造物菜单时只剥离这两个指令的受控包装，严格解码新增方法，逐字节核对其余 24 个 UnityWebData 条目。输入包不改，输出拒绝覆盖。

FullTest 选择器还绑定了 Start 回调。原版 `load/save` 会访问 WebPlayer 不允许的本地路径：仅当选择器由本工具挂载时跳过磁盘读取及文件写入，保留 `save` 组装的内存 Hashtable，生成后显示结果并回收窗口。校验时只剥离这段受控读写包装，再比较原始指令；其他实例保留原处理。

安装前检查本地身份、源包与构建摘要；备份和恢复记录先落盘，再原子替换实际资源层的包，最后检查代理下发摘要。不符时自动恢复原包。回退记录保存原目标相对路径；若当前包或备份摘要改变，拒绝覆盖别的改动。安装与回退后在原客户端黑色页头右键 `Reload`，无需重启 Stub。

## 验证记录

2026-11-24，补发物品页支持直接输入原表物品ID；服务端按类别生成实例或叠加库存，并用同一差分收据回退。图纸按钮、14 类混合批次与入仓建筑的 PC 读回／撤回已验证，新增 7 项测试通过，见[通用物品闭环](analysis/local-general-items-20261124.md)。

2026-11-24，首领 HUD 修复只改已存在资源的两处 `ToggleButton.buttons_` 元数据，427 个对象数据和客户端 DLL 保留。既有本地资源包已安装，原 PC 正常战斗后返回探索并完成第二章；宝玉详情显示合计 ×3、名物显示独立 ×3/×7，回退刷新均归零。新增 4 项 HUD、2 项收藏测试通过。生成工具为 `python -m tools.repair_quest_hud --source <已核对旧包> --output <独立新包>`，依赖可选 UnityPy；只接受补验报告中的旧 SHA，输出拒绝覆盖，不自动安装。运行期旧包及摘要记录位于本地 `backups/quest-hud/`，恢复时核对当前包为已安装 SHA、备份为旧 SHA 后再替换，避免覆盖后续改动。字段语义、抓包时刻、原包摘要和遗留问题见[补验报告](analysis/local-debug-partials-20261124.md)。

2026-11-24，`debug/debugAccelerateProduceTask` 完成原 PC 开工、桌面真实 HTTP 加速、正常地图读回及恢复计时：植林地 15 分钟生产从 09:29:34 提前至 09:15:31，回退后恢复 09:29:34（日志原值），原 PC 收获图标出现再消失；9 项回归通过。已修复生产按钮绕过 HTTP 的调用链，缺失武将卡图与任务图标另记资源问题，见[生产闭环](analysis/local-production-loop-20261124.md)与[问题台账](analysis/local-debug-acceptance-issues.md)。

2026-11-24，修复桌面补发按钮绕过 HTTP 的调用链，`debug/addItems` 经鉴权接口补发并由原 PC 仓库读回，恶鬼中回复药 `7 → 8 → 7`，8 项物品回归通过。详见[物品闭环](analysis/local-items-loop-20261124.md)；缺资源包与代码／协议支持缺口分别维护在[验收问题台账](analysis/local-debug-acceptance-issues.md)。

2026-11-24，原客户端 `debug/debugCreateCharacter` 完成表生成、MySQL 入库、编成页读取与事务撤回：`19/400 → 20/400 → 19/400`，生成武将小卡与立绘可见。原有状态恢复，版本号递增且退休编号高水位保留；新增五项回归，武将测试共 8 项通过。见[武将闭环记录](analysis/local-character-loop-20261124.md)。

2026-11-24，原客户端 `debug/debugCreateEquip` 完成生成、实际入库、正常装备页显示及回退闭环：`0/100 → 1/100 → 0/100`，完整玩家状态除 `_revision` 外恢复一致。新增五项回归，装备测试共 9 项通过。请求、时间、字段来源与卡图 404 边界见[装备闭环记录](analysis/local-equip-loop-20261124.md)。

2026-11-24：安装/回退、源包/候选摘要冲突、错误环境/实例、覆盖层选择、实际回包不符和替换失败恢复，共 12 项回归通过；二进制回归覆盖旧 Mono 的布尔/浮点等字段签名、两处生命周期接入和六个原生窗口条件包装。其余原指令与 24 个资源条目保留检查通过。

原 PC：F8 显示 `LOCAL TEST / verified`；战斗模式预设 `None → VS → Restore → None`；点击 City 不再误入下方鬼签；建筑调试窗列出建筑类型，同时 `politic/building/getDrafts` 返回 200。原生装备编辑器能显示 ID、阶级、等级、基础攻防知、六路技能输入；Restore 后宿主和菜单一并消失。没有点击生成装备或更改玩家物品。新版桌面入口正常启动，新增 F8 页显示已安装及回退按钮。

日志：原包全部 DLL 未发现日志回调注册引用，公开接口注册成功，128 条缓冲实际显示 `OniDebugSurface log capture started.`，停止恢复默认回调。原客户端仍有既有任务图标资源 404，本轮未改该资源链路。

FullTest：原生下拉列表可选真实武将 ID。本轮分别选择 `chara1_00001_01` 与 `chara1_00002_01`，Start 后选择器回收并返回 F8，显示生成成功。客户端原生 `Debug Battle:` JSON 实测含 `additionalResult/commandResult/information/log/process/result`，其中 process 为 52 项、log 为 13 项；同期代理没有新增战斗 HTTP。只生成本地数据，没有进入服务端结算。

本轮不增加游戏响应字段和 `debug/*` handler。账号沙盒剥空、假榜单接管、尚无玩法状态的服务端调试端点继续保留原状态；本工具不将这些入口改成空成功。

清单分歧（`bundle`）：当前 PC 的 `BattleDebugDataCreator` 只有构造、三项计算、`Awake`、`getDebugLogManager`，没有清单所列 `create/setupBeginBattle/setupRound/setupTactics`。`BattleFullTest.createFeed` 实际需要 `isBoss: bool`，不是无参调用。三个造物菜单的 OnGUI 同时检查 `Configs.IsDebugMode` 与 `GlobalDebugMenu.IsEnableDebug`，只挂载不能显示。WebPlayer 禁止反射读取 Unity 引擎的私有日志回调字段，因此改用构建前检查和公开注册接口。

## 本轮改动位置

| 文件:行号 | 内容 |
| --- | --- |
| `启动调试工具.cmd:1` | 双击入口 |
| `tools/start_debug_tools.ps1:1` | 复用现有本地后端启动桌面工具 |
| `tools/local_raid_debug.py:19` | 现有桌面壳接入 F8 页 |
| `tools/local_native_panel.py:13` | 安装状态、使用说明、客户端包回退 |
| `tools/client_debug_surface.cs:43` | 本地运行期控制台与受控窗口显示条件 |
| `tools/build_debug_surface.py:60` | 构建、依赖检查与资源保留验证 |
| `tools/patch_debug_surface.cs:156` | Cecil 注入、生命周期接入与原指令比较 |
| `tools/patch_debug_surface.ps1:1` | 补丁构建桥 |
| `tools/local_debug_surface.py:88` | 本地身份、资源覆盖层、摘要保护安装与回退 |
| `tests/test_debug_surface.py:14` | 安装与恢复回归 |
| `tests/test_debug_surface_binary.py:14` | 原始类型签名与受控窗口接入回归 |
| `docs/debug-tools.md:1` | 使用、构建、验收与分歧记录 |
| `docs/project-status/README.md:3` | 更新系统台账 |
