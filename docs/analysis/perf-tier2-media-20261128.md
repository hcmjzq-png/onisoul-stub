# Tier 2 音画离线瘦身工具与验证

本轮仅交付工具、测试和仓库外候选；未安装资源、未重启本地服务、未操作 GUI、未接触云端。UnityRaw 在原 WebPlayer 的播放兼容性、主人音频 A/B 听评与游戏内画面仍待获准部署后的定向验收。

## 构建与回退

使用既有 Python 3.12 分析环境及 `requirements-media.txt`：UnityPy 1.10.18、Pillow 13.0.0、etcpak 0.9.15、numpy 2.5.5；本次 FFmpeg 来自既有 imageio-ffmpeg 0.8.1 的 v9.0.2 二进制。`--ffmpeg` 可显式指定，未指定时先查 PATH，再查已有 imageio_ffmpeg。编码器 SHA256、库版本和所有参数写入私有离线 manifest。

以下路径均为占位符，输出必须位于仓库、原包目录及整个运行目录之外：

```powershell
python -B tools/optimize_pc_media.py build --kind bgm --bundles '<bundle-root>' --output '<offline>/bgm-192k-raw'
python -B tools/optimize_pc_media.py build --kind bgm --compression lzma --bundles '<bundle-root>' --output '<offline>/bgm-192k-lzma'
python -B tools/optimize_pc_media.py build --kind bgm --mode lossless-raw --bundles '<bundle-root>' --output '<offline>/bgm-lossless-raw'
python -B tools/optimize_pc_media.py build --kind textures --bundles '<bundle-root>' --output '<offline>/textures-dxt5'
python -B tools/optimize_pc_media.py verify '<offline>/textures-dxt5' --bundles '<bundle-root>'
python -B tools/optimize_pc_media.py restore '<offline>/textures-dxt5' --bundles '<bundle-root>' --destination '<new-offline-rollback-export>'
python -B tools/report_pc_media.py '<offline>/bgm-192k-raw' '<offline>/bgm-192k-lzma' '<offline>/bgm-lossless-raw' '<offline>/textures-dxt5' --output '<new-offline-report>'
```

`restore` 只向全新的离线目录导出原包，拒绝写回运行目录；工具没有部署、服务管理、数据库或客户端操作入口。每个修改包同时保存内容寻址的原件副本、原件/候选 SHA256、相对路径及验证记录。重复执行同一构建会核对原件和已完成候选并增量继续；改变源目录、参数、编码器或库版本须使用新输出目录。manifest 原子写入，源包构建前后 SHA 必须相同。原件副本和完整音画样例都留在仓库外。

## 音频策略与证据分歧

只选择 mm_14–mm_17 的 UTF-16LE MD5 请求路径，拒绝处理 mm_01–mm_03。默认 libvorbis `-b:a 192k -ac 2 -ar 44100`，不传裁剪、增益或循环修改选项，保留输入音频 metadata。192k 是目标码率，并非固定码率保证；14/15 从 PCM 转有损 Vorbis，16/17 从高码率 Vorbis 再编码，均不宣称数学无损。`lossless-raw` 保留整个 AudioClip 对象字节和音频 SHA，只替换容器。

复用 `port_legacy_media.repack_serialized/pack_pc` 保留 v9 元数据与对象表，只改必要对象数据和偏移/长度；新容器模块补充旧 format 3 UnityRaw。未使用 UnityFS、LZ4 或现代音频字段。LZMA 输出保留已知解压长度，避免旧 WebPlayer 的未知长度分配问题。

**实盘分歧：**任务预设全部 3.5.6f4/CAB；现有新增 BGM 实际是 **3.5.7f6 / CustomAssetBundle-***，巨恶包为 3.5.6f4。工具保留每个原包自己的容器版本、序列化版本、嵌入类型树与 archive 名称，不伪造 3.5.6f4 或重命名 archive；platform=7、container format=3、serialized v9、m_Stream=0 均验证。各包 AudioClip 名称、容器索引和全部其他对象不变。

