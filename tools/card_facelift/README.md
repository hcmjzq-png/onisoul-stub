# Item 58：v3 卡面试点工具链

本工具只在显式 `--staging-dir` 生成离线产物。19 包名单、五人手工锚点见
`specs.py`；组合引擎 `render.compose` 不依赖固定名单，可复用于后续批量翻新。
本轮没有安装、启动客户端、修改服务或数据库；客户端待批次回归。

## 来源与模块

- `backgrounds/bg-human.jpg`、`bg-oni.jpg`、`bg-genma.jpg` 是主人提供、Item 57 v3
  定稿的三阵营光影底图。直接保留提供的 JPEG 字节（合计约 1.9 MiB），避免再次有损
  转码造成定稿像素变化；它们不是 Capcom 提取素材。背景按原构图裁切，不镜像。
- `templates.py`：按本机 inventory 中 67 套 `original_pair` G1（人29/鬼21/幻17）
  动态取 RGBA 众数，使用原厂独立阵营章的 alpha 轮廓分离外框、角标，普通人物/姓名区
  强制透明。小卡另取原生小图 RGB，不拿大图 RGB 缩放代替。缓存仅写 staging，键含
  算法版与所有输入 SHA，读取时核对缓存 SHA。
- `typography.py`：从配置指定的原版 globalAssets 包读取 `eff3_100001`，裁出
  `[192,294,505,402]` 飞白 alpha；YujiSyuku → MaShanZheng → simkai 逐字选择，
  复用 `skillplate_fonts` 的 cmap 与非 `.notdef` 栅格验证。没有字体或原厂图入库。
- `render.py`：六倍工作画布，五人原画脸部锚点定位、92%原色/8%环境光、轮廓融边、
  底部渐暗；竖名与脸框外扩5px零相交。输出 128×256/256×256 RGBA，可见区分别为
  左上 120×160/180×240，补边全透明。
- `grades.py`：G1–G7 原厂雕花角标仅换数字；正立粗白字来自配置的 Arial Bold。
  `digit_box()` 外逐像素不变。G1 保留原始像素。
- v3 定稿在原厂模板 alpha 下沿用了 **v2 成品 RGB**，包含半透明框缘的混合色；为逐像素
  重现这五张，`approved_dir` 中的十张 v2 图作为只读边缘取色参照。原厂模板仍现场提取，
  v3 图仅用于独立对比，不直接复制当生成结果。后续新卡可省略 `compose` 的
  `approved_dir` 参数，改用原厂模板 RGB 和相同数字替换工艺，需批次审片。
- `bundles.py`：沿用 `legacy_pc_container`、`port_legacy_media.repack_serialized`，
  保持 UnityWeb format3 / serialized v9 / platform7 / **3.5.6f4**、CAB名和内嵌类型树。
  4.3.7 是本机客户端版本，不能写成包内 engine 版本。
  一国姬缺两小图时只延长原始20字节对象表，沿用原Texture2D schema、新建不冲突PathID，
  追加独立 preload 切片与 Container 导出；既有对象体逐字节保留，AssetBundle 索引按需改动。
  未调用 UnityPy 的旧版 recursive type-tree 全文件写回器。

PM 已批准16张修改纹理使用 **RGBA32（format4）**，以确保毛笔、极小数字和数字区外零
DXT5失真；这项例外覆盖10张主角图与6张孙市图。所有 sampler 保持 Point(0)、Wrap(1)、
Aniso(1)、MipBias(0)、no mipmap；11个归档包保持整包字节不变。

## 私盘配置

安装离线依赖：`python -m pip install -r requirements-media.txt`。
配置放仓库外的 `card-facelift.local.json`，路径按实际环境填入，不能提交个人路径/字体/原厂图。

