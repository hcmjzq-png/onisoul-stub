# Item25：契约断言修复与 X01/M01 离线编包

代码基线：main `4a9ce6c53a10c01fd676e3523c35342a8611766c`（已含 #142 及 Wave 3）。本轮仅改测试、离线工具和文档；生产 handler、31 个 BARE_MAP、`auth/createPlayer`、M03 禁用标志均未改。没有修改运行服、重启服务、写玩家库、操作云端或抢占鼠标键盘。

**服务端旧断言已修；客户端候选已真实重封、反编译及原PC Mono加载/JIT通过。Unity完整主包加载、界面与真实领奖仍待评审合并后的既有本地测试端批次回归，不能据此宣布安全激活。**

## 旧断言与修复范围

在最新 main 配置只读原表后，`tests.test_story_s24b_trophies` 实跑 **14 tests / 5 failures / 1 error**；均为普通拒绝已改成 `recoverable/message`，旧测试仍读取 `errorReason`。首个失败后还有一处循环内旧断言，故实际迁移 **7 个调用点**。

新增局部 `refused` 助手复用 #142 的 `assert_failure`，额外要求 `recoverable is True` 和精确 `business_rejected`/`state_conflict`。保留禁用成就、真实30次结算、污染存档、任务缓存重测、身份冲突、并发唯一获奖、CAS回滚和重放验证；未改成只检查HTTP200或任意失败。定向修后 **14 tests / 0 failures / 0 errors / 0 skipped，45.817秒**。

## 编包链路

旧 `patch_recoverable_error_client.py` 只生成反编译C#片段；原反编译含现代语法，不能当作原Unity工程重编。本轮保留该源码工具，新增 `build_item25_client.py`、`patch_item25_client.cs/.ps1` 和只读 `verify_item25_mono.cs`：

