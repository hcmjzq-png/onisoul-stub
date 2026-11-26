# 物语战斗回放引擎核对与候选验收（2026-11-26）

结论：修复物语专用技能槽投影、武具能力/技能接入、五人过量伤害后续出手和战斗记录统计；评审修正技能数/伤害/部队峰值为本场值，仅胜场/连胜累计，并补过量奖励与异常旧收据验证；未部署、未操作主人 GUI，原 PC 动画实播待批次回归。

研究基线 `5946f79`，交付前无冲突同步 `main 6366d5d`。对应系统子项 **S08.3 战斗解算与结果**。本报告是本候选的独立验收记录，供 PM 更新总台账，避免与并行物语任务修改同一台账文件。没有改 `combat_rules.py`、阵容公共基类、恶鬼、普通合战、大合战、主入口、教学或剧情脚本。

## 原版证据位置与类名校正

以下行号均相对于分析资料的 `country-select-20261115/pc/`，不公开本机绝对路径。已读 `BattleLogManager` 的信息模型、预技能/回合技能解析器、Boss 回合/HP/过量伤害解析、物语入口和结果读取；同时对照 `BattleEventList_PreSkill`、`BattleEventList_RoundSkill`、`BattleEventList_RoundBattleRes`、`BattleEventList_FinalResult`、`BattleResultManager`、`BattleSkipBtn`、`BattleOvercrankBtnBlinker`、`BattleReplayData`、`WebApiClient`、`IgBinary/Unserializer`。服务端对照 `combat_rules.py`、`quest_battle_formation.py`、`raid_battles.py:resolve`、`vs_combat.py` 和 `story_combat.py`。

在提供的分析目录中未找到独立的 `BattleScene`、`BattleProcess`、`BattleCharacter`、`SkillEffect`、`BattleResult` 类定义；现有 PC 反编译版本的对应消费者是 `BattleLogManager.Process`、`Information.Base.Character`、`PreSkillBlock`/`RoundSkillBlock`、各 `BattleEventList_*` 和 `BattleResultManager`。仓库也没有 `app/business/combat.py`，实际共享引擎为 `combat_rules.py`。没有用猜测的类名或字段名补协议。

物语入口 `BattleLogManager.cs:5355–5420` 中的 `setParameter_as_Quest` 在怪物请求回调里无条件设置 `bBossBattle=true`（5414），随后 `setParametersFromHash` 在 5563–5588 分发四段战报。因此 eventType 6 杂兵与 7 Boss 均使用单怪 Boss 回放解析器；不能凭事件 6 改成五对五战报。没有可供服务端设置的 `bBossBattle` 响应字段。背景/BGM属于客户端场景/资源选择，本次未增加虚构字段。

## 逐字段对照

`bundle` 表示来自本机原版反编译/原表的直接消费者证据；数据值本身不因此自动成为原服规则。`待验证` 明示本服策略，未冒充原服实现。下表覆盖本次涉及的关键消费字段，沿用字段也列出，防止把原有能力报告成新修复。

