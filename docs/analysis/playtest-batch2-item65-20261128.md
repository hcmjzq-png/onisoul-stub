# Item 65 新号实机第二批

2026-11-29 更新：[Item 69](bulk-produce-split-20261129.md) 已从现行构建撤回全局田地批量补丁。下方「田地批量」与构建摘要记录 Item 65 当时状态。

本轮交付客户端补丁和 28 个 PC 资源包。补丁以实机使用的 Tier 3 与 Item 52 主包为基线，内政批量生产和每日任务沿用已有服务端接口。游戏内画面、输入和音频仍待批次回归。

| 项目 | 修复 | 验证范围 |
| --- | --- | --- |
| 任务栏 | 审查 `politicMission` 可启用行引用的 26 个独立图标。6 个已存在，20 个缺包使用同类原版 64×64 像素原尺寸底板，保留任务列表过滤和编号图层 | UnityPy 校验导出名、画布、RGBA 像素与 PC 读回。下表列出逐包来源 |
| 对白、语音和背景 | `vse014_2_010201` 重封原版 PS3 的 104 条原声及原表使用的 1 条静音。`Script.StanderdLibrary.waitLoad` 忽略可选 `navigatorVoice` 网络等待，使用实机 Tier 3 的 404 空回调与负缓存 | 原 PS3 对象 SHA 与既有离线转换报告逐条对应，Ogg 字节和路径绑定读回。`pbg_0012_05` 至 `_08` 恢复原图，`_09` 至 `_12` 待补图 |
| 恶鬼好友救援 | `raidBoss` 缺 `UICamera` 时绑定原场景 `MainCamera`，输入面板保留碰撞体，独立 `WindowMaskColor` 使用原包黑色及约 0.549 透明度。原有模态缩放和关闭流程保留 | 客户端编译和 JIT 通过。720p、1080p 的视觉与交互待实机。两件奖励图和物语立绘已恢复，两项恶鬼素材待补图 |
| 每日任务 | 兼容窗使用简体中文和 Windows 中文字体，显示四目标、点数、北京时间日界线、四档奖励、两项药品兑换及状态反馈 | `dailymission` 参数及读回路径沿用现有接口。中文文本和方法编译通过，字形实机渲染待验 |
| 物语文字速度 | 新 `EffectiveText` 初始化为原版 `Normal` 的 33.2 ms/字，子脚本借用 `Layouter` 时设为 `Normal` 并在返回时还原父脚本档位 | `MessageSlow` 等脚本指令、翻页及点击 `flush` 沿用原方法。实际首末字耗时待测 |
| 田地批量 | 批量入口用 `getProductsByBuilding` 查询首块合规田地。只有可用列表含 `product060_001_01_01_1_1` 且本地原表确认 900 秒时才纳入田地；教学中仍可按原入口单独开工和收获。沿用同一配方进行预检、发包和 HUD 扣费 | `submitBulkProduceTasks` 定向回归覆盖教学首次、未收获、已收获、普通混合批量、归属、耐久、余额、PP、重放和原子回滚。田地原表仍为 `manual` |

## 补包来源

| 类型 | 请求资源 | 输入 |
| --- | --- | --- |
| `compat_generated` | `mission_000003`、`000004`、`000005`、`000006`、`000007`、`000022`、`000028`、`000030`、`000031`、`000032`、`000033`、`000034`、`000035`、`000036`、`000037`、`000038` | 原版 PC `mission_000029` 建筑类图标 |
| `compat_generated` | `mission_000015`、`000019`、`000025` | 原版 PC `mission_000002` 主城任务图标 |
| `compat_generated` | `mission_000017` | 原版 PC `mission_000020` 物语图标 |
| 原图重封 | `item11_0001501`、`item04_0200081` | 原版 PC 美术归档，各自的 `_01` 和 `_91` TGA |
| 原图重封 | `cch1_00445_01_3_01` | 原版 PC Qt 缓存，同角色、同阶、同版式 `chara1_00445_01_3_01` Texture2D |
| 原图重封 | `pbg_0012_05`、`pbg_0012_06`、`pbg_0012_07`、`pbg_0012_08` | 原版 PC 美术归档对应四张 2048×1024 TGA |
| 原声重封 | `vse014_2_010201` | PS3 原组包及原版静音包，复用已有单条 PC 转换后的 Ogg 字节与探针记录 |

待补图有 `cch2_00298_01_3_01`、`item02_0000298`（`_01` 和 `_91`）及 `pbg_0012_09` 至 `_12`。按实机日志将八个早段 `pbg` 404 解码为 `pbg_0012_05` 至 `_12`。对原件的查找覆盖了 PS3 解包、归档 PC 缓存、原版安装资源与按名称归档的原画。两个未解压归档仅登记了文件。原图包只有 Texture2D 与 AssetBundle 对象，原声包只有 AudioClip 与 AssetBundle 对象。

## 离线构建和回退

主包输入 SHA-256 为 `cc01478d18dcfda5976146af876bbf13723d3acefb7e9a796baf6abf9a22d708`。交付 SHA-256 为 `529d833cbcb05bdbd5f85a529768094ad5ec4fca464706c7043ee0fae3292ff2`，体积 4,065,819 字节。仅主程序集目录项变更，另外 24 项逐字节相同；Cecil 核对 26,915 个原方法保持一致，15 个方法按注入清单变更。结构检查解码 25,445 个方法体，原 x86 WebPlayer Mono 针对变更和新增代码 JIT 44 个方法。素材共 5,192,757 字节，逐包内容与 PC 路由由离线 verify 核对。

```powershell
python tools/build_playtest_batch2_client.py build --app '<active-local-app>' --base-sha256 cc01478d18dcfda5976146af876bbf13723d3acefb7e9a796baf6abf9a22d708 --cecil '<cecil-net40>' --references '<managed-ref-root>' --csc '<framework-csc.exe>' --mono '<webplayer-mono.dll>' --output '<new-offline-client-output>'
python tools/build_playtest_batch2_client.py verify --output '<offline-client-output>'
python tools/build_playtest_batch2_assets.py audit --tables '<table-root>' --original-root '<original-pc-cache>' --original-root '<unpacked-ps3-root>' --original-root '<original-art-root>' --output '<new-offline-audit.json>'
python tools/build_playtest_batch2_assets.py build --tables '<table-root>' --bundles '<unpatched-pc-bundle-root>' --ps3 '<ps3-assets-root>' --audit '<offline-audit.json>' --output '<new-offline-asset-output>'
python tools/build_playtest_batch2_assets.py verify --output '<offline-asset-output>'
```

本地回退只需保留生效的原 `app.unity3d`（4,066,073 字节）、剧情资源清单（约 304 KB）及网页客户端的短版本标记。用清单按相对路径撤除 28 个新增包，保留既有包和存档。