1. 显式源SHA256；输入只读，输出必须是新目录，拒绝运行根和覆盖。解UnityWeb/LZMA并核对完整文件长度、已知解压长度、条目名与边界。
2. 用Mono.Cecil直接改原程序集IL。`WebApiClient` 协程仅将一个原 responder 调用改成静态适配器，原 fatal filter、try/catch、清等待／减请求计数／Dispose完全保留。适配器只接受布尔 `succeeded=false && recoverable=true` 且无线上 `errorReason`；克隆后给旧回调补本地别名，捕获恢复路径回调/窗口异常并提示，正常成功路径仍由原catch处理异常。
3. `PoliticMissionProgressList` 仅在普通任务回调选择逐任务 `toInbox`；没有逐任务字段时回退顶层。诏令回调不动。新增方法无字段变动，不引入新程序集引用或现代运行时。
4. 重封UnityWeb format 3、单层已知长度LZMA；从**重封后主包**再次提取DLL，独立Cecil校验。全部新旧方法体与本工具预期精确比较；另撤掉两个hook后比较原调用者，包括分支和异常处理。
5. 可选编译x86探针，使用既有客户端的 `mono-1-vc.dll` 仅加载程序集和JIT四个改动相关方法；不启动Unity、不执行游戏方法、不注册Unity内部调用。API依据为 [Mono官方嵌入文档](https://www.mono-project.com/docs/advanced/embedding/)。
6. 输出原包、候选、前后DLL和 `manifest.json`；`verify` 复核哈希/结构/原条目，`rollback` 先验证整份清单再生成新文件，字节级还原输入。

PowerShell 5.1不能直接编译针对ILSpy netstandard Cecil的工具；本轮使用NuGet **Mono.Cecil 0.11.6 net40** 副本。PowerShell 7可显式提供对应Cecil。没有依赖 `pwsh` 必须安装、硬编码本机盘符、Unity编辑器或服务端新增运行依赖。工具使用参数传递路径，原版Unity/Mono引用由调用者提供。

## 现役只读副本实测

产物保留于本机 `%TEMP%/onisoul-item25-build/output-final/`，构建日志位于父目录 `build-final.log`；原始反编译对照和首次Mono日志也在其父目录。候选不是已发布资源，不入Git；[脱敏构建清单与验证数字](item25-client-build-20261127.json)随PR入库，供独立审阅。

| 文件 | 字节 | MD5 | SHA256 |
| --- | ---: | --- | --- |
| 原包／无损回滚包 | 4045174 | `ff0f8a5b15e45d6dd1f88f7d9b2cd223` | `693ad56180d5dbe20f6ba6dbc2422c3e8b3983ac6c374821fc8199b45001466a` |
| 候选 `app.unity3d` | 4042288 | `d1e56417de9f6c852092993afd1e4548` | `4815431e8fbdfb48a0675ae781cd19132c049d7b72eddef328611de38e1be741` |
| 原 `Assembly-CSharp.dll` | 4485120 | `331bdb34276c566f558118311a61dcdb` | `8a06f0b5cfcbaa08166cac264f7297999c06f25d85bd29f17945ca19a18f8ff0` |
| 候选DLL | 4472320 | `f75712d3caabd7fa0a238375f2f3a17c` | `2f344c4695b763482b3a18e94f43a5adb68baad3683a5c795ae343ce0d1b30d0` |

- 25个条目名称/顺序相同，其他24个条目逐字节不变；每项大小、MD5、SHA256均在清单中。两次独立编包的候选DLL SHA256相同。
- 头部均60字节，format 3，版本字符串保留 `3.x.x / 3.5.6f4`，不是伪造Unity4包版本；实际现役引擎info.plist为 **4.3.7f1**。候选已知LZMA解压长度 **19351528**，压缩段 **4042228** 字节。头部完整SHA256：原 `03f39f0cf381b25df32af5319eab7a741eff36716f5da3f521d4783e23e55f18`；候选 `d5d1448293a627334f9cfa0f4796a89b417b66e6313f5b799107dcbfaab3480a`。
- IL校验：**26709个未改方法，2个原方法改动，2个新增方法**；AssemblyRef和运行时版本不变。独立dnfile对照：**4176个TypeDef、22749个字段**不增不减，字段名/原始签名、模块MVID相同。
- `verify_il_bodies.py --json`独立校验 **26713个MethodDef，25199个方法体全部解码，677904条指令，0 failure**；1514个无方法体声明，3个既有无限循环分支以既有允许规则处理，没有隐藏失败。
- ILSpy **9.1.0.7988**反编译确认 `oniDispatchRecoverable25` 位于原过滤器之后，`oniMissionOverflow25` 从每任务Hashtable读 `toInbox` 并保留旧回退；原清理路径仍在。
- 原Mono SHA256 `9cf0a6ef7ae39fa4b8ba0c70f386f61eda449cda1704454536c20524b5a62a66`。实际加载后，`060016fc`（恢复适配器）、`06001725`（原HTTP MoveNext）、`06002d51`（任务回调）、`06002d53`（逐任务溢流选择）四个token全部JIT成功，输出 `assembly_loaded=true; game_code_executed=false; Unity_scene_playtest=pending`。
- 自动合成程序集执行测试覆盖：克隆不污染线上对象、严格bool标志、恢复拒绝回调异常、提示和teardown、普通成功回调异常仍触发原fatal路径、认证错误原filter、同奖品两个任务分别转投及旧顶层回退；同时拒绝重复补丁、篡改辅助方法和未授权改动原方法。合成probe不是原游戏界面验收。

## 可复现命令

所有路径均由操作者明确提供；`<new-output>` 位于运行根以外且不存在。只需基准app副本、现役WebPlayer只读引用（`mscorlib.dll`、`UnityEngine.dll`等放同一个reference目录）、Cecil和宿主编译器，不复制第二套客户端。分析依赖见 `requirements-analysis.txt`。

```powershell
python tools/build_item25_client.py build --app '<offline-app-copy>' --base-sha256 693ad56180d5dbe20f6ba6dbc2422c3e8b3983ac6c374821fc8199b45001466a --cecil '<cecil-net40>/Mono.Cecil.dll' --references '<reference-directory>' --output '<new-output>' --mono '<client-root>/WebPlayer/mono/Stable3.x.x/mono-1-vc.dll' --csc '<host-framework>/csc.exe'
python tools/build_item25_client.py verify --output '<new-output>' --base-sha256 693ad56180d5dbe20f6ba6dbc2422c3e8b3983ac6c374821fc8199b45001466a
python tools/build_item25_client.py rollback --output '<new-output>' --base-sha256 693ad56180d5dbe20f6ba6dbc2422c3e8b3983ac6c374821fc8199b45001466a --restored '<new-offline-restored.unity3d>'
```

## 最终检查

全量时显式设置 `ONI_STORY_S24B_TABLE_DIR`、`ONISOUL_REAL_TABLE_DIR`、`ONISOUL_PC_SOURCE` 和 `ONI_ITEM25_CECIL` 为本机只读目录；玩家状态全部内存测试。没有启用临时MySQL、连接运行玩家库或启动另一套游戏实例。

| 检查 | 实际结果 |
| --- | --- |
| 完整unittest发现套件（Python 3.15.0） | **1988 tests，0 failures，0 errors，120 skipped**；suite 267.770秒，含发现计时268.859秒 |
| 本任务4项工具测试 | 全部执行通过，含真实生成IL的合成程序集执行、双方法篡改拒绝、打包边界及精确回滚 |
| #142原表/原源码门禁及S24B原表测试 | 已配置且执行；没有用跳过规避本轮失败 |
| 契约检查 | **402端点、392边、5场景、111批次、1167响应键（824有类型）、0问题** |
| 公开配置全仓／实际暂存检查 | **checked=1416 / 11，findings=0 / 0**；Git历史不在本检查范围 |
| `git diff --cached --check` | 0空白问题 |

120项跳过为未授权的临时MySQL、未配置其他批次原资源/客户端、可选媒体/portal依赖及不可用symlink；本轮未启用这些外部条件。完整日志 `%TEMP%/item25-final-unittest.log`，结构化摘要为同名 `.json`。基线未配置原表的全量为1972 tests、0 failure、0 error、128 skipped，不拿这组跳过数代替修后原表覆盖。

修改文件：`tests/test_story_s24b_trophies.py:205`；`tests/test_item25_client_build.py:32`；`tests/fixtures/item25_client.cs:1`；`tools/build_item25_client.py:136`；`tools/patch_item25_client.cs:166`；`tools/patch_item25_client.ps1:1`；`tools/verify_item25_mono.cs:24`；`tools/README.md:33`；`docs/project-status/README.md:87`；本报告及同名JSON。没有新增生产接口或变更handler回包契约。

## 评审合并后的本地同步步骤（本轮不执行）

1. owner跨模型评审并合并PR后，从远端取最终main，记录merge SHA、运行服旧HEAD/dirty差异、环境身份和现役app SHA。若app已变，停止套用本清单，先从新现役副本重编，不能跳过输入指纹。
2. 关闭既有本地客户端以消除写入，使用既有环境管理器按PID/命令路径停本地stub和proxy，MySQL一致性备份期间禁止写入；不碰云端。将整个 `<local-runtime>`（server、assets、Client、data、logs、MySQL数据/一致性SQL导出）备份到运行根之外的新目录，记录逐文件SHA256、文件数、总字节及玩家库一致性校验；已有其他批次资源和用户未提交内容全量保留。备份不完成不覆盖app。
3. 在 `<local-runtime>/server` 确认无未保留改动，再 `git fetch origin main`、`git switch --detach <approved-merge-sha>`；若工作树不干净，先归档差异并核对，禁止reset/clean。本轮无SQL迁移或其他资源安装，保持现役Wave 3资源清单。先跑上述 `verify`，再 `Copy-Item -LiteralPath '<new-output>/app.unity3d' -Destination '<local-runtime>/assets/pc/web/client/app.unity3d'`，写后 `Get-FileHash -Algorithm SHA256` 必须等于候选指纹。
4. 使用合并后的 `tools/game_environments.py --config '<private-profiles.json>' --action backend --restart` 和既有“本地测试”入口启动；检查status角色/实例/build_id及客户端实际取得的app哈希，按既有客户端缓存策略刷新本包，不能误用旧缓存。此为后续明确授权的同步操作，本轮未调用。
5. 实机验收：登录→主城→核心面板；普通商店/任务/强化的不足资源拒绝只弹业务提示且可继续输入，故意认证失效和非法建角仍触发原fatal处理，裸映射拒绝不能误成功；单任务99/100+10应直入1、持久包裹9；批量同奖品各自toInbox/HUD准确；满武将/武具整包、收件箱领取、丢响应重试/重登零双发；M03真实改城名、简介/余额读取及原禁用任务保持关闭。逐项记录请求、回包、存档、HUD和是否解除冻结，不以HTTP200替代结果。
6. 任一项失败，立即保持门禁：在客户端关闭和本地服务停写时，成对恢复备份的服务代码、原app及确需回退的状态；对账新增正常奖励/包裹，不能只换旧服务导致权益丢失。校验恢复哈希、环境身份后从既有入口重开，保留本轮差异及日志用于定位。

当前结论：**编包/IL/原Mono层没有发现签名或格式阻塞；Unity完整加载与面板门禁尚未取得实机证据，未激活本地服。** 下一个接口闭环是 `politic/mission/changeState` 的原PC领奖／HUD／收件箱批次验收；没有新增服务端端点或原服字段证据。
