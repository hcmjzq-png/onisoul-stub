# 修复包 B：战斗粒子颜色与原曲离线交付

结论：修复 PS3→PC 的打包 Color32 字节语义，360 个粒子对象的 19,440 个颜色字段全部对齐原包；327 个对象的 770 处非对称整数得到纠正。跨模型复核另确认托管 `BattleEffectEvent.eff_pos` 残留 PS3 `Vector3` 标签，已统一生成 PC schema，并全量扫描 1,608 个托管组件。没有发现另一处材质、动画、网格顶点色、纹理 Alpha 或混合状态缺陷。产物未安装，原 PC 画面与两首 BGM 的播放／循环仍待合并后批次回归。

## 来源与实现

- `bundle`：原 `vsBattleAssets` 的 SHA256 固定为 `6ac5be7bcc8a94a5d1d7b17595aa114f18afaf0e0e82c7802f5cc00e9498e6a6`；原 `vsBattle` 为 `683118ed81af5544d209dc34766dd18a8e3e43004446123dd2289cece97272c1`。
- 原 Unity 3.5 类型树把 4 字节 Color32 写作 `ColorRGBA → UInt32 rgba`；16 字节浮点 Color 也叫 `ColorRGBA`。转换器按**类型、字节数与整数叶子结构**识别，另兼容同结构的 `ColorRGBA32`。遍历数组、map、全部模块及禁用的梯度键，不按字段名猜测，不交换整份 ParticleSystem。
- 对每个匹配整数执行 `unpack('<I', pack('>I', original))`，使 PC 写出的四个字节保持原 `(R,G,B,A)`；种子、时间、曲线和浮点颜色按原方式序列化。托管 `Color32` 的四个 UInt8 成员无需转换。
- 保留原空卡 `card_image_enpty_001`、PC 托管布局、时间轴、全部路径 ID，以及现用 `vs-replay-prefabs`／`vs-replay-scene` 依赖命名。
- 与只读现用 PC 包逐对象比较：**仅 327 个 ParticleSystem 的原始对象数据字节改变，另外 12,224 个对象数据字节完全相同**；对象集合及外链相同。本轮还规范化 770 个 MonoBehaviour 的 PC 类型树元数据；这些元数据修正不改变对象原始数据字节，不应因数据字节相同而漏检。

## 托管结构体标签复核：P1 与审计门禁修复

- 原 `6b5968e2` 只为 `BattleEventTimeline` 生成 PC schema，遗漏其他无 PC 原生模板的 MonoBehaviour。原包 `pid=11779`、`BattleEffectEvent`、`EE_Combo_L_Test` 的路径 `Base/eff_pos/Array/data` 实为 `Vector3`；跨模型原版考据指出 Unity 3.5 PC 会静默丢失这种数组元素。
- 现在所有非原生 MonoBehaviour 目的 schema 均传 `pc=True`，固定映射 `Vector2→Vector2f`、`Vector3→Vector3f`、`Color→ColorRGBA`、`Rect→Rectf`，包括数组元素和嵌套对象。源 PS3 schema 的解析逻辑不变，已有原生 PC 模板继续沿用。
- 新包 1,608 个托管组件和场景的另外 30 个托管组件全部纳入类型树标签扫描；禁止 `Vector3/Vector2/Color/Rect`，缺类型树也记录问题。`pid=11779` 的 10 个 `eff_pos.x` 仍为 `[0,350,0,-350,0,0,0,0,0,0]`，数组元素标签已为 `Vector3f`。单独扫描旧交付则准确报出该对象的一条残留标签问题，证据在离线 `managed-review-proof.json`。
- 审计不再在末尾清空 `issues`；逐包、依赖及内置资源的发现累积保留，CLI 有发现时非零退出并保留报告。包级测试直接扫描全部 MonoBehaviour 标签，另专项断言 `pid=11779` 的原名与非零坐标。
- 交付 `verify` 除核对审计文件本身的 SHA，还解析其中 `pc_prefabs_sha256` 并绑定清单战斗包 SHA；报告有问题、报告属于另一包，即使重新计算审计文件摘要也会被拒绝。合成回归覆盖这两种反例。

