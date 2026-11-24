# 普通恶鬼罗刹玩法与验收

2026-11-24验收更正：普通讨伐、救援、连续削血、结束确认、目标领奖、排名和调试回退已接入，限定原PC流程与本地MySQL读回通过；**普通首领的遭遇生成尚未完成，不能按完整玩法交付**。本次已去掉查询和确认后的自动续生，服务端请求重放通过，客户端待批次回归。没有新建客户端、数据库或服务实例，没有部署云端。

## 本轮发现及处理

| 类别 | 原现象 / 根因 | 处理结果 |
| --- | --- | --- |
| 服务端逻辑bug R1 | 原本地战斗只在胜利时发奖，忽略原表 losePoint/loseSoul；等级与救援比例也未使用 | 胜败均结算，按原表本人/好友比例；费用、奖励、HP、收据同一事务 |
| 服务端协议bug R2 | 战报回包带 succeeded/now，原PC逐项强转Hashtable并解析数字键 | 改为数字键记录表，包含实际伤害；救援收件人数也按原客户端要求返回裸记录表 |
| 内部功能补齐 R3（不计原业务bug） | 原代码将totalWin/consecutiveWin固定为0 | 已持久化胜场、连胜及记录标记；但原PC恶鬼分支设置bBossBattle=true，BattleResultManager.setDefaultEvents不读取这两项，不能把恶鬼画面仍为0当作服务端显示故障证据 |
| 功能缺口 F1 | 战斗引擎及3个依赖只在本机运行目录，主分支缺文件/接线 | 纳入仓库并正常注册，保留其他战斗类型及其他成就分类的原处理器 |
| 功能缺口 F2（未完成） | 普通物语遭遇尚未接通 | 已去掉entries无目标默认生成贝格丹娜、remove后重生同种的逻辑；原始遭遇表与等级表已找到，但尚未接入，不能算完整生成玩法 |
| 本轮补丁引入的逻辑缺陷 G1 | 查询与结束确认均可生成目标，导致同种首领无限续生 | 已改为查询返回已有目标、结束确认只清理该次目标；明确与原有R1/R2分开计数 |
| 功能缺口 F3 | friend始终空，救援请求与跨角色结算未实现 | 双向已接受好友、首领求援授权、好友费用、共享HP和参战记录全部接通 |
| 功能缺口 F4 | 目标进度恒lock，正常领奖未实现 | 原表35档逐档判定及发奖；每次客户端点击有稳定operationId，重试返回原结果 |
| 功能缺口 F5 | 日/周/国排名无处理器，列表rank恒-1 | 同一结算事务记录分数，正常排名读取实际记录；按期切换及历史日/周查询 |
| 调试适配 | 旧回退只认识固定首领、16条收据，不含参战记录/排名/掉落 | 适配新版账本、按攻击链回退；有其他修改时拒绝覆盖 |

统计更正：**2类明确服务端bug已修；5类功能缺口中4类补齐，F2仍未完成；另1项内部统计补齐和1项调试适配**。R3按客户端真实消费路径重新分类，不把内部功能或兼容网页重复计为历史bug。此前“13类已修、剩余0”的统计仍不使用。

用户确认在普通面板点“确认完了”后出现，因此重新实测普通路径，全程不调试生成、不回退：第一战未击破，HP50000→2626，回面板仍Lv1且保留残血；第二战击破，HP2626→0，存档defeated=1；在普通面板点“确认完了”后，客户端与存档均变Lv2、HP130303、index36。“击破确认后仍为1级”在当前版本这次未复现，不能直接归因于用户操作；已知固定同种首领的生成逻辑仍未完成。升级曲线只是本服兼容规则，不作为原版规则证据。此次正常战斗进度及奖励保留，未用回退掩盖结束后的状态。

## 本次四个问题的取证与修正

