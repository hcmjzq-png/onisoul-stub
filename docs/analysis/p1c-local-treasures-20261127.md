# P1-C：r25 真图审验与客户端 MP3 核对（2026-11-27）

交付 **43 包有效武将立绘 + 759 包原版图标，合计 802 包、813 张有效纹理**；新增 BGM 为 **0**。原报告所称“新增 248 名真立绘”中有 **205 包的主立绘全透明**，不能按真立绘交付。本批只交付离线包，未挂载、未操作原客户端或数据库、未部署。

## 范围与证据

- 只读今早全量静态备份中的 `assets/pc`、`local-library-captured-r25-20261123`、`Client/sound` 和 `pc-source-manifest.json`；没有访问活动运行目录。
- 交付根目录是用户指定的 `D:/onisoul-analysis/p1c-local-treasures-20261127/`；正式载荷在其 `delivery/` 子目录，早期规则审验与安装演练保存在 `qa/`，不混入交付 ZIP。
- `captured-audit.json` 逐一记载 806 个 chara 包和 785 个 item 包的 SHA256、表行、容器检查结果、像素检查或拒绝原因。全部入选包逐字节保留，SHA256 必须同时等于 r25 `active.json` 的原始记录。
- `captured_original_pc` 表示来自本任务指定抓包库、合法 PC 包且图像有效；不表示这些新包已列入旧的安装器 `pc-source-manifest.json`。后者用于识别旧包及确证音乐引用，不把本服后补音频当原版映射证据。
- 18 张原始表（character、item01..16、music）及两份来源清单随包保存，并列入 `evidence_sha256`。验证器独立重建表→请求路径映射，检查全部入选像素与源字节。

| 证据 | SHA256 |
| --- | --- |
| `character.json`，3,814 行 | `811b7dc8d58563dc287cfdce07104cabf5bda49823d976e1fd9440f0f05f90c8` |
| `music.json`，41 行 | `027971134a181461247ca58c37d0fcfda1ddffca7f2ea8c8fcb4b6d2685db228` |
| 正式 `p1c-manifest.json` | `6b0b885d5c825cbea0c0071cce3b7c28f27e6580f1cd69384784a6664a470c19` |

## 精确筛选结果

| 类别 | 库中包数 | 入选包 | 有效纹理 | 入选字节 | 其余处置 |
| --- | ---: | ---: | ---: | ---: | --- |
| chara | 806 | **43** | 51 | 10,631,793 | 531 个有效包目标已存在；205 个全透明主立绘拒绝；27 个无精确表映射拒绝 |
| item | 785 | **759** | 762 | 3,710,679 | 26 个无精确表映射拒绝 |
| bgm | 20 首 MP3 | **0** | — | 0 | 2 首确证但已有；2 首 PR #152 保留；16 首待确认 |
| 合计 | — | **802** | **813** | **14,342,472** | 533 个已有目标前像保留（含 2 个无表映射旧包） |

chara 的表命中且目标缺失数确实是 248，但其中 205 包的 `<logical>_3_01` 为 **1024×1024、RGBA 全 0、visible_pixels=0**；虽然 `_1_02` 缩略图有图，主立绘仍为空，因此整包拒绝。逐包证据含名称、PathID、尺寸、可见像素数与 RGBA SHA256；例如 `0043c8aaf2d8733faa419853f6b511ac` 对应 `chara1_01717_01`。未给这些缩略图补造立绘，也未算成“+248 真立绘”。

43 个入选 chara 包内另有 22 张未导出的 `unused_*` 1×1 占位纹理；这类必须同时满足不在容器导出表、RGBA32、数据恰好 4 字节，单独记录且不计入有效纹理。所有真正命名导出的图像仍必须非空、有足够可见像素与颜色。

请求键与容器键严格区分：chara 哈希 `character.images + "_01"`；item 哈希 `iconName`，容器资源使用 `iconName + "_01"`。`item07_0010002`、`item11_0001201`、`item11_0001301` 还各自导出合法 `_91` 立式图，故 759 包含 762 张图。所有路径均是 `md5(UTF-16LE(request_name))`，没有拿 item 行 ID 或 UTF-8 哈希替代。