```json
{
  "assets": "<existing-local-runtime>/assets/pc",
  "release": "local-library-captured-r25-20261123",
  "inventory": "<item57-preview>/character-grade-inventory.csv",
  "native_large_dir": "<archive>/gallery/cardfaces_bundle",
  "crests": "<item57-preview>/evidence/converted-components",
  "brush_bundle": "<existing-local-runtime>/assets/pc/bundles/scene/<globalAssets-request-hash>.unity3d",
  "approved_dir": "<item57-preview>",
  "rescue_proof": "<item57-preview>/rescued-original-proof.json",
  "fonts": ["<font-dir>/YujiSyuku-Regular.ttf", "<font-dir>/MaShanZheng-Regular.ttf", "<system-font-dir>/simkai.ttf"],
  "digit_font": "<system-font-dir>/arialbd.ttf"
}
```

当前生效源选择与服务端一致：先查配置 release 的 `active.json` 白名单，再按
`bundles/chara` 与 cache 的普通名/`chara__`前缀回退。请求散列使用逻辑名的
UTF-16LE MD5。11个抢救来源及来源SHA直接读取本机 proof，拒绝包/像素不符的输入。

## 离线构建与读回

```powershell
python -m tools.card_facelift --config '<private-config>/card-facelift.local.json' --staging-dir '<scratch>/card-facelift-pilot'
python -m tools.card_facelift --verify --staging-dir '<scratch>/card-facelift-pilot'
```

staging 必须为新目录，并与工作树、原厂素材、字体、既有运行目录分离；不会创建测试服。
成功构建自动执行一次完整读回，已通过不必重复执行第二条。

输出：`manifest.json`（私有输入SHA、逐对象像素/字节SHA、67套采样参数、Container证据）、
`verification.json`、`active-merge.json`、`payload/<release>/chara/<hash>.unity3d`、
`originals/`、`renders/`、`cache/`、`saika-grade-comparison.png`。
这些包含原厂资源和私盘路径，**全留私盘，均不提交Git**。

完整验收包括：19包解析/尺寸/Container+preload、10张v3逐像素一致、原画和其余对象字节不变、
6张数字外像素不变、11包归档SHA与四纹理SHA、所有输入保持原样。
通过真正的 `StaticFiles.resolve` 对 staging 执行38次 assets/assets2解析；这是离线路由证明，
不是运行服HTTP200或原客户端验收。

## 合并后由部署人员执行

**本阶段不执行下列命令。** 跨模型审核通过、owner合并后，在合并后的源码工作树使用
既有本地测试端的 operator profile（`ONI_ENVIRONMENT=local-test`、原instance/build标识）。

```powershell
python -m tools.card_facelift --apply-local --staging-dir '<scratch>/card-facelift-pilot' --runtime-root '<existing-local-runtime>' --backup-dir '<private-backups>/card-facelift-pilot'
```

工具先完整读回并核对现有 active.json 与19个覆盖目标的 staging 基线；不同则停止，要求重新
构建，避免覆盖其他批次。将19包统一发布进既有 catalogue release 并合并19个白名单键；
保留其他白名单项和自定义字段、tableRevision，rootRevision 增至 `max(当前值,release编号)+1`。
这11个新增包因此走与既有r25相同的优先路由，避免只复制文件却仍被白名单挡住。

备份只含将覆盖的包、active.json、restore.json与独立回滚脚本，不复制客户端或数据库。
失败会恢复本次已写文件；成功后输出 `rollback.cmd`。部署人员重启**既有**本地stub和客户端，
使进程重新载入白名单/rootRevision；工具不自动起停服务，也没有云端部署入口。
确认 `getRevisions` 的新root与38条实际资源GET，再验收720P卡库/预览，客户端结果另记。

回滚：双击备份内 `rollback.cmd`，或 `python '<backup>/rollback.py' --backup-dir '<backup>'`。
恢复原包/原active.json并删除本次新增的包，不依赖源码工作树。若任何覆盖目标后来又被改动，
会在写入前拒绝回滚，避免覆盖后续工作；恢复后重启既有stub与客户端。

测试：`python -m pytest -q tests/test_card_facelift.py tests/test_perf_tier2_media.py tests/test_port_legacy_media.py tests/test_local_library_overlay.py`。
合成v9包、缺节点插入、名称克隆修复、像素朝向、非法Container、字体替身、部署失败恢复、
白名单与revision合并和回滚冲突均不依赖任何私盘文件；同一命令由PR workflow运行。
