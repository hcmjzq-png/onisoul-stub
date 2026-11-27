# S10 / S12 巨恶第二步 A：菜单资产与兼容结果页

2026-11-27 修复补记（基线 main `56cfd3d7`）：撤除 #162 战斗 001/002 新增的原生渲染链，
导出根恢复为纯 GameObject + Transform、无 children。每包仅 5 对象，严格禁止
MeshFilter / MeshRenderer / Mesh / Material / Shader；保留原逻辑名及 MD5 文件名，
名牌与 Result 两张 RGBA32 纹理的序列化字节与 #162 逐字节相同。
三项 export 的 preload 分别是名牌自身 `[10]`、Result 自身 `[11]`、空根闭包 `[2,3]`，
不再共用整包预载。两个菜单包重建 SHA256 与 #162 完全相同，构建分支未改。

| 修复产物 | 字节 | SHA256 |
| --- | ---: | --- |
| 战斗 001 | 74786 | `34cdffdbdb449add156e93f22a56b7fdd36b5de1e9f865ab73b3ea41f1b599bf` |
| 战斗 002 | 70103 | `6b04720b0284f529a086eea7649cc711b7b60e1b98df8e64f4646f1e3e7fb48d` |

定向离线测试 12/12 通过，包含真实四包校验、空根、零渲染对象、RGBA32 完整性、
独立 preload 闭包及错误注入；另比较旧新名牌 / Result 原始对象字节和菜单整包字节。
旧空 001 的 PC 战果返回依据见[既有验收 R-G02](../analysis/gigantic-gameplay-20261126.md)。
#162 新渲染链是本轮撤回的回归嫌疑项；尚不能断言某个 Shader 字段或 Renderer 析构行为已被实锤。
本轮客户端待主人重启 WebPlayer 后进行单变量 002 战斗返回验证；待不崩溃且 DeepSeek 评审 PASS 后由主人合并。
只允许本地精确四文件备份 / 换包与 rootRevision 33→34（tableRevision 25 保持），
app.unity3d 保持 COMPAT SHA256 `e8ff88b85af80e90a55606b7c014686ec524d544d96eac88dc5d7ac596110fc7`。
业务、Portal、MySQL、菜单分发及云端均不在本轮修改范围；下文保留 #162 原始交付记录。

## #162 原始交付记录（历史）

2026-11-27，基于 main `4a9ce6c53a10c01fd676e3523c35342a8611766c`。
本项交付离线构建器、独立校验命令和静态 HTML；尚未安装、部署或通过原 PC 客户端验收。
复用既有 `raidBossAssets`、PR #157 的 `vsBattleAssets`，没有修改这些包及其构建脚本。
业务接口、排程、准入、结算、炮击和 portal 均不在本项范围。

## 原版证据与兼容边界

| 内容 | 来源与处理 | 状态 |
| --- | --- | --- |
| 菜单场景 | `16edff41b47bcfe014071d5fe97f335f.unity3d`，原 SHA256 `4042fef996a8faeae360f27b981033894b4c689304d538df07b347cd3680d0b2` | `orig_ps3` → `pc_compat` |
| 菜单控件 | 62 GameObject / 78 MonoBehaviour / 47 Mesh，15 类脚本全部保留 | `bundle`，未引入 PS3 结果窗类 |
| 脚本字段 | 同版 PS3 / 2014 PC IL 只读提取；SpriteText 仅删 PC 不存在的 endlineWhiteSpace；AsyncLoadSprite 补六个 PC 字段 | `bundle`，默认值取 PC 类声明 |
| PC 类型 | ColorRGBA / Vector2f / Vector3f / Rectf；原生 flags/version，Rectf 使用 width/height | 离线校验通过 |
| 字体边界 | PS3 内置 Arial 的 10100–10103 在 PC WebPlayer 中不存在；原 TextMesh 内容为空 | 保留 GO / TextMesh，清空无用字体、禁用对应空 renderer；清除其 preload 引用 |
| 菜单背景 | 2014 `giganticRaidBossScene.createBg` → `AsyncLoadSprite.load<Texture2D>` | `_01` 必须导出 Texture2D，并非 GameObject |
| 两只巨恶 | 大玄武教经 / 大菩仁的原版模型与专属背景仍未找到 | `compat_generated`，画面上写 COMPAT 和原模型缺失 |
| 共用背景 | `fb01ce789263f841e681f582cb313dff`，SHA256 `7a892869c6080ec17d00f98643a8226d3ed8eacb0f9501ea679e33d9efc27591`；PathID 241 原 Result 背景为 512×512 | 用于 1280×720 带标注衍生图；战斗包另导出其原始像素 |
| `_03` 纹理 | 同源 PathID 408 `btl_tex_back_GiganticRaidBoss_03` 仅 32×32 | 不能直接充当完整背景，最终使用上述 Result 图 |
| BGM mm_16 / mm_17 | 本项不产出音频或推定曲目映射 | 继续 `audio_fallback` |

