# S12：其余六个已迁移 PS3 场景的 P0 修复

六包离线重建完成；未安装，未操作客户端、运行目录、MySQL 或云端，原 PC 画面仍待合并后批次回归。本记录仅覆盖这六包，不代替 PR #150/#151/#152 的独立验收。

## 缺陷、修复与独立证据

保留归档 PC 前像中的对象集合、路径 ID、外链、已有文本及布局兼容改动。只重写粒子打包颜色和三个错误 Shader，修正托管类型树；5 个托管组件的原始对象数据完全保留。

| 包前缀／逻辑名 | 全包对象 | 全部 MonoBehaviour，禁用标签数 | 粒子对象／逐通道字段／纠正字段 | 目标修复 |
| --- | ---: | ---: | ---: | --- |
| `2d9a23a1`／BuildPlayer-vsSetting | 1,791 | 125，0 | 0／0／0 | 658：ColorRGBA、Vector2f；326/327/328：恢复灰显、常量透明、Unlit Shader |
| `3b824679`／vsSettingAssets | 619 | 121，0 | 15／810／25 | 587：两阵营 ColorRGBA；527：Rectf、Vector3f；14 组粒子改变 |
| `b4fb0f45`／mypageAssets | 5,306 | 926，0 | 3／162／14 | 3 组领奖／暗火粒子；全部托管组件扫描通过 |
| `cff3aca0`／BuildPlayer-raidBoss | 415 | 70，0 | 0／0／0 | 386：hpRootPos_ 为 Vector3f，保留 `(0,28,-1)` |
| `245bc99a`／raidBossAssets | 255 | 57，0 | 1／54／2 | 背景火粒子；全部托管组件扫描通过 |
| `05b17454`／BuildPlayer-onikuji | 124 | 18，0 | 0／0／0 | 113：enableLot_g／disableLot_g 为 ColorRGBA，保留白／红 |

独立校验总计 8,510 个对象、1,317 个 MonoBehaviour、19 个粒子对象、1,026 个打包 RGBA 字段、5 个 Shader。41 处非对称颜色纠正，21 个对象的原始数据改变（18 个粒子、3 个 Shader），其余 8,489 个对象数据不变；5 个托管组件的类型树改变。没有 RSX 残留、未知 Shader 静默降级或禁用的 `Color/Vector2/Vector3/Rect` 标签。

校验器不导入修复器，不使用生产转换函数构造源字段或回读结论。它自行解释二进制类型树，把 PS3 大端和 PC 小端的**磁盘四通道字节**逐项比较；同时证明每个粒子 RGBA 之外的全部字节不变。七个原版托管目标字段从独立提取的 PS3 IL 布局直接读原始字节，精确比较浮点值；全包扫描类型标签和 Rectf 子字段。逐对象前后数据／类型树 SHA256 全部记录在交付 `audit/`。

Shader 326、328 的完整对象值与 PC 原生供体一致；327 沿用既有依赖转换器的已审计固定功能纹理乘 `_Color` pass，独立校验器另核对原 PS3 前缀及预期 pass。329、330 也逐对象核对，没有只检查三个指定 ID。

## 新发现的考据分歧

- `bundle`：PS3 `AsyncLoadSprite` 的 IL 序列化字段为空，原组件仅有 24 字节引擎头。`size_=(0,0)` 与 `color_=(1,1,1,1)` 是既有 PC 兼容转换补入的默认值，不能写成“与 PS3 同名字段精确一致”。本次保留默认值、只修 PC 类型树；最终显示尺寸仍待实机验证。
- `bundle`：Shader 328 的实际 `m_Name` 是带尾空格的 `Sprite Simple Texture `；其脚本文本声明 `Shader "Sprite/Simple Texture (Unlit)"`。PC 供体使用相同名称和脚本，保留原名称，没有按报告简称另造对象名。
- `bundle`：PC `Rectf` 的子字段是 `x/y/width/height`，PS3 是 `x/y/w/h`。本批同时修复子字段名，保留 `(-580,-250,1120,500)`；不能只把 `Rect` 父标签替换掉。

