# 全服体检 Batch 3-B：魂签、恶鬼与战斗音乐离线构建

日期：2026-11-27；代码基线：`origin/main 30a37f440cee4e7d9818cf24be30b754ae905c33`。

已在仓库外生成 **324 个 UnityWeb PC 包，100,582,210 字节**，覆盖全部缺失或残缺目标。
本批只新增配置、构建器、测试和本报告四个文件；没有修改任何既有仓内文件，未安装资源、未改数据库、未接触云端、未操作 GUI、未合并 PR。
这是一份离线媒体交付，不代表原 PC 已播放验收。

## 实盘范围及口径

读取 `D:/OniSoul-Local/assets/pc/tables/` 的五张开放奖池表，以及 `item01.json`、
`character.json`、两张名称表、`onoff_table.json`、`raidBoss.json`、`music.json`。
奖位通过 `item01.parameterId` 关联角色，只纳入启用、正权重的武将奖项；五池共 233 个武将奖位，去重后为 208 个 G1 包。
147 个首领对应 137 个去重 G1 立绘。

客户端证据来自 `E:/oni-soul/work/decompiled/`：

- `onikujiChara.cs:24-40`：抽签以 G1 包前缀请求 `_3_01`。
- `CharacterTableAccessor.cs:29-39,115-153`：小卡 `_1_02`、出场卡 `_1_03`、立绘 `_3_01`；角色包按 `images + _01` 请求。
- `CharacterTableAccessor.cs:135-141`：同角色 G1 立绘允许 `chara` → `cch` 命名空间对应；仅重命名，不裁剪、不缩放。
- `RaidBossTableAccessor.cs:29-48`：首领请求名包含完整 `_01_3_01`；其请求哈希不能套用武将包前缀。
- `AssetPathConverter.cs:211-225` 与存量文件实测：目录按资源族区分，请求名使用 UTF-16LE MD5。

“存量有效”要求容器键实际指向同名、PC 平台的纹理，且解码后有可见像素、不是纯色图。
该计数表达结构和可见性通过，不把未经来源鉴定的历史派生图额外宣传成新抢救原画。
`repacked_original` 的原画声明针对三张必需纹理：输入解码 RGBA 与输出 RGBA 的 SHA256 完全相同。
角色模板额外保留的 `_1_01` 头像按配置 `[128, 128]` 从立绘居中裁剪、LANCZOS 高质量缩放，
清单的 `auxiliary_texture_policy` 明确说明其为派生预览，`auxiliary_verification` 单独记录其对象名、尺寸、可见像素和像素 SHA256。
三张必需纹理保持原尺寸和原像素，头像的派生处理不改变原画声明范围。

## 五池前后对照

以下按奖位计数，跨池重复武将保留各自奖位，不能与去重包数相加。

| 奖池 | 武将奖位 | 原有规范路径 | 原缺包 | 原三对象完整可见 | 新完整原画包 | 含可见 COMPAT 替补 | 审阅覆盖 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| lottery_oni | 85 | 64 | 21 | 15 | 1 | 69 | 85 |
| lottery_turf_war | 44 | 30 | 14 | 3 | 0 | 41 | 44 |
| lottery_green | 74 | 63 | 11 | 5 | 1 | 68 | 74 |
| lottery_yellow | 16 | 4 | 12 | 3 | 0 | 13 | 16 |
| lottery_black | 14 | 11 | 3 | 0 | 0 | 14 | 14 |
| 合计（奖位） | 233 | 172 | 61 | 26 | 2 | 205 | 233 |
| 去重 G1 包 | 208 | 166 | 42 | 22 | 2 | 184 | 208 |

**新发现的分歧：**原“缺 61/233 包”统计成立，但没有覆盖 146 个已存在却缺少必需对象的奖位。
例如 `chara1_00171_01`（上泉信纲）存量包只有 `_3_01`，缺 `_1_03`、`_1_02`。
本工具同时补齐这类残缺包，因此生成 186 个武将包，远多于 42 个去重缺路径包。

完整抢救的两包是大久保忠世 `chara1_00659_01`、蒲生贤秀 `chara1_00726_01`。
三张纹理均取自 `E:/oni-soul/客户端缓存武将_15人60张.zip` 的同名 PNG，按原尺寸无损重封。
该 ZIP 为 6,880,353 字节，SHA256：
`9268ae312b5b2474f1ed775b9508f290334756c9089c6f722ae9709228823d9e`。
每个成员名、归档 SHA256、成员 SHA256、源像素 SHA256 和输出像素 SHA256 均在离线清单逐对象记录。

