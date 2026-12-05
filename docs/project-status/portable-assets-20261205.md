# 2026-12-05 本地测试服补素材

来源为**第三方便携包补素材，非原版证据**。12 月 4–5 日本地代理与本地测试网关记录的 `GET 404` 有 10 个请求路径精确匹配 `evidence/pc-derived/reconstructed-assets/index.json`，按路径去重。安装后按历史查询参数从本机 80 端口重放，10 项均返回 HTTP 200，响应长度与 `Content-Length` 一致，响应体的 SHA-256 与索引一致。状态为**服务端已重放，客户端待批次回归**。

## 逐项清单

表中的请求路径省略 `/client/pc/jp/assets/`，包内文件相对 `evidence/pc-derived/reconstructed-assets/`，安装路径相对 `<local-runtime>/assets/pc/`。`bundles/` 是基础目录，r45 是当前的 `local-library-captured-r45-20261204/` 覆盖层。

10 个文件均为 `UnityWeb`。离线读回 `AssetBundle` 容器键和 28 个 `Texture2D`，像素均可解码且非空。每个武将包都有以表中逻辑名开头的 `_1_01`、`_1_02`、`_1_03`、`_3_01` 四个纹理对象。道具和战术包各有一个与表中同名的纹理对象。包内 SHA-256、安装前核对的素材 SHA-256 与 HTTP 响应 SHA-256 一致。

| 请求路径 | 包内文件 | 逻辑名或纹理对象名 | 来源分类 | 安装位置 | SHA-256 |
| --- | --- | --- | --- | --- | --- |
| `chara/1f96e90d2b893fd9b003c387f55fac5e.unity3d` | `pc-tutorial-restoration-v1/1f96e90d2b893fd9b003c387f55fac5e.unity3d` | `chara1_02094_01` 技能继承祭品【飞脚】 | 以原 PC 截图为底的 AI 修复重封 | `bundles/` + 请求路径 | `76e3a083f991000942d635d696296f0cc4a01b1213bc65080ca4a0e4e4c1ccf6` |
| `chara/4b67adb428e8948a8d6f97ba3e99d0f3.unity3d` | `lottery-entry-v1/0dc268a9fa291e7e7d4d6be5eefd419a6468b345721a410323382aa90eb46056.unity3d` | `chara1_01567_01` 武将强化祭品【蝶】 | 包索引标注为留存原素材插图和无框预览重封，原阵营卡面待验证 | `bundles/` + 请求路径 | `0dc268a9fa291e7e7d4d6be5eefd419a6468b345721a410323382aa90eb46056` |
| `chara/81ec3f26d3d0bf38fdea8cc411fa9680.unity3d` | `lottery-entry-v1/98a76a47192c4a8a56b74e8e40f46e7dffa577b3063bdd37ffe7efc332c2af15.unity3d` | `chara1_01560_01` 武将强化祭品【樱】 | 包索引标注为留存原素材插图和无框预览重封，原阵营卡面待验证 | `bundles/` + 请求路径 | `98a76a47192c4a8a56b74e8e40f46e7dffa577b3063bdd37ffe7efc332c2af15` |
| `chara/9b4ae6d7beaf9908965db49b46b5af85.unity3d` | `pc-tutorial-restoration-v1/9b4ae6d7beaf9908965db49b46b5af85.unity3d` | `chara1_01566_01` 武将强化祭品【杯】 | 教学素材替图重封，所请求的原画版本未恢复 | `bundles/` + 请求路径 | `e93eb6189a7836427de092c44725804928514430dd99a55e1d6695792dc1ded4` |
| `chara/bf22e0fd9cc489eebe36911e9164669f.unity3d` | `pc-tutorial-restoration-v1/bf22e0fd9cc489eebe36911e9164669f.unity3d` | `chara1_01545_01` 武将强化祭品【杯】 | 教学素材替图重封，所请求的原画版本未恢复 | r45 + 请求路径 | `357f8c56972f7cdac60448b0a96b090df2249e4d60277fcf4103138022e73e1c` |
| `chara/e932b438be2e04bc6a5b9a26a48c1c50.unity3d` | `lottery-entry-v1/cd89e8f510f7d907ec5e557679a9da27b7d81ef2de12bef2847e7e4440be6439.unity3d` | `chara1_01562_01` 武将强化祭品【蝶】 | 包索引标注为留存原素材插图和无框预览重封，原阵营卡面待验证 | r45 + 请求路径 | `cd89e8f510f7d907ec5e557679a9da27b7d81ef2de12bef2847e7e4440be6439` |
| `item/4d99ce4dc8b18cd418eb8b6230be0f95.unity3d` | `pc-ability-stones-v1/4d99ce4dc8b18cd418eb8b6230be0f95.unity3d` | `item07_0040003_01` 攻石（大） | 同系原 PC 图标 `item07_0040005_01` 替图 | `bundles/` + 请求路径 | `beb60061ecc1694f6c40c2ddddfca0c4617ec7cd9b14a7cc2a2471bed3887c10` |
| `item/79b7f36dbb2a21ecd9c655219d3279fb.unity3d` | `pc-ability-stones-v1/79b7f36dbb2a21ecd9c655219d3279fb.unity3d` | `item07_0040008_01` 防石（大） | 同系原 PC 图标 `item07_0040010_01` 替图 | `bundles/` + 请求路径 | `92a0cf49282830ebfed10a3e9554047b0617f5a5df2e88dbf317fc8fc71cdd41` |
| `item/d45efe86b3f4c8f1239624d4aa5185d6.unity3d` | `pc-ability-stones-v1/d45efe86b3f4c8f1239624d4aa5185d6.unity3d` | `item07_0040018_01` 神石（大） | 同系原 PC 图标 `item07_0040020_01` 替图 | `bundles/` + 请求路径 | `48da3d91e549edc473c2ec903c55b4b9b9e7f0ca311e618031e6c639506bcd4d` |
| `card/5af3c2fdafa14364e16bfbdeda00b1ea.unity3d` | `tactics-ebook-v1/card1_00001.unity3d` | `card1_00001_01` C 级攻击战术卡 | 电子书截图裁切重建 | `bundles/` + 请求路径 | `04b1c7d85fc81a53443ae274305885708456588724e5824894cb57f902391158` |

## 本地安装、回退与客户端验收

首轮重放中，r45 覆盖层优先返回了【杯】`01545` 与【蝶】`01562` 的同名旧包。这两个旧包都缺少 `_1_01` 小卡纹理。备份旧包和 `active.json` 后，用已核验的便携包替换 r45 的两个文件，并更新清单中对应的两项 SHA-256。其余 8 个文件新增于 `bundles/`。本机 80 端口 `/client/status` 返回 `local-test`、`up`，补素材前后实例 ID 一致。

回退时先核对当前文件与表中 SHA-256，再删除 `bundles/` 中本批新增的 8 个文件，并从 `<local-backups>/portable-assets-20261205/` 按原相对路径恢复两份 r45 武将包和 `active.json`。若清单此后已有其他发布改动，保留其他改动，只恢复本批变更的两项哈希。

实机可在武将强化的祭品选择里查看【樱】【蝶】【杯】并核对同名卡的具体 ID，在技能继承的祭品列表查看【飞脚】，在能力石选择中核对攻石（大）、防石（大）、神石（大），在战术卡列表检查 `card1_00001_01`。本次提交的交付物为文字清单与台账记录。
