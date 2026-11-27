# Item #43：Capcom 原厂巨恶图集、原生战斗背景和三枚奖励图标（v3）

基线 `71c85677`（含 #162、#165），原位更新 PR #168。本记录对应 S10.1、S10.2、S12.3、S12.4 的离线资源交付；代码待 owner 合并，资源未安装、客户端待批次回归、云端未部署。v3 全面使用主人提供的 Capcom 2014 真原厂渲染图，替换之前的 AI 风格图；GO63 修复、零本地 Shader 方案 A、安全退路和三枚奖励图标保留。为避免与并行后端任务冲突，本批验收记录独立维护，不改共享系统台账或 API 文档。

## 现象、依据与结果

| 项目 | 根因／原版依据 | 本批结果 |
| --- | --- | --- |
| 菜单向右下偏移、顶部名牌采到背景 | `bg` 中心 `(+384,-152)`，实际需要 2048×1024；名牌共享材质裁 `x=0..1280,y=728..856` | 001/002 均重建 2048×1024 RGBA32 图集，背景 1280×720 不透明、8px 透明隔离带、独立透明书法名牌、其余 RGBA 全零；完整图集仅翻转一次写入 Texture2D |
| 连锁领主名缺失、倒计时协程未启动 | `giganticRaidBossInfo.setUp()` 先访问 `renderer.material.color`；#162 清掉材质会提前抛 NRE | 保留原包 GO63 的字体 `(3,10102)`、材质 `(3,10100)`、启用 renderer 和 PreloadData；实际外链 FileID3 指向 `library/unity default resources` |
| 动态战斗背景卸载安全 | 原生背景使用引擎常驻 Shader；旧生成 Shader、共享 preload、手拼朝向均有嫌疑 | 默认 `native_plane`：0 本地 Shader、外链内置 `(1,7)`，逐字节拷贝 `vsBattleAssets` Mesh70 `Plane001`，复用 Transform4684 的全部局部变换，只改 owner/father 引用；关闭投射／接收阴影 |
| 退路 | #165 空根已实机验证过，不能丢失 | `--backdrop-mode empty_root --only battle` 生成两枚空根包，无 Mesh、Material、Renderer、Shader；名牌／Result 对象字节与 native_plane 相同，三导出预载闭包隔离 |
| 三枚道具 404 | 已只读核对 Unity 日志及 item 表 iconName | 输出请求名无 `_01` 的三个 hash 包，保留原版包内 `_01`／`_91` 等纹理对象名；15 个纹理全部逐像素回读一致 |

原版依据来自只读报告 `gigantic-raidboss-2014-audit-20261127.md`、主人提供的原厂渲染与实机截图、原包及日志。001 使用 `大玄武教経_特写_1920x1080.jpg`，对照 `大玄武教経_讨伐界面_1280x720.jpg`；002 使用 `大菩仁_本体原画_640x456.jpg`；战斗构图对照 `ギルデンスタン_战斗界面.jpg`。未画新巨兽、未新增客户端脚本、未改服务端或本地运行目录。

## 美术和命名分歧

