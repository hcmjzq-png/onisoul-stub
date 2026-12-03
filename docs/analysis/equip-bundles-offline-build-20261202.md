# S12.2 武具与武具技名牌离线交付

从 72 个 G1 武具请求与 117 个武具技请求中交付 **71 个武具包、117 个武具技名牌包**。188 包、493 个 Unity 对象均通过结构、像素与 SHA-256 对账。桔梗现存包留在原位。交付未安装，原 PC 客户端待批次回归。

## 原版画面与本机实测

- 4Gamer 的卡普空发布图中，「鬼斬り左文字」「一文字吉房 暴食」为 120×160。左侧为白色近笔刷竖题，有深色描边，金属色窄框在四角加亮，赭色暗底向边缘收暗，中心留给斜向武具。左下圆章与右下 G1 嵌牌有独立留白。两图在同阶仍有插画和圆章差别，亮度与颜色对应何种品阶待验证。下载并放大检查了图库实际提供的卡图。 [卡普空发布稿](https://www.4gamer.net/games/150/G015000/20140206069/) · [左文字图](https://www.4gamer.net/games/150/G015000/20140206069/TN/006.jpg) · [一文字吉房图](https://www.4gamer.net/games/150/G015000/20140206069/TN/009.jpg)
- ファミ通的发布图另显示「雑賀発破」为捆扎火药器物，「青吸魂の数珠」为环形饰品。两图延续同一金角、竖题、深色赭底及 G1 标识。这组图将「杂贺发破」的兼容主题明确为火药器物，和「杂贺三连铳」分别处理。 [ファミ通发布稿](https://www.famitsu.com/news/201401/23046971.html)
- 另下载并检查 640×358 的 PC 界面参考与三张 120×160 强化材料图。截图可见暖金笔画、细边和深底衬托，材料卡另有红纹、蓝纹、灰纹。640×358 图是参战部队选单，专用武具技牌的原版字体、透明留白和发光颜色仍待验证。采访中的装備 PV 留有 512×286 的战斗预览帧，分辨率和画面不足以辨认专用名牌。 [PC 界面](https://www.4gamer.net/games/150/G015000/20131219097/SS/003.jpg) · [材料发布稿](https://www.4gamer.net/games/150/G015000/20131219097/) · [装備 PV 所在采访](https://www.4gamer.net/games/150/G015000/20131007059/)
- 日服 Wiki、官网特设页和快照未取到可查图页。巴哈论坛有装備系统及 PV 索引，图页直接访问受限。本轮接受的网页图只留系统临时目录，构建输入来自本机表、模板与字体。 [日服 Wiki](https://oni-soul.wikiru.jp/) · [官网特设页](https://members.oni-soul.jp/preview/honnouji/index.html) · [巴哈整理帖](https://forum.gamer.com.tw/C.php?bsn=22241&gothis=63735&page=4&snA=1530)

| 本机包 | UnityPy 实测 | 来源 |
| --- | --- | --- |
| `equip/495eef2287eebf2710e92b3a44776711.unity3d` | 1 AssetBundle + `equip_00001_01` Texture2D，400×560，BC3/DXT5 (12)，无 mipmap，Point/Clamp，预加载指针 (0,2) | 本次资产根唯一既有武具包。SHA 与清单一致。历史桔梗 COMPAT 曾在原 PC 强化画面加载。 [前次报告](equip-powerup.md#资源单列) |
| `skillplate/002aa0c4f7c81e58070a3c76c177effe.unity3d` | 1 AssetBundle + `skill1_09014_01_S` (256×64) 与 `skill1_09014_01_L` (512×128)，RGBA32 (4)，无 mipmap，Point/Clamp，预加载指针 (0,2)/(0,3) | 既有 v2 离线 COMPAT 名牌，SHA 与清单一致。仓库历史勘误确认原版普通 skillplate 为 0。 [名牌来源](gacha-skillplates-v2-20261127.md#来源勘误与完整范围) |
| `mskillplate/eab6f5c9f86e24101d95b635aeadc116.unity3d` | 1 AssetBundle + `mskill1_00004_01_L`，512×128 RGBA32，透明底、深紫笔画、浅描边，无小牌 | 与原审计 SHA 一致，原厂来源待验证。 [历史资源审计](story-battle-animation-assets-20261126.md#实盘缺口) |

三包中 Sprite、GameObject、Prefab 均为 0。经查看基础资源库、既有离线技能牌交付、旧只读档案与日版 1.00.18 APK 内可解析的 71 个 Texture2D／Sprite，原厂 PC 武具与专用武具技样包仍缺。以兼容样包锁定封装，以原 PC 反编译确认加载契约。网页小图尺寸为发布尺寸，存盘尺寸以 UnityPy 为准。

## 目标清单与构建

- `EquipTableAccessor.cs:31` 的对象名取 `images_01`，`:99` 的包名同式。72 条 `equip` 行的图片基名均唯一。G1 指资产对象后缀，对武将有装备限制的 `equipGrade` 来自独立字段。武具标题按原版 `item16.parameterId → nameId → item16Message.tw` 查找，缺 TW 文本的 7 件用原对象 ID，标记「待验证」。
- `EquipSkillTableAccessor.cs:107` 派生 `_S/_L`，`:186` 汇入同一小写基名的包。 `BattleLogManager.cs:4133` 与 `:4158` 分别走武具技两档纹理加载，尺寸为 512×128 与 256×64。 `AssetPathConverter.cs` 分流到 `equip`／`eskillplate`，文件名为 UTF-16LE MD5 再加 `.unity3d`。117 个名字均查原表 `equipSkill.name → equipSkillMessage.tw`。
- 武具复用仓库 400×560 的双层底板和 BC3 打包工艺，五档底纹、十类器物徽记及横排标题为兼容美术。技能牌复用审批的志莽行书亮芯和双层柔光，四倍绘制后降采样，透明底、文字居中。两类图均有可见 COMPAT 标记，清单中 AssetBundle 与每张 Texture2D 也逐对象标记 COMPAT。人工检查了代表性出包图。362 个不同字符全部覆盖，其中 7 字使用已记录的回退字体。
- 序列化保留 UnityWeb v3、Unity 3.5、PC 平台 7、小端 v9、单 archive 与无外部依赖布局。独立核对 archive 内容身份、小写容器键、精确对象名、预加载闭包、采样参数、尺寸、载荷字节数、解码 RGBA SHA 与名牌透明边界。命名、型号与图样证据见 [逐包清单](equip-bundles-offline-manifest-20261202.json)。

## 离线复现

使用 `requirements-media.txt` 中的 UnityPy、Pillow 与 etcpak。原表、包模板、字体链、OFL 与工具版本均在清单中固定指纹。若系统字体目录缺少回退文件，按清单顺序用 `--fallback-font` 逐个传入。复现完整批次时，`--existing` 传入本批基线的 PC 资产视图，可以重复传入另一个具有 `bundles` 子目录的保护根。模板仍可从既有离线技能牌交付读出。程序只在新离线目录出包，和仓库、输入根分离。下列 PowerShell 变量由操作者自行指定。

```powershell
$expected = 'docs/analysis/equip-bundles-offline-manifest-20261202.json'
python -m tools.build_equip_bundles build --tables $env:ONI_TABLES --existing $env:ONI_PC_ASSET_ROOT --equip-template $env:ONI_EQUIP_TEMPLATE --skill-template $env:ONI_SKILL_TEMPLATE --font-dir $env:ONI_BRUSH_FONT_DIR --out $env:ONI_EQUIP_REVIEW_DELIVERY
python -m tools.build_equip_bundles verify $env:ONI_EQUIP_REVIEW_DELIVERY --expected $expected
```

187 个未受图样修订影响的包，在独立构建中 SHA 一致。「杂贺发破」依据补查的发布图调整徽记并单独复现字节。临时输出通过校验后归档至本机离线分析的 `blitz13-equip-bundles-20261202-delivery` 子目录，归档后 188 个 SHA 一致。参考图和预览留在系统临时目录。Git 中保留代码、测试、逐包清单和本记录。

## 安装、回滚与原 PC 验收

按仓库规程获准本地同步后，先检查目标资源视图。配置了其他资源层时，把每个具备 `bundles` 子目录的保护根用 `--protected-root` 一并传入。目标与新收据目录需在支持硬链接的同一卷。安装验完整清单，发现任一候选位置已占用就拒绝整批写入。每个文件通过硬链接独占发布。收据保留链接身份，回滚仅删除身份及 SHA 都匹配的链接，遇到随后替换或编辑会拒绝。收据及其载荷留在目标外备查。撤回后可能留下空的资源分类目录。

```powershell
python -m tools.manage_equip_bundles install --delivery $env:ONI_EQUIP_REVIEW_DELIVERY --target $env:ONI_PC_ASSET_ROOT --receipt-dir $env:ONI_EQUIP_RECEIPT_DIR --expected $expected
python -m tools.build_equip_bundles verify $env:ONI_EQUIP_REVIEW_DELIVERY --expected $expected --asset-root $env:ONI_PC_ASSET_ROOT
python -m tools.manage_equip_bundles rollback --receipt-dir $env:ONI_EQUIP_RECEIPT_DIR
```

专项单测 11 项通过，含临时夹全批 188 件安装、逐包读回和撤回，以及占用冲突、篡改、中断和同字节替换保护。原 PC 批次验收在既有测试端检查武具列表、强化预览、武具技实际发动的大小牌请求及可见字图，并抽看原有桔梗。此次未安装到测试服或云端。 [同步规程](../remote-development.md)
