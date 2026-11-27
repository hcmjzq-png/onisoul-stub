# 抽卡修复包 C：首张后处理与技能牌离线交付

**来源勘误（501包定稿）**：本文旧3条original_preserved是早期本地测试占位，c7d5b600也为AI占位；全库0个真原版skillplate。最新[501包志莽行书定稿](gacha-skillplates-v2-20261127.md)统一替换，本文保留PR#150历史场景/字节证据。

日期：2026-11-27。基线：`5f9e5eb`。范围：S06.5 抽卡演出、S12.2/3 魂签媒体。
仅生成离线交付；没有安装资源、修改运行目录、存档、数据库、云端或客户端缓存。
原 PC 客户端待合并后批次回归，离线校验不能代替实际 D3D9 画面验收。

## 首张模糊：修复与证据

原 PS3 `onikujiAssets`：`4e70b111df605cff46bdd3d6f775c150.unity3d`，
SHA256 `ff84e64026aa4356467a12f984ffddc89dad3625841b2e9faef6dc34f7a56942`。
旧转换器把四个后处理 Shader 都替成 `Sprite Vertex Colored, Fast`，丢失淡出、
柔光合成与历史帧累积语义。此次提升各 Shader 原包第二个通用固定管线 SubShader，
删除 PS3 专用第一段及 Downsample 中空的 `Program "vp" {}` 占位，保留原 Properties、
Shader 内部名称、对象名称、纹理组合器、混合、深度、雾和颜色写入状态。
这些是 Unity 3.5 ShaderLab 固定管线语句，可由 PC D3D9 使用，不包含需要移植的 RSX 微码。

| 对象 | 名称 | Pass / SetTexture 数 | 自动核查的关键语义（来源 bundle） |
| --- | --- | --- | --- |
| 472 | GlowCompose | 1 / 1 | `Hidden/GlowCompose`、`_Color`、`Blend One One`、`constant * texture double` |
| 473 | GlowEffectDownsample | 1 / 6 | `Hidden/Glow Downsample`、四个 0.25 加权采样、`_Color` 乘法、alpha 偏置与亮度组合 |
| 474 | MotionBlur | 2 / 2 | `Hidden/MotionBlur`、`_AccumOrig=0.65`、RGB SrcAlpha 混合和独立 Alpha 写入 |
| 475 | GlowConeTap | 1 / 4 | `Hidden/GlowConeTap`、`_Color`、四纹理阶段加权累加 |

没有跳过首张、关闭组件、改画质或缩短动画。组件 3885 MotionBlur、3911 GlowEffect
均保留 `m_Enabled=1`；除值反读外，还独立检查实际输出的原生 TypeTree 标签及 flags。
87 张 Texture2D 的尺寸、方向与 RGBA 像素 SHA256 逐张等于 PS3 原图；
914 个 Transform、14 个 AnimationClip、6 个 Camera 的字段全部保持原值。

**PC TypeTree 约束（复评补正）**：旧逻辑只给菜单合成 schema 传 `pc=True`，
导致 GlowEffect.glowTint 与 OnikujiResultPrizeObj.rareColor_ 的标签仍是 `Color`、flags=0。
值能自洽反读不能证明 PC 运行时会接受该标签。现在所有合成的**目标** schema 一律使用
`pc=True`，在魂签转换器内补充 `Rect→Rectf`，不改共享战斗转换器；源 PS3 读取保持原规则。

独立扫描交付场景全部 **247 个 MonoBehaviour** 的每个 TypeTree 节点，
`Color/Vector2/Vector3/Rect` 合计 **0**；原生节点计数：`ColorRGBA=114`、
`Vector2f=221`、`Vector3f=71`、`Rectf=25`。114 个 ColorRGBA 均为 16 B，
`m_MetaFlag=0x200800`、`m_TypeFlags=0`、version=1，与既有 112 个 PC ColorRGBA 一致。
该检查直接读输出 TypeTree，不调用 `converter.managed()`。

另从原 PS3 MonoBehaviour 头及已知前置字段布局直接解码大端 float32，候选用自身
TypeTree 反读，两者逐分量精确相等；不通过生成 schema 取得原值：