Ogg 检查 identification header、单流完整页、最终 EOS granule，并用 FFmpeg 完整解码；以最终 granule 计算完整时长，误差必须 <0.05 秒。短合成曲的解码器可能扣除 128 个 Vorbis 首块样本，或输出至多 2048 个尾部 padding，不能把这些当作主动裁剪。

## 纹理策略与质量门禁

默认仅处理 chara、cch、building、giganticRaidBoss、giganticBack 中无 mipmap、宽高均为 4 倍数的单张 RGBA32 Texture2D。`--include <relative-bundle>` 可显式纳入其他非文字大图；font、skillplate、mskillplate、item、scene 目录/对象前缀和 `MONSTER_MSG_NAME_2_*` 永远优先拒绝，原有 DXT1/DXT5 也跳过。其他格式、非块对齐尺寸或有 mipmap 均安全跳过，写明原因。

etcpak BC3 编码后通过 UnityPy 的 PC 解码路径计算指标，源分辨率、m_MipMap、Filter/Wrap、材质、Prefab、所有 PathID、外链和未修改对象原始字节保持。透明像素强制选 BC3 alpha 的精确零项；必要时仅重新拟合该 4×4 块 alpha 端点，RGB 编码不变。默认质量门禁为黑/白背景合成 PSNR ≥30 dB、全图 alpha 最大误差 ≤32/255、源 alpha=0 像素的新非零 alpha 数必须为 0；不合格纹理自动跳过，不静默降标。

RGBA PSNR 会计入完全透明像素的隐藏 RGB；合成 PSNR 取黑/白底中较差结果，更接近可见误差。alpha edge 指源 0<alpha<255 的半透明边缘，全图 alpha 最大误差另行计算。以上指标不能代替全部资产的人工观察。

巨恶菜单默认在 BC3 编码前加入确定性的 4×4 弱有序抖动（RGB ±2，alpha 不变），其余资源默认不加；可显式传 `--dither-strength 0..3`。离线观察发现“大善仁”暗红渐变在普通 BC3 下虽有 41.29 dB 合成 PSNR，仍可见块状色带；加入弱抖动后为 40.94 dB，渐变明显更连贯，白字形状与透明边界保持。这说明不能仅按全图 PSNR 挑选画面。Pillow DXT5 对比候选 alpha 最大误差为 47，被默认 32 门禁拒绝，未采用。

giganticBack 必须原来就是 empty-root，遇到 renderer/material/mesh/shader 直接拒绝。文字名牌对象整段原始字节不改，因此左上 512×128 固定槽的透明边界不可能被本工具扩大。菜单图中的名牌随原画整体编码，另在视觉样例中检查字边。纹理包保留 LZMA；GPU 载荷下降 75% 不等于 HTTP 包体必然下降 75%。

`port_building_bundle.py` 与 `build_gigantic_compat_media.py` 已评估：它们的现有交付 proof、像素 SHA 与 `verify_media` 明确要求原像素/RGBA32，本轮不改这些来源证明协议。新工具作为它们完成后的显式可选后处理：将它们输出的离线资源根作为 `--bundles` 输入，输出到另一个离线目录，可避免以后将 RGBA32 版本直接作为最终候选。巨恶构建器已保留资源族目录；单建筑构建可把 `--out` 指向 `<review>/building`，再传 `<review>`；平铺建筑包也可通过逐个 `--include <hash>.unity3d` 显式纳入。默认保留上游原图证明，新增独立 BC3 证明和回滚，不影响现有构建调用者。

## 实测结果

以下均来自原件只读与仓库外候选，单位 B 为字节，MiB=2²⁰ B；计时为同机 Python 3.12 对内存中整包的一次容器提取，Raw 时间仍含复制，不含磁盘、反序列化、音频解码或原生 WebPlayer 加载。未用这些数值推算 FPS。

### 四首 BGM

| 曲目 | 原包 B | 192k Raw B | 192k LZMA B | 原 LZMA ms | Raw提取 ms | 回退LZMA ms | 完整秒数 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| mm_14 | 26,719,287 | 3,826,480 | 3,836,618 | 1,128.98 | 1.32 | 154.04 | 166.120 |
| mm_15 | 33,406,710 | 5,126,712 | 5,142,815 | 1,375.12 | 1.31 | 212.08 | 207.320 |
| mm_16 | 9,685,462 | 3,941,552 | 3,949,204 | 377.63 | 2.19 | 156.52 | 168.533333 |
| mm_17 | 10,694,755 | 4,498,060 | 4,503,414 | 417.42 | 1.29 | 173.77 | 191.080 |

