# 技能名牌 v2：透明书法字与唯一原包保护

本轮完成 500 个技能牌的离线兼容美术重制，清除全部 9 个「本地测试」占位；没有安装、部署或运行客户端。所属子项：S06.5、S12.2/3。客户端待主人肉眼审稿及后续批次回归，配色与字体不宣称原画复原。

## 实际范围与来源纠正

原表 `skillRefreshG2/G4/G6` 去重 494 项，其中与 9 个旧占位相交 3 项，故生成集合为 **494 + 9 − 3 = 500**。唯一真原包不在该抽卡集合，单列只读记录、不复制进安装载荷：

| 记录 | 来源及处理 |
| --- | --- |
| 500 个新包 | `compat_generated_calligraphy`，每包 2 张纹理 |
| 9 个被清理前像 | `legacy_local_test_placeholder`，逐包钉住实际 SHA256 |
| `c7d5b6008517382d7895c17cfeb2152f` | `original_preserved`，`skill1_04011_01`「连盾【壹】」，永不参与安装 |

纠正 PR #150 的历史结论：`e49ab2b4…` 女杰、`e1161eea…` 车盾【参】、`17c03406…` 紫草都是「本地测试」青蓝框，并非原画。其余 6 项为伏龙乃咆哮、天然乃杀气、紫阳花【壹】、天魔波旬剑、火神、幻魔五星剑 炎。实际 9 项及 SHA256 固化在策略模块和新 manifest 中；不再把“文件存在”视为原版证据。v1 生成入口已停用，历史校验及历史收据回退保留。

唯一原包 SHA256 为 `3c58c319c228ef200cccf68918841772ade2f8be2311c0196961ccb1d1d04f5c`。生成目标身份、v1/v2 安装及回退路径、底层原子发布均有硬门禁；即使 manifest 或收据被改成原包路径，也在写入前拒绝。

## 字体、配色与实际像素

实际盘点系统字体：未装华文行楷、华文楷体、方正舒体、隶书示例文件；已装 `simkai.ttf` **KaiTi / Regular（楷体）**、方正魏碑、方正隶二。500 包共 1000 张纹理均以楷体为主字体；其中 5 个技能名（10 张纹理）的特殊标点 `｢｣`、`‧` 逐字形回退到系统 Noto Serif SC，其余中文继续使用楷体，没有因一个缺字而整行改成宋体，没有安装或复制字体。字体从 CLI 参数或系统 `WINDIR/Fonts` 发现，文件名大小写不敏感，按行楷→舒体→楷体→魏碑/隶书→完整 CJK 字库回退，逐字拒绝缺字/tofu。实际回退字符和字体另记 `font_fallbacks`。`--font` 可覆盖优先级；预览命令支持只重画 9 项，方便快速改字体审稿。

单行居中，S/L 分别从 4 倍目标分辨率独立渲染；字形核心高度通常为 S 的 40 px，含描边/光晕约 48 px，长名压紧字距、适度横向收紧并缩字号。左右透明安全区至少 16 px，上下至少 4 px，L 等比例加倍。没有任何矩形底、圆角框或外框绘制，全部视觉层都由字形蒙版派生：黑褐/酒红粗描边、暗金/深玫瑰内缘、垂直金黄→暖橙或白→浅樱粉→玫瑰渐变、有限范围柔光。形态膨胀用可分离位移最大值合成，在保持精确方形膨胀结果的同时避免大核 MaxFilter 的超采样性能开销。

配色是本次兼容美术规则，**不是原服字段语义的恢复**。实际 `skill.json` 有 `rarity`、`multiple`、`category` 等，没有 `isUnique`：

| 样本 | 实测原表依据 | 本次配色 |
| --- | --- | --- |
| 太刀攻击【极】、盾【壹】、车盾【参】 | `rarity=1`、`multiple=true`、阶位后缀 | 金黄暖橙 |
| 姬将决河 | `rarity=3`、`multiple=true` | 粉白玫瑰 |
| 清风渡海 | `rarity=2`、`multiple=false` | 粉白玫瑰 |
| 武魂梦想 | `rarity=1`、`multiple=false`、无阶位后缀 | 粉白玫瑰 |
| 无鹿席卷、女杰、紫草 | `rarity=100` | 粉白玫瑰 |

阶位后缀优先用金色；其他显式稀有或不叠加技能用粉白，其余用金色。manifest 每项留实际字段和 `compat_art_direction`，不凭名称硬编码“固有技”。原版透明字图以只读真原包实证；主人实机图的视觉结论来自任务提供的证据基线，本轮未声称另行取得该截图文件。

## 审稿拼图与真实缎带提取

离线交付根目录为 `D:/onisoul-analysis/fix-gacha-skillplates-v2-20261127/`；`preview-comparison.png` 为 **2260×2592**。三分区包含真原「连盾【壹】」、PR #150 三个旧黑盒与女杰青蓝框反例、新版 9 个指定样本，每项展示原生 S、S 的 2 倍像素放大、透明棋盘格；新版及原版另列独立 L 原生图。

