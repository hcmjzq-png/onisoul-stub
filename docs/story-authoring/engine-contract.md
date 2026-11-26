# PC 客户端剧情演出命令

这些命令来自本地原始 PC DLL 静态核对，说明引擎具备的能力。前两话的 stq 脚本缺失，尚不能确定它们逐句怎样调用这些命令。

## 版本依据

| 文件 | SHA256 |
|---|---|
| `work/static-review-20261115/Assembly-CSharp.dll` | `b27be6995d07248f860e2c0700b50d52e936b17922b5568fa24f5d6659e6334e` |
| `assets/pc/bundles/scene/1243ea6aa67634ac98d68538c84a3a84.unity3d` | `0d9b8aa529e81c157eab58d87abe6bc5c26c90476da1ba597d4ccc7a1b088511` |

下列文件与行号指本机 `C:/Users/74378/AppData/Local/Temp/onisoul-story-pc-20261119/` 下的该 DLL 反编译结果，未作为游戏源码入仓。反编译器或格式变化后行号可能不同，按类名和方法名定位。`node` 必须是实际布局中的节点名；`handle` 是载入命令返回的对象句柄。

## 对象与画面

| 原生命令及参数 | 返回或等待 | 代码定位 |
|---|---|---|
| `loadLayout(string layout)` | 载入布局 | `Script/Layouter.cs:77` |
| `loadChara(string node, string filename)` | 返回 uint 句柄 | `Script/Layouter.cs:78` |
| `loadObject(string node, string filename)` | 返回 uint 句柄 | `Script/Layouter.cs:79` |
| `createPlane(string node, float r, float g, float b, float a)` | 返回 uint 句柄 | `Script/Layouter.cs:80` |
| `waitLoad()` | 等待资源载入 | `Script/StanderdLibrary.cs:32` |
| `setVisible(uint handle, bool visible)` | 改变可见性 | `Script/Layouter.cs:402` |
| `removeObject(uint handle)` | 清理该对象 | `Script/Layouter.cs:393` |
| `playEffect(uint handle, int pattern, float sec)` | 发起动画，调用本身不等待 | `Script/Layouter.cs:410` |
| `stopEffect(uint handle)` | 停止对象动画 | `Script/Layouter.cs:418` |
| `waitEffectEnd(uint handle)` | 等该对象动画结束 | `Script/Layouter.cs:426` |
| `waitEffectEndAll()` | 等所有对象动画结束 | `Script/Layouter.cs:439` |
| `fadeout(float sec)` / `fadein(float sec)` | 协程等待 | `Script/Layouter.cs:95` |
| `quest_loadQuestChara(string node, string characterId, int type)` | 查角色表取得图像，再返回句柄 | `QuestScriptCommand.cs:2060` |
| `quest_changeNode(uint handle, string node)` | 更换挂载节点 | `QuestScriptCommand.cs:248`，绑定处 |
| `quest_playShake(int x, int y, float sec)` | 镜头震动，与对象的 `Shake` 分开 | `QuestScriptCommand.cs:243`，绑定处 |

绑定声明的泛型第一个 `uint` 对上述载入函数是返回类型，不能误写成额外的输入参数。现有原始教程 XML 证实 `talk_layout`、`chara1_C`、`layer3`；没有据此确认左右位对应的节点名。`message/text`、`message/next` 来自 `Script/Layouter.cs:318`、`:326`；姓名栏节点 `messageName` 来自 `QuestScriptCommand.cs:22`。具体布局中是否具备所需节点仍要查资源。

## 动画编号

`EffectiveAnimation.cs:69` 绑定以下常量，`:100` 起按编号分派。创作稿可直接引用常量名，不能凭视觉效果自造原生命令。

| 编号 | 常量 | 已由代码证实的用途 |
|---|---|---|
| 0 / 1 | `SlideInL` / `SlideInR` | 从左右滑入 |
| 2 / 3 | `SlideOutL` / `SlideOutR` | 向左右滑出 |
| 4 / 5 | `SlideInY` / `SlideOutY` | 垂直滑入滑出 |
| 6 / 7 | `SlideInMinokiti` / `SlideOutMinokiti` | みの吉专用进退，见 `:229`、`:238` |
| 8 | `IdleMinokiti` | 上下往复循环，见 `:248` |
| 9 / 10 | `FadeIn` / `FadeOut` | 透明度变化；本版本 `FadeIn` 的目标 alpha 为 0.5，见 `:321` |
| 11 / 12 | `FadeGrayIn` / `FadeGrayOut` | RGB 在 0.375 与 1 之间变化，见 `:344`、`:361` |
| 13 / 14 | `FadeBlackIn` / `FadeBlackOut` | RGB 在 0 与 1 之间变化，见 `:378`、`:395` |
| 15–24 | `Transition1` 至 `Transition10` | 对应 10 个转场模式；逐个外观尚未试播 |
| 25 | `Shake` | 对象震动 |

发言者提亮、其余人物压暗可用灰度变化组织，但前两话实际脚本选了哪种效果、秒数多少仍未取得。不要把 `FadeOut` 当作“留在场上但变暗”，也不要因为常量存在就认定原作在某页使用了它。

`playEffect` 在跳过时把秒数改为 0（`Script/Layouter.cs:414`）。`IdleMinokiti` 使用 `pingPong` 循环，`IsPlaying` 按 iTween 计数判断（`EffectiveAnimation.cs:49`）。循环没有停止时，等待全部对象结束可能持续不返回。

## 文字与名字