- 原表 `monsterMessage` 实际外层键为 `message`，名称仍为 **大玄武教经**、**大菩仁**。主人本轮明确指定视觉名牌 **大玄武教經**，因此仅美术展示转换为繁体「經」，不改原表。已对比 Windows 本机方正魏碑、方正隶二、楷体及仓库字体定位工具，选用 `方正魏碑_GBK.ttf`（`FZWeiBei-S03 Regular`）；全部所需字形（含「經」）由该字体直接提供，无缺字或回退。字芯高 92px，纯白、约 6px 圆润黑描边、3px 柔影；字体及原画外置，不提交二进制。
- 001 菜单按原始 1920×1080 的 0.84 倍、置于 `(-245,0)` 全屏放大构图，面部参照点约 `(662,332)`；不再将画面缩进小矩形或补模糊边。002 原白底以颜色距离与反白混合 matting 去背景，保留半透明红光，细化不透明内部与边缘，避免白色肢体间隙被错误填满；Lanczos 放大并适度锐化，置于 `(180,65)`，主体 alpha 边界 `[262,144,962,632]`，右侧外沿不越过战况栏 x964。
- 菜单和战斗分别构图，共用纯黑与可复现的低频暗绯血雾背景，不绘制静态火焰；实际火焰留给原版粒子。战斗 001 面部约 `(923,284)`、002 面部约 `(861,347)`，给左侧我军立绘留出空间；002 战斗完整主体边界约 `[556,141,1231,612]`。四张预览只输出背景及菜单实际名牌，无 UI 模拟文字、黑框、黄线或标尺。
- 引擎内置 Shader 的资源对象名为 **Normal-Diffuse**，ShaderLab 名为 **Diffuse**，pid7；pid30 对象名为 Alpha-Diffuse，ShaderLab 名为 Transparent/Diffuse。战斗使用不透明背景，选择原生背景同款 pid7。原生相机朝 -Z，Plane001 局部 -Y 法线经原变换朝世界 +Z，UV 映射屏幕左 u=0、屏幕顶 v=1，无水平镜像。
- `unity_web_old` 提供 pid7/30，`unity default resources` 另提供 Arial/Font Material/Font Shader（10102/10100/10101）。它们都属于引擎内置资源地址空间，场景校验同时读取两份文件，避免再次漏判字体。
- 银矿山的真原版建筑包实际上包含 **4 顶点图像平面**，不是需要离线重建的复杂 3D 模型。工具沿 Mesh→Renderer→Material→Texture 读取真实 UV，从 building00001 的 2048×2048 图集裁 `[196,662,388,854]`，再缩至图标尺寸；保留原版 `item04_*_91` 金框，替换内部图像。建筑等级变体使用同一已证实银矿山外观，属于兼容补图，不冒充缺失原版图纸像素。
- 黑魂以原版紫魂像素变色，保留形状、alpha、幽光和 `_91` 金框，明确标 `compat_recolor_original_purple_soul`；铜钥匙 `_01` 直接无损封装原版 64×64 PNG。二者来源不同，不笼统称三枚均为原图恢复。

| 逻辑请求 | 文件 hash（UTF-16LE MD5） | 包内纹理 |
| --- | --- | --- |
| `giganticRaidBoss_00001` | `3ba7a94e58f282bd3b5161d3cad1d07b` | `giganticRaidBoss_00001_01` |
| `giganticRaidBoss_00002` | `b6f6acc32586487c954f38b62b31ca76` | `giganticRaidBoss_00002_01` |
| `eff_GiganticRaidBoss_001_01` | `bf73136252cddb77ce36254babe71955` | GameObject + `MONSTER_MSG_NAME_2_00001_01` + 原名 Result 纹理 |
| `eff_GiganticRaidBoss_002_01` | `341c53b47ac6e0eceb33fb8ccb1c1d2d` | GameObject + `MONSTER_MSG_NAME_2_00002_01` + 原名 Result 纹理 |
| `item04_0200674` | `f2c5f3797cab7db4d0c2d3828027fcee` | `_01.._10`、`_91` 共 11 个 |
| `item07_0080001` | `738565de306bfe182e5021374c211634` | `_01`、`_91` |
| `item11_0001601` | `11f0354b4bd5c7271806eb1d1010d699` | `_01`、`_91` |

钥匙带 `_01` 的 hash `72a60d730ef8c97ff104557c4dcd57ea` 是纹理名对应的另一文件名，不是本次实测下载 URL；不生成无证据的别名包。黑魂沿用紫／赤／青魂同系列约定：文件名不带 `_01`，包内纹理仍带变体后缀。

## 离线复现

仅依赖既有可选离线工具 UnityPy 1.10.18、Pillow；不需要游戏、服务、数据库、容器。所有构建输出目录必须新建、与输入分离，工具拒绝向本地运行根写入。原图、字体与大包不入 Git；传入显式本机路径即可复现。旧 `build_gigantic_scene_media.py` 保留历史 #162/#165 工具和测试兼容入口，本批请使用以下 v3 构建入口。

