# 第3.2步：PC全8篇选关、步数、HUD与脚本分派规格

本 PR 交付可离线验证的400章底座与模板，不接业务路由、不修改客户端或运行目录。以下均为后续实装规格；客户端待批次回归。术语对应为 `questId=篇`、`chapterId=话`、`areaId=章`，键为 `story/q/c/a`，不要把40话误作400章。

## 证据与补丁版本

读取分析目录的 `story-stage21/{QuestStorySelector,QuestStoryAreaSelector,QuestAreaTableAccessor,QuestScriptCommand,QuestDataCache,Script.Interpreter}.decompiled.cs`，以及已存在旧PC反编译的 `Quest.cs`、`QuestHUDController.cs`。只读检查既有 `patrol-first-two/app.unity3d` 中的 DLL，未加载执行 CLR、未连接客户端、未改部署文件。

| 输入 | SHA256 / 定位依据 |
| --- | --- |
| 原始 Assembly-CSharp.dll | `0c34100effc18c976850ba66b42660366b0fc2e6cb718abc77204b95b4a512e1`，`tools/patch_native_story_client.cs` 的 Run 白名单 |
| 现有巡检 app.unity3d | `cb55e0177aa880bca87ae7f00a3eb2ffc7f74dca493c1982c576319e0fafb84b` |
| 其内巡检 DLL | `1479038236d931a70b53ffd7efc8f8163761de73011d7dd0924409c7096f74b0` |
| web/client/app.unity3d | `693ad56180d5dbe20f6ba6dbc2422c3e8b3983ac6c374821fc8199b45001466a`，与巡检包不同，不据此断言当前URL服务哪一份 |

差异：仓库 `tools/client_native_story.cs` 的 `CurrentStep()` 仍为教程 `quest0/chapter1/area1`，`PreviewDialogueChapter()` 返回 `q*10+c`，HUD全隐藏；现有巡检DLL已放宽至 `questId<=1`，前两话分派用 `c*100+a`，HUD仅放行 `q=1,c<=2`。因此必须先识别输入版本，不能仅替换仓库常数后宣称已覆盖既有客户端。

后续构建应从白名单原始程序集重建 helper；如要增量修复巡检DLL，必须完整比对方法的规范化IL、字段引用与分支目标。下述巡检IL偏移为**方法代码起点相对偏移**，token仅对上述巡检DLL有效；未知指纹、未知控制流、重复helper一律停止输出。仅生成到明确的评审输出目录，不覆盖源包；本 PR 没有执行该构建。

## 1. 第三话禁选、跨篇及章资格

原始 `QuestStorySelector.setQuestId(Type,int)` 在 `m>0` 时读取前一话的 `CompleteFlags["chapter"+m]`。`Prev_isOpen(type,id)` 读取前篇最后启用话的完成旗标。保留真实完成数据，不能改成常量 true 或读取收集4/4作为通关资格。

`tools/patch_native_story_client.cs` 中 `RestrictPatrolEpisodeScope()` 在原始 `setQuestId` 的 `IL_02a4: ldloc.s V_19` 前插入下列调用；V_18 是零基话索引：

```text
ldarg.1                    // kind
ldarg.2                    // questId
ldloc V_18                 // chapterIndex 0..4
ldloc V_19                 // original flag4
call bool OniNativeStory::IsPatrolEpisodeUnlocked(int,int,int,bool)
```

现有 helper token `0x0600685d`：`IL_0007 ldarg.1; IL_0008 ldc.i4.1; IL_0009 bne.un fallback; IL_000e ldarg.2; IL_000f ldc.i4.2; IL_0010 blt fallback; IL_0015 ldc.i4.0; ret` 导致巡检第三话起禁选。后续替换该helper整个方法体，或从原始程序集重新插入通用helper，签名不变，语义精确为：

```csharp
bool EpisodeUnlocked(int kind, int quest, int zeroBasedEpisode, bool original) {
    if (kind != 1) return original;
    if (quest < 1 || quest > 8 || zeroBasedEpisode < 0 || zeroBasedEpisode >= 5) return false;
    return original && EnabledBatch(quest, zeroBasedEpisode + 1);
}
```

`EnabledBatch` 读取新清单的 batchId 与已放行最大批次；七批是本服放行政策，非原版规则。开放8篇不等于将全部进度解锁，服务端仍以永久完成账本核验严格前序。