| 原生命令或机制 | 用途 | 代码定位 |
|---|---|---|
| `setMessageSpped(int type)` | 设置文字速度，原名确实拼作 `Spped` | `Script/Layouter.cs:87`、`:480` |
| `clearMessage()` | 清文字 | `Script/Layouter.cs:88` |
| `setVisibleMessage(bool visible)` | 显示或隐藏文字框 | `Script/Layouter.cs:89` |
| `quest_setMessageName(string name)` | 设置姓名栏内容 | `QuestScriptCommand.cs:2007` |
| `quest_setVisibleMessageName(bool visible)` | 显示或隐藏姓名栏 | `QuestScriptCommand.cs:2025` |
| XML `<message id="消息键" />` | 取配套消息并交给渲染器 | `Script/Interpreter.cs:1118` |

`EffectiveText.cs:19` 的四档逐字延迟为：`MessageSlow=0` → 0.0664 秒，`MessageNormal=1` → 0.0332 秒，`MessageFast=2` → 0.0055 秒，`MessageFlush=3` → 0 秒；这是逐字配置，不含玩家读完与翻页所需时间，也不是已测得的前两话速度。

消息表根为 `message`，每个消息键下读取大写 `JP`（`Script/Messages.cs:10`、`:22`）。中文内容也需要写入本版本实际读取的键，不能照目录表的 `tw` 字段直接替换。

原生文本不是任意纯字符串，需在做导入器时处理：

- `EffectiveText.cs:87` 起要求文本中有 `!` 或 `@` 才进入显示流程；没有它们会直接结束。`!` / `!\n` 被转换成内部段分隔，`@` 被转换为 `\r`；人工换行与这些控制符不要混用。
- 同文件 `:159` 起，文字未全部显示时点击会补完；文字处于 `IsPause` 时进入下一页等待回调（`Script/Layouter.cs:237`）。不能把“点击补完”与“点击继续”算成一次固定延时。
- `Script/Messages.cs:59` 会把 ASCII 字母和下划线开头的标识符当变量替换。正文里的英文单词、下划线、转义换行以及控制符须专项验证，不能把普通英文译文原样拼进去。`@` 在变量替换阶段被保留。
- 人工正文、变量和分页应分别保存。当前只有写作模板，还没有验证过这些控制符的自动编码与往返转换。

## 选择与流程

| 原生命令及参数 | 含义或限制 | 代码定位 |
|---|---|---|
| `setSelectTitle(string title)` | 选择框标题 | `Script/Layouter.cs:90` |
| `addSelectCommand(string text)` | 添加选项 | `Script/Layouter.cs:541` |
| `showSelectCommand()` | 等待选择，协程给出 SelectedId | `Script/Layouter.cs:549` |
| `showSelectCommandSkip(int selectId)` | 支持跳过时指定选择 | `Script/Layouter.cs:570` |
| `waitSec(float sec)` | 按实时钟等待 | `Script/StanderdLibrary.cs:49` |
| `waitKey()` | 等空格、回车或鼠标释放 | `Script/StanderdLibrary.cs:58` |
| `quest_waitSecSkip(float sec)` | 时间到或玩家输入时继续 | `QuestScriptCommand.cs:2047` |
| `playScript(string filename)` | 等待子脚本完成 | `Script/Layouter.cs:655` |
| `quest_transitionBattle()` | 等待战斗切换；战后续接需结合具体脚本核对 | `QuestScriptCommand.cs:223`，绑定处 |

`showSelectCommand` 不会替所有多选题自动选择第一项。多选跳过应由脚本策略明确指定；`showSelectCommandSkip` 也需要合法选项。现阶段不推荐模板依赖 `waitFrame`：本次反编译 `Script/StanderdLibrary.cs:43` 的循环条件异常，运行语义未核实。

## 声音

| 原生命令及参数 | 代码定位 |
|---|---|
| `game_playSe(string id)` | `GameScriptCommand.cs:22` |
| `game_fadeSe(float volume, float sec)` | `GameScriptCommand.cs:23` |
| `game_playBGM(string id, float fadeTime)` | `GameScriptCommand.cs:24` |
| `game_playCrossFadeBGM(string id, float fadeTime)` | `GameScriptCommand.cs:25` |
| `game_stopBGM(float fadeTime)` | `GameScriptCommand.cs:26` |
| `game_loadVoice(string filename)` → uint | `GameScriptCommand.cs:30` |
| `game_playVoice(uint handle)` / `game_removeVoice(uint handle)` | `GameScriptCommand.cs:31`、`:33` |
| `quest_loadQuestCharacterVoice(string characterId, int type)` | `QuestScriptCommand.cs:2070` |
| `quest_playQuestCharacterVoice()` | `QuestScriptCommand.cs:2083` |

`game_playCrossFadeBGM` 在这个版本中与普通 BGM 命令都调用 `bgmPlayStream`（`GameScriptCommand.cs:82` 起），不能仅凭名字推断具有双轨交叉淡化。翻页暂停后播放 `se032` 的代码位于 `EffectiveText.cs:154`；不能因此认定录像中其余场景也用了这个 SE。声音是否实际存在、加载成功和与画面同步仍需试播。

## 接回客户端所缺的内容

`Quest.cs:6` 的入口是 `stq0_main_01`；`Script/StanderdLibrary.cs:94` 按脚本名前两段分组，`Script/Interpreter.cs` 的载入流程同时取 XML 与 `_stringtable.json`。`QuestScriptCommand.cs:754` 的 `eventScript` 是要执行的脚本选择，不是完整台词和演出正文。

需要把创作稿转换为这套原生语法，制作配套 TextAsset / AssetBundle，核对 MD5 路径、资源和布局，再做客户端试播。现有写作稿没有执行这些步骤；单改接口响应不会产生缺失的 stq 资产。