背景不是人工重画：从允许只读的静态备份 `onikujiAssets` 中，沿 GameObject **1047** → MeshFilter → Mesh **233** / MeshRenderer → Material **68** → Texture2D **110** `OniKuji_BushoParam_tex_01` 解析。真实 atlas 为 1024×128，四顶点 UV 的范围 `(0.61328125,0.0625)` 到 `(0.86328125,0.5625)`，对应顶朝上的像素裁片 **[628,56,884,120] = 256×64**。提取图像 SHA256 为 `c9553f3de974608faf976b306d67cf844df2d125375f33c473c87e791e580d56`；链路、UV 与场景摘要均存 `ribbon-extraction.json`。没有修改任何场景或 battle 相关文件。

太刀攻击【极】、盾【壹】不在本次 500 项安装集合，依真实原表另画为审稿 PNG，`preview-details.json` 明确 `preview_only=true`；没有为凑样本扩大安装范围。

## 独立校验与可回退安装

`delivery-final/` 含 500 个 UnityWeb 包、v2 manifest、逐纹理验证报告和独立安装/校验工具；不包含真原包载荷、场景或字体。全部二进制与 PNG 留在离线目录，不提交 Git。

独立验证器不调用生成器或其验证函数，检查 500 包/1000 图的 Unity 3.5、v9、小端、PC platform 7、自包含 AssetBundle、两纹理容器与 preload 指针、S=256×64 / L=512×128、RGBA32=4、无 mipmap、Point=0、Clamp=1、原始底朝上像素与 Unity 解码像素完全相同。再检查四角及整圈安全区 alpha=0、居中非空、无顶边裁切、透明比例和非矩形占用率，最后与渲染文字及像素 SHA256 对齐。拉丁长名 TESTAMENT 的光晕占用较大，S 透明像素约 47.19%，故不把参考原包的 74% 误当所有技能的硬阈值。

安装必须匹配清单中**全部 500 个现存前像**：491 个 PR #150 生成包 + 9 个旧占位；任何缺失或不匹配在全批写入前拒绝。还要求目标原包存在且等于钉住的真原 SHA。先完整预检和验证载荷，再备份、外部收据持久化写入意图、同盘逐文件 `os.replace` 原子发布；普通异常自动回退，进程中断可凭同一收据恢复。这里的原子性为逐文件发布，批次通过日志和回退恢复，不声称多文件系统调用整体原子。回退先全量检查目标和备份，拒绝覆盖后续改动，正常恢复全部实际前像；可重复调用。

在指定离线输出下的临时资源夹中实测，夹内只有 501 个技能资源文件，没有客户端、服务或数据库实例：500 包 install → 500 包 rollback → 501 文件逐字节摘要与初始完全一致；另测错误前像全批拒绝及伪造原包覆盖拒绝。`installation-smoke.json` 保存结果。没有触碰运行目录、MySQL 或云端。

## 验证结果与复现

- v2 专项 **19/19 通过**，含真实 500 包演练、前像拒绝、原包身份/路径/低层发布保护、篡改收据、后续编辑保护、备份篡改保护、发布异常自动恢复、逐字形字体回退、空图/框图/越界图拒绝及长短中英文排版。
- 现有 gacha 专项 34 项：28 项通过，首次 6 项 opt-in 跳过；只对其中缺表的 4 项补给允许的只读原表后，4/4 通过。剩余 2 项是历史 v1 场景/交付完整性 opt-in，未重跑。业务与协议合计 **32 项通过，2 项历史 opt-in 跳过**。
- `contract_check`：402 端点，0 问题；`check_public_config`：0 findings；提交前另跑 staged 检查和 `git diff --check`。

只读输入分别由参数指向备份原表、备份 10 包目录、PR #150 离线交付；所有输出必须是输入与仓库之外的新空目录：

```powershell
python -m tools.build_skillplates_v2 --tables $env:ONI_TABLES --existing $env:ONI_EXISTING_SKILLPLATES --previous-delivery $env:ONI_GACHA_V1 --out $env:ONI_SKILLPLATES_V2_DELIVERY
python -m tools.verify_skillplates_v2 $env:ONI_SKILLPLATES_V2_DELIVERY
python -m tools.preview_skillplates_v2 --delivery $env:ONI_SKILLPLATES_V2_DELIVERY --previous $env:ONI_GACHA_V1 --existing $env:ONI_EXISTING_SKILLPLATES --scene $env:ONI_LOTTERY_SCENE --tables $env:ONI_TABLES --out $env:ONI_REVIEW_DIR --label-font $env:ONI_LABEL_FONT
```

预览命令增加 `--font <installed-font-file>`，可快速重画全部 9 个审稿样本，原交付不变。后续获准安装的操作者才执行：

```powershell
python -m tools.manage_skillplates_v2 install --delivery $env:ONI_SKILLPLATES_V2_DELIVERY --target $env:ONI_PC_ASSET_ROOT --receipt $env:ONI_SKILLPLATES_V2_RECEIPT
python -m tools.manage_skillplates_v2 rollback --receipt $env:ONI_SKILLPLATES_V2_RECEIPT
```

本轮无新增业务接口；下一步由主人审稿字体/色彩，再由协调者安排已批准安装及原 PC 批次回归。未声称当前运行客户端已显示新版。