`Prev_isOpen` 只保留 `kind==Story && id==1` 的首篇入口豁免；q2..8必须验证 `q-1` 的5话全部完成，缺键/空表返回false。该豁免不等于绕过服务端正常玩法准入。现有原始实现只看前篇最后话，应补齐1..5缺键防御，不能被异常缓存中孤立chapter5误放行。`setQuestId` 内 `quest_1_open` 开关为true时可能绕过 `Prev_isOpen`，因此通用helper还须在 Story 第一话位置显式合取前篇资格，而不能依赖这个UI开关维持顺序。

章资格：原始 `QuestStoryAreaSelector.setup` 的 `IL_039e: ldloc.s V_26` 被 `IsPatrolAreaUnlocked(int kind,int quest,Hashtable chapter,int areaIndex,bool original)` 替换；调用局部变量按现有验证器为 `V_1.type_, V_1.questId_, V_8, V_23, V_26`。现有helper token `0x0600685e` 在 `IL_0007..0009` 仅接受quest1。后续扩大到quest1..8，保持零基 `areaIndex==0` 由已解锁话资格决定；`areaIndex>0` 只认 `ChapterData["area"+areaIndex]["complete"]==1.0`，并合取当前话资格。键缺失、类型错误、索引不在0..9返回false，其他模式返回original。

`setStoryNextButtonSetting` 原始 `IL_015c` 曾被预览常数改写：先按 `RestoreInstruction` 与原始指令核对恢复，再在 enabled story 列表构造处过滤 `1<=questId<=8`；保留教程原导航分支，禁止把停用quest9加入 next/skip 列表。空列表先禁用按钮并返回，防止 `array3[0]` 越界。q8末尾 next/skip 必须关闭。下一篇按钮可以显示锁定篇的简介，但点进后所有话仍按真实前序禁用。

注意：上面的4参数 EpisodeUnlocked 仅处理范围与批次；前篇/当前话资格在插入点调用的独立资格查询中合取，不能在不改签名的情况下凭4参数伪造完整跨篇校验。推荐新增 `CampaignEpisodeGate(kind,quest,chapterIndex,original)` 包装器，内部从 QuestDataCache 安全取完成旗标后组合范围／批次／前序；替换一次调用引用即可。

## 2. CurrentStep 与稳定探索请求

现有 `OniNativeStory.CurrentStep()` token `0x06006859`：

```text
IL_002f ldloc V_0
IL_0033 ldfld int QuestDataCache/ProgressParameter::questId_
IL_0038 ldc.i4.1
IL_0039 bgt IL_0048
IL_003e ldloc V_0
IL_0042 ldfld int QuestDataCache/ProgressParameter::step_
IL_0047 ret
IL_0048 ldc.i4 2147483647
IL_004d ret
```

不能只把 `ldc.i4.1` 换成8：原逻辑没有下界，会接受负questId。重建整个helper体，保留null/type检查，对主线要求 `1<=q<=8,1<=c<=5,1<=a<=10,0<=step<=manifest.steps(q,c,a)`，满足时返回 `p.step_`。独立教程 `q0/c1/a1` 保持现有教程步数来源；其他模式、负数、9篇、越界章返回 `int.MaxValue`。范围校验是本服兼容保护，客户端值不能代替服务端扣费/步序校验。

`WebApiClient.executeQuest` 中 `quest/executeQuestEx` 调用之前继续调用 `OniNativeStory.Annotate(Hashtable)`。一次新点击生成一次operationId；可靠队列重试复用已经序列化的同一请求，不能在网络重发时生成新nonce。expectedStep必须取已同步进度。通用状态机只计算下一状态；原子扣费、会话、版本校验和回包收据由后续2.2适配器持有。

## 3. HUD 全8篇可操作

`QuestHUDController.setup(int)` 尾部已插入 `call OniNativeStory.DisablePreviewActions(hud)`。现有helper token `0x0600685c` 在 `IL_000a..0010` 检查q==1，在 `IL_001f..0025` 检查c<=2，然后 `IL_002a ret`；其余路径 `IL_002b..0062` 隐藏 questButton/autoSkip/fullAutoSkip。

后续保留调用插点，替换整个helper体：若参数为已放行批次内且合法的Story q1..8/c1..5/a1..10，直接return，让原setup决定按钮可见性和Valid状态；其他路径保持既有版本行为，教程分支单独回归。不能在helper里无条件 `SetActive(true)`，否则会覆盖原待战、点数不足、剧情禁止操作的状态。手动探索随七批范围开放；autoSkip/fullAutoSkip仅在2.2的服务端能力已实际挂载时保留原setup设置，否则明确禁用这两个按钮，不能单靠HUD提前宣称自动探索可用。

## 4. 通用命名与原生脚本入口

