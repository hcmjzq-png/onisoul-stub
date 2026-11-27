# Item52：PC 混合 1080P 离线交付

本轮保留 PC 中文场景资产，在现役 Wave4 主包上叠加网页、相机、输入框、聊天显示与 Qt 壳补丁；未安装、未重启服务、未启动游戏或修改桌面入口。原客户端实测留给评审合并后的本地同步任务。

## 原版证据与注入边界

沿用两份 2026-11-28 前置考据，另外逐个核对离线 2014 PC 反编译源码及现役程序集。以下 `PC/` 指提供的反编译源码目录，不是仓库内虚构文件。

| 原版位置 | 原版行为与本轮处理 |
| --- | --- |
| `PC/SceneStarter.cs:17`、`:27` | `Start()` 先创建全局对象再调用 `getSceneCamera()`；在后者改写尺寸前记录每台相机原值 |
| `PC/FullScreenChanger.cs:35`、`:51`、`:65`、`:80` | `Awake` 安装唯一驱动；替换三个相机 setter 并适配 `OrthoSize` getter；`getSceneCamera` 触发缓存更新，高分辨率旧全屏按钮只完成回调，不改变分辨率或全屏标记；720P保留原切换路径 |
| `PC/FullScreenChanger.cs:116` | 原有 `EZScreenPlacement.SetCamera(RenderCamera)` 重排语义沿用；活跃对象在场景/尺寸/新相机变化时重排 |
| `PC/WindowMaskColor.cs`、`PC/WindowMaskPanel.cs` 的 `init()`；`PC/FullScreenChanger.cs:116` | 无边框窗口不会进入原全屏协程，故在遮罩初始化及尺寸/场景变化时补相同的模态遮罩缩放，保证颜色和点击屏蔽覆盖视口；与被禁用的 `Out_Window_0001` 黑边框不同 |
| `PC/PoliticMapCamera.cs:187`、`:194`、`:219`、`:327`、`:450` | `Start` 从相机派生 min/max；在原 `execute()` 前更新范围，随后原 `checkRange()` 用新值钳制拖拽；保留缩放比例与 `ZoomType` 逻辑 |
| `PC/PoliticMenuWindow.cs:276`、`:339`、`:347`、`:481`；`PC/PoliticMenuWindowF.cs:118` | 原菜单按物理 `Screen` 像素钳制，politic 保持一世界单位对应一像素；不改菜单与建筑命中逻辑，待客户端边缘点击验收 |
| `PC/BrowserProxy.cs:114` | `openProcess` 原协程会退出全屏；高分辨率绕过该条件，保留等待一帧、遮罩、回调与输入恢复 |
| `PC/Option.cs:72`、`:121` | 高分辨率禁止创建/开启 `Out_Window_0001`；已有遮罩仅关闭，720P 原逻辑保留 |
| `PC/GloabalObjectRead.cs:88`；`PC/GlobalCamera.cs:15`、`:27` | 聊天相机是常驻全局对象；隐藏 Camera、移除 UIManager 相机注册并屏蔽子 Collider，不关闭对象或后台 IRC 更新 |
| `PC/GloabalObjectRead.cs:47`、`:61`、`:93`；`PC/SceneStarter.cs:21`、`:27`；`PC/Title.cs:11` | 已核对全局创建/注册及场景启动入口；在 setup/getSceneCamera/新相机注册事件更新缓存，原生聊天重注册后仅反注册一次，稳态不轮询场景名或扫描对象 |
| `PC/Chat.cs:309`、`:325`；`PC/mypageCastleTownRename.cs:75`；`PC/mypageSelfIntroduction.cs:149`；`PC/mypageSerialCodeWindow.cs:69`；`PC/FriendSearchWindow.cs:76`、`:94`；`PC/vsSettingMacroProvisionWindow.cs:46` | 六个 `OnGUI` 保留为原方法，新增 `try/finally` 包装，恢复旧 `GUI.matrix`；替换相应 Screen 尺寸 getter。好友输入 Rect 是 Start 缓存，绘制前另重算中心 |

原版 PC 源码中搜索 `KeyCode.F9` 无命中。本服新增 F9 默认隐藏聊天，偏好键为 `oni.chat.visible.52`；显示时恢复先前 Camera/Collider 状态，保留原本已禁用的 Collider。隐藏不写 `Chat.GUIOn`、不销毁对象、不停止收发消息。

## 行为

