# Item #43：巨恶图集、原生战斗背景和三枚奖励图标

基线 `71c85677`（含 #162、#165）。本记录对应 S10.1、S10.2、S12.3、S12.4 的离线资源交付；代码待 owner 合并，资源未安装、客户端待批次回归、云端未部署。为避免与并行后端任务冲突，本批验收记录独立维护，不改共享系统台账或 API 文档。

## 现象、依据与结果

| 项目 | 根因／原版依据 | 本批结果 |
| --- | --- | --- |
| 菜单向右下偏移、顶部名牌采到背景 | `bg` 中心 `(+384,-152)`，实际需要 2048×1024；名牌共享材质裁 `x=0..1280,y=728..856` | 001/002 均重建 2048×1024 RGBA32 图集，背景 1280×720 不透明、8px 透明隔离带、独立透明书法名牌、其余 RGBA 全零；完整图集仅翻转一次写入 Texture2D |
| 连锁领主名缺失、倒计时协程未启动 | `giganticRaidBossInfo.setUp()` 先访问 `renderer.material.color`；#162 清掉材质会提前抛 NRE | 保留原包 GO63 的字体 `(3,10102)`、材质 `(3,10100)`、启用 renderer 和 PreloadData；实际外链 FileID3 指向 `library/unity default resources` |
| 动态战斗背景卸载安全 | 原生背景使用引擎常驻 Shader；旧生成 Shader、共享 preload、手拼朝向均有嫌疑 | 默认 `native_plane`：0 本地 Shader、外链内置 `(1,7)`，逐字节拷贝 `vsBattleAssets` Mesh70 `Plane001`，复用 Transform4684 的全部局部变换，只改 owner/father 引用；关闭投射／接收阴影 |
| 退路 | #165 空根已实机验证过，不能丢失 | `--backdrop-mode empty_root --only battle` 生成两枚空根包，无 Mesh、Material、Renderer、Shader；名牌／Result 对象字节与 native_plane 相同，三导出预载闭包隔离 |
| 三枚道具 404 | 已只读核对 Unity 日志及 item 表 iconName | 输出请求名无 `_01` 的三个 hash 包，保留原版包内 `_01`／`_91` 等纹理对象名；15 个纹理全部逐像素回读一致 |

原版依据来自只读报告 `gigantic-raidboss-2014-audit-20261127.md`、主人定稿两张巨兽原画、2014 台服截图、原包及日志。未画新巨兽、未新增客户端脚本、未改服务端或本地运行目录。

## 美术和命名分歧

- 原表 `monsterMessage` 实际外层键为 `message`，名称为 **大玄武教经**、**大菩仁**。按原表保留简体「经」，没有擅自改成「經」。字形使用 #158 同一套已校验 SHA256 的 `ZhiMangXing-Regular.ttf`，逐字检查覆盖，纯白字芯、约 6px 黑描边和柔黑影；字体及原画外置，不提交二进制。
- 001 原画完整缩放至宽 900px、置于 `(198,60)`；002 完整缩放至宽 840px、置于 `(194,88)`，收回右螯。外侧由同一原画的暗化模糊风暴天空延展，顶部及底部平滑压暗。背景区域没有文字、水印、占位框。预览参考线及 UI 模拟只写 PNG，不进入图集。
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

仅依赖既有可选离线工具 UnityPy 1.10.18、Pillow；不需要游戏、服务、数据库、容器。所有输出目录必须新建、与输入分离，工具拒绝向本地运行根写入。原图、字体与大包不入 Git；传入显式本机路径即可复现。旧 `build_gigantic_scene_media.py` 保留历史 #162/#165 工具和测试兼容入口，本批请使用以下 v2 构建入口。

