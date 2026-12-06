# 2026-12-06 朋友包原画与 v3 武将卡

S12.2、S12.4。565 个审计卡位逐项核对，558 个通过离线编包与读回。另配对补齐千于银 `01553` G1，总计 559 包。**客户端待批次回归**。各卡位的武将编号、阵营、阶位、原图指纹、证据类型、处置和包 SHA-256 见[批次清单](friend-art-v3-20261206.tsv)。

| 阶位 | 审计卡位 | v3 包 | 暂缓 |
| --- | ---: | ---: | ---: |
| G1 | 74 | 74 | 0 |
| G3 | 286 | 281 | 5 |
| G5 | 147 | 145 | 2 |
| G7 | 58 | 58 | 0 |

## 原画与暂缓项

按 UTF-16LE MD5 检查本地包是否已存在，并与 3,795 个去重本地包中 3,125 张立绘的归一化像素指纹对照。高阶另与该武将 G1 对照，排除共享图和近似重复。每项匹配朋友包角色表、本服 PC 原表与本服武将物品姓名，核对卡号、阵营和图鉴逐阶原画编号。罗伯特‧弗洛伊斯采用 PC 原表的间隔号。可儿才藏 吉长 G1 采用图鉴武将编号、历史发布记录的全阶同姿说明与几何匹配记录。

本批采用 1024² 无框原画，按 SHA-256 校验朋友包实际图档。图鉴证据来自随包的编号及几何匹配记录，所指对照截图未随包，逐项原厂包字节身份仍待验证。所有成品均由本服 v3 管线重新合成，大小卡使用原厂模板及大字竖名。AI 补图、朋友包成品图及只换数字的派生图均未进入本批。两份与原站缓存对应的真原版 CCH 请求已在本地有包，本批没有安装 CCH。

- 图鉴与本服阵营冲突，暂缓 `chara1_00011_03`、`chara1_00011_05`、`chara1_01698_05`。
- 原画并排复核显示 G1 画心基本沿用，暂缓 `chara1_00012_03`、`chara1_00611_03`、`chara1_00762_03`、`chara1_00980_03`。对应原图 SHA-256 随清单记录。

## PC 包契约

以原 PC 的实际导出契约为准。`_1_01` 是 128×128 头像，`_1_02` 是 128×256 小卡，`_1_03` 是 256×256 大卡，`_3_01` 保留 1024×1024 原画 RGBA 像素。大卡与小卡写在同一阶位的 UnityWeb3 / Unity 3.5.6f4 / v9 / platform 7 包内，HTTP 请求以阶位逻辑名取散列。编包后逐对象核对名称、容器绑定、RGBA32 像素及采样配置。

当前 r45 供表有 23 行武将使用占位图键，涉及 30 个审计卡位。逐行比对编号和阵营后，只修供表 `character.json` 的 `images` 字段。千于银的 G3／G5 位需要同时恢复 G1 图位，补入图鉴独立验证的 G1。编包读回核对供表其余对象的字节。

## 复现与本地交接

1. 从现有 v3 私盘配置提供原厂模板用的 inventory、native_large_dir、crests，以及 brush_bundle、fonts、digit_font。在仓库外配置 donor 为有四个原生尺寸纹理的既有 G1 包，donor_logical 为该包逻辑名。
2. 使用 `python -m tools.card_facelift.friend_v3 --friend "<friend-pkg>/evidence/pc-derived" --assets "<local-server>/assets/pc" --release local-library-captured-r45-20261204 --stage "<staging>" --recipe "<private-config>" --public-manifest "<public-tsv>"`。基线使用安装前既有资产。仅核验可用 `--audit-only`，在同一基线接续私盘审计可用 `--from-audit`。
3. 在既有 local-test 操作配置运行 `python -m tools.card_facelift.friend_publish install --stage "<staging>" --runtime "<local-server>" --backup "<local-backups>/friend-art-v3-20261206" --instance "<local-instance>"`。发布到当前 r45 覆盖层，备份被覆盖的供表和 `active.json`，精准清理目标阶位的派生包文件。重启既有本地 stub，加载新的表与资源 revision。回退用 `python "<local-backups>/friend-art-v3-20261206/rollback.py" --backup-dir "<local-backups>/friend-art-v3-20261206"`，之后重启既有本地 stub。
4. `python -m tools.card_facelift.friend_publish replay --stage "<staging>" --instance "<local-instance>"` 检查三端口健康、从 80 重放 `assets` 与 `assets2` 两种原路径，并比较 HTTP 响应 SHA-256 与已验 v3 包及供表。

本地发布与回放记录见对应 PR。原 PC 验收从本地武将资料馆进入，点开武田信玄 `01444` G1、伊达政宗 `00055` G1 的小卡与预览，以及今川寿桂尼 `00481` 的 G1／G3／G5／G7 对照。