部分原图仍可保留的包按对象混合处理：原图保持像素不变，只有缺失对象生成姓名及 `COMPAT` 卡。
整包只要存在替补即标 `visual_fallback`。最终 694 张必需纹理中，148 张保留原图，546 张为明确标识的替补。
没有生成透明空图或白卡。已检查 160×224 小卡与 512×768 首领预览，姓名和 `COMPAT` 均清晰可读。

## 恶鬼首领前后对照

| 范围 | 行数 | 去重立绘 | 存量有效 | 新原画抢救 | visual_fallback | 审阅覆盖 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| raidBoss G1 | 147 | 137 | 1 | 0 | 136 | 137 |

**与任务基线的分歧：**按本次实盘及客户端完整请求名核对，只有 `cch2_00148_01_3_01` 存在且可用；
不是基线中的 2 张。因此本批补 136 张，而非 135 张。
其余首领未找到具备准确对象身份的原图，生成原名称表真名与 `COMPAT` 立绘，全部标 `visual_fallback`。
清单保留每个去重立绘对应的全部首领 ID，没有把 147 行误计成 147 种图。

## mm_14 / mm_15 原曲抢救

扫描具名 Unity 对象时没有找到原 PC `mm_14/mm_15` 包；继续追查本机原盘后，在台服告别资料中找到原版 OST APE。
实盘 `music.json` 中 `music_versus.fileName=mm_14`、`music_king01.fileName=mm_15`；
原版 OST 第 14、15 曲分别为《紫電一閃》《悪鬼羅刹》。依原 OST 曲序及用途建立映射，清单记录 `mapping_basis`。
原 PC 编码字节及循环点没有恢复，OST 完整曲目和客户端循环版本的一致性仍待原 PC 批次验证。

原曲目录为：
`D:/BaiduNetdiskDownload/鬼武者魂台服最后的告别/Capcom - 鬼武者Soul オリジナル_サウンドトラック/`。

| 目标 | 原版来源 | 输入字节 | 输入 SHA256 | 最终 provenance |
| --- | --- | ---: | --- | --- |
| mm_14 | 14. 紫電一閃.ape | 18,534,967 | `5e54925f65e0cec6e8284e836d4617793b35bcdca80892683b6c123e26565348` | repacked_original |
| mm_15 | 15. 悪鬼羅刹.ape | 24,103,651 | `b4c0e420f4866cd60d9bc7fb9d5dd05aad183ea3d60264d9348f8a890861cc68` | repacked_original |

APE 原头确认 16-bit、双声道、44,100 Hz。工具只解码为相同 PCM16，无重采样、增益处理或有损编码，
以 WAV / AudioClip type 20 重封。输入头声明的样本数与实际解码输出严格一致：

| 目标 | 每声道帧数 | PCM SHA256 | 输出 bundle 字节 | 输出 SHA256 |
| --- | ---: | --- | ---: | --- |
| mm_14 | 7,325,892 | `1d3144a073bcf969927bbe25f86607ceba406dc4647813e79bf31af4f006ecc9` | 26,719,287 | `41eeb09b0d9ede159b7726f84e0433670515775de34d802b29aac4f56a045ab7` |
| mm_15 | 9,142,812 | `1e0df149afcbbfaa4716a4fa1b443f09797f96a1eb68508565825e49590a9bb5` | 33,406,710 | `1bc99386140d3032cb165b5f194bf3f08477fb2ce011693bea33013953973c24` |

定位并修正过一个实际解码问题：FFmpeg 从不可寻址的 APE 管道读入时可能只解出部分样本却退出 0；
构建器改用只读源文件路径，并以 APE 头的精确样本数兜底，已加入合成回归测试。

最终交付没有音频替补。若用户提供的原盘中没有目标曲目，工具仍支持真实 PC `mm_02→mm_14`、`mm_03→mm_15` 的字节原样过渡包，
明确标 `audio_fallback`、`source_bundle`、`reversible: true`；`--original-only` 禁止生成此类替补。
WAV 载荷比原 OGG 更大，原 PC 的实际播放、循环及内存表现仍待后续客户端批次验收。

## 原盘覆盖与来源限制

离线 `source-inventory.json` 记录 **40,586 个候选文件**的精确绝对路径、字节数及 SHA256，
并区分显式原盘根与仅盘点的派生目录。`gacha-raid-media-manifest.json` 同时嵌入盘点记录，逐包记录请求哈希、来源类别和对象验证结果。
只有来源明确、对象名准确的内容用于原画重封；不以“同名角色的另一版本”猜测替代缺失卡。