默认四包合计 **80,506,214→17,392,804 B，减少78.40%**；四首时长和解码帧数差均为 0。完整解码波形 SNR 分别 25.65/25.22/23.85/25.02 dB，RMS变化 -0.00014/+0.00202/-0.01023/-0.00148 dB；波形 SNR 不是主观听觉评分，完整曲目 A/B 已导出，听评待主人确认。

无损 Raw 四包分别 29,307,936 / 36,575,616 / 9,632,680 / 10,637,264 B，原音频与整个 AudioClip 对象字节保持。14/15 因去掉 LZMA 而变大，16/17 略缩小。**回退实测154–212 ms，未达到任务预估的全部≤150 ms**；默认 Raw 确实不含 LZMA 解压步骤，原生兼容仍待实机验收。192k 高码率 Ogg 再编码的包体仅约2.4倍瘦身，未把“3–8倍”当作每首必达承诺。

### 全量纹理候选

实盘五目录共1,293包/1,634张纹理：1,236个包有变更，**1,376张通过质量门禁并压为DXT5**；54张未过PSNR/alpha门禁、22张非4倍数、2张giganticBack文字名牌、180张既有压缩/其他格式均保留。物理资源和上游来源证明不变，兼容图不能因此改称原画。

| 分组 | 变更包 / 纹理 | 变更纹理载荷 MiB（前→后） | 整个目录包体 MiB（前→后，含保留项） |
| --- | ---: | ---: | ---: |
| chara | 916 / 1,054 | 3,684.25→921.06 | 221.88→84.22 |
| cch | 39 / 41 | 156.31→39.08 | 9.92→2.80 |
| building | 277 / 277 | 95.25→23.81 | 14.67→10.00 |
| giganticRaidBoss | 2 / 2 | 16.00→4.00 | 1.07→0.26 |
| giganticBack纯画面 | 2 / 2 | 2.00→0.50 | 0.16→0.09 |

变更纹理载荷合计 **4,145,872,896→1,036,468,224 B，节省3,109,404,672 B（2.896 GiB），恰为75%**。五目录实测磁盘包体 **259,734,445→102,106,961 B，减少60.69%**。这是全资产累积载荷与磁盘量，既不去重跨包重复图，也不表示游戏同时占用这些显存；按同日体检的五目录全纹理载荷基线（包含未修改项）估计装载总载荷由4,236,689,496降至1,127,284,824 B，降约73.39%。实际场景峰值显存尚未采样。

全1,376张通过项的最差合成PSNR **30.02718 dB**，alpha边缘/全图最大误差均≤31，源透明像素的新非零alpha总数 **0**。所有包保留原分辨率、mipmap与采样设置。2张giganticBack名牌原始对象SHA完全保持、仍为empty-root无渲染器。

### 六张必需视觉样例

已逐对查看原尺寸前后图：两张立绘未见明显新增色带或透明毛边，原件已有黑底拼片保持；两栋建筑的瓦、树叶、轮廓未见明显锐度下降；两张巨恶菜单采用上述弱抖动，暗部未见原普通BC3的明显块带，白字笔形可辨。局部仍有DXT量化差异，不宣称像素无损。原客户端缩放/混合后的效果未验。

| 样例对象 | 原尺寸 | 合成PSNR dB | Alpha边缘最大误差 | 透明泄漏 |
| --- | --- | ---: | ---: | ---: |
| chara1_00278_01_3_01 | 1024×1024 | 43.12752 | 31 | 0 |
| chara1_00013_01_3_01 | 1024×1024 | 42.93617 | 31 | 0 |
| building00273 | 512×256 | 39.19392 | 31 | 0 |
| building00174 | 256×256 | 41.51172 | 29 | 0 |
| giganticRaidBoss_00001_01 | 2048×1024 | 38.62086 | 28 | 0 |
| giganticRaidBoss_00002_01 | 2048×1024 | 40.94327 | 29 | 0 |