## 专项证据

以下为源层级路径中实际对象数／非对称颜色修正数；完整路径、对象 ID、字段路径、原整数和 RGBA 四通道在离线 `vfx-audit.json`。

| 原对象根／子树 | 粒子对象 | 修正字段 |
| --- | ---: | ---: |
| `eff_VS_Start_0001` | 11 | 16 |
| `eff_Round_Name_001` | 3 | 5 |
| `eff_Round_Name_002` | 3 | 5 |
| `eff_Round_Name_003` | 3 | 5 |
| `eff_Round_Name_004` | 3 | 5 |
| `eff_Round_Name_005` | 3 | 5 |
| `Reincar_eff_L` | 7 | 22 |
| `Reincar_eff_R` | 7 | 22 |
| `eff_Card_Down_001` | 3 | 13 |
| `eff_Card_Nutral_001` | 5 | 18 |
| `eff_Card_UP_001` | 4 | 16 |

原容器键实际为小写 `effect_99_n_0002`（path ID 1157）及 `effect_99_n_0003..0007`（846..850），对应开战及五席根对象；客户端描述中的大写 N 不改变包内原键。

| 原 PS3 整数 | 正确 RGBA | 漏转换时 PC RGBA | 来源 |
| --- | --- | --- | --- |
| `FFFFFF00` | 255,255,255,0 | 0,255,255,255 | 开战／五席透明白色尾键 |
| `FFFFB700` | 255,255,183,0 | 0,183,255,255 | 左右 `Particlebackmist`（10521／10354） |
| `FFF40081` | 255,244,0,129 | 129,0,244,255 | 左 `Particleshock`（10293） |
| `FFF40080` | 255,244,0,128 | 128,0,244,255 | 右 `Particleshock`（10544） |

新发现的细节：左右 shock 的原 Alpha 分别是 129／128，保留原值，没有强行统一。透明尾键恢复为 Alpha 0，不再把本应淡出的刀影／烟雾变为不透明色块；最终画面恢复程度仍须实机确认。

## 第二根因排查范围与限制

- 两个主包及三个嵌入依赖逐对象检查：339 个 Material 的浮点颜色／参数、70 个 AnimationClip 的全部曲线、301 个 Mesh 的顶点／索引及 Color32 字节、283 张原纹理的完整 RGBA 像素全部与原 PS3 语义一致。`vsBattle` 场景自身没有打包 Color32 字段。
- 所有 360 个 ParticleSystemRenderer 的非材质数据、材质槽、外部材质名称、颜色参数、纹理引用、UV 变换及贴图 Alpha 均核对。含 3 个原有空槽、9 个原有内置 Default-Particle 槽，没有把原有空槽误判成移植丢失。
- 非内置粒子材质引用 202 张去重贴图；纹理完整 RGBA 比较没有发现新增黑底或 Alpha 丢失。黑色本身可能是原 Multiply 贴图的正常数据，不据此更改原图。
- 实际 PC WebPlayer 的 `Data/unity_web_old`（序列化版本 4.2.0a1）与 PS3 原 `Media/Resources/unity default resources`（3.5.3f3）中，内置 Shader 30／200／203／205／207 的名称及所有 Blend、AlphaTest、ColorMask、ZWrite 状态一致：分别包括 Alpha-Diffuse、Additive、Alpha Blended、Multiply、Premultiply Blend。双方 Default-Particle 材质和 64×64 纹理的完整像素也一致。这里比较的是本机实有资源与绑定，不宣称两平台 shader 机器码相同或已验证最终 GPU 画面。
- 审计正确处理 PS3 RGB565 字体的 16 位字节序；现有依赖转换器已处理该字体，不属于新发现的颜色缺陷。四种已支持网格布局的颜色偏移分别按是否存在法线处理，顶点色字节不做整字交换。
- 颜色／Alpha 扫描没有发现 ParticleSystem 之外的第二处字节序／黑底异常，没有改材质、贴图、混合或场景包；托管结构体标签 P1 是另外一类兼容缺陷，已按上述范围修复并纳入审计，不能再将托管对象排除在审计范围之外。

## 离线产物与精确覆盖清单