| 对象 / 字段 | 原 PS3 与交付反读均为（RGBA，float32） |
| --- | --- |
| 3911 GlowEffect.glowTint | `(0.09000000357627869, 0.09000000357627869, 0.09000000357627869, 0.0)` |
| 4007 OnikujiResultPrizeObj.rareColor_ | `(1.0, 0.5607843399047852, 0.2078431397676468, 1.0)` |

顺带实证：83 个 ParticleSystem 中共 214 个非对称 `ColorRGBA.rgba` 被旧通用整数
换端序反转。现在仅在魂签 ParticleSystem 树中把 packed 四字节保留原 RGBA 顺序，
不改浮点颜色、渐变时间、曲线、随机种子及开关。83 个粒子树对照原包只允许此项转换。

交付场景已原位重建，大小 **5,852,884 B**，SHA256：
`339a71301a2433bb180fce0fd221899b4eca51d075219ffef89969fe8035c410`。
旧离线场景以原 SHA 为文件名保存在 `history/`，不参与安装。
四段 Shader 脚本 SHA256、87 张逐像素 SHA、247 个 MonoBehaviour 标签扫描、
两处原表颜色和组件原始数据摘要完整保存在交付 manifest。

## 技能牌 404：原表与兼容生成

真实 `skillRefreshG2/G4/G6` 共 593 行，去重后 **494 个技能**，全部关联 `skill` 的
真实 `images` 和 `skillMessage/message/tw` 的中文／原表技能名（来源 bundle）。
`SkillTableAccessor.getAssetName` 将 images 转小写，再由 AssetPathConverter 按 UTF-16LE
MD5 请求；`getImages` 保留原 images 大小写，拼 `_S` 或 `_L`。
`onikujiParam.cs:80-106` 请求 Small，不按 learning 门槛过滤演出牌。

读取既有 PC skillplate 结构：AssetBundle + 两张 Texture2D，无外链、无脚本，Unity 3.5、
platform 7、小端。S=256×64，L=512×128；容器键小写，对象名分别为精确的 `<images>_S/L`，
preload 表和对象引用一一对应。生成包沿用此原生 metadata 和纹理设置，使用 RGBA32，关闭 mipmap。

- **历史3个占位包按存在性跳过（当时错误标成原包，现已纠正）**：`skill1_02004_01`、`skill1_04053_01`、`skill1_09287_01`。
- **491 个缺包**标记 `source=compat_generated`。文字、圆角暗底、细金边和透明外缘为本服兼容字图，原版配色／字体外观**待验证**。
- S/L 各按原生尺寸直接栅格化，绝不从小图拉伸；S 字号 23–36 px，自动缩字但不裁剪原名，逐字符拒绝缺字/tofu。
- 用原生尺寸长名样张检查字形与边距；完整包反读后的像素 SHA 必须等于实际绘制结果，透明、纯色或错尺寸立即失败。
- 当日既有本地 capture 中 **36 个不同 skillplate URL、180 次 404** 均命中交付集合；manifest 留存去重 hash 和请求次数，不包含请求凭据／存档。
- 没有改武将技能、重抽技能或改 learning 门槛。

技能牌合计 5,593,330 B，场景与技能牌共 **495 个 UnityWeb 包**。二进制、字体、原表、日志、
预览图均只在离线目录，不提交 git；仓库仅含工具、文本测试夹具及验收记录。

## 统一 manifest 与回退规范

`gacha-fix-manifest.json` 的 `schema_version=1`，`mounted=false`、`client_verified=false`。

| 字段 | 必备内容 |
| --- | --- |
| `table_proofs` / `font_sha256` | 五张实际原表及生成字体 SHA256 |
| `skillplates[]` | 原技能 id、images、name、G2/4/6 来源、字段来源、规范相对路径、bytes、sha256、source、install |
| `validation.objects` | 两个原生对象名、尺寸、有效 alpha 像素数、反读像素 SHA256 |
| `rendering` | 仅生成包：原表文字、字号、bbox、缺字检查与绘制像素摘要 |
| `failed_request_hashes` / `failed_request_count` | 36 个去重失败路径 hash 与 180 次请求证据 |
| `scene` | 规范路径、交付 SHA、安装前场景 SHA、source、install、完整原包对照校验 |
| `scene.validation` | 四 Shader、87 纹理、83 粒子树、相机/Transform/动画与组件启用证明；managed_types 全量原生标签/flags 扫描、color_fields 两处 PS3 原值对照 |