- 生成来源：原始`quest_index`引用`raidBossEncountId`；本机原表`raidBossEncount`有52行，`raidBossLevel`有100行。示例`raidBossEncount_1_0001`含stepMin=10、stepMax=20、encountRatioMin=50及四个候选、各权重25。字段值不直接等同于已经恢复的触发概率。等级表含up/down及param/payment各组参数，不能把现有线性插值说成原公式。[先前原表取证](research-331/results/b-adventure/README.md)已经记录这两张表；是代码未接入，不是资源永久缺失。
- 无限续生：本轮补丁原先在entries和remove中调用spawn，每次重置时限、击破后按同种累计击破数升一级、最高100级继续续生。这个行为没有原服证据，G1已修：无本人目标时返回`player={}`，确认击破或逃跑目标只删除该目标。`RaidBossList.createBossList`原生支持空player映射。显式调试生成仍可用；新目标的普通物语生产入口继续列F2未完成。
- 6:17 PM：原`RaidBossBattleInfo.setUp`读取每名参战者的`lastDate`，从Unix秒转换后加8小时，再调用`ToShortTimeString()`；表示最后一次攻击时间18:17，不是首领剩余时间。首领倒计时另读`limitDate`，无需为这个显示修改服务端。
- HTML：当前`ranking/ranking_score.html`和`reward/reward.html`是本服写的简化兼容页，不是原版网页恢复。原讨伐主面板是Unity原生，排行和奖励预览由原`app.js`加载外部iframe、经原生Mediator交换数据。本机美术目录已确认有`raidBoss.tga/png`、`mypageRanking.tga/png`、`RewardMenu.tga/png`，实际查看过图集；可复用按钮、边框、底图等素材。检查过的美术、原客户端及webclient目录未找到这两页原始HTML，不能由此断言所有存档都没有；图集也不等于完整网页布局。页面视觉重建仍未完成，不再笼统计作缺图片。

G1验证：原有25项相关测试通过，另加旧current迁移后清理的回归1项通过。在既有辅助角色上使用其原有过期首领：查询迁移旧current → 正常remove → 同请求重试 → 两次entries均为空；MySQL中encounters为空、无activeBoss，nextIndex未增加、库存和奖励未变。首次返回的旧首领来自旧档迁移，不是自动生成。之后恢复辅助角色原有账本并撤销临时会话；未触碰用户当前角色。此项客户端待批次回归，不把服务端重放冒充客户端验收。

## 实际闭环

- 原PC从主城进入本人讨伐，正常战斗胜利：扣20 BP，获得300讨伐点、150紫魂，HP归零。原请求重放不重复扣发。
- 既有第二角色正常接受好友并请求救援，原PC看到好友目标及10 BP费用，正常救援胜利获得90讨伐点、150紫魂。双方存档和共用HP读回一致。
- 两个并发相同救援请求只扣一次10 BP，只增加一条收据、一次HP变化。
- 原PC正常领取第一档目标奖励，武将19→20；六个奖励槽均发放。界面下一目标5000，显示还差4561；原operationId重放未增加库存或推进档位。
- 此前原PC确认过期讨伐后自动生成新目标的行为已归为G1并撤销；当前仅服务端重放确认清理后为空，客户端待批次回归。正常发送救援请求返回一名好友的原实测仍有效。
- 原PC排名页显示实际139讨伐点、第一名；目标奖励预览显示原表奖励。兼容页经原客户端消息桥调用，不读取或复制Token。
- 第二种首领通过真实HTTP接口完成三次攻击（两次未击破、一次胜利），分别发250紫魂，胜利另掉一件珍宝；调试回退恢复库存、BP、积分及排行。
- 所有35档目标奖励在实际安装表和当前角色副本上校验发放，不写真实角色。没有将35档全部点领的客户端测试当作前提。
- 本批清理撤回测试奖励、好友及排行贡献，恢复19武将、25建筑及原有资源；保留实例/遭遇ID高水位和撤销收据，避免旧请求击中新目标。临时第二角色会话撤销。

最终完整回归1056项：997通过、59项跳过。其中35项MySQL集成未启用、9项本地输入路径未指定、4项HUD测试缺UnityPy、11项可选Portal缺测试依赖。[59项逐项清单](raid-skipped-tests-20261124.md)。不能把997项通过解释为全部功能验收通过。最终战绩字段调整另跑38项相关回归通过。

## bundle证据与字段