- 1280×720 的相机、全屏切换、原 GUI 坐标和布局不加宽屏改写；聊天显示偏好适用于所有尺寸。
- 1920×1080 / 1600×900 的 politic 正交 UI 和全局相机为 540 / 450；地图范围为 540..810 / 450..675，保留当前缩放比例并由原代码钳制边界。
- 相机注册时先按原地图范围保留缩放比例，设计最小值取捕获值与 `orthoMin_` 的较小值；Start先选到450也不会被误存为设计最小值，720P精确回到300..450，两种Start顺序和缩放偏好均覆盖。
- 场景/注册或尺寸事件刷新相机、聊天相机及Collider缓存；F9只操作缓存和一次必要的UI注册/反注册。稳态直接返回，零对象扫描、零子组件数组扫描、零重复注册/反注册，也不读取会生成字符串的场景名属性。
- 在 `Screen.width > 1280 || Screen.height > 720` 时，游戏内旧全屏按钮不改变分辨率/标记，仍完成调用方回调以免挂起；1280×720继续走原版函数。
- 其余场景恢复各台相机捕获的设计值，保留 `vsBattle` 的 360.05；透视 EffCamera 不改。稳态不持续重置相机，保留场景自己的相机动画。
- 非 politic 的六个输入框按 720P 逻辑坐标等比映射，politic 按物理像素绘制。GUI 矩阵在正常返回、早退和异常路径均由 finally 还原。
- 模态颜色/点击遮罩随 politic 变为 1.5 / 1.25 倍，在其他场景及退回 720P 时恢复原尺寸；新建遮罩同样适配。这是原全屏协程中的行为，前置轻量方案未单列，本轮补齐。
- Qt 临时把插件缩为 1px 时不改相机/地图状态；关闭 HTML 浮层恢复到当前视口，不恢复旧缓存尺寸。
- 网页保留隐藏的 header 供环境标题追加，`<title>` 继续显示环境标识。16 个固定 iframe 全部 CSS2 居中，额外 `bbs_frame` 保持全屏。
- `app.html`、CSS、JS、主包的常规静态路由原已有 `no-store, no-cache, must-revalidate`；presentation overlay 主包路由为 `no-store`。增加 `item52-v1` URL 参数，包含新 `viewport.js` 和 Unity 主包 URL，避免旧 Qt/插件 URL 缓存。

## 可复现构建与回退

所有输出必须是运行目录外的新路径；工具拒绝覆盖原件和输出，禁止写入既有本地测试端。游戏资产和二进制不入 Git。

Unity 输入是当前完整补丁链主包，SHA256 为 `a02baa2d283137159db891d1482f357737246842d7c97ce50b6abb8c200c1699`。原始源片和现役 Wave4/Item25 打包链参见 [Item25 记录](item25-client-build-20261127.md)；本工具要求既有两个 Item25 helper，且逐方法精确比较所有未改动原方法，不能从旧原版主包覆盖现役修复。

```powershell
python tools/build_widescreen_client.py build --app '<current-app>' --base-sha256 a02baa2d283137159db891d1482f357737246842d7c97ce50b6abb8c200c1699 --cecil '<cecil-0.11.6-net40>/Mono.Cecil.dll' --references '<original-shipped-managed-libraries>' --csc '<framework>/csc.exe' --mono '<client-root>/WebPlayer/mono/Stable3.x.x/mono-1-vc.dll' --output '<new-offline-unity-output>'
python tools/build_widescreen_client.py verify --output '<offline-unity-output>' --base-sha256 a02baa2d283137159db891d1482f357737246842d7c97ce50b6abb8c200c1699
python tools/build_widescreen_client.py rollback --output '<offline-unity-output>' --base-sha256 a02baa2d283137159db891d1482f357737246842d7c97ce50b6abb8c200c1699 --restored '<new-offline-restored-app>'
python tools/build_pc_shell.py --source '<client-root>/鬼武者魂.exe' --output '<new-offline-shell-output>' --csc '<framework>/csc.exe'
python -m tools.check_widescreen_web --orca '<orca-cli>' --output '<new-offline-web-output>'
```

依赖沿用 `requirements-analysis.txt` 的 dnfile/dncil、原版 Unity 3.5 托管引用、Windows .NET Framework 编译器与 Mono.Cecil net40；不需要 Unity 编辑器、另一个客户端或数据库。主包保持 UnityWeb format 3、原版本、25 个目录项、已知长度 LZMA；24 个非主程序集目录项逐字节保留。候选、原包、提取 DLL 和 manifest 同目录保存。

Qt 原件 SHA256 为 `dfa87c6b89ee78048e8c498069e2af61a2686be628ba6ef00a7a64a2b39cb744`。仅接受这一底片；检查全部已知指令前像，修正大屏分支 QSize、QRect **端点**、WebView 的 x=-7 与 viewport。旧按任务栏工作区尺寸判断的分支会令 1080P 回落 960×563，三个模式改为使用指定游戏尺寸。其他代码、导入、图标和原版依赖清单保留；新增只读 `.oni52` 节放 DPI Manifest 并更新 PE checksum。

原 manifest 无 DPI Awareness；以独立 Per-Monitor aware 只读进程查询，实际为 3440×1440 主屏和 1920×1080 副屏，两屏均 96 DPI（100%），与“仅按1080P主屏放置”假设不同。包装器自动优先选择物理1920×1080屏，900P/720P窗口也在该屏工作区居中，避免 Qt 初始坐标落在主屏后被误判不支持。新 manifest 同时声明 `true/pm` 和 `PerMonitorV2,PerMonitor`，无置顶、无主动聚焦；原生只读探针已实际执行生产包装器的显示器选择函数，选中1920×1080副屏，未创建窗口或游戏进程。探针源码为 `tests/fixtures/window_monitor_probe.cs`，可与 `pc_window_launcher.cs` 用 `/main:MonitorProbe` 编译。125%/150% 的真实显示设置切换未执行，留待合并后本地显示验收，不能把 manifest 验证冒充实机测量。