## 离线交付、安装与回退

本轮最终交付为 `D:/onisoul-analysis/fix-p0-migrated-scenes-20261127/delivery-final/`，六包总计 19,504,458 字节。早期 `delivery/` 是未完成构建，不用于安装。

`p0-scenes-manifest.json` 包含六个精确目标路径、前后长度和 SHA256、原始 PS3 指纹、完整前像、PC Shader 供体、布局证据、逐对象审计报告及工具源码门禁。全部二进制只在离线目录，未入 Git。

| 包前缀 | 新包 SHA256 |
| --- | --- |
| `2d9a23a1` | `3588ad4a508c2595abb264470d56209bad184508213aad0cfd8564d2a70a465d` |
| `3b824679` | `4f88163556194153f0218a0849ac24a0e6db8ca5e9b164a6f8080d26631bcaf0` |
| `b4fb0f45` | `b43841ebda1105d3d76b429936fb1bdc937c16e235925e3989a0dba5c6d51efa` |
| `cff3aca0` | `d3c0621e0a47960d2cab8c7a9b9431612606f57a881aec645407fc2f066861f3` |
| `245bc99a` | `f9e1bf6d685e28ff13b0d29f569d556c43706378e33b9a2a8d5fcc0e61387bdb` |
| `05b17454` | `ff44b8bf3b26bc558e5e0feeffdf5b1080f8e58647a6a044b680b8a6f10833ae` |

```powershell
python tools/p0_migrated_scene_delivery.py --verify --delivery "<offline-root>/delivery-final"
# 以下仅在 owner 合并后，在既有本地测试端执行；本轮没有执行。
git fetch origin
python tools/p0_migrated_scene_delivery.py --install --delivery "<offline-root>/delivery-final" --runtime-root "<existing-local-runtime>" --repo "<merged-checkout>"
python tools/p0_migrated_scene_delivery.py --rollback --delivery "<offline-root>/delivery-final" --runtime-root "<existing-local-runtime>" --repo "<merged-checkout>"
```

安装和回退先独立验证六包，再核对 `origin/main` 中工具源码与清单一致；Windows CRLF 与 Git LF 统一计算源码指纹。安装前一次性核对全部六个目标的前像；回退前一次性核对全部后像，后续人工改动会拒绝覆盖。原文件已保存在 `previous/`，中途写入失败会恢复已写目标。工具不改 revision、缓存、服务或数据库；路径固定为六个 `assets/pc/bundles/scene/*.unity3d`。

重建需要显式 `--build --delivery <new-directory> --ps3-scene-dir <original-scene-dir> --preimages <archived-pc-scene-dir> --layouts <ps3-target-layouts.json>`，并逐个传 `--donor <pc-bundle>`（deckAssets、mypage、globalAssets）。`dump_p0_scene_layouts.ps1` 以显式 Managed/Fallback/Cecil/Output 参数只读提取五个目标脚本的 IL 字段，不执行游戏程序集。

专项合成测试覆盖四通道反例、数组、浮点颜色排除、Rect 子字段、未知 Shader、六包前像门禁、撤回保护和写入失败恢复；旧六包作为反例均能检出对应缺陷。可选真实包测试只读取 `ONI_P0_SCENES_DELIVERY`，变量或依赖缺失时 `skipTest`，没有私有盘符默认值。

本轮验证：15 项专项合成测试通过（已包含在全量中），旧前像反例的六个子案例通过，离线 `--verify` 六包 0 问题；全量 `python -m unittest discover -s tests -v` 为 1,806 项、0 失败、83 跳过。全量单测的原表输入显式指向离线快照，MySQL 测试未启用；`contract_check` 为 402 端点、0 问题，公开配置全库／暂存检查和 `git diff --check` 均为 0 问题。

本批只修改 `tools/port_ps3_vs_setting.py`，其余均为本批新文件。与 PR #150/#151/#152 的修改文件交集为零；没有改动三个受保护转换器或任何 `app/` 文件。客户端待合并后按批回归，不能以离线通过替代画面验收。
