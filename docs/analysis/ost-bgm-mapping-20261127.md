# Item #49：20 首 OST 对齐与巨恶 BGM 候选离线封包

2026-11-27；基线 `origin/main 71c85677ea28673505dc05956ff370c3f1821d66`；关联系统 S12.2／S12.3。

**20 首官方 MP3 与 APE 已通过音频指纹一一对齐；优先推荐试听 mm_16《冥府魔道》、mm_17《天下分け目 - 布陣 -》，两者均为“原版待听音确证／推荐候选”。**
两包已经离线实封并通过 UnityPy 与 FFmpeg 回读，没有安装或修改运行目录。
本交付只包含两个独立工具、专属测试及本报告四个文本文件；PR 留给 owner 审批合并。

## 证据与限制

只读来源为任务指定的 20 首 APE、`<local-runtime>/Client/sound/BGM _1..20.mp3`、
`<local-runtime>/assets/pc/bundles/bgm/`、`tables/music.json`，及
`D:/onisoul-analysis/country-select-20261115/pc/` 的消费代码。
APE 原目录是 `D:/BaiduNetdiskDownload/鬼武者魂台服最后的告别/Capcom - 鬼武者Soul オリジナル_サウンドトラック/`。
工具参数均显式传入，不内置本机资源位置。

- **bundle 证据**：`music.json` 中 `music_king02.fileName=mm_16`、`music_operation.fileName=mm_17`。
  `BattleEventListBase.cs:755-757` 的 Gigantic 分支选择前者；`giganticRaidBossScene.cs:135` 选择后者。
- **新发现**：`RaidBossScene.cs:96`、`siegeBriefMenu.cs:125`、`StrategySelect.cs:122`、`vsSetting.cs:157` 也调用 `music_operation`。
  因此 mm_17 是多个玩法共用的战前菜单音乐，不能仅根据“巨恶”二字选一首最激烈的战斗曲。
- `SoundPlayer.cs:436-462` 实际走 `getBgmPath`／`bgmPreLoadStart` 的 bundle 分支，`SoundPlayer.cs:424` 生成 `.unity3d` 请求。
  同文件较早的 `.ogg`／`GetAudioClip` 辅助分支不能替代这一消费证据。
- **录音身份确认**：mm_01／02／03 分别是 OST 01／02／03；mm_14／15 当前载荷分别是 OST 14／15。
  后两包来自既有 OST 重封，因此 1.000000 的分数证明当前载荷身份，**不构成官方原映射的独立证据**。
  同号推断有三个存量原曲锚点；其余曲目的场景分配仍标待验证。
