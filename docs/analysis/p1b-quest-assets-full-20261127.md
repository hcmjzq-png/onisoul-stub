# P1-B：完整 questAssets 与 PS3 标题原音离线抢救

本批只新增工具、测试及验收记录；没有修改服务端路由、既有迁移器或其他批次文件，没有访问运行目录、数据库或云端，没有运行客户端。结构反读通过，原 PC 客户端待合并后批次回归，不能据此宣称宝箱玩法已经实现。

## 原版证据与实际交付

原 PS3 `4313f662f5b84d1790d4e7f1836b45ad.unity3d` SHA256 为 `47044ff1c0f5f96175c4d5c920ce51449fbb7ba0110e4e969d53109528b099eb`。完整保留其 **152 条有序容器记录、798 个主对象、23 张贴图、15 个 ParticleSystem、82 个 MonoBehaviour**。152 条记录只有 86 个去重名称；同名预制件、材质和贴图不是重复垃圾，不能使用 dict 去重。

全部原有容器／preload 条目逐条对照，包括 `eff_round_result_win/lose`、`eff_round_skipbattle`、原包实际存在的 `eff_skipbattle_*`、`treasurewindow`、`treasureindivisual`、`rewardnumber`。完整原／PC 容器清单及引用、30 个依赖对象的 ID、全部 serialized file 指纹都在离线 `manifest.json`。三个依赖文件使用独立 `p1b-quest-full` 命名空间，另附 3 个原 PC MonoScript 元数据，防止依赖全局包与其他场景撞名。

| 独立校验项 | 结果 |
| --- | --- |
| 原版容器有序记录／主对象 ID 与 class | 152／798，全部保留 |
| 原始贴图像素逐字节比较 | 23／23 相同 |
| ParticleSystem packed RGBA | 15 组 × 54 = 810 字段，共 3,240 通道，差异 0 |
| MonoBehaviour 非原生 `Color/Vector2/Vector3/Rect` 标签 | 82 个组件全部扫描，0 |
| 所有输出 serialized file 的 PS3 RSX 字节码标记 | 0 |
| 有效对象引用 | 3,105；无悬空的非 builtin 引用 |
| `eff1_100006_01` | GO 143、Clip 75，26 个依赖对象与 PR #139 实物 raw bytes 相同 |
| 推进动画 | `f_bg01`／`f_bg02` 齐全；219 个非零缩放关键帧、2 条变化曲线；曲线与 PS3 原版相同 |

Unity 3.5 的原生粒子 packed 节点实际名为 `ColorRGBA`，其唯一子字段是 `UInt32 rgba`，对应质检报告称的 ColorRGBA32。转换按四个字节通道处理；带独立 `r/g/b/a` 浮点字段的颜色不翻转。独立校验直接以 PS3 大端和 PC 小端取四通道比较，没有调用生产翻色函数。

本包所需 shader 最终全部连接到原 PC `Sprite Vertex Colored, Fast` 的同名原版引用，没有嵌入 shader。所有依赖引用闭包完成，任何需要转换的未知 shader 均显式失败；没有未知 shader 降级 Sprite 的分支。

## 与原质检报告的三处分歧

1. PR #139 的固定基线为 **11 个根预制件、453 个对象**，SHA256 `b42af083e9b6d6395518de044c3d534dedf3723a9488cf7b9db3d888b5bae909`，不是报告使用的更早 10 条基线。本批仍按 PS3 152 条完整记录重搬，没有把“142”当作删减或去重依据。
2. `TreasureIndivisualBase`、`TreasureIconAmountItem`、`TreasureWindowBase` 这三个类存在于原 PS3 程序集，原 PC 程序集中缺失。对应 4 个 MonoBehaviour 和 3 个 MonoScript 完整保留，字段使用 PC 原生 TypeTree 标签；没有伪造 PC 控制逻辑或静默删对象。它们属于**原版证据保留、PC 控制逻辑待验证／缺实现**；宝箱视觉资产齐全不等于 PC 宝箱控制器能运行。其余 UIScrollList／UISlider／UIListItemContainer 在 PC 程序集中存在，已补原 PC 元数据引用。
3. 官方 PC 缓存与旧离线资源中的 `se00001` 实际已有 **196 条 AudioClip**，含 PathID 186 的 **`title_L1_s`**（26,461 字节 Ogg），容器键为 **`title_l1_s`**，与原 `soundEffect.json` 的小写请求相同。两份官方缓存实物 SHA256 均为 `edd976454a0b3363ca62465c4e28065f1b8eeb68c85260895e3d2505823531fb`。报告把大小写敏感的 `m_Name` 差异算成缺失；原表 177 个请求名精确匹配 174 个，转小写后匹配 176 个，剩余仅 `koorogi2_`。因此**不覆盖 PC 已有标题音效、不虚报 174→175**；PC 整包字节不变。

PS3 `6fcc0e4e98d15157406b90361c9eabff.unity3d` 原包 SHA256 `e3e6a5cb61f3dd67d0aa00c255502c0aeb9a2b707b98a8b8ce85b7fe1d9a54c1`，其 `title_L1_s` 音频为 **61,824 字节**。仍完整抢救为独立合法 PC Ogg Vorbis AudioClip 与独立 `.ogg`：48kHz、双声道、91,008 帧，逐页 Ogg CRC／序列／EOS 与 Vorbis 头检查通过，独立解码和原 PS3 PCM 比较 SNR **36.471dB**，非静音。它以单独档案交付，不激活路由。若将来提供真正缺少标题音的前像，构建器才追加 1 条，专项用移除标题的合成前像证明其余 195 条原 SE raw bytes 不变。

## 离线交付与构建