原 `Quest.scriptName_g` 固定 `stq0_main_01`，`Quest.Start` 播放它；原 `QuestScriptCommand.startQuest` 也缓存它。保留教程入口与原始 `stq0_original_01` 回退。旧 `build_patrol_story.py` 仅生成20个 `stq1_patrol{c:02}{a:02}_01` 分支，而且分派值为 `c*100+a`，继续沿用会跨篇碰撞。

新增规范名与本 PR `script_name()` 一致：`stqcmp_q{q:02}_e{c:02}_c{a:02}_{01|pending|explore|completed}`，8×5×10×4共1,600入口。bundle基名通过去掉最后一个下划线后缀得到（`rsplit('_',1)`），PC缓存路径为 `stq/MD5_UTF16LE(bundleName).unity3d`。不要用 `split('_',1)` 截断新名字。

后续新增独立客户端helper `CampaignScriptName()`，读取/检查同一个QuestParameter后返回主线名或空串；在 `QuestScriptCommand.bindFunctions` 仿照 `quest_localCurrentStep` 绑定 `quest_campaignScriptName`（沿用原字符串代理delegate类型，不能用int代理）。主分派脚本按字符串调用 `playScript(quest_campaignScriptName())`；空串回退原入口，避免400个手写分支。保留旧 `quest_previewDialogueChapter` 供既有20个巡检脚本使用，不再用它驱动全8篇。后续编译器读取本PR模板及人工覆盖，不能覆盖2.4/3.1正在精修的巡检内容；优先按章节覆盖表读取已验人工脚本，其余才编译模板。

每章入口先 `quest_start`，读 `quest_getPunishScriptName` 处理pending/explore/completed恢复，再按可信step循环到15。每个正权重event6或7走 `quest_transitionBattle`；胜利后恢复同章后续step，失败返回可重试状态。不要以“看到了Boss战报”当整章完成。`transitionBattle` 中 `stepCount_==0` 会先调用 `stepNext`，后续恢复入口必须核对 `processStepEvent` 的待战恢复路径，避免重扣一步；不凭空设置stepCount_常量。

客户端 `startQuest` 原只会从Boss事件自动恢复，而第3.2步也有途中怪以及无Boss章；服务端 `getQuestBossPunish` 必须对全部pending事件6/7返回准确通用 `_pending` 脚本，或后续单独补通用遭遇恢复逻辑。该适配尚未挂载；不能把本PR纯状态机测试冒充原PC恢复已验。

最后一步普通事件仍要处理获物；若最后一步是event6，先等战斗胜利再结算。仅收到可信整章可结算状态后，依次等待 `quest_processQuestResult`、`quest_playItemGainResult` 两个IEnumerator，再转选关。全程无Boss不调用空monster的战斗；第10/14格Boss后继续走到第15格。

## 5. 必须通过的后续验收用例

| 用例 | 预期 |
| --- | --- |
| q1话2完成→话3；话2未完成但收集4/4 | 前者可选，后者话3禁选 |
| `1_5 -> 2_1 -> ... -> 8_5` | 只凭完整前篇五话旗标解锁；缺键或孤立chapter5不放行 |
| `quest_1_open` 为true/false、七个最大批次 | 无法越过批次／真实前序 |
| q8话5章10完成 | 不出现q9入口、next/skip禁用 |
| q1..8/c1..5/a1..10，step0..15 | CurrentStep准确；原生步数/HUD/章键一致 |
| q=-1/9,c=0/6,a=0/11,step=-1/16，非story | 拒绝主线分派；其他模式保持原行为 |
| 400个主入口、四个恢复后缀 | 无命名碰撞、对应bundle可加载；缺包应报缺资源而非改发501 |
| `story/3/4/10`、`story/7/5/9` | 第10步Boss胜利仅继续；第11..15步未付费/待战均不能领奖 |
| `story/8/1/7` | 第14步Boss胜利后仍有第15步，末格敌战失败不通关 |
| `story/3/5/3` | 没有正权重Boss；15步全部解析后完成，途中/末格敌战失败不通关 |
| 任意步pending重登、已胜未领奖重登、已完成重登 | 同run／原始布局版本恢复，不重扣、不重奖 |
| 教程q0、普通恶鬼、普通合战等 | 原入口／鉴权／分派行为不受主线范围改造影响 |
| 真实视觉574项、人工覆盖、模板回退 | 所有已声明替补有可见像素与sha证明；无透明占位；替补不称原图恢复 |

本PR对6000 section、四个特例的胜负/结算、400章顺序与归档做离线测试及真表只读预检。以上IL/GUI/客户端播放用例属于下一次实装验收，本次均未宣称通过。