产物根目录：`D:/onisoul-analysis/fix-wave1-b-battle-vfx-20261127/`。唯一最终交付目录为已刷新后的 `delivery-final/`；本轮原始重建在 `rebuilt-prefabs-pc-managed/`，前版最终交付留存为 `delivery-final-before-pc-managed/`，其他早期目录均不用于安装。

`delivery-final/battle-vfx-delivery.json` 记录三个新文件的长度／SHA256、每个目标的原文件状态、原字节备份和撤回动作；`vfx-audit.json` 是完整对象证据（含全部托管组件标签）。新文件共 60,471,112 字节，另保存原战斗包 346,176 字节的撤回备份；源码 merge-gate 指纹与本轮提交内容同步。

| 运行目录内相对路径 | 新字节数 | 新 SHA256 | 撤回 |
| --- | ---: | --- | --- |
| `assets/pc/bundles/scene/56f270161dfd00d357c585cd7c9f4407.unity3d` | 345,115 | `adab556ceb55cc01e8206ba77c9addfc0b7724771b0ce7ca30eed53a295ef2e2` | 恢复 `previous/` 对应原文件 |
| `assets/pc/bundles/bgm/1503116cde263b9b6f6f6feb140790ec.unity3d` | 26,719,287 | `41eeb09b0d9ede159b7726f84e0433670515775de34d802b29aac4f56a045ab7` | 删除新增文件 |
| `assets/pc/bundles/bgm/de5808c35b16c428b9426684a2a9135c.unity3d` | 33,406,710 | `1bc99386140d3032cb165b5f194bf3f08477fb2ce011693bea33013953973c24` | 删除新增文件 |

原战斗包 SHA256 为 `c6e6fb2f93a637927338267d4d25a32286c727ca20b4019344feb8776de29ea1`。本轮只读捕获时 mm_14／mm_15 均不存在，因此清单精确记录“原先缺失”，撤回不会创建假备份。