离线根为任务指定的 `D:/onisoul-analysis/p1b-quest-assets-full-20261127/`；正式交付子目录 `delivery-final/`，早期 `delivery/` 是审阅历史，不可混用。Git 只含源码和本文，没有 `.unity3d` 或音频载荷。

| `delivery-final/` 文件 | SHA256 |
| --- | --- |
| `scene/4313f662f5b84d1790d4e7f1836b45ad.unity3d` | `82962417ddc34d8cd3a8753a06ad185c66c3934403b0e42d6ced4394fc2e7115` |
| `se/8374ee1fba90f54f800a690c5dfa1976.unity3d`，原 PC 原字节 | `edd976454a0b3363ca62465c4e28065f1b8eeb68c85260895e3d2505823531fb` |
| `title/title_L1_s.unity3d`，独立 PS3 原音 PC 包 | `7df57514c9422e17140665057431d39e4c704f66757eca74304be27801b2924a` |
| `title_L1_s.ogg` | `fd4e9454946f1823419cbd4aeeed488e576914e719a298fdef9291a1ec08066c` |

`manifest.json` 包括全部输入及产物指纹、原版／PC 容器完整清单、依赖命名空间和原版专属控制器说明；`independent-verification.json` 绑定该 manifest 的 SHA256。私有输入路径仅在本机离线清单中。

构建需要既有分析 Python 的 UnityPy／Pillow、FFmpeg，以及原版程序集元数据，不需新建环境。先用既有 `port_ps3_quest_scene.py` 从 PS3 quest 与 PC questSelect/global/audio/app 产生 PC quest 参考；本批工具不修改该迁移器。

```powershell
powershell -File tools/dump_p1b_quest_layout.ps1 -Managed <ps3-managed> -Fallback <ps3-managed> -Cecil <Mono.Cecil.dll> -Out <new-ps3-layout.json>
powershell -File tools/dump_p1b_quest_layout.ps1 -PC -Managed <pc-managed> -Fallback <pc-unity-reference> -Cecil <Mono.Cecil.dll> -Out <new-pc-layout.json>
python tools/build_p1b_quest_assets.py --ps3-scene <original-scene-dir> --pc-global <pc-global> --pc-quest <converted-pc-quest> --pc-anim <pc-animation-bundle> --pc-audio <pc-audio-bundle> --pc-app <pc-app> --pc-se <original-pc-se00001> --ps3-layout <ps3-layout.json> --pc-layout <pc-layout.json> --baseline <pinned-pr139-questAssets> --ffmpeg <ffmpeg.exe> --out <new-delivery-dir>
python tools/manage_p1b_quest_delivery.py --verify <delivery-dir> --ffmpeg <ffmpeg.exe>
```

输出目录必须新建、不得和输入重叠；构建和独立校验拒绝运行目录输入。原始 PS3 包、依赖和 #139 基线指纹强制核对；所有对象和 TypeTree 读取消耗严格检查。可选依赖缺失不影响服务端导入。

## 安装与回退（本批均未在真实安装执行）

默认仅生成只读计划，必须显式指定既有 assets 根及实际生效的 quest/SE 相对路径。工具要求 quest 前像精确等于上述 #139 基线、SE 前像精确等于已审阅原 PC 包；任何漂移立即拒绝。已存在标题音的 SE 完全不写入。

若 quest 由 #139 presentation overlay 提供，应显式指定该层文件，并加 `--presentation-relative patrol-first-two/presentation/presentation-manifest.json`；工具同时更新唯一对应的白名单 row 与 quest 说明，其他演出文件不变，避免旧 manifest 失配导致整套回退。不能把仅替换底层 `bundles/scene` 当作已覆盖正在生效的 presentation 层。

```powershell
python tools/manage_p1b_quest_delivery.py --delivery <delivery-dir> --assets-root <existing-assets-pc> --quest-relative patrol-first-two/presentation/scene/4313f662f5b84d1790d4e7f1836b45ad.unity3d --se-relative bundles/se/8374ee1fba90f54f800a690c5dfa1976.unity3d --presentation-relative patrol-first-two/presentation/presentation-manifest.json
# 检查只读计划后，同一命令显式添加 --apply --backup <new-private-backup-outside-assets-and-delivery>
python tools/manage_p1b_quest_delivery.py --rollback <private-backup/receipt.json>
# 检查回退计划后，同一命令显式添加 --apply
```

安装先检查全部前像、备份，再原子替换；中途失败恢复已写文件。回退要求当前文件仍等于安装后像且备份校验通过，防止覆盖其他批次后续修改。旧 bundle、manifest 原字节都可恢复；不会改 hosts、静态路由、MySQL 或服务配置。PS3 标题音独立包保持离线，不会挤占 PC 已有同名容器。

## 验收记录

- 专项 15 项通过，包括真实原包反读与粒子／标签／RSX／容器缺行负向回归、Ogg CRC 拒绝、真正缺标题时仅追加、安装回退和失败恢复；外部资源测试只读 `ONI_P1B_DELIVERY`、`ONI_P1B_FFMPEG`，缺失时优雅 skip，无盘符默认值。
- 离线 `--verify`：0 issues；全量 unittest **1,804 项，0 failures／errors，87 skipped**；contract_check **402 端点、0 问题**；公开配置全仓及暂存、`git diff --check` 均 **0 findings／问题**。离线日志保存专项 14 项与随后新增的真实缺标题追加 1 项，各自通过；全量没有设置外部原资源环境变量。
- 原 PC 客户端待批次回归，尤其宝箱控制类缺失的实际影响；本批未改业务接口，下一项是协调合并后的原 PC 物语／宝箱视觉与控制器验收。
