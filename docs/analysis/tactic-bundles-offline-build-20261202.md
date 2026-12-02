# S12.2 战术卡离线构建与验收

2026-12-02。离线交付 315 个 `COMPAT` Unity3D 包，覆盖原 PC 战术表 595 行。当前状态为离线校验通过、未安装、原 PC 客户端待批次回归。

## 原版界面和取证

| 来源 | 实际可见或可读 |
| --- | --- |
| [日服 Wiki「戦術」](https://oni-soul.wikiru.jp/?%E6%88%A6%E8%A1%93) | 指定地址返回托管默认页，未取得专页正文或阵点原图。 |
| [日服实玩「兵法書をセット」](https://asset.watch.impress.co.jp/img/gmw/docs/531/039/oni_31.jpg) | 2012 年初阵截图。竖式兵法书有金色细框、竖排墨字和斜放书页图案。截图中鹤翼、鱼鳞、雁行使用红、灰、蓝底。编队槽和库存都显示卡片，数量叠在右下，详情栏另排名称、类别、时机、目标。 |
| [4Gamer 编队图](https://www.4gamer.net/games/150/G015000/20120621103/SS/012.jpg) / [战斗图](https://www.4gamer.net/games/150/G015000/20120621103/SS/015.jpg) | 第二次体验的五人编队和红黑金面板。战斗截图可见横向触发字幕，仅供演出布局对照。 |
| [台服巴哈姆特试玩](https://gnn.gamer.com.tw/detail.php?sn=96032) / [编队截图](https://p2.bahamut.com.tw/B/2KU/10/0000980510.JPG) | 可见五个编队席位、库存栅格和下方详情。截图选中的是武将，未提供可读的战术阵点坐标。 |

截图下载到系统临时目录 `onisoul-blitz14-research`。四张比对图的文件名分别为 `watch-main-31.jpg`、`4gamer-012.jpg`、`4gamer-015.jpg` 和 `baha-980510.jpg`。原包、截图、字体和输出包均保留在仓库外。

## PC 加载链与包结构

| 本地证据 | 结论 |
| --- | --- |
| `TacticsTableAccessor.cs:162–170`、`DeckConflateCards_Tactics.cs:124–151`、`AsyncLoadAssetHolder.cs:111–125` | 客户端按原表 `images` 请求资源，再以 `images + "_01"` 取一张 `Texture2D`。截图中的库存数量由场景 `SpriteText` 叠加。 |
| `AssetPathConverter.cs:41–44,211–224`、既有 PC 路径盘点 `path-inventory.tsv` | 315 个资源键的 `MD5(UTF-16LE(images))` 全数与盘点路径互证，物理路径 `bundles/card/<md5>.unity3d` 对应 `/client/pc/jp/assets/card/<md5>.unity3d`。 |
| 原厂 PC `deckAssets`（`7bf2c1d92f87d89a4f646a9cefb8fb62.unity3d`），`renderTextureObject` PathID 872 的 `SimpleSprite` 8652 和 `MeshRenderer` 5816，后者引用 `cardMaterial` 100 → `ui4_020_079_1_1` 164 | 图为 128×256、DXT5/BC3、解码 RGBA、无 mipmap、Point/Repeat、ColorSpace 1。场景采样左上 120×160 像素，`pixelsPerUV=(128,256)`，`lowerLeftPixel=(0,160)`。原位纹理的字样为「讀取中」。 |
| `Deck2TacticsSelect.cs:60–75`、`TacticsStatusSprite.cs:101–113` | 详情重用卡面快照，名称、效果、时机、目标、数量和品质由客户端单独排版。 |
| `BattleLogManager.cs:4259–4269` 与原厂 PS3 场景 `fb01ce789263f841e681f582cb313dff.unity3d` | 战斗触发名称由 `vsBattleAssets.unity3d` 的 `cbtimages` 对象单独加载。从 PS3 原场景解读出 45 张 `btl_eff_Tactic_Name_*`，均为 256×256 DXT5，抽检为透明底纵排字样。本机读取的 PC 场景副本没有这些命名对象。场景资源维持独立验收。 |
| 原厂 PC 道具纹理包 `item__059e5789c848f6ead1827e213ad5a55d.unity3d`，纹理 `item04_0200087_91` | 采用 UnityWeb v3 / Unity 3.5.6f4、little-endian v9、平台 7 的序列化类型及容器结构。输出按战术加载链保留一个容器键、一个本地纹理及一个对应的 preload 指针。 |

PC 盘点在该路由类目没有留下原厂独立卡面包，原包内部未见字段的精确同一性仍待验证。输出使用编队原厂采样规格，像素为新绘 COMPAT 图。图内类别、名称和效果目标来自原表，五点仅作效果目标示意，具体原版阵形坐标待验证。图库里的竖式兵法书、编队详情文字和战斗名牌由不同加载链呈现。

原表 `card1_00001` 是 281 行的共用图键，剩余 314 键各覆盖一行。共用卡面文字取同键的标准 `card1_00001_01` 行，具体详情仍按玩家选中行的 ID 查表。其余卡面同样用对应标准行的 `item03Message.json` 字段，标准行 315 个名称均由 `tw` 提供。[逐行映射](tactic-bundles-map-20261202.tsv) 同时列出原 `cbtimages` 供战斗侧后续核对。

## 构建与独立读回

Python 3.12+，使用现有 `requirements-character-assets.txt`。用本地 PC 导出的 `tactics.json`、`item03Message.json`，以及上表列出的原厂 PC 供体。供体 SHA-256 为 `bbd62574300789e7fe63f7832f1f611cfede0c6c5f26814e55f7f6c6ce9c53bb`。本批使用本机 `msyh.ttc` 第 0 个字面，SHA-256 为 `d79c55e68b1131eea0cc1c47be4f572d964f28c682e143db2ad09c1e4cb07a3f`。

```text
python -m tools.build_tactic_bundles build --tables "<pc-tables>" --donor "<original-item-bundle>" --font "<cjk-font>" --output "<temp-delivery>" --existing-root "<pc-bundle-root>" --existing-root "<pc-cache-root>"
python -m tools.build_tactic_bundles verify "<temp-delivery>"
python -m pytest -q tests/test_tactic_bundles.py
python tools/check_public_config.py --staged
```

`--existing-root` 可重复添加原厂归档的 bundle 或 cache 根；规范路径、扁平文件及 `card__` 缓存路径有冲突时跳过。输出目录须为新的离线目录。运行时包名和纹理名保留客户端请求值，包内部、绘制像素和交付清单使用 `COMPAT` 标记。逐包重新打开容器，检查对象闭包、纹理设置、像素方向、采样区外透明度和压缩读回。透明像素要求零泄漏、Alpha 逐像素一致，黑/白合成 PSNR 门槛为 30 dB。

实测 315/315 包通过。包总计 675,540 字节，最低合成 PSNR 为 33.92154 dB，Alpha 最大绝对误差和透明泄漏均为 0。两次独立构建的 315 包、315 张预览及清单逐文件 SHA-256 一致。离线产物在系统临时目录 `onisoul-tactic-compat-20261202`，其中 `tactic-compat.json` 记录每包 SHA-256、源与解码像素 SHA-256 和像素指标，清单自身 SHA-256 为 `60b25416b25e7bb482ee0aa5c30e08eabdbbde6f9790731fffcc121905dde012`。未启动服务器、代理或客户端。

## 安装、回滚与下一批验收

在获准同步既有本地环境后执行。两个根目录取该环境的 `ONI_PC_BUNDLE_DIR` 和 `ONI_PC_CACHE_DIR`，安装卷需支持硬链接。

```text
python -m tools.manage_tactic_bundles install "<temp-delivery>" --bundle-root "<pc-bundle-root>" --cache-root "<pc-cache-root>"
python -m tools.manage_tactic_bundles rollback --bundle-root "<pc-bundle-root>" --receipt "<install-output-receipt>"
```

安装先校验全批，逐文件以独占硬链接发布，任何已有名称均保留。回滚以本地收据、硬链接身份和 SHA-256 识别本工具写入且未改动的文件，可在离线构建目录移除后执行。7 项定向单测通过，覆盖原厂同字节文件保留、故障后复试、改动文件保留、标准静态路由和回滚。

下一批在既有原 PC 客户端打开编队战术库存，分别检查基础卡、同图异 ID、异类别卡和已选卡，确认渲染、名称、数量叠层与更换操作。复查实际请求路径及回包，并将 `vsBattleAssets` 名牌另列为待验项。