上述双屏为首轮交付时的快照；评审修复轮原生只读探针在当前环境选中1920×1080目标屏，并用目标屏DPI计算窗口外框为16×39像素。现在所有显示器/工作区预检均先于 `Process.Start`：1080P模式要求目标屏实际为1920×1080，窗口模式要求含原生外框的尺寸装得进工作区；不支持则明确记录拒绝且不启动子进程，不自动降级。若启动后发生意外窗口配置错误，清理的仅是本包装器刚创建的子进程；原壳回退仍保留自己的原版小屏分支。

合并并获得本地同步任务后，从离线输出显式启动（本轮没有执行）：

```powershell
# 默认 1920x1080 无边框，复用原 Client 的 Qt DLL、config 和 data；不复制客户端。
& '<offline-shell-output>/OniSoulWindow.exe' '<local-client-root>'
& '<offline-shell-output>/OniSoulWindow.exe' '<local-client-root>' window900
& '<offline-shell-output>/OniSoulWindow.exe' '<local-client-root>' legacy720
# 原壳逐字节备份，恢复原 1280x762 壳及其原 DPI 行为；legacy720 为去栏后的 1280x720 壳。
& '<offline-shell-output>/OniSoulWindow.exe' '<local-client-root>' original
```

## 验证与边界

机器可读的摘要在 [同名 JSON](item52-pc-widescreen-20261128.json)。本轮验证包括真实 helper 的多场景/多尺寸行为夹具、原版 Mono JIT、主包逐项比较、Cecil 引用与原字段/原方法检查、全程序集 IL 解码、三尺寸浏览器实排、PE 独立解析及 Windows 资源加载器读取 Manifest。

首轮 `60e5277d` 全量 `unittest`：**2313 项，0 失败，124 项按既有外部资源/环境条件跳过**，426.732 秒。另修正四个旧测试文件的过期接线/鉴权断言、教学夹具时钟和战斗重放信封时间戳比较，不修改业务实现。协议契约402端点、392条边、111批次，0问题；防泄露扫描记录见同名JSON。

第1轮评审修复运行受影响的9项定向测试，0失败/0跳过，包含Node夹具、三模式PE字节验证和真实C#运行时/启动器夹具。运行时249条断言覆盖720个稳态帧，FindObjectsOfType、FindObjectOfType、GetComponentsInChildren、UI注册/反注册及场景名读取均为0；两种Start顺序×两种缩放偏好完成12次1080P↔720P往返，精确还原300..450。启动器通过缺1080P屏/工作区不足的拒绝测试，启动回调计数始终0；原生只读预检未启动游戏或创建窗口。更新主包通过50个原Mono JIT、全程序集IL零失败、24个非程序集项及26,815个未改原方法保留；新增的2个全局初始化挂钩与原17个改动合计19个原方法，旧Wave4修复继续保留。离线 `unity-deliver` 与 `shell-monitor-final` 已更新，前版产物另存备份。

`PoliticMapCamera.execute` 所在原类型的静态初始化器调用 Unity Quaternion internal call，脱离引擎时不能安全单独 JIT；它的新增 prefix 经 Cecil/结构检查，实际 `Map` helper 经原版 Mono JIT。没有靠启动 Unity 引擎绕过本轮禁启动约束。

生产 TableCatalog 按协调器明确批准的基线例外记录：**708/710 实存表全绿，2 既有缺表无新增回归**。`combo.json`、`strategy_battlefield.json` 的原版缺口见 [表说明](../tables.md)，不造假补空表。

## 合并后本地上线清单

1. PM 安排 DeepSeek 评审，owner 审批合并；本轮不自行合并。
2. 另开本地同步任务，核对现役 app 指纹仍为构建输入；若变化，针对新的完整链重建，不覆盖期间新增修复。备份原主包、网页四文件和壳入口。
3. 同步 `app.html`、`app.css`、`js/unityProxy.js`、`js/viewport.js` 与候选主包；若既有 presentation overlay 接管主包，同时更新其发布清单/hash，禁止只换未生效的副本。
4. 保留原 exe，不覆盖桌面；经单独同步任务把本地启动器接到默认 borderless1080，提供 window900 / legacy720 / original 入口。不要调用环境切换器误重启服务或改云配置。
5. 复用既有本地客户端验收：登录→politic→各目标场景往返，建筑点击和地图边缘菜单、六处中文输入、HTML 浮层、F9 收发消息/底部点击；核对物理 1920×1080、1600×900 与 720P，另验 125%/150% DPI、Alt+Tab/Win。记录实际画面，不把离线证据写成实机通过。
6. 回退按 manifest 校验恢复原包和四个网页文件，启动 `original.exe` 或 legacy720；本轮无数据库变更。云端不在本次操作范围。