## 20 首 MP3 全量对账

20 首共 **33,699,647 字节**，逐首保存源 SHA256、ID3 原值和可逆修复后的标题、声道、采样率、码率、完整解码 PCM 指纹、时长、RMS 与峰值。ID3 标题将 UTF-8 字节误存为 Latin-1，修复只用于审阅，不改源 MP3。

表中的“待确认”没有分配 `mm_*`。专辑曲序和文件数字都不能证明 PC 曲目编号，分轨、静音和追加曲目也不能由这 20 首自动补齐。

| 文件 | ID3 轨号 | ID3 标题（修复后） | PC 名称与处置 |
| --- | ---: | --- | --- |
| `BGM _1.mp3` | 2 | 出陣前夜 | **mm_02，波形确证，目标已有** |
| `BGM _2.mp3` | 6 | 幻魔侵攻 | 待确认 |
| `BGM _3.mp3` | 16 | 冥府魔道 | 待确认 |
| `BGM _4.mp3` | 17 | 天下分け目 - 布陣 - | 待确认 |
| `BGM _5.mp3` | 1 | 戦国の夜明け | **mm_01，波形确证，目标已有** |
| `BGM _6.mp3` | 9 | 鬼物語 - 幻夢 - | 待确认 |
| `BGM _7.mp3` | 11 | 鬼物語 - 村落 - | 待确认 |
| `BGM _8.mp3` | 12 | 怒髪衝天 | 待确认 |
| `BGM _9.mp3` | 19 | 大合戦 | 待确认 |
| `BGM _10.mp3` | 20 | 戦国の夜明け - 一門 - | 待确认 |
| `BGM _11.mp3` | 3 | 人世泰平 | 待确认；与 mm_03 相似，未过严格对齐门禁 |
| `BGM _12.mp3` | 4 | 鬼世泰平 | 待确认；禁止当成 mm_12 |
| `BGM _13.mp3` | 5 | 幻世泰平 | 待确认 |
| `BGM _14.mp3` | 14 | 紫電一閃 | **mm_14，PR #152 保留，不封包** |
| `BGM _15.mp3` | 13 | 力戦奮闘 | 待确认；禁止当成 mm_15 |
| `BGM _16.mp3` | 8 | 鬼物語 - 戦痕 - | 待确认 |
| `BGM _17.mp3` | 10 | 鬼物語 - 繁街 - | 待确认 |
| `BGM _18.mp3` | 7 | 鬼物語 - 山河 - | 待确认 |
| `BGM _19.mp3` | 15 | 悪鬼羅刹 | **mm_15，PR #152 保留，不封包** |
| `BGM _20.mp3` | 18 | 天下分け目 - 乱舞 - | 待确认 |

确证基准仅采用 SHA256 与 `pc-source-manifest.json` 相同、AudioClip 名称和 UTF-16LE 哈希路径一致的 PC 原包。统一解码到 8 kHz 单声道，要求三个独立 10 秒窗口相关系数均 ≥0.90、相对延迟漂移 ≤2ms；已有 64kb/s MP3 与 PC 有损编码不要求 PCM 逐字节相等。

- `BGM _1`→`mm_02`：相关系数 **0.98388780 / 0.95757584 / 0.96371661**，延迟 **3515 / 3516 / 3515** 样本。
- `BGM _5`→`mm_01`：相关系数 **0.94425984 / 0.94994765 / 0.95030905**，延迟均为 **3007** 样本。
- `BGM _11` 与 `mm_03` 对齐后为 **0.93647736 / 0.82890367 / 0.85326842**，不通过；只记录相似，不强行定名。
- `mm_16`、`mm_17` 是本服后补包，解码 PCM 与 `mm_02` 相同；不能反过来充当这些名字的原版证据。
- PR #152 曲名对应依据是 ID3 与既有 `config/gacha-raid-media-assets.json` 的 `original_ost` 两项记录；归属保留与封包器硬拒绝双重防冲突。