| 字段/事件 | 改造前 | 改造后 | 原版预期与精确来源 |
| --- | --- | --- | --- |
| 根 `log/information/process/result` | 已有 | 保持四段 | `BattleLogManager.cs:5563–5579`，bundle |
| `log.time/isBot/attackerId/attackerName/attackerCountryId/defenderId/defenderName/defenderCountryId/winner/decision` | 已有 | 保持身份/胜败及时间；重放取已存收据 | `Log.setup`，`BattleLogManager.cs:17–54`；胜败读取 4725，bundle |
| `information.attacker.characters.1st..5th`、`positions` | 公共阵容基类本来就遍历五格，空格跳过 | 保持实际五格；不填造不存在的武将 | `BattleLogManager.cs:574–588,4021–4038`，bundle；此前“四/五人被截断”不适用于该基类 |
| 每将 `name/characterCode/troopClass/attribute/sex/baseId/grade/level/voice` | 已有 | 保留，五人信息完整 | `Information.Base.Character.setup`，`BattleLogManager.cs:455–485`，bundle |
| 每将 `atk/def/int` | 角色存档总值，未计所选武具 | 加入满足装备等级门槛的自有武具总值；不重复加石头/武具的 `*Add` | `BattleLogManager.cs:479–484`、库存字段含义沿用已有 `VsFormation.formation`；装备门槛/独立技能组使用仓库既有实现，bundle/本服沿用策略 |
| 每将 `atkAdd/defAdd/intAdd` | 战报缺失 | 从存档单独投影，缺项为 0；不再加入总值 | `BattleLogManager.cs:482–484`，bundle；0 是可选记账字段缺省值 |
| 每将 `skills.1/2/3.{id,learning,level,exp,visible}` | 直接复制库存 `0/1/2`，消费者漏读第一个并错位 | 按原槽顺序投影为 `1/2/3`，不改库存 | `BattleLogManager.cs:139–157,486–493`；库存 `CharacterStatus.cs:205–215` 按原数字 key 创建 Skill，bundle |
| 每将 `bonus/work.{atk,def,int,tactics}` | 已有，work是开战技能后的值 | 保持；装备在开战前进入默认 ADI | `BattleLogManager.cs:161–180,495–497`，bundle |
| 武具技能 ID | 公共物语阵容没有载入武具技能 | 合格武具按学习门槛载入真实 `eskill...`，独立装备技能组；无独立虚构 equip 动画字段 | `BattleEventList_RoundSkill.cs:123–146` 区分 eskill；共用说明编译器只读复用，求解仍为 STORY_MONSTER |
| 双方 `category/name/level/attribute/country/leaderPosition` | 已有；怪物 level固定1 | 保留；有原来源 level 时透传，当前缺项仍为1 | `BattleLogManager.cs:547–558`、怪物 355–360，bundle；当前怪物 level缺省为本服待验证 |
| 双方 `maxHp/initHp/hp` | 已有；求解中每击将怪物HP夹为0并立即退出 | 内部保留负HP完成本轮后续出手；最终展示 hp夹为0；我方团体HP独立扣减 | `BattleLogManager.cs:559–565,3330–3338,3673–3687,3793–3810`，bundle；本服HP公式/敌攻防智仍待验证 |
| `defaultTotal/totalParameter` | 已有 | 保留默认/技能后全队总值，含合格武具 | `BattleLogManager.cs:571–572,3330–3348`，bundle |
| `maxDamage/totalDamage/roundDamage` | 玩家有，敌方缺总伤害/峰值 | 双方由实际出手累计；含过量伤害 | `BattleLogManager.cs:566–570`，bundle；按格累计属于本服统计策略 |
| 双方 `skillCount/comboCount` | 缺失，读成0 | 分开统计玩家/怪物实际 execSkill；当前没有连携求解，comboCount保留0 | `BattleLogManager.cs:568–569`，bundle；不能伪造非零连携 |
| `characters.monster.{id,name,category,level,attribute,maxHp,atk,def,int,voice,skills,work}` | 原名/HP/voice保留；技能写空 | 原来源有技能时载入 monsterSkill，按0起始连续key投影；区分敌我技能统计 | `BattleLogManager.cs:242–258,350–377`，bundle；当前原物语表只有 name/maxHp/voice/images，缺失能力继续用已标待验证配置 |
| 怪物可选 `action/action2/action2HpRatio/finishTurn/finishAction/attributeCoefAtk/attributeCoefDef` | 未投影 | 有真实来源时才透传，当前安装原表没有这些列 | `BattleLogManager.cs:369–375`、`getAttributeBonusValue:5014`，bundle。仅证明消费字段；特殊行动/属性倍率求解未新增原服规则，待验证 |
| `beginBattle` 与 `execCommonEffect/.../endExecCommonEffect` | 已有阵营加成 | 保持相同时机和mode | `BattleLogManager.cs:3275–3279,3373–3375`，bundle |
| `execSkill.value.id/owner.{attacker,defender}.0/target.target1/target.target2` | 已有字符技能事件；真实队已有合法开战技能，不是完全不触发 | 保留原事件；新增合格武具来源和可支持的说明变体；保持完整效果原子执行 | `PreSkillBlock:2077–2146,2178–2215`、`RoundSkillBlock:2835–2888,2945–2977`，bundle |
| `changeParam.{type,position,param.{atk,def,int}}/updateTotalParam.{type,param}/endExecSkill` | 已有 | 完整保留，旁路观察全队攻击峰值 | 同上；引擎只读复用说明编译器，不借用VS求解器 |
| `beforeSkills/turnSkills/skillEffects` | 无 | 不新增 | 本版本消费者使用线性 process 事件，未找到这些响应字段；不得按目标举例名称编造 |
| `beginTurn.value.turn`、`beginRound.value.{roundNumber,attacker,defender,attackerParam,defenderParam}` | 已有多轮五格 | 保持；击杀后完成当轮余下武将，再结束turn | `BattleLogManager.cs:3551–3613`，bundle |
| `beginPlayer/.../playerAttack.{turn,round,damage,critical,coef,additionalDamage}/endPlayer` | 单次攻击合法；杀敌立即终止余下格 | 每击一个完整块；critical来自真实技能状态；不把HP差直接塞进瞬时结算 | `BattleLogManager.cs:3653–3715`；真正读取damage/critical/additionalDamage，3673/3683/3688，bundle |
| `beginMonster/.../monsterAction.detail.{action,1st..5th,critical}/endMonster` | 已有攻击反击块 | 保留正确归属格/伤害；仅怪物存活时反击；死亡怪物不补假反击 | `BattleLogManager.cs:3771–3817`，bundle |
| `endRound/endTurn/endBattle.value.winner` | 已有 | 保持闭合顺序，败局我方0HP即停；已杀怪不启动新turn | `BattleLogManager.cs:3551–3569,3625–3630,3913`，bundle |
| `overkill/compoverkill/overkillRemainHP` | 服务端无这些字段，但提前终止导致缺后续hit | 仍由客户端从累计damage推导第二条血条；补齐余下hit，最终HP为0 | `checkOverkillFlags:3719–3768`；`BattleEventList_RoundBattleRes.cs:108–162`，bundle。不是额外传三个字段 |
| `information.battle.{isSettled,prevWinner,roundDecision,effects,usedTactics}` | 已有 | 保留，技能/战术消耗仍走原事务 | `Information.Battle`，`BattleLogManager.cs:641`起，bundle；没有跨模式改动 |
| `result.record.{skillCount,comboCount,totalDamage,maxAttack,totalWin,consecutiveWin}.{value,update}` | 技能/伤害按单场；maxAttack误取单将；胜场/连胜固定0，update固定false | 技能数/伤害为本场值，maxAttack为本场全队峰值 `combat.max_attack`，三项不跨历史累计；仅胜场/连胜从有效唯一收据累计，当前败局断连胜 | 字段消费 `BattleLogManager.cs:762–792`、`BattleResultManager.cs:739–741`，bundle；仓内 `raid_battles.py:563–566`、`normal_vs.py:429–430,498`、`tools/native_story_battle.py:198–201` 同为本场指标；胜场去重/排序策略为本服账本设计 |
| `result.payment/bonus/skill` | 由StoryQuest与StoryRewards结算 | 保持既有奖励/成长逻辑；重放不再结算 | `BattleLogManager.Result.setup:1013`周边；本次未修改奖励层 |