- **来源分歧**：任务提到 PR #152；[该 PR](https://github.com/hcmjzq-png/onisoul-stub/pull/152) 的 BGM 交付复用
  [PR #146](https://github.com/hcmjzq-png/onisoul-stub/pull/146)，实际是 APE → PCM16 WAV／AudioClip type 20，并非 Ogg。
  本次容器复用 `tools/port_legacy_media.py` 的已验证 UnityWeb／v9 重封函数；Ogg 规范来自同文件的 `transcode`：
  `libvorbis q10`、bitexact、`m_Format=2`、`m_Type=14`、无增益／重采样。
  详见[既有媒体报告](audit-batch3-media-builder-20261127.md)和[战斗交付报告](battle-vfx-wave1b-20261127.md)。

**无损描述仅指 APE 原盘和解码所得 PCM；本工具按任务要求输出 Ogg Vorbis，有损，不能称输出音频逐样本无损。**
完整 OST 的首尾、时长全部保留，没有恢复原 PC 循环点，也没有把纯静默替补当成音乐。
本次没有操作客户端 GUI 或播放原 PC；“试听推荐”是给 owner 的核对起点，不声称已由人耳确认官方原映射。

## 指纹方法与结果

`tools/audit_ost_bgm_mapping.py` 对全部 20 APE、20 MP3、7 个已装 AudioClip 做离线比较：

1. 仅分析副本解码为 mono／8 kHz PCM16，1024 点 Hann FFT、800 点步长，即每 0.1 秒一帧。
2. 80–3900 Hz 分成 24 个对数功率频带；去掉逐帧共同增益及每带长期均值，并按带标准化。
   RMS 对数包络取导数，避免同一 OST 制作习惯的共同淡出产生假高分。
3. 用 FFT 实现沿时间轴的归一化互相关，至少覆盖较短录音的 60%，且不少于 10 秒；
   总分 `0.85 × 频谱形状相关 + 0.15 × 包络导数相关`。偏移以“左录音相对 APE”的 0.1 秒网格表示。
   这是相似度，**不是正确概率**；不能用它计算缺失原曲与场景的匹配概率。
4. 保存所有 20 候选分数／排序、偏移、重叠时间、文件 SHA256、分析 PCM／特征 SHA256；不只保存赢家。
   本轮 20 首 MP3 的赢家覆盖全部 20 首 APE，TIT2 与 APE 文件名逐首一致；最低赢家分数 0.763793，
   最小领先次选 0.581676，所有赢家偏移 +0.1 秒；MP3 解码时长通常较 APE 多约 0.26–0.28 秒。

另定位了 ID3 格式问题：本机 20 个 TIT2 均声明编码 `0`（Latin-1），实际文本为 UTF-8 日文。
解析器先做严格 UTF-8 解码，不成功才按声明的 Latin-1；没有 `errors=replace`，没有回写标签。
单测也保留了标准 UTF-16 日文标签用例。

| 当前逻辑号 | 音频实际对应 OST／MP3 | 长度（秒） | 赢家总分／次选 | 最佳偏移／重叠（秒） | 证据解释 |
| --- | --- | ---: | --- | --- | --- |
| mm_01 | 01 戦国の夜明け／MP3 5 | 106.436 | 0.950988／0.140094 | -0.3／106.4 | 存量原曲身份确认 |
| mm_02 | 02 出陣前夜／MP3 1 | 154.012 | 0.887809／0.140980 | -0.4／153.9 | 存量原曲身份确认 |
| mm_03 | 03 人世泰平／MP3 11 | 118.912 | 0.903834／0.117671 | -117.3／118.8 | 对上 OST 后段／重复段；并非完整 OST 长度 |
| mm_14 | 14 紫電一閃／MP3 14 | 166.120 | 1.000000／0.097619 | 0.0／166.0 | 已知派生 WAV 重封；不独立证明官方逻辑映射 |
| mm_15 | 15 悪鬼羅刹／MP3 19 | 207.320 | 1.000000／0.100540 | 0.0／207.2 | 同上 |
| mm_16 | 02 出陣前夜／MP3 1 | 154.012 | 0.887809／0.140980 | -0.4／153.9 | mm_02 克隆占位，非巨恶原曲证据 |
| mm_17 | 02 出陣前夜／MP3 1 | 154.012 | 0.887809／0.140980 | -0.4／153.9 | 同上 |

mm_02／16／17 的 `m_AudioData` SHA256 完全相同：
`2e57e794d5e8bcf3ecdb116004d801b1f144793602fe4356d8373e0084d12095`。
容器／对象重命名没有改变这段载荷；没有拿包文件 SHA 的差异冒充换曲。

## 完整 20 曲对照

日文名来自上述 TIT2 与 APE 文件名双向核对；中文是本报告自译，**不是官方中文曲名**。
时长为 APE 全曲解码时长（秒，小数三位）；MP3 列写实际 `BGM _N.mp3` 中的 N，不能按 N 选同号 APE。
除五条“当前身份确认”外，逻辑号均为**推荐候选／待验证**，不假称已恢复整张官方配曲表。

| OST | 日文原名 | 中文自译 | 秒 | MP3 N | MP3→APE 总分 | 当前确认或推荐游戏场景 |
| ---: | --- | --- | ---: | ---: | ---: | --- |
| 01 | 戦国の夜明け | 战国的黎明 | 109.653 | 5 | 0.855796 | 当前身份确认 mm_01／music_promotion |
| 02 | 出陣前夜 | 出征前夜 | 304.920 | 1 | 0.874733 | 当前身份确认 mm_02／music_utility；已占用 |
| 03 | 人世泰平 | 人世太平 | 240.560 | 11 | 0.928498 | 当前身份确认 mm_03／music_map_hum |
| 04 | 鬼世泰平 | 鬼世太平 | 220.067 | 12 | 0.916121 | 候选 mm_04／music_map_oni，鬼阵营主城 |
| 05 | 幻世泰平 | 幻世太平 | 247.240 | 13 | 0.918982 | 候选 mm_05／music_map_gen，幻魔阵营主城 |
| 06 | 幻魔侵攻 | 幻魔侵攻 | 223.320 | 2 | 0.820234 | 候选 mm_06／music_invade，侵攻 |
| 07 | 鬼物語 - 山河 - | 鬼物语·山河 | 210.987 | 18 | 0.874469 | 候选 mm_07／music_grass，山河探索 |
| 08 | 鬼物語 - 戦痕 - | 鬼物语·战痕 | 215.280 | 16 | 0.925804 | 候选 mm_08／music_historic，历史战场 |
| 09 | 鬼物語 - 幻夢 - | 鬼物语·幻梦 | 191.307 | 6 | 0.873039 | 候选 mm_09／music_bizarre，异境探索 |
| 10 | 鬼物語 - 繁街 - | 鬼物语·繁街 | 167.987 | 17 | 0.858613 | 候选 mm_10／music_town，城镇 |
| 11 | 鬼物語 - 村落 - | 鬼物语·村落 | 197.013 | 7 | 0.920622 | 候选 mm_11／music_village，村落 |
| 12 | 怒髪衝天 | 怒发冲天 | 246.133 | 8 | 0.763793 | 候选 mm_12／music_battle，普通恶鬼战斗 |
| 13 | 力戦奮闘 | 力战奋战 | 272.133 | 15 | 0.767468 | 候选 mm_13／music_boss，上位首领战 |
| 14 | 紫電一閃 | 紫电一闪 | 166.120 | 14 | 0.821584 | 当前身份确认 mm_14／music_versus；原官方映射待证 |
| 15 | 悪鬼羅刹 | 恶鬼罗刹 | 207.320 | 19 | 0.836868 | 当前身份确认 mm_15／music_king01；原官方映射待证 |
| 16 | 冥府魔道 | 冥府魔道 | 168.533 | 3 | 0.844471 | **优先候选 mm_16／music_king02，巨恶战斗，原版待听音确证** |
| 17 | 天下分け目 - 布陣 - | 天下分界·布阵 | 191.080 | 4 | 0.835050 | **优先候选 mm_17／music_operation，共用战前菜单，原版待听音确证** |
| 18 | 天下分け目 - 乱舞 - | 天下分界·乱舞 | 161.880 | 20 | 0.930742 | 候选 mm_18／music_war，天下分界／国战；TurfWarBrief 调用已读 |
| 19 | 大合戦 | 大合战 | 218.520 | 9 | 0.908381 | 候选 mm_19／music_dealing；大合战主题用途待消费点补证 |
| 20 | 戦国の夜明け - 一門 - | 战国的黎明·一门 | 245.880 | 10 | 0.924183 | 候选 mm_20／music_guild，一门 |

这里的 scene 推荐结合表内逻辑名称、已读消费分支、日文曲名与三个独立同号锚点；
不能从 20 曲完整对齐，推导“20 个场景均已官方确证”。拆轨／静音变体如 `mm_16_strings_mute` 没有原版分轨证据，本次不生成。

## 巨恶配曲选择与排除

优先给 owner 试听 **OST 16《冥府魔道》→ mm_16、OST 17《天下分け目 - 布陣 -》→ mm_17**。
两首分别对应官方 MP3 **3 与 4**，不是 MP3 16 与 17。
支持点是三个独立同号原曲锚点、曲名含义与共用战前菜单的消费场景；缺口是原 mm_16／17 编码载荷或可信历史录像音轨。
没有缺失原曲样本，所以本轮无法通过指纹给这两个场景的候选打“官方正确率”。

- 《出陣前夜》已由 mm_02 占用；继续用于 mm_17 无法解决本次确认的克隆问题。
- 《悪鬼羅刹》《紫電一閃》当前分别已在 mm_15／mm_14，不能当作本次新增恢复的巨恶原曲。
- 《怒髪衝天》《力戦奮闘》保留为普通／上位恶鬼战斗候选。其同号与 `BattleEventListBase` 对普通／上位首领选择
  `music_battle`／`music_boss` 的分支相容；仍没有把同号推断升级为官方证据。
- 《大合戦》虽名称接近活动，但 MP3 9 对上的是 OST 19，同号推断落在 `music_dealing`；
  没有证据能把名字近似直接盖过上述编号与场景链，因此不优先塞给 mm_16。

后续确证只需由 owner 把两份试听与历史原 PC 录像／记忆对照，补充具体时间点和意见；
若候选不符，可换映射参数重封，无须修改业务代码。本次没有肉耳播放证据，故该项继续标**待验证**。

## 构建、校验与可复现参数

新增工具 `tools/build_ost_bgm_bundles.py`：

- `.ape` 使用既有精确 APE 头样本数校验，以可 seek 的源路径解码，避免管道截断后 FFmpeg 仍退出 0 的旧问题。
  MP3 可以显式回退，清单记录 `lossy_mp3_fallback`；不将其标成无损源。
- 从现有 mm_02 仅取 Unity 3.5 模板，保持 UnityWeb v3／serialized v9／little-endian／平台 7 与内嵌 TypeTree。
  `AudioClip` 命名、容器键、指针和 UTF-16LE MD5 请求文件名逐一校验；GUID 同时纳入对象名与重建内容摘要。
- Ogg Vorbis q10／bitexact，输出保留输入采样率、声道数、精确 EOS 样本数；拒绝空音频、全静默、
  SNR <24 dB、RMS 改变 >0.5 dB、解码长度错误、mm_02 相同载荷。不会设置增益、裁剪或重采样。
- 构建前后复核源文件、模板、表及 FFmpeg SHA；清单记录来源／映射依据、编码参数、原 PCM 和回读 PCM 的 SHA、
  RMS、峰值、SNR、样本数与完整包摘要。相同编码器与源输入的字节可复现性由合成全链路重建断言覆盖。
- 输出只接受仓库外新建／空目录；拒绝输入目录、其祖先／子目录和按结构识别的既有运行目录。
  不提供安装、服务重启或数据库命令；失败的非空审阅目录不会被自动覆盖。

环境：本机已有 Python 3.15.0、UnityPy 1.10.18、numpy；FFmpeg `9.0.2-essentials_build-www.gyan.dev`，
编码器 SHA256 `3256173f3f8bffd7df12227c68adf68025edb1832273a9530688a7bb1ed8edec`。
没有新建环境或安装依赖；CI 如需实际合成编码测试，使用项目既有 `requirements-media.txt` 并提供 FFmpeg。

映射 JSON 示例（源路径相对配置文件所在目录解释）：

```json
{
  "mm_16": {
    "source": "<ost>/16. 冥府魔道.ape",
    "mapping_status": "candidate",
    "mapping_basis": "原版待听音确证；按已知原曲锚点、曲序和巨恶战斗用途推荐"
  },
  "mm_17": {
    "source": "<ost>/17. 天下分け目 - 布陣 -.ape",
    "mapping_status": "candidate",
    "mapping_basis": "原版待听音确证；按曲序及共用战前布阵场景推荐"
  }
}
```

```powershell
python tools/audit_ost_bgm_mapping.py --ost "<ost>" --mp3 "<client>/sound" --bundles "<existing-bgm>" --ffmpeg "<ffmpeg.exe>" --output "<new-fingerprint-review>"
python tools/build_ost_bgm_bundles.py build --mapping "<input-dir>/mapping.json" --music "<tables>/music.json" --bundles "<existing-bgm>" --ffmpeg "<ffmpeg.exe>" --output "<new-bundle-review>"
python tools/build_ost_bgm_bundles.py verify "<bundle-review>/ost-bgm-manifest.json" --ffmpeg "<ffmpeg.exe>"
```

单曲也支持 `build --source "mm_16=<ost>/16. 冥府魔道.ape"`，其余必需参数相同。
任意后续选择只需显式指定 `--source "<logical>=<ape-or-mp3>"`；逻辑名必须存在于传入的 `music.json`。
同名映射拒绝重复；配置必须写出 `mapping_basis`。没有默认把曲号等同于逻辑号，也不会默认输出全部 20 曲。

## 本机真实离线产物

审阅根：`<user-profile>/.orca/bots/pm/scratch/ost_bgm_verify/`。
`fingerprint-final/ost-fingerprint-audit.json` 是最终 20×20 MP3／APE 和 7×20 bundle／APE 证据，
SHA256 `3c619cbcd200c02d7160f6808bb197a67da0f31ae2fbb4a04f3b7bc49fe1cac3`。
`fingerprint/` 是修正共同淡出评分之前的中间结果，不作为最终证据。
`input/mapping.json` 保存本轮确切候选来源和不确定性；`candidates/ost-bgm-manifest.json` 保存全部封包证据，
SHA256 `92cec231b92c189c069e30643b5b3d28515dff9a6538325c7925485160040df0`。

试听文件为从已验包内原样提取的 Ogg，未再次转码：
`candidates/audition/mm_16.ogg`、`candidates/audition/mm_17.ogg`，SHA 等于下表载荷 SHA。
这些文件只放在本机仓库外，不提交 Git。原运行包没有覆盖，因此本轮撤回仅需弃用审阅目录，无须改运行配置或还原数据库。

| 目标 | 源 APE SHA256 | 每声道帧数／秒 | 输入→回读 RMS dBFS | SNR dB／RMS 差 dB |
| --- | --- | --- | --- | --- |
| mm_16 | `b7f05edaf1c2c1b95843dfd17ecb685c5a32ca934a28e477c6d576896033b7c5` | 7,432,320／168.533333 | -14.770409→-14.730942 | 35.583441／+0.039467 |
| mm_17 | `810a9dad4dc036369725877af46d9955720ba02d79f779de67bc8223a13ae2a7` | 8,426,628／191.080000 | -14.312714→-14.269953 | 36.226551／+0.042761 |

两首均双声道／44,100 Hz，零附加尾垫帧；原 PCM SHA 分别是
`d485bf8f280b31d368f5190a775efe3007abc6919040fc2d263a669808e7e126`、
`b97c3413db59e9ab79b9c099e2b0b3bf7fd8cac7802acad81561416936446126`。

| `candidates/` 内路径 | 包字节数 | 包 SHA256 | Ogg 载荷 SHA256 |
| --- | ---: | --- | --- |
| `bundles/bgm/93de5c1a9dfd8c5e0dff5a8391fbbcee.unity3d` | 9,685,462 | `121c32a4b15d104437ae90af611114ea6c9834d815f0321b373b61293cd330b5` | `fe6e970a3da0994a3ca62f24e3d10d83757a0f2bd32166ef113c790e225bc52f` |
| `bundles/bgm/36d01565d62e68cfa93cf42545cac03d.unity3d` | 10,694,755 | `626535154fa650cb4d98c76b255d157cad845bc95932919839dbe534155cb8ad` | `43ed7a10149ef827f7b16f0269119fcb6c078eeb05287aec7a1650ad4fff81c0` |

两包实际 Unity 版本均 `3.5.7f6`；AudioClip type 14、format 2、2D／禁用硬件／stream 0；
容器只指向同名 AudioClip，内嵌 TypeTree 非空，Ogg 可完整解码，载荷均不同于 mm_02，也彼此不同。
独立 `verify` 返回 `verified=2, native_playback=pending`，没有以这个离线结果冒充原 PC 播放／循环验收。

## 验证与后续

- `python -m unittest tests.test_ost_bgm_bundles -v`：**12 项全部通过，0 skipped**，不依赖任何外置 APE。
  合成用例从零创建 WAV、MP3 和完整 Unity 3.5/v9 模板，覆盖实际 Vorbis 编码、双曲构建、UnityPy 回读、
  同输入重建相同字节、源文件不变、克隆拒绝、静默拒绝、错对象／越界／漏列拒绝，以及公共淡出假匹配回归。
- 纯标准库测试可运行；缺 numpy 或 UnityPy／FFmpeg 时，仅对应可选分析／实编码用例跳过，
  配置、安全边界、标签、PCM 与 APE 截断防护仍执行。无客户端、MySQL、网络或服务依赖。
  `python -S -m unittest tests.test_ost_bgm_bundles -v`：12 项，8 通过、4 项依赖缺失时按预期 skip，0 errors／failures。
- 真实 20 曲对齐与两首候选 APE 实封／清单验证通过；本轮仅做相关离线检查，不运行全游戏回归。
- 后续是 owner 对上述两份候选试听及可信原版音轨作确认；映射、循环点与原 PC 播放仍待验证。
  未部署、未改运行目录、未合并；不涉及任何 RPC 接口变更。