`repack_mp3` 已提供 MP3→Ogg Vorbis→PC v9/platform-7 AudioClip 能力，来源标为 `repacked_original_client_mp3`，保留“全曲、原 PC 循环点待确认”的边界说明。质量验证使用已确证的现有曲目做 QA 回读，产物仅在 `qa/`，不进入正式载荷。检查每页 Ogg CRC、页序号、BOS/EOS、三个 Vorbis 头、最终 granule、完整非静音解码及转码 SNR；没有可确证且缺失的曲目，因此正式 `bundles/bgm` 没有新增。

## 复现与离线安装

所有源路径必须显式传入；工具及新增测试没有本地盘符默认值。可选离线依赖见 `tools/p1c-treasures-requirements.txt`，不改运行服务依赖。

```powershell
python tools/p1c_local_treasures.py --baseline $env:P1C_BASELINE_ROOT --captured $env:P1C_CAPTURED_ROOT --sound $env:P1C_SOUND_ROOT --original-manifest $env:P1C_ORIGINAL_MANIFEST --ffmpeg $env:P1C_FFMPEG --output $env:P1C_NEW_DELIVERY
python tools/p1c_local_treasures.py --output $env:P1C_TREASURE_DELIVERY --verify
```

安装是**独立发布目录的原子发布**，不是向已有 `bundles` 合并。`--destination` 必须不存在，且与只读基线和来源目录分离。安装前及发布前再次检查所有入选目标在基线中仍缺失，并核对 533 个已有包前像和全部交付 SHA256；任何现存目标、漂移、路径穿越、链接或 PR #152 音乐都会拒绝。创建暂存目录并完成所有复制校验后，只做一次同父目录重命名。

```powershell
python tools/p1c_treasure_delivery.py install --source $env:P1C_TREASURE_DELIVERY --baseline $env:P1C_BASELINE_ROOT --destination $env:P1C_NEW_RELEASE
python tools/p1c_treasure_delivery.py rollback --destination $env:P1C_NEW_RELEASE --archive $env:P1C_WITHDRAWN_RELEASE
```

撤回归档必须是同父目录下的新名称。撤回前验证收据、manifest、全部文件和无额外文件；通过后一次目录重命名撤下整个发布目录，保留全部字节、删除文件数 0。发现用户改动就拒绝撤回。这里的原子性是同一文件系统上的目录可见性，不承诺断电持久性。工具强制拒绝活动运行目录写入，**不会自动改变静态路由或挂载配置**，实际挂载与 PC 回归留待后续授权。

完整离线包另附独立标准库安装器和校验清单；审验器需要本仓库与可选媒体依赖。真实安装演练仅在本批 `qa/` 内完成 802 包发布及撤回，源备份与运行目录保持不动。

## 验证与零冲突边界

- 离线 `--verify`：**802 包，0 issues**；所有容器及 813 张有效纹理逐一重读。
- 专项测试覆盖已有目标拒绝、前像/载荷/证据漂移、单次原子发布与撤回、失败恢复、路径门禁、表映射、空图拒绝、音频指纹正反例、真实 MP3 封包/Ogg CRC 损坏拒绝；真实源均 env-var-only，未配置时 skipTest。
- 专项 unittest：**20 项，0 失败/错误，3 项按条件跳过**；全量 unittest 含真实媒体 opt-in：**1,809 项，0 失败/错误，71 项跳过**，耗时 510.498 秒。真实 MP3 封包与 CRC 损坏门禁已在全量测试执行；跳过项包括未启用的 MySQL、缺少外部源及当前 Windows 无符号链接权限的用例。
- `contract_check`：**402 端点，0 问题**；`check_public_config`：暂存 6 文件及全库 1,351 文件均 **0 findings**；`git diff --check` 无问题。全量日志保留既有弃用及 ResourceWarning，不运行隔离 MySQL。
- 仅新增 P1-C 独立工具、测试与两份独立文档。未修改 `app/transport/static.py`、`port_ps3_*`、PR #150/#151/#152 或 P0/P1-A/P1-B 文件；未合并 PR。

后续只推进尚待确证的音乐映射或单独处理透明主立绘缺口；这些缺口不计为已恢复。接口及业务 handler 本轮没有改动。