技能特写是客户端根据 `execSkill.id`、owner 和参数差分选择 `Skill_Pre_*` / `Skill_After_*` clips；`BattleEventList_PreSkill.cs:128–151,201–239` 和 `BattleEventList_RoundSkill.cs:80–176` 负责名称、立绘、技能效果、语音和增减值。服务端不应添加“技发动文本”来替代特写资产。库存技能槽修正使结果技能成长/卡面数据与1基消费者对应；**不会把它夸大成原先所有execSkill都没播放的唯一原因**。缺少贴图/clip/音效包仍由资产任务排查。

原版结果页 `BattleResultManager.cs:737–753` 读本场技能数/本场累计伤害/本场部队峰值，“累计伤害”指这一场内各次出手之和。初稿曾误将三项按历史累计，评审后已纠正；本场三项 `update=false` 与现有求解器保持一致，胜场/连胜仍在胜利时更新。该函数在 `!isBossBattle()` 时才显示总胜利/连胜；物语走Boss解析，后两项虽已正确回填，**不能声称原PC物语页会显示它们**。胜/败大屏由 `BattleEventList_FinalResult.cs:15–47,87–98` 根据 log.winner选择。

历史收据仅供胜场/连胜使用，按数值时间排序并去重；缺失/非法的收据容器、`information.attacker.totalDamage`、`log.time` 或胜负字段安全跳过，NaN/Infinity/布尔时间与非数值伤害也不计入，避免统计层因坏旧条目抛异常。统计读取不修改旧收据，已结算encounter仍按原不可变收据重放。

## 过量伤害奖励行为披露