私有离线证据包含 `report-final/index.html`、`summary.json`、`selection.json`（推荐4首Raw音频+1,236个纹理包，共1,240条，逐条关联SHA与原件回滚副本）、三个BGM变体manifest、全量纹理manifest和两张巨恶修订manifest。报告按后传入的纹理目录覆盖相同相对路径；普通BC3巨恶仅留作比较，最终选择来自弱抖动批次。只重构这两包，不重做已通过的其他纹理。

## 质量门禁与剩余验收

- 4首BGM × 3模式共12包，UnityPy回读、头/版本/平台/AudioClip和时长校验通过；全量纹理1,236包及巨恶修订2包分别verify通过，解析错误0，源文件SHA一致。
- 新增8项合成单测覆盖转码参数/完整时长、Raw/LZMA、类型树/对象字节、可重复编码、黑白名单、块对齐、名牌/empty-root、透明泄漏与PSNR拒绝、路径/运行目录保护、增量、回滚及篡改检测；相关集成14项通过。
- 协议契约402端点/392调用边/111批次，问题0；生产TableCatalog 708/710，只有既有缺表 `combo.json`、`strategy_battlefield.json`，无额外校验问题。
- 首轮全量2,312项出现2个既有旧断言失败：仍将已挂载的随机探索getQuestEncountWorks列为占位，且要求后续物语返回占位错误。仅更新两份集成测试，保留未实现模式拒绝和鉴权前零DB访问断言，未改业务代码；修正后全量 **2,312项 / 643.983秒 / 0失败 / 125项按既有环境条件跳过**，新增巨恶弱抖动后媒体8项定向测试另行通过。
- 防泄露全仓扫描1,539文件0发现；两次代码暂存扫描分别2文件/7文件0发现，暂存差异人工检查及 `git diff --check` 通过，Git历史未扫描；资产/音频/原件副本不入库。仓库无远程CI配置，本轮以这些本地门禁为准。

PR #178复审：协调者回报DeepSeek为0项P0、0项P1；按复审意见在写入settings前规范化include路径，补充合成报告manifest测试，并清理JSON写入失败时的临时文件。小修验证为 `test_perf_tier2_media` **11项通过**、契约检查0问题；覆盖 `./` 路径的verify/restore/增量等价性、报告候选覆盖/统计/回滚索引、写失败后旧manifest保持与临时文件清理。

合入PR #176后的 `origin/main`（35f0fc7）：仅两份旧集成测试发生冲突，保留随机探索鉴权及物语后续章节/未知模式拒绝边界；宽屏与媒体功能均保留。冲突文件两组测试和媒体专项共 **17项通过**，使用普通merge提交与push。

剩余工作：owner合并后另行备份和部署；既有本地客户端只做一次定向UnityRaw播放/循环及典型BC3画面验收。未进行云端部署或配置修改。

## 文件定位

| 文件 / 行 | 改动 |
| --- | --- |
| [legacy_pc_container.py:40](../../tools/legacy_pc_container.py#L40) | 旧format3容器读写，已知长度无EOS兼容 |
| [optimize_pc_media.py:190](../../tools/optimize_pc_media.py#L190) | BGM、BC3、质量门禁、增量与离线回滚 |
| [report_pc_media.py:53](../../tools/report_pc_media.py#L53) | 选择索引、完整音频/视觉QA、全量指标 |
| [test_perf_tier2_media.py:65](../../tests/test_perf_tier2_media.py#L65) | 11项合成媒体与保护规则测试 |
| [test_parallel_342_integration.py:27](../../tests/test_parallel_342_integration.py#L27) | 同步已挂载随机探索读接口预期 |
| [test_research331_b_integration.py:35](../../tests/test_research331_b_integration.py#L35) | 物语后续章节/随机探索鉴权与占位模式边界 |
| [系统台账:193](../project-status/README.md#L193) | S12.2离线交付与待验收范围 |
| [工具索引:54](../../tools/README.md#L54) | 使用入口与只写离线目录范围 |
