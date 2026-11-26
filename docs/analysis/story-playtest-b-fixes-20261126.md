# S08／S12 试玩 B 组演出交付（2026-11-26）

结论：20 份中文物语脚本已接回原生推进、获将、小怪双选与恶鬼提醒；审阅目录产物反读无问题，尚未安装或进行原 PC 批次回归。

基线为 `origin/main 30a37f440cee4e7d9818cf24be30b754ae905c33`，包含 #133–#136。本批只修改任务白名单文件，未修改 A 组业务／测试文件，也未操作运行目录、数据库、桌面 GUI 或云端。系统台账全局页因零冲突文件边界保持原样，本页记录 S08 物语演出及 S12 资产交付能力。

## 行为修复与证据

| 试玩问题 | 根因／修复 | 原版证据与边界 |
| --- | --- | --- |
| 探索黑屏、无推进演出和脚步 | 剧情清场后新增独立 `explore_init`；加载背景与玩家，等待后显示，执行 `game_playBGM`。每步加载 `nextBG`，用 `exploreBG/nextBG` 真 uint 句柄调用 `quest_stepNext`，回收旧背景并交换句柄。 | `QuestScriptCommand.stepNext` 的非零句柄路径触发镜头、地形音效和切曲；原表 `none`／空沿原生命令停曲，不改音乐表。作者 `intentional_black` 页仍由原剧情清场，不进入探索初始化。 |
| 获将只有右侧格子 | eventType=3 独立加载目标大立绘、等待、显示、SlideInR、名牌、原生登场语音，展示通用提示，清提示和名牌后恰好一次 `quest_playItemGainDemo`，最后回收立绘。 | `EffectiveAnimation` 的 `SlideInR`、`quest_playGetCharacterVoice`、`characterVoice` 的 Appearance=12。提示明确写“本服通用获将提示”，借原生单项选择窗展示，没有伪造原版招募台词或改写 428 句作者正文。 |
| 小怪只能强制看动画 | eventType=6 手动模式显示原生两项选择；自动模式直接选择单场结算且保留自动状态。Boss=7 和 pending 恢复仍进入原战斗入口。 | 新增 `quest_localSetBattlePresentation(int)`，只存当前 `encountId` 与 choice+1；权威 quest `setParametersFromHash` 返回后才标记，FlowManager 已 ready 且完成首轮初始化后才消费；choice=0 调原生 `skipToResult`，choice=1 走完整动画。消费先清三个字段，重播、错场、非法选择不继承；不改全局自动标志或战报。 |
| 恶鬼出现没有可见提醒 | eventType=8 先停止自动，安全调用一次奖励展示，再激活恶鬼按钮、播放遭遇语音，用原生标题和两项选择提醒；“稍后”返回探索。 | 原 `playItemGainDemo` 对空 rewardInfo 安全，结束时清空；兼容 A 组同格恶鬼＋普通掉落。提醒是本服兼容演出，不是找回的原版脚本。 |
| BGM 没有播放 | 探索开场／恢复调用原生播放，推进沿原切曲；战斗仍由原生 StartSound 决定曲目。缺曲通过独立 bgm 覆盖层提供真实原曲库替代。 | 不改 `music.json` 或服务端战斗逻辑。仅改变目标 AudioClip 名与容器键，音频负载保持源字节一致。 |

恢复 pending 直接进战斗，不执行推进或新增扣点。CanStep 失败仍是停自动 → 一次点数弹窗 → 等新输入。“60 组零点路径”准确指 20 份生成脚本 × 手动／普通自动／完整自动的 60 组指令路径静态执行：模拟 `quest_localCanStep` 返回 0，确认停止自动、点数弹窗恰好一次、再次阻塞于输入等待且不调用 `quest_stepNext`；不是 60 次原 PC 实测，也不代替服务端扣点、自然恢复及费用边界验收。

## 资产来源与逐包反读

所有包保存在独立审阅目录。`presentation-manifest.json` 逐项包含相对路径、source／requested 名、分类、源 SHA256、产物 SHA256、大小与图像／声音证据；二进制及机器私有路径不入库。