补完杀敌当轮余下五人的出手会增加本场实际 `information.attacker.totalDamage`，因此也会恢复原先因提前截断而未触发的过量奖励资格；这次变化不只有演出效果。`story_quest.py:484` 已有规则：胜利且本场伤害达到 `overkillMultiplier * maxHp` 时，将冻结事件的 `source[6]` 作为bonus奖励来源。本次未改该判断、奖励表或倍率配置，保留原版过量演出/奖励列设计；倍率的原服数值证据仍按既有文档标待验证。

新增测试经真实内存 `StoryQuest.battle` 结算与奖励入账验证：Boss HP2700、五将攻击各3000时，首击3750已杀敌但未达5400；余下补刀后本场伤害18750，触发 `source[6]` 并保存bonus奖励收据；同阵容攻击各600时本场伤害3750，获胜但不足5400，无bonus及bonus收据。两种情况都验证同encounter重放不再次发奖，不根据请求中自报伤害决定资格。

## 原实况观察

参考 [BV1Rx411T7nJ，22:36–23:00](https://www.bilibili.com/video/BV1Rx411T7nJ/?t=1356)。通过公开媒体接口读取该段，每3秒抽帧，共8帧，只存本地work，不提交视频或原图。

可见敌方HP归零/追加杀提示后，次锋、中坚、副将、大将依次换人，攻击闪光和伤害数字仍继续播放；底部五张卡逐格高亮。末尾转场。该段支持“杀敌后保留同一轮余下武将出手”，不支持“第一击打空血条就立即endBattle”。片段没有提供本服真实战报、服务器数值公式或原服怪物反击概率；不能据此推算敌方属性。本次没有把视频抽帧当成本服GUI验收，也没有声称从该24秒验证了技能特写和战斗记录整页。

## 数值与只读真环境预检

使用真实 `TableCatalog`（无fixture/清单绕过）和本机既有测试MySQL。连接明确回环3307，`START TRANSACTION READ ONLY`，不调用数据库save、不开服务、不换客户端、不覆盖运行目录。取当前主力配置，在内存副本运行真实 `build_registry`、`StoryQuest` 和 `battle/executeBattle`；事务及服务依赖注入为内存存储，战斗handler本身未替换。模拟的pending遭遇账本是显式构造的，怪物/阵容/技能/装备使用真实来源；**这是结算仿真，未冒充300步探索/GUI通关验收**。

本节21场真实账号结果为初稿预检证据；本轮评审修正只改展示统计及历史读取防御，不改变出手数值，按约束未再连接数据库或读取运行目录，而用仓库fixture在内存补验。

主力五人原始总能力为攻4301/防4523/智5176，含实际9项可用技能，未指定武具。弱队同样五人，三维各100，移除技能/武具/战术；只在内存副本变更，不改主人存档。主力高触发种子 `animation-audit` 10场全部9次技能、5次攻击、累计62155伤害、全队峰值26764；包含暴击，怪物第一击已死，所以反击为0，**没有人为安排死怪反击**。

| 地点 | 杂兵HP | Boss HP | 主力（两种遭遇） | 弱队（两种遭遇） |
| --- | ---: | ---: | --- | --- |
| 1-1 | 2160 | 2700 | 胜，1轮，5次攻击，0反击 | 败，2轮，7次攻击/反击，进度归0 |
| 1-10 | 3277 | 19848 | 胜，1轮，5次攻击，0反击 | 败，2轮，7次攻击/反击，进度归0 |
| 2-1 | 4828 | 4828 | 胜，1轮，5次攻击，0反击 | 败，2轮，7次攻击/反击，进度归0 |
| 2-9 | 6453 | 27439 | 胜，1轮，5次攻击，0反击 | 败，2轮，7次攻击/反击，进度归0 |
| 2-10 | 6453 | **40748** | 胜，1轮，5次攻击，0反击 | 败，2轮，7次攻击/反击，进度归0 |

另取明确披露的种子 `no-critical-first`，原主力2-10 Boss：**胜，2轮，10次攻击，7次技能，7次反击，2次暴击，累计50321伤害，部队攻击峰值19107，我方HP 14000→13160**。验证怪物未死时正常反击、真实扣血；不为保留反击而篡改数值或暴击。

21场都验证同encounter重放严格相等且重放后内存存档不变；弱队经真实handler结算后的step为0。每场事件均有对应的出手/结束块，单位测试额外按逐击扣血回放到最终HP。JSON战报 **9010–18360字节**，IgBinary **5266–9928字节**（均为脱敏仿真身份）；高触发主力的IgBinary在约9KB，未因多轮/过量伤害膨胀失控。弱队技能数0是移除技能后的真实结果，不伪造非零技能记录。

原怪物表的 name/maxHp/voice/images照旧。敌 atk240/def180/int120、evil/class1、无级别列时level1、玩家HP公式、maxTurns100以及数值公式继续是已有 **待验证** 本服策略；没有按视频推造属性。源行若以后带入属性系数/特殊行动，透传只解决消费者元数据，特殊行动/系数的原服解算仍需直接证据。未将这些待验证项写成“完全还原原服平衡”。

## IgBinary与重播/高速/略过

`WebApiClient.cs:1407,1519–1531` 的请求方法声明IgBinary偏好，但 `sendRequest:300–318` 按响应Content-Type选择IgBinary/MessagePack/JSON。本服物语当前由现有HTTP层返回JSON，原PC可以读取；未改公共传输层影响其他模式。

预检额外编码完整战报为IgBinary v2：字符串去重，数字保持PC double范围。`tools/check_story_igbinary.ps1` 在进程内编译**原版** `IgBinary/Unserializer.cs`，只适配反编译文件作用域namespace语法和类可见性，没有替换解码逻辑。21场全部经原C#解码器解码，与编码前JSON结构严格相等；另有现行MessagePack编码器往返验证。IgBinary输出仅为预检数据，未声称线上响应已切IgBinary。

`BattleSkipBtn.cs:7–28` 的略过/重播使用FlowManager与已缓存的LogManager；`BattleReplayData.cs:15–23` 复用当前战报。`BattleOvercrankBtnBlinker.cs:17–48` 切1.75x/4x/1x，仅修改客户端timeScale。服务端保证事件完整、同encounter不重算/不扣第二次；**本轮未操作GUI按钮，按钮不卡死/实播无异常仍待批次回归**。

## 测试与门禁

- `python -m unittest discover -s tests`：同步最新main后的最终全量 **1562项，0 failures / 0 errors，73 skipped，166.095秒**，包含新增的 **11项回放测试**。同步前1549项也已通过；因基线新增内容才执行最终全量，没有重复无关整轮。共享模式既有恶鬼/普通VS/大合战测试由全量覆盖，未修改其实现。
- 跳过项来自现有缺省SQL/二进制或本机可选条件；没有为它们另建数据库/容器。不能把跳过计为通过。
- 新增回放测试覆盖五格与技能槽、开战/回合技能完整块、装备门槛和归属、STORY_MONSTER过滤、暴击、连续反击、弱队败局、过量伤害余下出手、收据去重/时序/连胜、JSON/MessagePack/IgBinary结构与PC数值范围。
- 评审修正定向 **13项通过**：连打两场后第二场三项指标只显示当前值、旧坏收据安全跳过、实际过量bonus资格及重放不重复入账；修正轮全量 **1564项、0 failures / 0 errors、70 skipped、142.300秒，进程退出码0**。
- 评审修正IgBinary：新增 **5场fixture战报**（首场/第二场/坏历史跳过/过量奖/非过量），全部经原C#解码器往返且结构严格相等；不读取数据库、运行目录或GUI。
- `python tools/contract_check.py`：**402端点，1167响应键，0 issues**。
- `python tools/check_public_config.py` 及 `--staged`：**0 findings**（全量1289文件，暂存6文件）。私有路径、账号标识、原存档、媒体和临时工具全部留work或私有配置，不提交。
- 评审修正再次运行 `contract_check.py` 与 `check_public_config.py`/`--staged`：**0 issues / 0 findings**，暂存仅本轮3文件。

复跑命令（占位路径，不能直接替换成正式服）：

```powershell
python tools/story_battle_animation_preflight.py --tables '<local-tables>' --profiles '<private-local-profiles.json>' --private-dir work/story-animation-native --client-source '<analysis-pc-source>' --report work/story-animation-preflight.json
python -m unittest tests.test_story_battle_replay
```

`StoryQuest` 已向求解器传入完整player/source/config，未发现需要新增透传字段，因此没有修改该并行敏感文件。已结算旧encounter仍直接读原收据，不迁移/改写原战报；新解算使用本候选。下一项是由PM合并相关资产候选后在既有本地客户端批次验证技发动特写、怪物受击/反击、胜败页和三枚回放按钮；本候选不自行部署或合并。