两首 BGM 直接复用已合并 [PR #146](https://github.com/hcmjzq-png/onisoul-stub/pull/146) 的 `repacked_original` 产物；固定包 SHA、AudioClip 容器、PCM16 数据和原清单证据全部重验。mm_14 为《紫電一閃》，每声道 7,325,892 帧；mm_15 为《悪鬼羅刹》，9,142,812 帧；均双声道、44,100 Hz，无重采样或有损重编码。PCM SHA 分别为 `1d3144a073bcf969927bbe25f86607ceba406dc4647813e79bf31af4f006ecc9` 和 `1e0df149afcbbfaa4716a4fa1b443f09797f96a1eb68508565825e49590a9bb5`。原 PC 编码／循环点仍待验证，不能把 OST 整曲恢复等同于已找回原客户端循环版。

### 合并后的同步与撤回

以下命令本轮**没有执行 install／rollback**，只执行了离线 build／verify。安装器只接受上述三个路径，先检查所有目标当前字节与清单前像一致，再执行写入；安装失败恢复已写文件，撤回同样先校验当前包，拒绝覆盖后续用户改动。安装门禁从 `origin/main` 核对三个构建／审计工具的源码摘要，未合并会拒绝安装。

```powershell
python tools/battle_vfx_delivery.py verify --delivery "<offline-root>/delivery-final"
python tools/battle_vfx_delivery.py install --delivery "<offline-root>/delivery-final" --runtime-root "<existing-local-runtime>" --repo "<merged-checkout>"
python tools/battle_vfx_delivery.py rollback --delivery "<offline-root>/delivery-final" --runtime-root "<existing-local-runtime>" --repo "<merged-checkout>"
```

合并后在既有本地测试服同步一次这三个文件，正常静态资源路径即可提供 mm_14／mm_15；重新进入普通合战及恶鬼，检查 BGM 请求、开战／五席和左右立绘背后效果。若客户端继续使用旧包，检查其实际下载／缓存内容摘要；本工具不修改缓存、revision、覆盖层配置或数据库。

### 重建与审计入口

```powershell
python tools/port_ps3_battle_scene.py prefabs --root "<ps3-scene-root>" --ps-layout "<ps3-battle-layouts.json>" --pc-layout "<pc-battle-layouts.json>" --pc-quest "<existing-pc-quest-bundle>" --pc-global "<original-pc-global-bundle>" --pc-app "<original-pc-app>" --empty-card-art "<original-card_image_enpty_001-image>" --out "<new-offline-raw-output>"
python -m tools.namespace_bundle_dependencies --source "<raw-prefabs>" --source-sha256 b20e717364e69cf82d0dcad2f844e2073cf543d21641a7b8f4c4df97a12089eb --namespace vs-replay-prefabs --dependency-manifest "<offline-root>/scene-dependency-aliases.json" --output "<new-offline-final-prefabs>"
python tools/audit_battle_vfx.py --ps3-root "<ps3-scene-root>" --pc-prefabs "<final-prefabs>" --pc-scene "<existing-pc-vsBattle>" --pc-global "<original-pc-global>" --ps3-builtins "<original-ps3-default-resources>" --pc-builtins "<existing-webplayer-unity_web_old>" --output "<new-audit.json>"
python tools/battle_vfx_delivery.py build --prefabs "<final-prefabs>" --media-manifest "<PR146-review>/gacha-raid-media-manifest.json" --runtime-root "<existing-local-runtime>" --audit "<new-audit.json>" --output "<new-offline-delivery>"
```

外部依赖映射使用现用 `vs-replay-scene` 命名；完整映射在离线 `scene-dependency-aliases.json`。源布局复用既有 `ps3-battle-layouts.json`／`pc-battle-layouts.json`，未重新猜测字段。构建器反读全部 PC 对象并校验对象字节，独立审计进一步从原 PS3 按通道比较。

## 验证与状态

- 新增合成类型树、RGBA Alpha、全部模块、数组／map、浮点及非颜色保护、反向／同端序、非法输入、错误 PC 包检出测试；另覆盖四种网格布局、三文件白名单、前像漂移、未合并门禁、写入失败恢复及新增 BGM 撤回删除。本轮追加所有 PC 引擎结构体／嵌套及数组映射、托管残留标签审计、有发现时 CLI 失败、错包审计与有问题审计拒绝共 5 项回归，并增强实包测试。
- 真实包测试仅由 `ONISOUL_BATTLE_PS3_ROOT`、`ONISOUL_BATTLE_PC_PREFABS`、`ONISOUL_BATTLE_PC_SCENE`、`ONISOUL_BATTLE_PC_GLOBAL`、`ONISOUL_BATTLE_PS3_BUILTINS`、`ONISOUL_BATTLE_PC_BUILTINS` 和 `ONISOUL_BATTLE_DELIVERY_DIR` 显式启用；缺变量／输入不存在时 `skipTest`，测试无硬编码盘符默认值。
- `python -S -m unittest tests.test_battle_vfx -v`：21 项，0 failures／0 errors，2 项真实包测试按预期 skip；无可选分析库也能运行合成及交付测试，包含源码合并门禁的 Windows CRLF／Git LF 一致性。日志为 `unittest-review-fixes-synthetic.log`。
- 本轮重建审计与 `battle_vfx_delivery.py verify`：0 issues；360 粒子、19,440 颜色字段、770 修正不变，新增 1,608＋30 个托管类型树扫描全部通过。
- 全量 `python -m unittest discover -s tests`：1,810 项，278.541 秒，0 failures／0 errors，81 skipped，真实 Python 退出码 0；本模块 21 项全部通过，实包／最终交付两项已显式启用。日志为 `unittest-review-fixes-full.log`，日志中的云端校验及临时 HTTP 服务属于既有测试夹具，没有访问真实云端或启动游戏实例。原有 ResourceWarning 不计为测试失败。
- contract_check：402 端点、392 边、111 批次，0 issues。
- public-config：全仓 1350 文件、暂存 6 文件均 0 findings；`git diff --check`／`git diff --cached --check` 均通过。暂存仅 6 个纯文本文件，未触及并行 A／C 路禁止修改的文件。
- 代码／离线资源已修；客户端待合并后批次回归；未改运行目录、MySQL 或云端，未提交二进制，PR 不合并。