| 类别 | 本次产物／来源分类 | 验证 |
| --- | --- | --- |
| stq | 20 包；原 428 句中文补写稿全部保留，原 7 个选择点和 39 个战斗注释边界保留 | XML、字符串表、跳转、真实句柄、探索初始化、BGM、获将、双选和恶鬼命令齐全；`stepNext(0,0)` 为 0 |
| questAssets | 1 包，`repacked_original`；固定 PS3 原包 SHA256 `47044ff1c0f5f96175c4d5c920ce51449fbb7ba0110e4e969d53109528b099eb`，新增 `eff1_100006_01`，GO 143／Animation 682／loop Clip 75 | 11 个根预制件、453 个对象；完整 preload 引用、Mesh 字节序、未压缩动画、外部材质／着色器重连、对象顺序与像素逐项反读。产物 SHA256 `b42af083e9b6d6395518de044c3d534dedf3723a9488cf7b9db3d888b5bae909` |
| 获将 cch | 92 包：83 `repacked_original`，9 `visual_fallback` | 前两话 20 章四格＋eventType=3 完整奖励池；原画像素无损，目标名称与 UTF-16LE MD5 路径准确，全部非透明。替补有可见 `COMPAT: substitute portrait` 标签，源与目标身份分开记录 |
| 地形脚步 | 12 条现存 `original` 音频，未重封或替换 | `se100/101/102` 普通、`se251/252/253` 泥地、`se254/255/256` 赤足、`se257/258/259` 洞穴；反读命中真实 AudioClip、音频负载非空 |
| 登场语音 | 原表 Appearance=12；完整事件池实际引用并命中 152 个现存 `original` 音频名 | 全部容器名／AudioClip／音频负载反读通过；任务提到 116，本次覆盖更完整的奖池，记录差异并保留原表，不把数量缩减为 116 |
| BGM | 10 包，均为 `audio_fallback`、`restored_original: false` | 来源是真实 PC `mm_01/02/03`，音频负载无损；目标 clip 名／容器键／MD5 包名反读通过，绝不声明缺失目标原曲已恢复 |
| app.unity3d | 1 包，`compatibility_patch` | 只替换 Assembly-CSharp；其他 24 项字节一致，原巡检／章节解锁及战斗相关 229 个方法 IL 一致；两个权威 quest 回调挂钩。产物 SHA256 `2855dd6f7003e47eeacb2355cb6835a0e06703a60aaf619765f18bd670a2631f` |

9 个缺原画目标：`chara1_00099_01`、`00180`、`00307`、`00720`、`00960`、`01496`、`01497`、`01499`、`01505`（后八项同 `chara1_…_01` 命名）。已查现有本地 PC chara 包、原归档 chara 包及原画目录，未见这些目标；替补使用 `chara1_00498_01_3_01`，不声称是目标人物原画。恢复真图后重建即可撤换。

配乐映射：

| requested_clip | source_clip | 分类 |
| --- | --- | --- |
| mm_07、mm_11、mm_14_rhythm | mm_01 | audio_fallback |
| mm_08、mm_12、mm_16_strings_mute | mm_02 | audio_fallback |
| mm_09、mm_09_rhythm_mute、mm_13、mm_17_rhythm | mm_03 | audio_fallback |

这 10 首 `audio_fallback` 在 local-test 中按目标 bgm 包名全局覆盖，并不限于前两话：开启巡检及完整 presentation overlay 后，任何场景请求这些包名都会命中替代曲，包含其他战斗／场景对 `mm_12`、`mm_13` 的请求。生产环境不启用此路由；需要收窄本地影响时设置 `disabled_categories: ["bgm"]`，回退到底层原包（底层仍缺曲时会恢复缺曲状态），不修改 `music.json`。

源 SHA256：mm_01 `1ccab366e85de6075add61ee17e5a2151244e245c3819482edae12f3722ea4d3`；mm_02 `e686db9ee9ea03c2c6e7923f1b4232fb70018c98c10b8194d6ac03f8c97773d4`；mm_03 `ab064107e800cde656f33dde0cca1df3469b887bed314895f11c671691eb0e64`。每个目标产物 SHA256 见审阅清单。原曲档案的 LZMA level 带填充，构建器从 UnityPy 解析后的有界 serialized node 重封为严格 PC 包，没有放宽通用解包器校验或改源文件。

## 构建、同步与撤回

