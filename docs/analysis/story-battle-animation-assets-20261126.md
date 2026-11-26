# 物语战斗动画、图像及声音资产审计（2026-11-26）

结论：战斗渲染器及核心特效时间线仍在，主要缺口是透明怪物／背景、缺图包、技能牌与 BGM；本 PR 新增只读审计和可撤回审阅构建工具，不安装资源、不改战报引擎。

本记录作为 S08.3／S12.2／S12.3 的独立验收附件。遵守本轮“只新增文件”约束，没有改系统总台账、任何 handler、客户端补丁或运行目录。基线为 main `6366d5d`；全部计数来自本机原表、原客户端代码及真实包的读取，不能当作原 PC 界面验收。

## 证据和边界

- 配置：[story-battle-visuals-audit.json](../../config/story-battle-visuals-audit.json)。记录表与代码 SHA-256、760 格引用、82 怪物 ID、329 种初始武将、4469 条技能牌映射、5998 个去重包请求及逐对象证据。
- 读取指定分析资料库中的 `country-select-20261115/pc`、物语表和指定本机只读素材库；没有全盘搜索。原先约定的旧本地工程路径本机不存在，因此没有在那里调试或声称跑通客户端。
- 资产根、原画根、资料库根和审阅输出根全部由命令参数输入；公开文件只记相对路径，不记录本机路径、账号、连接配置或云端地址。
- 用户给出的 [BV1Rx411T7nJ 22:36](https://www.bilibili.com/video/BV1Rx411T7nJ/?t=1356) 无法通过本次网页读取工具取到画面；未声称看过该帧。下面的机制结论依据反编译代码，不能拿视频描述反推该片段的战斗模式。
- 指定的 `BattleScene / BattleEffect / BattleCharacter / BattleSound / BattleBg` 不是这份 PC 源码里的实际类名。对应实现在 `BattleLogManager`、`BattleEventList_*`、`BattleFlowManager`、`BattleTextureCreator`、`BattleVoiceManager`、`BattleBGNameCache`；没有编造同名类。

## 实盘缺口

以下为明确选择的既有本地目录视图：r25 目录优先、patrol 目录其次、基础包最后。它复现资源优先级，未读取或改写运行进程，也不保证当前进程已启用这些挂载开关。所有“有效”均要求包存在、容器对象名命中、图像可见；音频另外记录有效载荷，听感待验证。

| 类别（去重包） | 有效 | 透明／对象异常 | 缺包 | 说明 |
| --- | ---: | ---: | ---: | --- |
| 怪物图 `cch` | 2 | 14 | 32 | 82 怪物 ID 复用 48 张图 |
| 战斗背景 `qbg` | 8 | 25 | 58 | 91 张表内战场图 |
| 初始武将 `chara` | 59 | 0 | 270 | 覆盖 47 国初始获得的全部 329 种卡；不假定某人的实际五卡编成 |
| 技能牌 `skillplate` | 10 | 0 | 3942 | 广覆盖目录，不代表一场战斗会请求全部 |
| 怪物技能牌 `mskillplate` | 1 | 0 | 399 | 同上 |
| 武具技能牌 `eskillplate` | 0 | 0 | 117 | 同上 |
| 战斗及返回场景 | 4 | 0 | 0 | 包及核心对象存在，运行表现待批次回归 |
| 语音 `vse` | 1042 | 0 | 0 | 40 组语音 ID，六类战斗场景映射；不把有数据等同于有可闻声音 |
| 背景音乐 `bgm` | 0 | 0 | 14 | 包名从 `music.fileName` 解析 |
| 公用音效包 `se00001` | 0 | 1 | 0 | 一个环境音对象 `koorogi2_` 不在容器中；另见战斗音效表缺行 |

总计 1126 个有效包、4832 个缺包、40 个异常包。**真实资源门禁不通过；没有宣称运行目录“零 404”。** 配置离线校验成功只表示这份证据自洽。

按怪物 ID 统计（与去重包口径不同）：

| 范围 | 怪物 ID | 有效 | 透明 | 缺包 |
| --- | ---: | ---: | ---: | ---: |
| 教学十格 | 2 | 1 | 0 | 1 |
| 巡检第一、二话二十章 | 32 | 3 | 23 | 6 |
| 巡检第三至五话三十章 | 48 | 0 | 7 | 41 |

## 实际加载链和精确修复点

### 背景和怪物：没有独立 bbg 或死亡图

`QuestScriptCommand.cs:1486` 选择当前／下一格 `bgImage`，在 `:1498` 写入 `BattleBGNameCache`。`BattleLogManager.cs:4110` 将它按原对象名加载为 `questBG`，使用 `qbg`；不是另造 `bbg` 命名。只补场景包无法解决表内战场贴图缺失。

`MonsterTableAccessor.cs:52` 将 `images + "_" + grade:D2 + imageType` 拼成对象名；`:210` 的包名固定调用 `_3_01`。`BattleLogManager.cs:4400` 对怪物同样请求 `_3_01`、grade=1、1024×1024、无 snapshot。因此 `cch2_00004_01_3_01` 确实同时服务对话和战斗；没有找到战斗专属 `_hit`、`_dead` 后缀。受击、退场、闪光和移动由场景时间线实现。

根因已定位到 `tools/build_patrol_story.py:330`：找不到原画时创建全透明 1024×1024 图，再重封到合法请求名。包能回 200、LoadAsset 能命中，画面仍然空。当前 patrol 覆盖层还可遮住下层真包；审阅构建按原请求名重封，保持对象与容器绑定，不能只重定向 URL。

文件名采用逻辑包名的 **UTF-16LE MD5，不包含 `.unity3d`**，再追加扩展名。例如 `vsBattle → ec7eb72b0c3a6d0d07f2445ffe4645e9.unity3d`。审计还解码 alpha、可见像素、颜色跨度和像素 SHA-256；仅文件存在不算成功。

### 玩家立绘、卡片和技能特写

`CharacterTableAccessor.cs:194` 的武将包名为 `character.images + "_" + grade:D2`，对象仍是 `chara…`，不可与独立 `cch` 包混为一谈。`BattleLogManager.cs:4213` 请求 `_3_01` 立绘；`:4267` 请求 `_1_03` 出场卡片；`:4321` 请求 `_1_02` 小卡片，后两种还经过 snapshot。审计按这三个真实对象检查，不使用猜测的 `_1_01` 代替。

「技発動」演出包括 `Skill_*` 时间线、角色图、语音和技能名字牌。`SkillTableAccessor.cs:163` 将 `images` 拼成 `_L`／`_S`；`BattleLogManager.cs:4130` 根据战报收集技能牌再加载。`BattleEventList_RoundSkill.cs:119` 开始逐个技能展示，并使用表内 `effectCategory` 选择动画；`mskill` 只请求大牌。空 `skills` 或缺少触发事件时，素材齐全也不会演出。

精确建议：引擎保持真实 `baseId/grade/voice/skills` 和按序过程；资源侧补确切 `chara` 三对象及 `skill/eskill/mskill` 容器对象，不能拿怪物图替换整个武将包。本 PR 找回七个符合这三个对象和 PC 平台要求的现有武将包，只做审阅复制。

### 效果、动作和镜头

`BattleFlowManager.cs:776` 只把 `<BG>` 当挂接层标记；`:788` 通过 `BattleResourceLoader` 找时间线 prefab，再取 `BattleEventTimeline`。缺 prefab 时会记录 `can't find timeline prefub` 并跳过创建。`BattlePrefabManager.cs:35` 优先从场景资源加载，缺失才走外部包分支；不存在“所有效果必须在 effect 目录”这个规则。

实际 `vsBattleAssets` 有 3526 个 GameObject、69 个 AnimationClip、360 个 ParticleSystem、674 个时间线组件（662 个不同 GameObject 名）。开场、技能、攻防特写、暴击、过量伤害的 18 个关键导出对象全命中。场景、全局及返回包全部 managed 对象可按现有布局读取，外部 cabinet 引用均能在既有 scene 包中解析；不能仅凭外部文件名与 URL 哈希不同就报缺依赖。

四条时间线存在空 root/model 轨道：`Compati_After_0001`、`Compati_Pleyer_0001`、`VS_Start_0001`、`VS_Start_0001_Test`。它们不属于本次物语关键时间线门禁，保留为结构差异，未臆造动画修补。材质、shader 在原 Unity WebPlayer 内的实际播放及粒子显示仍待客户端验收。

### 声音：包存在、表有行、事件触发是三道不同条件

`VoiceTableAccessor.cs:138` 以语音 ID 和数字场景码读取 `characterVoice`。本次覆盖 1 出场、2 技能、3 胜利、4 败北、5 攻击、6 受击；`BattleVoiceManager.cs:131` 最终按完整文件名加载 `AudioClip`。82 怪物使用八种原表 voice key，没有擅自统一替换声音。1042 个去重包均命中，六类映射没有缺列，但未播放听音，也未把未出现的战报事件算成素材缺失。

`BattleEffectSEPlayerCS.cs:16` 取 prefab 中的 `seData.id`，`SoundPlayer.cs:791` 再通过 `soundEffect` 查文件。现有战斗 prefab 共引用 29 种 SE：28 种有容器对象及非空载荷，**`se503` 在当前 PC `soundEffect` 表无行**。这是客户端包／表版本差异，不能靠后端多发一个 event 补出声音；未找到可信原始映射，标待验证，禁止捏造对应音效。

`BattleEventListBase.cs:746` 选择普通 `music_battle` 或高等 Boss `music_boss`。`MusicTableAccessor` 映射为 `mm_12`／`mm_13`；`SoundPlayer.cs:445` 的实际 `bgmPlayStream` 路径调用 **AudioClip bundle 预加载**，不能拿旧 `getUrl` 的 OGG 分支直接判定它必然请求 `.ogg`。本次按真实 `bgm/<MD5(mm_12)>`／`mm_13` 和其对象核对，连同所有表内探索 BGM 共 14 个未命中。Qt 目录里的 MP3 不能直接冒充 Unity AudioClip。工具不会生成空音频伪装“补齐”。

## 「杂兵多兵种 vs 单怪 Boss」结论和引擎对接

`BattleLogManager.cs:5355` 的原 `setParameter_as_Quest` 在成功取得 `executeBattleQuest` 回包后把 `bBossBattle` 置 true；途中怪和章末 Boss 均走此 HP 怪物显示分支。`bHighClassBossBattle` 另由 `BattleCategory.Boss` 判断，用于 Boss 音乐／标题等。**`QUEST_BATTLE` 本身不表示右侧五张兵种武将。**

`BattleEventList_Round.cs:92` 将怪物立绘固定取 defender order=4，贴到 `chara_R_001`；位置、大小、镜头路径在 prefab／AnimationClip 内。战报未见通用的怪物 `x/y/scale/camera` 控制字段，不应为追求视频画面新增猜测字段。

兵种动画另由 `BattleEventListBase.cs:69` 映射 spear=1、troop=2、bow=3、gun=4、blade=5、navy=6；`BattleEventList_Round.cs:334` 与 `RoundBattleRes.cs:66` 多处在 `!info.isBoss` 时才添加 `Heishi_00{兵种}_{L/R}`。因此仅把单怪 `category` 改成某兵种不会变出五敌或群兵。若要确认视频的“刀足轻”特写属于哪个模式，需补可读取视频帧或原模式上下文；本次没有据此改服务端模型。

| 演出 | 引擎侧已有可提供的协议材料（bundle 来源） | 资源／客户端条件 |
| --- | --- | --- |
| 五武将出场 | `information.attacker` 真实五序位卡；`baseId/grade/troopClass/attribute/voice` | 三类卡图、Intro prefab、BeforeBattle 语音 |
| 怪物出场 | `information.defender.monster` 的 `id/maxHp/voice` 与原 category；合法遭遇归属 | `MonsterTableAccessor` 命名、右侧立绘与 Intro 对象 |
| 技能特写 | 与技能规则一致的 battle／round 技能过程、技能 ID、使用者、顺序；客户端内部转为 `msg_skill_a/d`、`msg_round_skill_a/d` | `_L/_S` 牌、effectCategory 对应 Skill 时间线、SkillAndCombo 音频 |
| 攻击／防守交锋 | 有序 beginRound／玩家攻击／怪物动作／endRound；胜方、damage、hp | Round／受击 prefab；Attack／Damage 语音；兵种群兵分支由客户端模式决定 |
| 暴击 | 实际攻击 `critical` | `Round_Critical_A0001` 和相应 effect |
| 过量伤害 | 客户端转换后的 `overkill/initHP/overkillRemainHP/compoverkill` 必须来自一致的过程状态 | OverKill Start／End 与血条动画；本服阈值仍属待验证策略 |
| 胜败和返回 | 最终胜方、endBattle、result 和结算收据一致 | `Result_Win_*`／返回场景；VsWon／VsLost 语音 |

表中 `msg_*` 是客户端内部消息，不能直接替代 HTTP 过程事件。对接时沿现有 Combat 事件及客户端转换器发送；本 PR 没改任何字段，也没有为触发视觉伪造技能、暴击或战斗胜败。

## 补丁只读检查

读取基础和实际 patrol `app.unity3d` 的程序集，记录各自包／程序集 SHA-256。与独立原 PC 程序集反编译结果比较：RoundSkill、PreSkill、FinalResult、TextureCreator、VoiceManager、ResourceLoader 六类逐文本相同；Intro 的唯一反编译差异是奖励图标 `DoAnim` 调用显式转换为 `AutoSpriteBase`，没有删除开场。`BattleLogManager` 的 VS／debug 路径有 operationId 等改造，未用“整个 DLL 不同”推断战斗渲染被阉割。

基础与 patrol 的规范化 IL 对比共 1835 个方法，十处差异主要在 VS、debug 控件及 `BeforeBattle` 注入。`tools/patch_native_story_client.cs` 与 `tools/patch_patrol_client.cs` 没有覆盖 Intro／Skill／FinalResult 渲染方法。`OniDebugSurface.BeforeBattle` 确实可能向下一场战斗写参数，但仅在本地授权后应用 `nextBattle`，初始表为空（`tools/client_debug_surface.cs:11`、`:71`）。未发现无条件屏蔽动画或静音；实际会话里的调试覆盖项仍待检查。

另一个确切条件是原 `setParameter_as_Quest` 调用 `skipModeEnable(Layouter.isAutoSkip_ || Layouter.isFullAutoSkip_)`。启用巡检自动／完全自动会影响战斗播放；素材修复不会取消用户选择。客户端回归应记录这两个开关以及 `BattleEnvironment.soundOff` 的实际值，不改这三处同时碰运气。

## 审阅补全和回撤

已创建 **136 个审阅包**：8 个 `repacked_original`（一张同名本机提取原画无损重封＋七个资料库 PC 武将包原字节复制），128 个 `visual_fallback`（沿既有同类映射或明确的通用怪物／背景真图，写入可见 `COMPAT - REVIEW ONLY` 标记）。历史提取链未签名，配置把身份溯源边界另标待验证；不称这些替补为原怪物身份或原场地。

139 个去重怪物／背景需求由 10 个有效基础图＋129 个新图覆盖；新包逐一读回验证 PC 平台、导出对象名、容器绑定、非透明及像素指纹。**审阅组合的图像缺包／透明项为零，运行目录未变。** 武将覆盖在审阅组合由 59 增至 66／329；其余武将、技能牌、BGM 和 se503 仍保留明确缺口。全量审阅构建列出 4736 个未解决包，不用替补包的数量冒充全战斗复原。

工具的输出目录必须不存在、名称含 `review`，且不能与资产根、原画根、资料库根或运行安装目录重叠。所有源文件及像素由 SHA-256 固定；变更即拒绝构建。工具只写显式审阅目录，没有安装、挂载、HTTP、SQL、云端或 GUI 操作。回撤就是不挂载／丢弃此目录；不需要恢复数据库或覆盖运行文件。

复现命令使用参数占位符：

```powershell
# 仅验证公开快照自洽；不声称实盘资产通过。
python tools/verify_story_battle_assets.py

# 只读检查真实资产；本次正确退出 1，报告现存缺口。
python tools/verify_story_battle_assets.py --assets <assets-root> --overlay <explicit-library-release> --overlay patrol-first-two --out <new-audit-report.json>

# 从原表重新抓取；输出必须是不存在的新文件。
python tools/verify_story_battle_assets.py --capture --assets <assets-root> --client-code <decompiled-pc-root> --out <new-snapshot.json>

# 模板指纹已在审阅构建证据中记录；从指定单纹理 PC 真包无损重封。
python tools/build_story_battle_visuals.py --assets <assets-root> --art <original-art-root> --library <readonly-library-root> --template bundles/cch/0ff63c49ee6ae845d8645aa799c9795a.unity3d --template-sha256 8b28bea6a8e83e040fc5ba927aa9fb67b1d04a4f8a60c82b60ad2e34a32ab862 --out <absent-candidate-review>
```

`--capture` 记录失败也可成功退出，不能充当资源验收；通常不带 `--capture` 的真实审计才执行拒绝缺包的门禁。UnityPy/Pillow 只在真实解码或构建时导入，未安装时给明确的分析依赖错误；离线快照和服务器测试不需要 UnityPy。

## 门禁和后续

验证结果见配置的 `validation` 与 `review_build`。新增测试覆盖完整范围、哈希规则、危险路径、运行目录输出拒绝、源文件篡改、透明图、替补标记、损坏包及可选依赖缺失，不连接数据库或启动客户端。

下一步是引擎 PR 按上表补齐可信过程后，在既有本地客户端按批回归：关闭自动跳过，记录一场普通怪／一场章末 Boss／一次真实技能触发的 URL、控制台、画面和声音。资产安装另行审阅；云端部署、补丁写入和 PR 合并不属于本轮。本轮没有新增能回包的业务接口，既有 `battle/executeBattle` 仅作为读取的渲染契约。

新增分歧：透明包不等于缺 HTTP 响应；怪物战斗复用对话图后缀；QUEST_BATTLE 与五敌兵种不是同一个显示分支；BGM 当前走 bundle 而非旧 OGG 分支；PS3 移植战斗 prefab 的 se503 在 PC 表无行。上述均已与待验证项分开记录。

## 逐怪物资产清单

下列状态属于实盘读取；审阅补全列是候选包，不代表已安装。全部教学／两话／后三话 82 个 ID 均列出；重复立绘仍按各自原怪物 ID 追踪。

| 怪物 ID | 原 `images` | 实盘状态 | 审阅策略 |
| --- | --- | --- | --- |
| `q_boss_0001_01` | `cch2_00011` | 有效 | `original_asset` |
| `q_boss_0001_02` | `cch2_00119` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_03` | `cch2_00027` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_04` | `cch2_00120` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_05` | `cch2_00029` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_06` | `cch2_00058` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_07` | `cch2_00002` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_08` | `cch2_00028` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_09` | `cch2_00015` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_10` | `cch2_00049` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_11` | `cch2_00130` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_12` | `cch2_00130` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_13` | `cch2_00058` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_14` | `cch2_00058` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_15` | `cch2_00049` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_16` | `cch2_00074` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_17` | `cch2_00049` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_18` | `cch2_00122` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_19` | `cch2_00085` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_20` | `cch2_00097` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_21` | `cch2_00006` | 缺包 | `visual_fallback` |
| `q_boss_0001_22` | `cch2_00033` | 缺包 | `visual_fallback` |
| `q_boss_0001_23` | `cch2_00037` | 缺包 | `visual_fallback` |
| `q_boss_0001_24` | `cch2_00130` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_25` | `cch2_00039` | 缺包 | `visual_fallback` |
| `q_boss_0001_26` | `cch2_00087` | 缺包 | `visual_fallback` |
| `q_boss_0001_27` | `cch2_00057` | 缺包 | `visual_fallback` |
| `q_boss_0001_28` | `cch2_00070` | 缺包 | `visual_fallback` |
| `q_boss_0001_29` | `cch2_00054` | 缺包 | `visual_fallback` |
| `q_boss_0001_30` | `cch2_00125` | 缺包 | `visual_fallback` |
| `q_boss_0001_31` | `cch2_00042` | 缺包 | `visual_fallback` |
| `q_boss_0001_32` | `cch2_00050` | 缺包 | `visual_fallback` |
| `q_boss_0001_33` | `cch2_00180` | 缺包 | `visual_fallback` |
| `q_boss_0001_34` | `cch2_00074` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_35` | `cch2_00122` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_36` | `cch2_00044` | 缺包 | `visual_fallback` |
| `q_boss_0001_37` | `cch2_00087` | 缺包 | `visual_fallback` |
| `q_boss_0001_38` | `cch2_00126` | 缺包 | `visual_fallback` |
| `q_boss_0001_39` | `cch2_00121` | 缺包 | `visual_fallback` |
| `q_boss_0001_40` | `cch2_00097` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_41` | `cch2_00066` | 缺包 | `visual_fallback` |
| `q_boss_0001_42` | `cch2_00074` | 透明／异常 | `visual_fallback` |
| `q_boss_0001_43` | `cch2_00087` | 缺包 | `visual_fallback` |
| `q_boss_0001_44` | `cch2_00123` | 缺包 | `visual_fallback` |
| `q_boss_0001_45` | `cch2_00068` | 缺包 | `visual_fallback` |
| `q_boss_0001_46` | `cch2_00039` | 缺包 | `visual_fallback` |
| `q_boss_0001_47` | `cch2_00169` | 缺包 | `visual_fallback` |
| `q_boss_0001_48` | `cch2_00072` | 缺包 | `visual_fallback` |
| `q_boss_0001_49` | `cch2_00070` | 缺包 | `visual_fallback` |
| `q_boss_0001_50` | `cch2_00153` | 缺包 | `visual_fallback` |
| `q_mons_0000_01` | `cch2_00007` | 有效 | `original_asset` |
| `q_mons_0000_02` | `cch2_00004` | 缺包 | `repacked_original` |
| `q_mons_0001_01` | `cch2_00007` | 有效 | `original_asset` |
| `q_mons_0001_02` | `cch2_00004` | 缺包 | `repacked_original` |
| `q_mons_0001_03` | `cch2_00006` | 缺包 | `visual_fallback` |
| `q_mons_0001_04` | `cch2_00027` | 透明／异常 | `visual_fallback` |
| `q_mons_0001_05` | `cch2_00010` | 缺包 | `visual_fallback` |
| `q_mons_0001_06` | `cch2_00019` | 缺包 | `visual_fallback` |
| `q_mons_0001_07` | `cch2_00029` | 透明／异常 | `visual_fallback` |
| `q_mons_0001_08` | `cch2_00058` | 透明／异常 | `visual_fallback` |
| `q_mons_0001_09` | `cch2_00011` | 有效 | `original_asset` |
| `q_mons_0001_10` | `cch2_00012` | 缺包 | `visual_fallback` |
| `q_mons_0001_11` | `cch2_00008` | 缺包 | `visual_fallback` |
| `q_mons_0001_12` | `cch2_00049` | 透明／异常 | `visual_fallback` |
| `q_mons_0001_13` | `cch2_00037` | 缺包 | `visual_fallback` |
| `q_mons_0001_14` | `cch2_00015` | 透明／异常 | `visual_fallback` |
| `q_mons_0001_15` | `cch2_00020` | 缺包 | `visual_fallback` |
| `q_mons_0001_16` | `cch2_00060` | 缺包 | `visual_fallback` |
| `q_mons_0001_17` | `cch2_00030` | 缺包 | `visual_fallback` |
| `q_mons_0001_18` | `cch2_00086` | 缺包 | `visual_fallback` |
| `q_mons_0001_19` | `cch2_00004` | 缺包 | `repacked_original` |
| `q_mons_0001_20` | `cch2_00008` | 缺包 | `visual_fallback` |
| `q_mons_0001_21` | `cch2_00006` | 缺包 | `visual_fallback` |
| `q_mons_0001_22` | `cch2_00010` | 缺包 | `visual_fallback` |
| `q_mons_0001_23` | `cch2_00038` | 缺包 | `visual_fallback` |
| `q_mons_0001_24` | `cch2_00033` | 缺包 | `visual_fallback` |
| `q_mons_0001_25` | `cch2_00039` | 缺包 | `visual_fallback` |
| `q_mons_0001_26` | `cch2_00065` | 缺包 | `visual_fallback` |
| `q_mons_0001_27` | `cch2_00085` | 透明／异常 | `visual_fallback` |
| `q_mons_0001_28` | `cch2_00050` | 缺包 | `visual_fallback` |
| `q_mons_0001_29` | `cch2_00057` | 缺包 | `visual_fallback` |
| `q_mons_0001_30` | `cch2_00087` | 缺包 | `visual_fallback` |

门禁实测：默认 Python 全量 1565 项通过（跳过 70）；无 UnityPy 的现有 `.venv` 全量 1565 项通过（跳过 74）。最终新增文件定向回归两环境各 15 项通过，`.venv` 仅跳过 UnityPy 损坏包解码用例；contract_check 为 0 issues。