场景所有源 PathID 保留，输出共 373 对象；独立结构校验检查 910 条非空 PPtr。
源值比较覆盖 47 Mesh（含空占位）、72 个实际顶点的浮点 / 索引及 72 组 Color32 原始 RGBA 字节；
两个场景 Texture2D 的解码像素保持相同。场景没有本地 Shader 对象，使用重绑后的 PC global / WebPlayer Shader，
校验拒绝引用的 RSX 程序。生成战斗包的 Shader 使用明确的 ShaderLab 固定功能纹理通道，并检查 Blend / Cull / ZWrite / Lighting。

## 四个精确请求目标

下列目录相对于客户端的 `assets/`；安装库的对应位置为 `<asset-root>/bundles/`。
每个 battle 包有启用的 GameObject / Transform / MeshFilter / MeshRenderer / 四顶点 Mesh / Material / PC Shader、
1280×720 标注背景、1024×1024 名牌及 512×512 原 Result 纹理，全部 PPtr 在包内闭合。

| 请求 / 容器导出 | 文件 | 对象数 |
| --- | --- | --- |
| giganticRaidBoss_00001 / giganticRaidBoss_00001_01 (Texture2D) | giganticRaidBoss/3ba7a94e58f282bd3b5161d3cad1d07b.unity3d | 2 |
| giganticRaidBoss_00002 / giganticRaidBoss_00002_01 (Texture2D) | giganticRaidBoss/b6f6acc32586487c954f38b62b31ca76.unity3d | 2 |
| eff_GiganticRaidBoss_001_01 / 同名 GameObject + MONSTER_MSG_NAME_2_00001_01 | giganticBack/bf73136252cddb77ce36254babe71955.unity3d | 11 |
| eff_GiganticRaidBoss_002_01 / 同名 GameObject + MONSTER_MSG_NAME_2_00002_01 | giganticBack/341c53b47ac6e0eceb33fb8ccb1c1d2d.unity3d | 11 |

本次实跑产物（字节 / SHA256）：

| 包 | 字节 | SHA256 |
| --- | ---: | --- |
| 场景 16edff41… | 293855 | `0a6e71643f229f60d4f8b0ee3a288c0d215a9c90f6469c1d2bd726e4b27d061d` |
| 菜单 001 | 250919 | `2275ad27cd81a21bb70bf032292d22b0d5750904732ec90291a6b7d1ded47942` |
| 菜单 002 | 249162 | `5088a3e969b0c6233ec1cf9c92bc48adec5165e8871bf00f40a2cdaaa91c4f1b` |
| 战斗 001 | 327051 | `d604f2041bfa114b745cb601113193ab33b8ef4a73bccfd9f1279d868bacba78` |
| 战斗 002 | 320644 | `f9cfca4fdd65f4a046528be07bec4e682cb98a75d144ce425efee5bb2d196a79` |

二进制及完整逐对象 manifest 留在离线交付目录，不入 Git。manifest 记录输入 / 输出 SHA256、PathID、对象清单和 orig/compat 属性。
字体为构建时显式传入的本地中文字体，字体文件不分发，manifest 记录其 SHA256；换字体会改变兼容纹理及输出哈希。

## 2014 HTML 消费契约

依据 `GiganticRaidBossResultRenderer.cs` 的 `convertHtmlParameter` / `append*`，以及 `BrowserProxy.cs` 和
仓库 `assets/pc/web/client/js/unityProxy.js`。`PoliticButton.goGiganticRaidBoss` 的 close 路径创建 Renderer，
打开 `giganticRaidBossResult/giganticRaidBossResult.html`，frame 为 `result_frame`。

| 输入字段（均为 bundle） | 页面处理 |
| --- | --- |
| schedule / country / punishPoint / bonus | 使用 Renderer 已本地化的字符串，全部 textContent |
| countryRank / gainRatio | 数字有效时显示名次与国力百分比；不会把 gainRatio 当奖励倍率或宣称已到账 |
| attackerRank / contributionRank | 使用 Renderer 整理的最大伤害 / 贡献榜文本；只把字面 BR 分隔符转为换行，再 textContent |
| chainCounts / chainPlayers | 配对显示已排序的幸运记录，长度不齐取较短列表，最多 500 行 |
| names.attackerRankTitle / contributionRankTitle / chainRankTitle / detail | 本地化标题与提示；缺失用中文兜底 |

`names.phasePoint` / `chainPoint` 是单位文案，不是数值；页面不凭空生成讨伐阶段或连锁总点数。
Renderer 删除 luckyCountList 后才传给 HTML；页面不请求或重新解释原始业务字段。
启动调用 `parent.unityProxy.send("load", {}, callback)`；返回调用原 proxy.close，由它触发 onEnd 和移除 frame。
页面 ES5、无外链、无 fetch、无直接业务写请求；CSP 禁止外部资源。所有用户名与本地化字符串均作为文本插入，
不使用 innerHTML / eval；包含 `<img onerror>`、`<script>` 的名字只显示为文字。