```powershell
python tools/build_story_presentation_assets.py --assets <asset-root> --ps3 <original-questAssets> --cecil <Mono.Cecil.dll> --managed-reference <UnityEngine.dll> --out <new-presentation-review>
python tools/package_story_s22_s23_combo.py --stage22 <stage22-review> --combo <combo-review> --presentation <new-presentation-review> --commit <full-source-sha> --out <new-delivery.zip>
python tools/sync_story_combo.py <new-delivery.zip>
```

构建仅接受显式审阅目录，保护原资源与既有运行端；`--resume` 复用完成的反读检查点，仅修正变化的生成脚本，不反复重建已通过资产。UnityPy/Pillow/IL 工具均延迟导入，无 UnityPy 环境可运行项目测试，离线构建缺依赖会给出明确提示。

PR #139 与 PR #137 必须同批合并；owner 合并后，必须从同时包含两者的新 `main` 重建组合 ZIP，再同步既有本地测试服。不得直接 sync 合并前的旧 ZIP，包括本批早期审阅 ZIP，否则其中携带的旧服务端载荷可能覆盖 #137 修复。

打包纳入全部 124 个演出文件、manifest、路由和配置；新内容置于 `patrol-first-two/presentation/`，保留旧合体包。`mergeGateFiles` 覆盖每一个打入 ZIP 的 `server/` 源文件，包含未在本 PR 改动的 `BACKEND` 文件及随包交付的文档；`require_merged` 拒绝缺少任何 server 文件门禁的旧 ZIP，并逐项核对 `origin/main`，main 变化后旧包必须重建。同步器继续检查精确 ZIP 清单、哈希及整套演出完整性，执行仍受“代码已合并＋现有本地安装＋私有备份”门禁保护，本批没有执行 `--apply`。

路由仅在 local-test 且旧巡检 active.json 已存在时启用，只接受 manifest 白名单中的 cch／stq／bgm、指定 questAssets 和 app；不开放任意 scene 包。manifest 按 `(mtime_ns, size)` 缓存解析结果，每次请求仍检查所有声明文件的存在性／大小，SHA256 按文件版本缓存；manifest 声明的 app 缺失或任何文件校验失败时整套回退，不让新 stq 运行在旧 app 上。现有 r25 发布清单与本批路径冲突为 0。移走 presentation manifest 可撤回整套演出；设置 `disabled_categories: ["bgm"]` 可仅撤回配乐兼容包；完整回滚使用同步器生成的私有 restore-list，包括 rootRevision。

拿到缺失真曲后，把原包放入独立目录，以 `--original-bgm <recovered-original-dir>` 重建；对应目标自动记录为 `repacked_original`、`restored_original: true`，仍使用相同包名和路由，无须改代码或音乐表。

## 验收范围

2026-11-27 合并前加固：覆盖全 server 载荷的门禁、缺失／损坏 app 时 stq/cch/bgm 整体回退及缓存更新已加定向测试；Pillow 测试缺依赖时 skip；客户端注入点要求末尾是异常处理保护区外的 `ret`，缺失纹理错误包含人物、目标名与源包上下文。此轮只使用既有分析 Python、原资源及审阅目录，未访问运行目录；无 UnityPy 全量检查采用进程内禁止导入可选包的方式，不新建环境。

- 加固后有／无 UnityPy 的全量 unittest 各 1628 项，均 0 failures／errors，分别 76／80 skipped；缺 Pillow 的标签测试单独验证为 skip。现有 ResourceWarning 为测试文件未关闭提示，不是失败。
- 指定真实审阅目录的演出专项 19 项全部通过、无 skip：真实音频重封、124 文件哈希、20 脚本＋60 组零点指令路径静态执行、替补可见标签、桥接实际 IL 执行、旧 ZIP 门禁、manifest 缓存及 app 缺失／损坏整体回退。
- 实际原程序集可通过新增注入点检查，生成程序集 SHA256 保持不变；构造的非 ret、异常处理器内 ret、空方法体均被拒绝。实际旧审阅 ZIP 缺少 13 个 server 载荷门禁，已验证会在 fetch 或运行目录访问前被拒绝；该旧包不得部署。
- `tools/contract_check.py`：402 端点，0 问题；`tools/check_public_config.py` 和提交前 `--staged` 检查 0 findings。
- 未改新业务接口；本批改善客户端演出与资产交付。下一步是 owner 合并后按既有客户端做一批实机回归，特别核对转场、名牌／语音时机、双选直达结算、同格恶鬼掉落及配乐实际听感；本页不把结构反读写成原 PC 验收通过。