| 精确来源路径 | 本轮只读覆盖 |
| --- | --- |
| `D:/OniSoul-Local/assets/pc/bundles/chara`、`cch`、`bgm` | 现行实盘包、完整性检查与原图保留 |
| `D:/OniSoul-Local/assets/pc/converted` | 不存在，记录探测结果 |
| `D:/OniSoul-Local/assets/pc/bundles/converted/pr69/index.json` | 12,162 条派生媒体索引，目标对象匹配 0；未冒称原盘 |
| `C:/RPCS3/dev_hdd0/game/NPJB00304/USRDIR/Media/Raw` | 10,462 个原 PS3 包，实际内容族为语音、建筑及场景，无目标具名对象 |
| `E:/oni-soul/downloads`、`E:/oni-soul/10-原版客户端` | 原 Android 归档与原客户端数据 |
| `E:/oni-soul/work/and_data`、`E:/oni-soul/work/official_cache`、`E:/oni-soul/work/webcache` | 解出的 Android 序列化文件和原 PC 缓存 |
| `E:/oni-soul/work/apk_current.apk`、`installed_base.apk` | 额外本机 APK，未发现目标对象 |
| `E:/oni-soul/美术资源` | 原美术包及已解出的同名 TGA；有证据的 G1 CCH 立绘命名复用 |
| `E:/oni-soul/客户端缓存武将_15人60张.zip`、`武将卡_提取_2136张.zip` | 归档成员；不把编号/未知名称图片猜配成协议对象 |
| `E:/oni-soul/鬼武者魂/cache`、`D:/鬼武者魂/cache` | Qt 缓存响应体只读解析；`E:/oni-soul/cache` 空候选 |
| `D:/onisoul/assets/pc/bundles` | 另一份已有 PC 包来源，不启动实例 |
| `E:/oni-soul`、`E:/oni-soul-recovered-20261112-0109` | 全树候选指纹盘点；历史生成品、图库和补丁不自动升格为原画 |
| `D:/BaiduNetdiskDownload/鬼武者魂台服最后的告别` | 20 首 APE、查看器图片与其余图片；未凭名称/曲序猜配武将版本 |
| `D:/BaiduNetdiskDownload/鬼武者魂台服最后的告别.7z` | 3,094,721,579 字节；SHA256 `db6c49babdb7233d6c74b5e6e20158e5092bb33dafbf3d0bc6f968ba7d2c8e22` |
| `D:/BaiduNetdiskDownload/鬼武者魂立绘查看器（整合版）.7z` | 1,691,367,268 字节；SHA256 `d5548ed847ac6b453e8adf54dede932427f13d190787dd4e2a39a1f612fc9495` |

关键归档指纹：

| 文件 | SHA256 |
| --- | --- |
| `E:/oni-soul/downloads/gwzsoul_1.00.15_20140217.apk` | `4c8546829e6c444331e672c8300f5f53ae883a08f902e5d79a699bc192cdb79c` |
| `E:/oni-soul/downloads/onisoul_1.00.13.apk` | `35ccbb174c396939eafb9847b1f8e9a2c9eef313f9e04b9aaf024fcc2c6616bb` |
| `E:/oni-soul/downloads/onisoul_1.00.18.apk` | `38ebe7df34a03034a8c3464d24862555e974958cbcb300effa0ae608fd6e0021` |
| `E:/oni-soul/ps3/NPJB00304_OnimushaSoul_JP.pkg` | `c8a19a789468b6674f643a46c496ea9b22d1510f9dd82f3fe3aae52e548aad3c` |
| `E:/oni-soul/美术资源/1.6G鬼武者页游U3D版卡牌2D全套资源下载-UI界面，头像，卡牌，角色.rar` | `0d098641c68a2671ecbe712e6e6f711a854aede81fb77dc786db50b7c6a396ad` |
| `D:/OniSoul-Local/assets/pc/bundles/converted/pr69/index.json` | `c8068dbf604b5490f77b4cb719475002914402100f2465e58e9bfce7940bc385` |

归档限制如实保留：构建器对 PKG/RAR/7z 记录原文件指纹，使用既有已解出原盘目录读取内容；不安装或运行新的客户端。
Windows bsdtar 列出美术 RAR 的 2707 项（2705 张 TGA，未见 mm_14/mm_15），但再次抽取样本报 `Invalid PPMd sequence`；
因此没有声称本轮重新解压成功，使用已有同名 TGA 并单独记录其指纹。
两个 7z 的目录可读取，查看器图使用自己的编号及姓名体系，缺少到全部协议 ID 的可靠版本对应，仍保留替补。
扫描过程中可解析原盘的对象读取错误为 0；不透明归档限制与候选原图解码拒绝另列，不用“0 错误”掩盖来源缺口。