## 复现与离线验证

使用已有离线分析 Python（本次 UnityPy 1.10.18 / Pillow）；不改服务端运行依赖。
所有输出均应指定为**不存在的新目录**，禁止指向运行端或源输入目录。
下面的占位符通过本机私有配置解析，不把机器路径 / 连接资料提交到仓库。

```powershell
# 提取两版 IL；PC 缺 UnityEngine 时 Fallback 指向既有的 Unity 引用程序集目录。
powershell -ExecutionPolicy Bypass -File tools/dump_gigantic_scene_layout.ps1 -Managed <ps3-managed> -Fallback <unity-reference> -Cecil <Mono.Cecil.net40.dll> -Out <new-ps3-layout.json>
powershell -ExecutionPolicy Bypass -File tools/dump_gigantic_scene_layout.ps1 -Managed <pc-managed> -Fallback <unity-reference> -Cecil <Mono.Cecil.net40.dll> -Out <new-pc-layout.json>

python tools/port_ps3_gigantic_scene.py build --ps3-scene-dir <ps3-scene-dir> --ps3-layout <ps3-layout.json> --pc-layout <pc-layout.json> --pc-quest <existing-pc-quest> --pc-global <original-pc-global> --pc-app <original-2014-pc-app> --pc-builtins <webplayer-unity_web_old> --out <new-scene-output>
python tools/port_ps3_gigantic_scene.py verify --scene <scene-output/16edff41b47bcfe014071d5fe97f335f.unity3d> --manifest <scene-output/manifest.json> --pc-global <original-pc-global> --pc-app <original-2014-pc-app> --pc-builtins <webplayer-unity_web_old> --source <ps3-scene-dir/16edff41b47bcfe014071d5fe97f335f.unity3d>

python tools/build_gigantic_scene_media.py build --ps3-art <ps3-scene-dir/fb01ce789263f841e681f582cb313dff.unity3d> --pc-template <existing-pr157-vsBattleAssets> --pc-global <original-pc-global> --font <local-chinese-font> --out <new-media-output>
python tools/build_gigantic_scene_media.py verify --directory <media-output>

# 不带私有路径时跑合成 / 静态门禁；具名真实产物验证显式 opt-in。
$env:ONI_GIGANTIC_ASSET_SPEC = '<private-spec.json>'
python -m unittest tests.test_gigantic_scene_assets -v
```

private-spec.json 包含 `scene_dir`、`media_dir`、`ps3_scene_dir`、`pc_global`、`pc_app`、`pc_builtins` 六个显式路径。
本项共 11 个专属用例，覆盖真实四包 / 场景、源通道错误注入、PC TypeTree / Shader / PPtr、
禁止 PS3 结果脚本、输出隔离、供体哈希及 Renderer 字段 / load-close / XSS / 空数据。
另在 Orca 浏览器以 772×700 视口检查结果页，并查看解码后的实际兼容纹理；这不是原 WebPlayer 客户端验收。

## 评审合并后的安装 / 回退

1. 由 owner 审阅并合并 PR；在离线目录按上述命令构建 / 校验，保留两个 manifest 与全部 SHA256。
2. 在既有本地测试端备份五个精确目标及 HTML 的已有文件，记录缺失项；不要备份或覆盖其他玩法包。
3. 只将场景放到 `<asset-root>/bundles/scene/16edff41b47bcfe014071d5fe97f335f.unity3d`，四个媒体包按表中子目录放到 `<asset-root>/bundles/`。
   HTML 安装到 `<asset-root>/web/client/giganticRaidBossResult/giganticRaidBossResult.html`。既有 AssetPathConverter / 静态服务解析这些原请求名，无需修改业务路由。
4. 保持 raidBossAssets / vsBattleAssets / BGM 原文件；在同一既有 PC 会话按批验菜单控件、两只首领背景 / 招牌及结果页打开 / 返回。
   同时记录 GPU 实际画面、文字位置和缺资源日志；离线验证不宣称模型恢复或玩法结算已完成。
5. 回退只恢复该五包与 HTML 的备份，原本缺失的目标则删除本次安装文件；不触及存档、数据库、业务服务或其他资源。

仍待验证：原 PC 真实渲染与菜单覆盖位置、战斗背景深度 / 镜头范围、结果页在原 Qt/WebPlayer 中的显示。
本项没有写入既有本地运行目录，也没有操作云端。原报告中的“两套巨恶真模型缺失”和 mm_16/mm_17 替补结论不变；
新增分歧仅是 `_03` 不具备完整背景分辨率，及菜单 `_01` 的消费类型必须为 Texture2D。