安装工具先全量反读交付，再核查所有目标条件：新技能牌必须不存在，场景必须匹配
`previous_sha256`。安装收据必须写到交付与目标之外的新目录。先备份旧场景、持久化意图，
再同盘原子发布文件；不覆盖已有原版技能牌。回退先对所有已安装文件和场景备份验 SHA，
如有后续编辑则拒绝覆盖；正常情况删掉本批新技能牌并原子恢复旧场景，重复回退无副作用。
缺失 scene 清单或场景文件会明确抛出 ValueError；已有新技能牌的拒绝覆盖分支也有独立测试。

以下命令由后续获准安装的操作者执行；本次没有执行 install。变量必须显式指向实际目录，
`ONI_PC_ASSET_ROOT` 为含 bundles 的 PC 资源根；`ONI_GACHA_RECEIPT` 是新外部目录中的 receipt.json。

```powershell
python -m tools.manage_gacha_delivery install --delivery $env:ONI_GACHA_DELIVERY_DIR --target $env:ONI_PC_ASSET_ROOT --receipt $env:ONI_GACHA_RECEIPT
python -m tools.manage_gacha_delivery rollback --receipt $env:ONI_GACHA_RECEIPT
```

## 可复现构建与检查

所有输入均由参数显式传入，无固定盘符默认值；输出必须位于仓库及只读输入之外的新空目录。
可选分析依赖见 `requirements-media.txt`。生成技能牌前设置下列输入，保留同一个 out 给场景构建。
修订既有离线交付时，仅场景命令额外传 `--rebuild-scene`：先核对既有文件匹配 manifest SHA，
完整校验新候选后保留旧包到 history，再替换场景及其 proof；494 个技能牌不变。

```powershell
python -m tools.build_gacha_skillplates --tables $env:ONI_TABLES --existing $env:ONI_EXISTING_SKILLPLATES --template $env:ONI_PLATE_TEMPLATE --font $env:ONI_CJK_FONT --failed-log $env:ONI_CAPTURE_LOG --out $env:ONI_GACHA_DELIVERY_DIR
python -m tools.verify_gacha_scene --ps3-scene-dir $env:ONI_PS3_SCENES --ps3-layout $env:ONI_PS3_LAYOUT --pc-layout $env:ONI_PC_LAYOUT --pc-quest $env:ONI_PC_QUEST --pc-global $env:ONI_PC_GLOBAL --pc-app $env:ONI_PC_APP --previous-scene $env:ONI_PREVIOUS_LOTTERY_SCENE --out $env:ONI_GACHA_DELIVERY_DIR
python -m tools.build_gacha_skillplates --verify $env:ONI_GACHA_DELIVERY_DIR
python -m tools.verify_gacha_scene --verify $env:ONI_GACHA_DELIVERY_DIR
python -m unittest tests.test_gacha_wave1_c -v
```

不设 `ONI_GACHA_DELIVERY_DIR` 时，真实全量离线目录测试优雅 skipTest；纯逻辑测试不依赖盘符。
设置后断言 494/491/3、36 个失败 URL、4 Shader、87 纹理、247 个 MonoBehaviour、
0 个非原生标签及两处原颜色的完整反读摘要。
测试覆盖 UTF-16LE hash、原表去重、Shader 引号/括号、Blend/Alpha/采样回归、packed RGBA、
大小牌结构与 preload、透明图、路径越界、安装及变更保护回退，新增覆盖已存在新牌拒绝覆盖、
缺 scene 明确异常、非菜单目标 schema 的 PC 标签、全量标签/flags 拒绝以及原色被归零的独立回归。

最终检查结果记录在 [本批子项验收](../project-status/gacha-wave1-c-20261127.md)。
交付后下一项是由协调者批准合并后安装本批资源，复用既有本地测试端批次观察首张长演出、
后续短演出及三技能小牌；没有新增业务接口，没有服务端协议分歧。