## 使用、分类开关与撤回

离线交付根：`D:/onisoul-analysis/gacha-raid-media-review-20261127/`。
媒体仅在其 `bundles/` 下；仓库不提交任何媒体二进制。

复用本轮指纹盘点进行新构建（所有源目录只读，输出必须为全新空目录）：

```powershell
python tools/build_gacha_raid_media_assets.py --tables <tables> --bundles <existing-bundles> --inventory <review>/source-inventory.json --font <cjk-font> --ffmpeg <ffmpeg.exe> --output <new-review>
python tools/build_gacha_raid_media_assets.py --verify-manifest <new-review>/gacha-raid-media-manifest.json
```

不复用盘点时，重复传入 `--source-root <original-root>`；`--survey-root <derived-root>` 只记录来源，不信任派生物。
原版 OST 以配置中的精确曲目名匹配，转换前校验 `music.json` 对应键；单独修改名称不能凭空证明原曲身份。
`--category gacha_chara`、`--category raid_boss`、`--category battle_bgm` 可单独或组合构建，
`--disable-category <category>` 排除某类；完整盘点缓存可供任意分类子集复用。
`--original-only` 只输出完整原画包和原曲，对残缺原图保留 `unresolved` 记录，不生成任何替补。
若普通完整构建仍有 unresolved，CLI 非零退出，避免“清单能读”等同于覆盖完成。

安全边界：拒绝仓库内输出、源目录及其祖先/子目录重叠、运行目录重叠、非空审阅目录覆盖；
选择过的原盘文件在使用前重新核对 SHA256。清单拒绝越界路径、错误请求哈希、重复或漏列包、字节/摘要不符、错误容器指针及全透明/纯色纹理。
生成武将包的 `_1_01` 同时校验声明尺寸及独立对象读回；损坏清单缺键、类型错误或非法 JSON 时，CLI 输出简短错误并非零退出，不打印 traceback。
`audio_scope` 已由构建器正式写入所有新清单，说明逐对象来源、OST 映射依据、原 PC 编码/循环点未从 OST 恢复及客户端待验状态，不依赖构建后手工补字段。

本 PR 不修改 `patrol_assets.py` 或任何静态路由。后续与 PR #139 合并后，覆盖层仅在本地显式启用时引用本清单，
按清单 category 选择根路径，先查覆盖目录，再回落原目录；默认关闭。
一键撤回就是清空覆盖层的这个根路径配置，或将离线目录改名为 `.disabled`；原资源从未覆盖，无需回写和数据库迁移。
覆盖层开关名称及接入代码留待后续 PR，本文不假称当前已存在运行开关。

## 验证结果

| 检查 | 本轮结果 |
| --- | --- |
| `python -S -m unittest tests.test_audit_batch3_media_builder -v` | 16 项，0 failures / 0 errors，2 项按预期 skip（实盘变量与 Pillow 均未提供）；无 site-packages |
| 无实盘环境变量的新增测试模块 | 16 项通过，实盘项按预期 skip 1 项，0 failures / 0 errors；`unittest-media-no-env.log` |
| `python -m unittest discover -s tests` | 1625 项，0 failures / 0 errors，72 skipped，185.492 秒；日志在审阅目录 `unittest-full.log` |
| 注入 `ONISOUL_MEDIA_REVIEW_DIR`、`ONISOUL_REAL_TABLE_DIR` 后新增测试模块 | 16 项全部通过，无 skipped，21.018 秒；`unittest-media-real.log` |
| `--verify-manifest` | 324/324 包通过字节、SHA256、容器、可见性、原画像素/原曲 PCM 一致性及 186 个派生头像尺寸检查 |
| 重建前后对比 | 186 个生成头像均为可见的 128×128；694 张必需纹理与 2 个 AudioClip 的逐对象摘要不变，`audio_scope` 正式生成；`avatar-review-validation.json` |
| `python tools/contract_check.py` | 402 端点、392 边、111 批次，0 issues |
| `python tools/check_public_config.py` 及 `--staged` | 全仓 1323 文件 / 本轮暂存 3 文件，均 0 findings；`git diff --cached --check` 通过，PR 相对 main 仍仅原白名单 4 个纯文本文件 |

实盘环境变量仅在验证进程注入，没有在测试文件中写死任何本机 D:/ 或 E:/ 默认路径。
全量日志里的“云端正式服 已校验，版本 fixture”来自既有单测夹具，未执行真实云端操作；MySQL 集成测试保持未启用。
原 PC 的真实显示、音频播放和循环，以及覆盖层正式接入，留待合并后的客户端批次验收。