| 接口 / 内容 | 字段 | 来源 |
| --- | --- | --- |
| getRaidBossEntries | now、player、friend、score、normScore、rank；ownerInfo、entry.owner/index、raidBossInfo；无本人目标player={} | bundle：RaidBossScene.createList、RaidBossList.createBossList（hash.Count!=0才创建本人目标）、RaidBoss.setUp |
| raidBossInfo | id、hp、maxHp、level、limitDate、status=alive/punish/escape | bundle：RaidBoss.setRaidBossData、RaidBossMonsterInfo.setBoss |
| getRaidBossDetail | now、ownerInfo、playersInfo、raidBossInfo | bundle：RaidBossBattleInfoList.setRaidBossHistory |
| playersInfo每人 | playerId、name、avatar、grade、attackCount、totalDamage、lastDate | bundle：RaidBossBattleInfo.setUp；玩家身份来自真实存档 |
| executeBattle | log、information.attacker/defender/battle、process、result.payment/point/record/skill/bonus | bundle：BattleLogManager及原PC实际战斗播放；本服执行结果，不伪称原服战斗公式已复原 |
| getRaidBossLogs | 数字键；date、action、from.name、to.name、values.damage、punish | bundle：mypageRasetsu.resetItems及mypageRasetsuLog.init |
| sendRescueRequest | 每位实际收件好友一项，根无信封 | bundle：RaidBossScene.helpAppeal直接使用根Hashtable.Count |
| trophy进度及领奖 | raidBossPoint.level/status；progress、rewards、toInbox、characters、equips | bundle：RaidBossNorm.setNowNormStatus/receiveNorm；注意toInbox的小写b |
| 排名 | brief.rank/score/lastRank；entries、myRecord、rankers；rank/score/username/playerId/country | bundle：HTMLRankingMediator、HTMLRankingMediator_RaidBoss/National |
| 领奖operationId | 每次receiveNorm调用新建对象持有GUID，可靠队列重试复用 | 本服客户端扩展，非原协议字段；只改3个原方法，保留26760个其他方法体 |

localRaidV1、raid_rankings_v1、transition、trophyOperations等均为本服内部存储，不是新增原版回包字段。

## 明确的本服规则与待验证项

- 原表提供费用、时限、属性上下限、胜败奖励区间、本人/好友系数、技能定义、目标阈值和奖励物品。这些引用为bundle证据。
- **待验证**：原服等级曲线、参数/奖励区间抽选算法、暴击基础概率、每周维护切换时刻及全部技能解释器语义。本服采用每次击破升一级、1..100级线性插值、基础暴击0、CST周一0点换周，明确作为兼容规则。已支持的技能按实际定义/描述结算，未知效果不伪造发动。
- 原安装资源缺少reward02珍宝池；**兼容池**使用series08_01001中五件真实可入库珍宝，按原首领jewelRatioBase及本人/好友系数抽取、击破时发一件。不是原服reward02池或概率公式恢复的证据。
- 每周积分及目标领奖状态重置，旧operationId收据保留，旧请求不能领新周奖励。当前首次迁移保留已有分数，不捏造旧日/旧周事件；排名从实际记录的结算事件统计。
- 背包满或奖励定义无效时整个领奖失败，不消耗领取资格；本批未扩展通用收件箱的物品种类。释放容量后可重新正常领取。
- 不包含巨型恶鬼、大合战、战争或所有物语遭遇规则；不以此宣称全服原版规则已经复原。

## 缺资源单独统计

本批网关实际见10个不同404 URL：6贴图、2 BGM、1任务资源、1排行HTML；与历史61个URL不做未经去重的相加。
补了排行及奖励预览两个兼容HTML，排行URL已200且原PC可查看实际数据；剩余9个404不阻塞本批闭环。它们不计入服务端bug；有可复用的源图不等于资源包已经映射成功，分别记录文件可用与请求404。

## 安装与回退

服务端随正常main装配注册，不需要复制本机私有目录。原表仍从运营者已有目录装载。
客户端用tools/build_raid_client.py叠加在当前兼容包上，校验输入SHA并验证其他方法/资源未变；tools/local_collection_client.py的raid-client扩展提供备份安装和按摘要回退。
两个兼容HTML随仓库web目录发布。真实本机路径、Token、MySQL凭据和私人抓包不入库。