```powershell
python tools/port_ps3_gigantic_scene.py build --ps3-scene-dir <ps3-scene-dir> --ps3-layout <ps3-layout.json> --pc-layout <pc-layout.json> --pc-quest <pc-quest> --pc-global <pc-global> --pc-app <original-pc-app> --pc-builtins <unity_web_old> --pc-default-resources <unity-default-resources> --out <new-scene-review>

python tools/build_gigantic_compat_media.py build --ps3-art <fb01ce78-original> --pc-template <pc-vsBattleAssets> --pc-global <pc-global> --pc-builtins <unity_web_old> --painting-001 <original-001-1920x1080.jpg> --painting-002 <original-002-640x456.jpg> --monster-message <monsterMessage.json> --title-font <installed-WeiBei.ttf> --out <new-media-review>

# 预先生成安全退路，保持同样输入；只生成两枚 battle 包。
python tools/build_gigantic_compat_media.py build --ps3-art <fb01ce78-original> --pc-template <pc-vsBattleAssets> --pc-global <pc-global> --pc-builtins <unity_web_old> --painting-001 <original-001-1920x1080.jpg> --painting-002 <original-002-640x456.jpg> --monster-message <monsterMessage.json> --title-font <installed-WeiBei.ttf> --backdrop-mode empty_root --only battle --out <new-empty-root-review>

python tools/build_gigantic_reward_icons.py build --bundles <existing-pc-bundles> --tables <existing-tables> --key-png <original-item07_0080001_01.png> --failed-log <player-log-1> --failed-log <player-log-2> --out <new-item-review>

python tools/verify_gigantic_visual_upgrade.py --spec <private-spec.json> --out <new-offline-audit.json>
$env:ONI_GIGANTIC_VISUAL_SPEC='<private-spec.json>'
python -m unittest tests.test_gigantic_visual_upgrade -v
python -m unittest tests.test_gigantic_scene_assets.OfflineUnitTests -v
```

私有 spec 仅含路径：`scene_dir`、`media_dir`、`empty_dir`、`icons_dir`、`ps3_scene_dir`、`pc_global`、`pc_app`、`pc_builtins`、`pc_default_resources`、`pc_template`、`painting_001`、`painting_002`、`title_font`、`monster_message`、`key_png`、`bundles`、`audit_report`。`audit_report` 指向独立校验命令的输出。`--title-font` 直接使用已安装字体并记录 family、SHA256，逐字核对所需繁体字形；字体文件不随产物重新分发。

产物包括：菜单原始图集 `menu-atlas-001/002.png`、四张纯净预览 `clean-menu-001.png`、`clean-menu-002.png`、`clean-battle-001.png`、`clean-battle-002.png`，以及保留的三枚道具 `_01` PNG／`_91` 金框预览、各构建 manifest、独立 `offline-audit.json`。菜单名牌按世界坐标 `(0,269)` 换算到屏幕 y27..155 叠加；独立校验逐像素确认四张预览与包内纹理一致，不含额外 UI 绘制。它们是离线原画合成，不冒充游戏实机截图。

## 本批验收

- 场景：373 个对象、47 个 Mesh、62 个 GameObject、78 个 MonoBehaviour、916 个 PPtr；GO63 字体／材质引用闭合且启用；源网格浮点、Color32、纹理对照通过。
- 菜单：各 2 对象；两张均 2048×1024、RGBA32、无 mipmap，`m_CompleteImageSize=8388608`；Alpha、透明区域、字形槽位、单次翻转和对象名通过。方正魏碑字芯高 92px，实际 alpha 边界分别为 `[403,3,877,121]`、`[478,3,801,121]`（名牌局部坐标）。
- 战斗：各 10 对象，0 本地 Shader、0 悬空引用，Mesh 原字节和局部 Transform 与真 donor 一致；名牌与 Result 各自闭包只有自身，eff 闭包包含 Mesh／Material／Texture 和引擎外链 Shader。安全退路各 5 对象，0 渲染对象。
- 道具：3 包、15 纹理，真实日志 URL／表内 iconName／包内对象名匹配，原 PC TypeTree 与 metadata 保留；钥匙 `_01` 与源截图字节级像素一致。
- 专属测试 21 项及已有离线回归 11 项，共 **32 项通过，0 失败、0 错误**。包括反白混合去白边、封闭白色间隙保持透明、黑底像素恢复、无 UI 装饰预览、可复现血雾、繁体展示策略、真素材与战斗偏右构图，以及重新计算 hash 后仍拒绝空材质、错误 Shader、共享 preload、镜像 Mesh 的负例。
- 已肉眼检查四张纯净预览；002 白边和错误填白的肢体间隙已消除。v3 重新构建的 GO63 场景与上一版完全相同，三枚道具包 SHA256 保持不变；只替换巨恶菜单／战斗视觉及同步名牌。真实火焰叠加、连锁倒计时、首次加载／退出 vsBattle 和内存卸载需 owner 合并后在既有本地测试端单变量验收，不能用 UnityPy 通过宣称已解决原生崩溃。

回退单位为独立 Git 提交，以及离线预先生成的两个 `empty_root` 背景包；本 PR 没有安装、重启、改数据库、推 main 或自行合并的步骤。下个动作是 owner 审稿并安排单变量实机验证，不是继续修改并行后端接口。