```powershell
python tools/port_ps3_gigantic_scene.py build --ps3-scene-dir <ps3-scene-dir> --ps3-layout <ps3-layout.json> --pc-layout <pc-layout.json> --pc-quest <pc-quest> --pc-global <pc-global> --pc-app <original-pc-app> --pc-builtins <unity_web_old> --pc-default-resources <unity-default-resources> --out <new-scene-review>

python tools/build_gigantic_compat_media.py build --ps3-art <fb01ce78-original> --pc-template <pc-vsBattleAssets> --pc-global <pc-global> --pc-builtins <unity_web_old> --painting-001 <approved-001.jpg> --painting-002 <approved-002.jpg> --monster-message <monsterMessage.json> --font-dir <approved-fonts-dir> --out <new-media-review>

# 预先生成安全退路，保持同样输入；只生成两枚 battle 包。
python tools/build_gigantic_compat_media.py build --ps3-art <fb01ce78-original> --pc-template <pc-vsBattleAssets> --pc-global <pc-global> --pc-builtins <unity_web_old> --painting-001 <approved-001.jpg> --painting-002 <approved-002.jpg> --monster-message <monsterMessage.json> --font-dir <approved-fonts-dir> --backdrop-mode empty_root --only battle --out <new-empty-root-review>

python tools/build_gigantic_reward_icons.py build --bundles <existing-pc-bundles> --tables <existing-tables> --key-png <original-item07_0080001_01.png> --failed-log <player-log-1> --failed-log <player-log-2> --out <new-item-review>

python tools/verify_gigantic_visual_upgrade.py --spec <private-spec.json> --out <new-offline-audit.json>
$env:ONI_GIGANTIC_VISUAL_SPEC='<private-spec.json>'
python -m unittest tests.test_gigantic_visual_upgrade -v
python -m unittest tests.test_gigantic_scene_assets.OfflineUnitTests -v
```

私有 spec 仅含路径：`scene_dir`、`media_dir`、`empty_dir`、`icons_dir`、`ps3_scene_dir`、`pc_global`、`pc_app`、`pc_builtins`、`pc_default_resources`、`pc_template`、`painting_001`、`painting_002`、`monster_message`、`key_png`、`bundles`、`audit_report`。`audit_report` 指向独立校验命令的输出。字体目录沿用 #158 的外置字体与 OFL 许可布局，详见 `tools/skillplate_fonts.py`。

产物包括：菜单原始图集 `menu-atlas-001/002.png`、模拟原版遮挡区预览 `menu-ui-preview-001/002.png`、战斗背景预览 `battle-preview-001/002.png`、三枚道具 `_01` PNG 及 `_91` 金框预览、各构建 manifest、独立 `offline-audit.json`。预览明确标离线 UI 模拟，不是游戏实机截图。

## 本批验收

- 场景：373 个对象、47 个 Mesh、62 个 GameObject、78 个 MonoBehaviour、916 个 PPtr；GO63 字体／材质引用闭合且启用；源网格浮点、Color32、纹理对照通过。
- 菜单：各 2 对象；两张均 2048×1024、RGBA32、无 mipmap，`m_CompleteImageSize=8388608`；Alpha、透明区域、字形槽位、单次翻转和对象名通过。实际书法 alpha 边界分别为 `[417,2,863,122]`、`[500,2,780,122]`（名牌局部坐标）。
- 战斗：各 10 对象，0 本地 Shader、0 悬空引用，Mesh 原字节和局部 Transform 与真 donor 一致；名牌与 Result 各自闭包只有自身，eff 闭包包含 Mesh／Material／Texture 和引擎外链 Shader。安全退路各 5 对象，0 渲染对象。
- 道具：3 包、15 纹理，真实日志 URL／表内 iconName／包内对象名匹配，原 PC TypeTree 与 metadata 保留；钥匙 `_01` 与源截图字节级像素一致。
- 专属测试 15 项及已有离线回归 11 项，共 **26 项通过，0 失败、0 错误**。包括重新计算 hash 后仍拒绝空材质、错误 Shader、共享 preload、镜像 Mesh 的负例；安全退路保留名牌／Result 字节的断言。
- 已肉眼检查两张菜单遮挡模拟及三枚图标；核心面部、刀身／双螯位于中部安全区，002 右螯收回日志框左侧。真实火焰叠加、连锁倒计时、首次加载／退出 vsBattle 和内存卸载需 owner 合并后在既有本地测试端单变量验收，不能用 UnityPy 通过宣称已解决原生崩溃。

回退单位为独立 Git 提交，以及离线预先生成的两个 `empty_root` 背景包；本 PR 没有安装、重启、改数据库、推 main 或自行合并的步骤。下个动作是 owner 审稿并安排单变量实机验证，不是继续修改并行后端接口。
