# 本批服务端字段来源与边界

## 天下割据战本地选场

| 接口和字段 | 来源 | 范围 |
| --- | --- | --- |
| `turfWar/getWarSituation` → `openWarTime`、`endWarTime`、`updateTime`、`bonus.endTime` | bundle，`PluginRunner_DoBattleNormal.cs:86`、`TurfWarWorldMap.cs:169,254` | 时间来自本地场次声明，刷新时间暂用关闭时间，原服排期及援军时段待验证。空援军使用原客户端识别的负值。 |
| `turfWar/getWarSituation.situation`、`isMovable` 和 `turfWar/moveBattlefield` | bundle，`decisiveBattleSituation.cs:88–102` 读取两军点数和以 100 为满值的比例；`TurfWarWorldMap.cs:294–324` 发送战场目录 ID 并读取成功信封 | 同一开放场次首次选场后可免费转场一次。阵营、比分和历史战场以服务器记录为准。免费、次数、胜方比值是本地规则，原服规则待验证。 |
| `ranking/getTopRankersInTurfWar` → `rankers` | bundle，`TurfWarBriefCache.cs:423` 和 `TurfWarDetailSide.cs:108–155` 读取 Hashtable 行的 `avatar.{baseId,grade}`、`rank`、`country`、`username` | 详情显示本场指定阵营的前五名。头像用胜方编队的领队武将，榜单由本地胜场积分生成。 |
| `ranking/getRankersInTurfWar`、`getDailyRankersInTurfWar`、`getBriefOfTurfWar`、`getBriefOfTurfWarDaily` | bundle，`HTMLRankingMediator_Tenka.cs:157–234`、`HTMLRankingMediator.cs:239–337`、`mypageRankingWindow.cs:786–835`。详榜 `entries/timestamp/myRecord/rankers`，排行行 `rank/score/playerId/username/country`，简表 `brief.{score,rank,lastRank}` | 本地总榜／日榜、阵营和战场筛选、分页。日界 UTC+8，最近闭场供上期总榜，按积分并列排名。 |
| `battle/getSelfRecord`（`matchingType=turfWar`）→ `costs.<编队>.{gold,food,wood,iron}`、`verificationCode`、`record.{won,lost,average,dailyAttackPoint,dailyDefensePoint,totalAttackPoint,totalDefensePoint}`、`bonus.{endTime,team,battlefield}`、`turfWarBattlePoint.{level,status}` | bundle，`decisiveBattleSituation.cs:116`、`PlayerDeck.cs:234`、`BattleCost.cs:75`、`NormRewardWindow.cs:179`。消费预览来自原 `battleCost` 类别 2 | 胜负来自当前本地场次，胜率按本地整数百分比，积分按攻守分别读取真实胜场。空验证码及无援军是本地占位。 |
| `battle/getRivals2`（`matchingType=turfWar`）→ `updateTime`、`rivals.<角色ID>.{username,country,level,countryRank,deck,record,gainPoint}` | bundle，`vsSettingCache.cs:94` 和 `AdversaryData.cs:58`。`deck` 是五个 `{baseId,grade}` 槽，`record` 提供 `dailyPoint`，`gainPoint` 提供 `base`、`countryRankBonus`、`hierarchy` | 同场敌方、最多八人、即时刷新、基础 1 分、无额外官位分及 `near` 是本地规则，原服匹配、刷新和计分待验证。 |
| `battle/executeBattle`（`VS_BATTLE`，`isTurfWar=true`）→ `log`、`information`、`process`、`result` | bundle，`WebApiClient.cs:1393–1407`、`BattleLogManager.cs:5469–5489,5563–5584`、`vsSetting.cs:785–815`。双方身份、编队、逐位置战斗过程、四资源扣费后 `amount/maxAmount`、胜负、`record.totalWin/consecutiveWin/skillCount/maxAttack`、`result.points.attacker/defender` 沿用 [VS 战报字段](analysis/normal-vs.md#字段来源) | `operationId`、数值战报编号、扣费收据和场内胜负属于本服兼容。沿用现有 VS 引擎，本地胜方 1 分且无单场掉落。原服战斗及计分待验证。失败沿用原客户端识别的 `errorReason`。 |
| `battle/getVsBattleLogs`（`type=turfWar`）→ `logs.<战报编号>.{battleType,type,date,winner,rival,rivalId,country,isBot,field,decision}`、`details`、`turfWarResultLogCount` | bundle，`mypageBattleLogUpdateTurfWar.cs:20,55–93`、`mypageBattleLog.cs:47–73`。上限来自原表 `defines.turf_war_log_max/turf_war_detail_max` | 本地攻守各取最新 50 条、各开放最新 3 条重放。本人有最近闭场结果时 `turfWarResultLogCount` 为 1，客户端据此启用上次结果按钮。履历只读，关闭场次保留。 |
| `battle/getVsReplayData`（`type=turfWar`）、`battle/getTurfWarReplayData` → 原战报四段 | bundle，普通重放按钮经 `mypageBattleLogItem.cs:96–111` 进入 `BattleLogManager.cs:5426–5448` 的共用接口。独立端点在 `WebApiClient.cs:1619–1626` 仅见包装器 | 两入口读取同一份存档，仅交战双方可取自己的可重放战报。本地通过守方索引查找原收据，读取不触发结算。 |
| `trophy/getTrophyProgress`、`trophy/completeTrophy`（`access=turfWarBattle`）→ `turfWarBattlePoint.{level,status}`、`progress`、`rewards`、`toInbox` | bundle，`NormRewardWindow.cs:66–98,131–153,179`，档位与奖品来自 `turfWarBattle_trophy`、`reward06_trophy`。`operationId` 与 `inventoryStatus` 沿用共用兼容字段 | 本地以当前场次进攻胜场积分依序领取，每档一次，库存满转收件箱。同编号重放无需重复发奖。 |
| `turfWar/getTurfWarResultLog`、`turfWar/receiveTurfWarReward` → `schedule.{open,close}`、`gainRedSoul`、`rank`、`score`、`defenseScore`、`global.{end,daily}`、`battlefield.{end,daily}`、`bonuses.{fieldWon?,teamWon?}` | bundle，`WebApiClient.cs:2834–2847`、`TurfWarResultRenderer.cs:61–195,197–234` | 两接口返回最近闭场的本人总榜、战场榜、日榜、赤魂与适用的胜利倍率。全局 `score` 为进攻分，`defenseScore` 为守备分，名次沿用攻守总分。`getTurfWarResultLog` 只读，`receiveTurfWarReward` 原子发奖或转投并记收据。排名增量、战场倍率计算与原结果 HTML 待验证。 |
| `common/getEventStatuses.turfWar.{status,closeWarTime,endWarTime,resultCloseTime,updateTime}`、`turfWar/getWarSituation.selfBelong` | bundle，`TurfWarBriefCache.cs:349–374,452–478`、`PoliticEventTurfWarButton.cs:119–157` | `close` 期对选场待领角色显示领奖入口，同期提供闭场阵营和战场。30 分钟图标窗口及最近一期范围为本服设计，原服时限待验证。 |

## Item 66 第三波 B 好友特典码与活动序列号

| 接口和字段 | 来源 | 范围 |
| --- | --- | --- |
| `invitation/getMyCode` → `invitation.myCode` | bundle，`mypageInvitation.getInvitationCode` | 本人码首次查看时分配，待建角返回空字符串。旧静态契约曾将 `myCode` 列在根级，以原客户端的嵌套读取为准。 |
| `invitation/getPlayer` → `invitation.playerId` | bundle，`LoginEnvironment.registerInvitationCode` 检查嵌套键是否存在 | 成功只回邀请人标识；无效、自邀或限频返回空 `invitation`。已认证的待建角账号可调用。 |
| `auth/createPlayer` 的 `invitationCode` | bundle，`LoginEnvironment.createNewPlayer` | 空值走普通建角。邀请码生成、首绑、限额及双方发奖是本服 `compat` 规则，原服规则待验证。 |
| `politic/mypage/useEventcode` → `error`、`name`、`itemIds.<道具ID>` | bundle，`mypageSerialCodeWindow.resultSerialCode` | `error` 空字符串表示成功，`used` 已用、`expire` 过期、`ban` 失败提示，`invalid` 由原客户端默认分支显示无效提示。发行批次、奖品、次数和 `operationId` 是本服兼容规则，原服值待验证。 |
| `politic/mypage/getEventcodeLogs` → `logs.<数字序号>.{eventcode,name,createdTime}` | bundle，`mypageSerialCode.getSerialCodeRecordLogs/resetItems` | 原客户端请求 `0,-1`，按键升序排列后每页 10 条。可选 `fromTime`、`toTime` 与服务端区间语义是本服兼容扩展，原服筛选规则待验证。 |

接入及验收范围见[第三波 B 记录](analysis/playtest-batch3-wave3b-reward-codes-20261129.md)。

## 2026-12-02 巨恶退场与国家加成

| 接口和字段 | 来源 | 范围 |
| --- | --- | --- |
| `giganticRaidBoss/entryGiganticRaidBoss`、`getGiganticRaidBossInformation` 拒绝时 `succeeded=false/recoverable/errorCode/message/sceneExit=politic` | 待验证（本服兼容信封） | 仅认证后可恢复业务拒绝。移除成功战况占位。原生场景离线守卫消费转场指示。 |
| `giganticRaidBoss/getGiganticRaidBossEventResult.countryRank/gainRatio` | bundle（原 PC `GiganticRaidBossResultRenderer.cs:30–37`、47 行原表） | 取冻结击破榜和表内百分比。未冻结或无击破回 `-1/0`。 |
| 战果、国力摘要 `nationalPowerGain.{eventId,countryId,rank,gainPercent,eligibleFrom,validFrom,validUntil,active,status}` | 待验证（本服权益投影） | 战果可为 `unsettled/noRank/scheduled/active/superseded/expired`。摘要只附在有效期内选中的权益，没有则回 `null`。 |
| `common/getBriefOfNationalPower.nationalPowerBase/nationalPowerBonus`，原有 `nationalPower` 和 `ranking/getBriefOfNationalPower.brief.score` | 待验证（本服基数、取整与择高规则），bundle（既有国力、排名字段） | 本地 `gold-only` 期以国家累计账本为基数，取最高有效比例，向下取整。国力摘要与排行使用同源场次。 |

考据、适用范围与客户端批验见[巨恶安全退场与国家加成](analysis/gigantic-exit-and-power-20261202.md)。

## 2026-11-27 巨恶第二步-B（历史记录）

| 接口／字段或行为 | 来源 | 范围及限制 |
| --- | --- | --- |
| 个人贡献／最大伤害 `brief/myRecord/rankers` 本国范围，国家行 `countryId`（保留country） | bundle（2014 PC Region.Prefecture／国家行消费者）；待验证（本服并列资格规则） | 报名本国、正伤害且已攻击；竞赛并列1,1,3，各得同档全奖。请求country不授权跨国个人榜。 |
| 结果 `gainRatio` | bundle（47行国力原表、PC结果消费者） | 30／25／20／15／10／5／3，非奖励倍数；未接实际国力基数，不能称已生效。 |
| 结果 `nationalPowerGain.{eventId,countryId,rank,gainPercent,eligibleFrom,validFrom,validUntil,active,status,reason}` | 待验证（本服国家权益读模型） | 持久国家／场次记录，当前pendingIntegration、active=false、有效期null；未冻结为unsettled，无名次结算后noRank。国力函数接口同源，不改变供纳、国力或奖品数值。 |
| 结果 `luckyCountList` 及新增 `luckyRecords[].phase/count/username/operationId` | bundle（数值字符串→姓名）；待验证（跨阶段显示／结构扩展） | 同次数拼接所有姓名及已知阶段，避免覆盖；旧行不猜phase。原HTML实机待验。 |
| 结果 `settlement` 收据映射；内部 `rewardTables/settlement/settlementReceipts/basicRewards` | 待验证（本服扩展／存档） | 奖励表版本、报名国家、名次冻结；贡献／最大伤害／未领目标／pending独立收据。grant_or_parcel、库存和收据同事务，GET不触发结算。 |
| `settle_due(event_id)`、LocalGiganticSchedule开／关／切／恢复排期后的委托 | 待验证（后台服务命令，非新增玩家RPC） | 关场控制提交后立即结算；同一控制重放可安全重试。自然排期需后台显式调用，未新增定时进程。 |
| `result.payment/toInbox` 中原reward15_01 A组黑魂；未决非A槽 | bundle（原行／数量／权重）；待验证（本服分组算法、独立概率／随机池） | 简单100、普通300／200权重1:4、困难1000；三种非A引用全部保留pending，不伪造随机池或独立槽概率。 |
| 状态／排行／结果等GET只读；资格仅报名命令提交 | 待验证（本服存储／准入时点） | snapshot只读一致性事务，无角色准备、计时同步、空记录插入或暗中发奖；仍按真实主城权限校验报名。 |

来源、事务规则及当时未恢复部分见[第二步-B记录](analysis/gigantic-step2b-settlement-20261127.md)。

## 2026-11-27 巨恶第一步（工作分支，未部署）

| 接口／字段或行为 | 来源 | 范围及限制 |
| --- | --- | --- |
| 真实missions派生的建设／收获／编队／物语／巨恶位 | bundle（原表）；待验证（本服资格策略） | 任务503为disable；完成主城四项权限且活动开放时服务端首次唤醒，资格收据投影巨恶位。客户端unlockBits不作为权限来源，不改原任务／奖励表。 |
| `giganticRaidsV1.eligibility[eventId].{playerId,eventId,policy,source,awakenedAt,derivedBits,missionStates}` | 待验证（本服内部收据，非wire） | 与活动探测／报名同事务，来源server-compatibility，永久保留审计；任务权限不满足时收据不能单独授权。 |
| Portal配置 `local_gigantic`；`GET /portal-api/admin/gigantic` 的 `now/source/status/eventId/boss/start/end/close/resultClose/remaining/tableVersion/override` | 待验证（本服管理协议） | source为schedule/local-test，status为idle/open/pause/close；时间Unix秒，无场时身份与时间null、remaining=0；tableVersion为冻结的首领整表SHA256。仅local-test、直接回环及管理员会话。 |
| 同路径POST请求 `action/operationId/expectedEventId/boss/durationSeconds` 与响应追加 `action/operationId` | 待验证（本服管理协议） | start/end/switch/clear；32位hex操作ID与完整意图、管理员、实例绑定，expectedEventId必传（无场null）；默认1800秒，phase=-1拒绝；同源＋CSRF；非本地正式模式无写路由。 |
| shared `localControl/localScheduleOperations`、event的 `sequence/source/tableVersion/createdBy/sealed` | 待验证（内部控制记录，非玩家wire） | 与原正常出击共享事务；封存原时段、操作者、操作身份，历史不覆盖，收据与权益本轮不淘汰；全部奖池版本冻结留后续结算步骤。 |
| 历史场显式 `eventId` 的战况／目标进度／领取／结果 | 待验证（本服兼容扩展） | 本人旧报名权益在显示窗口后仍可读／领已达目标，新出击仍只认当前场；没有暗中补发pending或期末奖。 |
| COMPAT `OnReply` 的 `succeeded=false/recoverable/message/errorReason/warning` | bundle（既有信封键）／待验证（兼容UI行为） | 可恢复失败显示message、停止成功跳转、清旧战况；6种真实C#回调测试通过；客户端待批次回归。 |

来源、规则分歧和脱敏金样见[巨恶第一步记录](analysis/gigantic-step1-20261127.md)。

## 2026-11-27 恶鬼履历与过期恢复（R10／R08）

基于 main `4a9ce6c`；服务端定向回归及原 C# 消费代码离线执行通过，**客户端待批次回归，未部署**。逐行证据、排序／保留／防重口径见[本轮记录](analysis/raid-logs-recovery-20261127.md)。

| 接口／字段 | 来源 | 范围及限制 |
| --- | --- | --- |
| `battle/getRaidBossLogs.<数字键>.date/action/from.name/to.name` | bundle：mypageRasetsuLog.init、mypageRasetsuItem.update | 裸映射；date 为 float Unix 秒，JSON 保留小数点以对齐 PC 的 double 拆箱，旧已存整数日志也在读取时归一；action 精确为 Encount／ReceiveRescue／Result；from.name 为显示姓名，to.name 为首领消息表键。 |
| 战果 `values.damage/punish` | bundle：mypageRasetsu.cs:61–72 | 实际 HP 减少量与是否击破 bool；遭遇／救援省略这两项。 |
| 履历数字键顺序／保留 | bundle（按数字升序、每页10条）；待验证（本服保留策略） | 最新事件置0，日期倒序／同秒提交逆序，总计保留100条；每遭遇每好友救援去重，解绑任一侧隐藏其请求；独立于不可裁剪的攻击收据。 |
| 普通恶鬼 `battle/executeBattle.warning` | bundle：BattleLogManager.cs:5293 | 旧entry／已击破／已逃跑／倒计时到期及事务冲突，附 #142 的 succeeded=false/recoverable/errorCode/message（待验证，本服扩展），wire 不含 errorReason；原客户端跳过扣本地BP和战报解析。鉴权不走 warning。 |
| 旧详情 `now/ownerInfo/playersInfo/raidBossInfo={}` | bundle：RaidBossBattleInfoList.cs:78–104 | 已鉴权旧目标详情利用原 OWNERACCEPT 返回列表；不替换为另一目标。当前已结束目标仍返回真实 status。 |
| 好友权限拒绝的 `succeeded=false/errorReason/message` | bundle（GameRestarter.isError 的拦截键）；待验证（本服拒绝策略） | 解绑／非好友、未获救援权限的攻击及缺失目标拥有者走 fatal，省略 recoverable/warning，由原过滤器阻断详情／战斗回调，#142 不改写。缺失的可选好友行仅跳过；旧履历迁移中的未知首领／损坏单条收据跳过且保留原收据。 |
| 可选攻击请求 `operationId`、内部 `localRaidV1.logs/operations`、`rescueRecipients` | 待验证（本服扩展／内部存档） | operationId 16–128位字母数字下划线连字符，绑定 owner／entry／固定双方deck0；同entry先重放原收据、不双扣BP；身份最多10000条且不淘汰。内部字段不进入wire。 |

## 2026-11-27 第一波合并后的现行契约

代码基线：main `5f9e5ebd33f4413dccfdf0dd971d094dd2b67f12`，含PR #137/#139/#140/#141/#143/#144/#145/#146/#147/#148。未找到生成本Markdown的脚本；本节按现行handler及各批字段证据手工核对，路由快照另由export_system_status.py生成。以下bundle均为原客户端消费／原表证据，不把本轮文档核对写成客户端动态实测；新增行为均为**客户端待批次回归**，未部署。下文逐日记录保留各批证据，涉及旧实现的结论以本节为准。

| 接口／字段或行为 | 来源 | 当前范围及限制 |
| --- | --- | --- |
| `politic/lottery/lot.characters.<序号>.skills.0/1/2.{id,learning,level,exp,visible}` | bundle（字段及门槛消费）；待验证（生成策略） | 新G1卡从真实skillRefreshG2/G4/G6选三槽，learning=2/4/6；SERVER_COMPAT_SKILL_POLICY为均匀、去重及保守继承资格过滤，不是原服固有技／概率。初始level=1、exp=0、visible=true为本服策略；旧测试目录未声明刷新表时可保留空槽。 |
| `deck/gradeUpCharacter.learningSkills`、`characterData.skills` | bundle（DeckConflate_Evo／CharacterStatus）；待验证（补槽策略） | 已有预设按保存门槛解锁；老空技卡仅在成功跨G2/G4/G6时补该门槛空槽并返回觉醒映射，失败不补、不覆盖旧技能，不生成未知G8池。 |
| `ordinaryLotteryReceiptsV1/ordinaryLotteryReceiptOrderV1` | 待验证（本服内部存档，不进wire） | 2048条显式FIFO取代满额硬停；窗口内同ID同意图精确重放，冲突拒绝、失败不淘汰；旧无nonce抽签仍拒绝，淘汰身份无无限期保护。 |
| 恶鬼／VS／大合战 `information.<side>.characters.<战位>.skills.1/2/3` | bundle（BattleLogManager.Character） | 战报键为1起，库存仍为0/1/2，解算仍按库存数字槽排序；只在投影时转换，不二次移动物语槽。恶鬼武具三围及原生eskill已接，未知条件／未支持效果不发动；恶鬼／大合战保持击破即停。 |
| `result.record.skillCount.value/update`、`maxAttack.value/update` | bundle（BattleResultManager）；待验证（统计计算口径） | 三模式取本场玩家阵营实际技能发动数及玩家全队攻击总和峰值，包含已支持武具；不把敌方技能计入，不用单卡峰值。 |
| 恶鬼 `result` 中既有家宝奖励映射 | bundle（raidBoss.jewelReward→reward02_battle→item08）；待验证（分布） | 99个非空引用全部存在，97池含合法家宝，2池仅item16；另5池混item04。只从启用category=jewel的合法条目去重均匀抽取，空／缺／无家宝池不造替代品，原服精确掉率仍待验证。 |
| `ranking/getBriefOfBattle`、`getBriefOfBattleDaily`、`getBriefOfCountryBattle` 的 `brief.score/rank/lastRank`、国家根 `timestamp` | bundle（mypageRankingWindow） | 同源详细周／日积分榜和国家当天胜率榜；国家时间严格为yyyy-MM-ddTHH:mm:ss+0000。无国家历史快照时lastRank=-1；未入个人榜rank=-1、score=0。不凭HTML奖励消费者补造unit/ranksize/isCurrent。 |
| 主城12条登记写RPC请求 `operationId`；三种升级可选 `expectedLevel` | 待验证（本服兼容请求扩展） | 覆盖建造／施工、三种升级、进化、道路、移动／收纳／部署，完整名单见[主城专项](analysis/audit-batch3-city-replay-20261127.md)。32位小写hex身份绑定API及除token／operationId外全部参数；expectedLevel在批量／连续升级逐建筑检查。无身份仍按原协议逐次执行，不外推到出售等其他入口。 |
| `cityWriteOperationsV1.{order,receipts}` | 待验证（本服内部存档） | 共用512条成功FIFO，费用／状态／完整原成功回包同次CAS保存；重放不执行动作、不保存、不刷新年龄。内部api/intent/response/responseDigest不进wire，保留数字根道路回包与原now；512是条数上限，非字节上限。 |
| `politic/task/accelerateProduceTask` 请求 `operationId/expectedDueTime`，内部 `productionAccelerationReceiptsV1` | 待验证（本服兼容请求／存档） | 显式身份512条FIFO，换token可重放；旧PC无身份按任务代次和目标时间采用120秒滑动防重，完全同体新点击仍可能被当作重发。超窗／已淘汰ID无永久保证，内部收据不进wire。 |
| `politic/support_item/useDopingItem/useSkillPotion` 请求 `operationId`，内部 `itemUseOperationsV1` | 待验证（本服兼容请求／存档） | 两入口共用512条FIFO，意图绑定API及业务参数／JSON类型，重放完整成功响应且不保存、不再扣道具或成长。原PC无身份仍允许合法同参连续使用；拆除铃未纳入新增收据；兼容客户端须在HTTP重试前生成一次身份。 |
| `common/stampLoginSheet` 请求 `operationId`；`accountProgress.loginStampOperationsV1` | 待验证（本服兼容请求／存档） | 独立512条FIFO；同日同ID同计划重放原成功，其他ID／无ID同日仍失败，旧ID跨日或计划冲突拒绝。getLoginStampSheet仍只允许token，既有stampCount保持bundle double。 |
| 月签到既有 `loginSheet/stampCount/nextStampDate` 及满仓交付 | bundle（字段／消费）；待验证（溢流策略） | 月计划cap路径按maxAmount直发，精确超额经既有收件箱转投；盖章、库存、包裹及可选收据同次保存。响应不新增toInbox，loginSheet仍给完整奖额；注入计划reject语义和指纹不变，不写成原服活动恢复。 |
| 大合战报名／新出击资格；`additionalResult.chain/chainBonus/chainId/bonusContributePoint/contributePoint/punishPoint/reward/toInbox` | bundle（任务解锁位、Addition消费者、原奖励表）；待验证（结算时点／映射策略） | 真实任务权限校验unlockGiganticRaidBoss，困难20级；幸运命中用数值字符串索引0投影次数／原幸运行ID／贡献点，物品独立放reward/toInbox，不重复payment。参与奖为每活动每阶段首次有伤害攻击发一次的本服策略，原服时点待验证。 |
| `giganticRaidsV1.events[event].extraRewards`、`ONISOUL_GIGANTIC_REWARD_TABLE` | 待验证（内部存档／加载配置，非HTTP字段） | 114行reward15原池已找回，65个参与与8个去重幸运引用核对；未由本轮安装。缺池保留pending，补池后同活动下一次新出击兑现，旧操作重放／查询不发奖；reward15_01基础池及独立排行／期末奖未接。 |
| 八条危险写占位的既有 `succeeded=false/errorReason` | bundle（错误消费者）；待验证（关闭策略） | 技能刷新／技能币／武具进化／地图切换／两种卡包／九宫格抽取及领奖明确拒绝且不扣费。local-test现有LocalPaidBooster可覆盖buy，其他七条不因此开放。 |
| `quest/getChapterData` 当前run步数；步进 `eventInfo.eventType/rewardInfo/bonusInfo/toInbox/encountInfo` | bundle（字段）；待验证（通知调度策略） | 复刷投影实际进度，保留历史complete；恶鬼通知持久绑定当前目标，获将3／道路战6／Boss7保留事件并顺延，物品2格保留完整奖励且可发eventType=8。稳定身份重放／跨章恢复不重复生成目标。 |

逐项来源、代码和验证边界见[第一波同步记录](project-status/wave1-sync-20261127.md)。#139／#146只提供待安装视听交付；#148的30章配置是author_completed前置内容，未扩大正常RPC开放范围，也未新增响应字段。

## 既有批次字段证据

2026-11-26 主线回归纠正：`common/getLoginStampSheet`／`common/stampLoginSheet` 的 `stampCount` 为 **bundle** 的 `double`，`UserStatus.addLoginBounus` 与 `LoginBounusMenu.setup` 均先按 double 读取再转 int；`key_types.tsv` 的 `LoginBounusMenu.setup@0x1F3343` 同样记录 `System.Double`。旧 `api_contract.tsv` 把最终计数转换误记为 wire 的 int，本轮纠正两条契约，成功回包保留已实现的 `loginSheet:Hashtable`、`nextStampDate:string` 及 double 计数。鉴权／重复领取失败仍只报错误，不补空奖励字段。`inbox/resolveParcels.inventoryStatus` 为本服兼容扩展：旧档缺少行动点时回空 map，原 `UserStatus.updateActionPoint` 逐项更新，空表不会清零或补发点数；资源、实体与奖励收据保持原值／既有事务规则。[本轮验收](project-status/main-regression-20261126.md)。

2026-11-25 普通武具强化：`deck/powerUpEquip` 的 `usedIds/usedResources.gold/addExp/addLevel/addParams/powerUpRank/equipData` 为 **bundle**，原消费者是 `DeckEquip_Conflate`，不把主件字段误写为 `characterData`。原 `equipLevel` 费用／材料点／经验和品阶上限已接；`growRate` 数值来自原表，但百分比曲线、取整及满级余经验处理为 **待验证／本服策略**。内部 `equipStrengtheningV1` 及编号上界不进响应。[字段、算法边界和原PC验收](analysis/equip-powerup.md)。

2026-11-25 养成连续推进：`deck/gradeUpCharacter`、`deck/inheritCharacterSkill` 和 `politic/support_item/useDopingItem/useDopingRemoveItem/useSkillPotion` 已接正常客户端。逐字段 **bundle** 消费点、数值规则和 **待验证／本服兼容策略** 分别见[进化](analysis/character-evolution.md#响应字段来源)、[继承](analysis/character-inheritance.md#规则与字段来源)、[道具](analysis/character-items.md#来源及支持范围)。继承槽号零基、技能宝珠 `slot` 字符串1～3；后者支持全数实际数量。`skills` 回包统一补齐0／1／2，空槽只给 `id=empty`，不改存档。原 PC 已验证两次进化、继承、吃石／卸除、技能1→4级；无操作编号的道具请求不能称通用幂等。随机觉醒、特殊成功／活动及重置／点数等原服细节仍有明确缺口。

2026-11-25 普通武将强化：`deck/powerUpCharacter` 已接入普通成功交易。`usedIds`、`usedResources.gold`、`addExp`、`addLevel`、`addParams.atk/def/int`、`powerUpRank`、`characterData` 的字段来源均为 **bundle**，逐项消费点见[强化字段与实测](analysis/character-powerup.md#回包字段)。属性逐级增长、封顶经验及固定普通成功为已注明的本服支持规则；大/超成功和活动不算完成。原 PC 两次强化、正常读回、重登和重试已验；资源 404 与服务端编号复用 bug 分开记录。

2026-11-25 战斗奖励数据恢复：原包 `reward02_battle` 403行已按固定哈希提取并装本地，存在技能经验、玩家经验及金钱参数；此前“没有奖励数值”的说法仅适用于旧安装范围。普通合战的胜败／攻守／等级选行规则仍缺，因此未新增每战奖励或经验回包；`audit_vs_rules.reward_sources` 为只读审计产物，**不是HTTP协议字段**。[来源、验证和缺口](analysis/normal-vs.md#恢复原始战斗奖励数据)。

2026-11-25 技能防重复：原 `skill.group` 与 `equipSkill.group` 为两个来源的编号，存在不同名技能重号；内部防重复键现按来源隔离，不改变 `execSkill` 等原回包字段。原表先驱与阿之呼气正常同场攻击1606→2489→2613，双战读回／重试／回退通过；7项定向及共用规则验证通过。国技接口的 `levelRate` 等字段虽已读出原消费者，正常点数生产者及倍率仍缺，不以常量补齐。[记录与边界](analysis/normal-vs.md#武将与装备技能组号隔离)。

2026-11-25 国家合战日统计：官方排行手册明确每天24时汇总国家胜率；当前采用已有UTC+8日界线。`ranking/getRecordOfCountryInBattle`、`getRankingOfCountriesInBattle` 从当天真实战报及完整收据按全局战斗编号、战时国别去重，不取累计胜负、不受50条履历截断。响应形状仍为 **bundle**，日统计及CPU例外见[国家当天胜率](analysis/normal-vs.md#国家当天胜率)。7项定向验证、正常真人战斗／读回／重试／回退及原PC100%→0%通过；国家上期快照、活动特殊截断和原周维护边界仍未恢复。下方累计国家统计为历史状态。

2026-11-25 个人合战排行纠正：`unit=kachi` 仅作客户端桥接类别，不能作为胜场算法依据。官方排行手册明确比较日／周战绩积分，现 `ranking/getRankersInBattle`、`getDailyRankersInBattle` 取 `localVsV1.days`；共用网页改“战绩积分”。正常HTTP读回周5点／日0点，原PC周榜实显5，进度不变；5项定向验证通过。国家仍按累计胜率，原国家日统计和周维护边界另列未完成。[当前规则及证据](analysis/normal-vs.md#个人排行榜按战绩积分)。

2026-11-25 武将技能顺序：**bundle** `CharacterStatus` 将 `skills` 的数字键保存为技能索引，台服原始攻略列出按武将位置及内部槽位发动。共用战斗编成现按数字槽位排序，`learning` 仅作开眼门槛；新增胜负边界用例和22项恶鬼关联验证通过，原表两开场技能正常HTTP顺序／数值／重试／回退通过。装备六槽和跨来源完整先后仍待恢复。[依据及闭环](analysis/normal-vs.md#武将技能按槽位发动)。

2026-11-25 装备生效限制：**bundle** `equip.equipGrade`→`EquipStatus.EquipGrade`，原生禁用判断对比武将 `CharacterStatus.Grade`。普通VS攻守均按此控制装备三围和技能；装备自身 `grade` 仍独立控制习得技能。原表／官位组合等3项测试、正常HTTP不达标与刚达标两战、库存读回／重试／回退通过。[记录](analysis/normal-vs.md#装备对武将品级的限制)。

2026-11-25 技能源文漏字：`skill1_09067_01` 的58%为 **bundle** 原值，减少方向为同组四段及 `changeId` 演进链的**推断／待验证**；仅精确匹配该残句和元数据时修补，不覆盖未知行。审计 `inferred_rules` 单列来源，正常战斗实际发动、读回／重试／回退通过。[证据及新恢复的官方手册](analysis/normal-vs.md#技能漏字推断与官方手册恢复路径)。

2026-11-25 防守兵法书：**bundle／原PC实测** 的防卫编成共享 `tactics.0`，各在场武将使用同一原表书；`usedTactics.defender` 仍按实际发动位置记录，库存按整场共享书去重扣除。库存0保留编成、停止发动，不拒绝整场被挑战；非零防守书槽在写入和出战校验时拒绝。每场最多一本为本服口径／原服消耗量 **待验证**。[证据、真人战斗与回退](analysis/normal-vs.md#防守共享兵法书与库存耗尽)。

2026-11-25 装备条件：`eskill1_10013_01` 仅在技能封印后解除自身封印，条件及100%发动率来自 **bundle** 原表。装备说明中的未知 `※` 条件不再略过，而在战斗扣费前拒绝；不是新增客户端字段。[纠正与验证范围](analysis/normal-vs.md#装备解封条件纠正)。

2026-11-25 吃石属性：`CharacterStatus`、`EquipStatus` 构造器分别读总三围和可撤回的 `*Add`，为 **bundle**。养成写入总值时已同步包含 Add，普通VS／共用PVE编成只消费总值；不把 Add 再叠加。正常角色读回、战斗初始属性、费用／积分重试和回退已核对；本批未重复原PC播放／领奖。[计算根因与验证](analysis/normal-vs.md#吃石属性重复计入修复)。

2026-11-25 兵法书：原 `tactics.effect*Action=changeParam` 的 `troop`／`sex` 更新战斗性状；`changeStaticParam` 的 `type/position/paramName/value` 为 **bundle**，`troop` 对应事件名 `troopClass`，`sex` 保持原名；消费者为 `BattleLogManager.Process.StaticParam.setup` 和 `BattleEventListBase.ShowStaticParamIcon`。`skillUpRatio` 按原表值增加技能发动率修正。只消耗实际发动的兵法书，不永久变更武将；未知有效规则在扣费前拒绝。[静默失效根因与验证](analysis/normal-vs.md#兵法书静默失效修复)。

2026-11-25 连续推进：`deck/getDeckBonus.countryRankId` 为 **bundle**：`DeckBonusIcon.setUp` 取根字段并查原官位说明；已有有效官位才返回。逐卡 `bonus.atk` 会被拼为特殊加成动画名，不能用普通官位15%或装备数值填充；`CardSet.setPlayerCard` 的合计直接读库存武将，不通过本接口改三围。原先4条未解释技能已按明确原文修3条，剩 `skill1_09067_01` 缺方向；收益基数和规则分布缺口仍保留。[记录](analysis/normal-vs.md#连续推进追加)。

2026-11-25 普通合战规则：`information.<side>.honor`、卡片 `bonus.countryRank.{atk,def,int}`、逐局参数的 `critical` 与 `execSkill.id` 的装备 `eskill` 前缀为 **bundle**；真实装备三围／技能、官位攻守比例、对手官位积分、暴击基数和发动上限取安装表。旧三围求和已移除，改攻方攻击比较守方防御；平局、百分比取整、随机均匀分布为**本服选择／待验证**。机器人原表2点，新胜场独立保存；真人已按官方手册接入进攻4／3／1、防守6／5／3，比较双方当日积分，格差阈值组合／等号边界仍为本服选择。匹配按积分距离取前八人；六档正常结算／双边读回／防重复／回退通过，原PC验证强档4点并恢复73267。经验／每战收益及装备限制等仍未补齐，**整套玩法尚未完成**。[最新闭环与剩余缺口](analysis/normal-vs.md#真人攻守计分与匹配闭环)。下方2026-11-24规则记录为历史状态，相关旧算法已由本条替代。

2026-11-24 合战履历协议修复：**bundle** 的strategy/turfWar回调会无守卫读取 `turfWarResultLogCount:double`，即使logs/details为空也必须回0.0；普通VS分支不消费此键。履历的 `type=attack/defense`、五局 `decision=win/lose` 及CPU名称文案键，区别于战斗收据的attacker/defender。旧收据在读取时投影，不改原战绩。`botNameKey`为本服元数据，日期按UTC+8排版为本服选择。[根因、验证和资源分类](analysis/normal-vs.md#履历联机中断修复)。

2026-11-24 本地机器人补位：用户要求本地流程有可挑战对象，`local-test` 真人不足3个时补CPU。`bots`、`level<0`、名称文案键及 `isBot=true` 为**bundle**；镜像编成、强度、补位数量和本地计分为**本服调试策略**。快照在本人匹配记录内，虚拟ID不创建SQL玩家；普通服务模式拒绝本地CPU。

2026-11-24 普通合战追加：仅允许原 `country_setting.neighboringCountries` 中的对手，列表与结算双重校验；同国玩家竞争本国日／周胜场榜，国家榜以合战累计胜率显示。排行字段及原桥接类别依据见[规则和字段证据](analysis/normal-vs.md#排行类别及邻国规则核对)。个人榜使用既有日期积分按本服固定每胜5点换算胜场；国家上期快照未恢复，明确返回空榜。

2026-11-24 普通合战：`VS_BATTLE`、对手／费用／战绩、逐位置战斗过程、`result.points`、战报／重放和 `vsBattlePoint` 目标领奖字段为 **bundle**；空位置必须显式 `baseId=empty`，四资源 `amount/maxAmount` 可回传实际扣费余额。逐字段消费者见[普通合战](analysis/normal-vs.md)。逐位置攻防智合计、同值守胜、胜方5点、UTC+8周一换周、匹配范围／有效期为**本服兼容策略／原服规则待验证**；官位无加成、`hierarchy=near` 为**待验证占位**。请求 `operationId`、调试 `id/week`、收据和回退墓碑为本服扩展。原PC已完成胜败结算、正常领奖、入库读回、重试和回退；不扩称天下割据战或原服全部战斗细则恢复。

2026-12-02 普通合战 `battle/executeBattle` 奖励字段见[结算考据](analysis/vs-battle-rewards-20261202.md#客户端兼容补丁)。`result.payment` 的金钱／玩家经验／技能经验参数、`result.skill` 位置下 1–3 槽的 `prevRatio/afterRatio/levelUpCount/changeId` 和国技 `execCommonEffect` 均为 **bundle**。固定槽位选行和胜败分配为本服设计，原服映射**待验证**。四资源余额保留扣费后、发奖前数值，客户端随后应用 `payment`，存档一次入账。

2026-11-24普通恶鬼罗刹：列表/详情/战报、救援裸表、战斗播放、raidBossPoint的level/status、领奖progress/rewards/toInbox及排名字段来自**bundle**；逐字段消费点见[字段与验收](analysis/raid-gameplay.md)。物语遭遇eventInfo.eventType=8/eventScript及encountInfo.monsterId/monsterLevel/entry.owner/index来自**bundle**：QuestScriptCommand.onEventRaidBoss。遭遇与物语步进收据同次保存。无本人首领时getRaidBossEntries.player返回空映射（**bundle**：RaidBossList.createBossList按hash.Count判断）；查询及结束确认不生成新目标。参战者lastDate为最后攻击的Unix时间，原PC加8小时后按短时间格式显示。原始raidBossLevel曲线及up/down参数已接入；曲线向min/max区间归一化、遇敌率插值、周切换及珍宝兼容池为明确的**待验证／本服策略**。operationId为本服客户端扩展。levels/search、收据及排名事件为内部存储，不冒称原版回包字段。

2026-11-24 resetPlayer：token、isCreatePlayer=true及成功无业务字段来自**bundle**。复用已存在创建工厂和原安装表初始化值；同名同国重建、operationId、双向好友清理、检查点封存、奖励来源墓碑和逆向恢复为**本地兼容策略**。原服重置语义、false分支及完整重建后新手流程**待验证／未覆盖**。实例编号单调保留。[证据](analysis/local-player-reset-20261124.md)。

2026-11-24 Cog：loginId/password、token/now/playerId/isCreatedPlayer和原SessionKeeper更新流程为**bundle**。已登录角色申请120秒本地短票据、同角色会话交换和吊销为**本地兼容语义**；外部Cog认证协议**待验证／未接入**。仅local-test有预认证例外，handler校验服务器保存的随机票据，云端仍关闭。[证据](analysis/local-cog-login-20261124.md)。

2026-11-24 大合战阶段：正常entry/getInformation和debug阶段／连锁API、HP双精度整数、300秒过期字段为**bundle**。固定原表首领minHp、显式30分钟单参与者场次、从1递增、阶段清空连锁、operationId与回退为**本地兼容语义／原规则待验证**；无战斗时伤害及积分0、未排名-1、奖励lock为**待验证占位**。不结算奖励。[来源与边界](analysis/local-gigantic-progress-20261124.md)。

2026-11-24 国力：common/dedicate、getBriefOfNationalPower和debug/dedicate/resetDedication消费字段、正常排名brief形状来源**bundle**。建筑石高逐个float32原公式；金钱1000为1点、上限石高×10沿用明确金钱模拟规则。30分钟测试期、单参与者、排名加分开关范围、operationId和逆序回退为**本地兼容语义**；官位空串、未覆盖历史名次-1为**待验证占位**。不提供虚构历史排名。[字段来源](analysis/local-national-power-20261124.md)。

2026-11-24 付费卡包：请求boosterPackId/quantity/cost、原价格列、remains、creditStepCount.singleRange/giftRange、receivedGiftExtra及购买items/characters/credit.amount为**bundle**。每抽一阶阈值与错价码值**待验证**；测试奖池、单抽开关、无限本地次数-1、operationId和回退为**本地兼容语义**。仅已准备local-test单抽，容量或余额不足不写入；原过期活动、十连与票券未开放。[来源与边界](analysis/local-paid-pack-steps-20261124.md)。

2026-11-30 原生卡包：`getRemains.localBooster` 仅在已开启的 `local-test` 经典卡包轮次出现，`id` 是原表行 `pack10002`，`limit` 是测试抽数上限，`items` 是本地原生奖池物品 ID 数组。该对象为**本地兼容语义**。`buy` 的单抽／十连档位和价格列、奖品索引回调及 `toInbox` 字段来源为**bundle**。本地 `toInbox` 值采用物品 ID 到数量的字典，满仓整单投递属于**本地兼容语义**，原服值形状待验证。[场景和协议依据](analysis/booster-scene-port-20261130.md)。

2026-11-24 军师租约：正常usable/details/hire/activate字段、status、expireAt、credit.amount、原表238/30天和地图嵌套expiredNavigators为**bundle**。60秒临近到期时长为**待验证**，当前本地测试政策；通知字典消费者仅检查Count，最小{id:{}}，租约账本、旧会话指纹及逆向回退为**本地兼容语义**。静态type字段来自本地选择回调，不属于usable HTTP。见[军师来源表](analysis/local-navigator-expiry-20261124.md)。

2026-11-24 移籍冷却（本地普通支付）：migrate表费用480与间隔2592000、状态migratableTime/migratePlans及理由、选国countries/selfCountry层级为 **bundle**。原简表country/rank是回调内层，完整层级已补入。国家排名未知用0占位（**待验证**），仅接入原表 upperRankAllowable=0 的方案，临时按排除当前国家的本地白名单选国；保留城市／卡牌／历史、活动阻止、收据重试及撤回是**本地兼容语义**，不恢复初始赠送。内部migrationV1与作废指纹不进入HTTP响应。见[移籍边界](analysis/local-migration-cooldown-20261124.md)。

2026-11-24 通用物品发放：**bundle**，原 `ItemsTableAccessor` 的 `category/parameterId` 及 `RewardProcessor` 区分武将、装备、战术、图纸、票券、药品、收藏、参数和军师；资源、经验、点数及 credit 的增量／赋值分支来自原 DLL。实际实例编号、容量拒绝、原子批次和退休编号保留属于**本服兼容策略**。`debug/addItems` 沿用 `ids` 与原成功信封，没有增加响应字段；版本 2 收据和 `localEquipDebugHighWater` 为内部状态，见[通用物品闭环](analysis/local-general-items-20261124.md)。

2026-11-24 收藏领奖：**bundle**，原 PC `mypageCollectionSeriesParam.setup/reward` 把可领奖套数加回各件余数；`items` 现返回扣除可领套数后的余数，`payableCount` 为整套数，`receiveCount` 为领取次数。宝玉每件消耗 `max(1, needAmount/items.Count)`、名物每件消耗 1。领奖响应 `series.<id>.payable/receive`、`reward.<itemId>`、`toInbox` 来自原包装及回调。首／重复奖励 ID、分组、固定权重与数量来自原 `reward04_mypage`。同组加权抽一项、数量区间均匀取值属于**本服兼容策略**，原服随机算法**待验证**。

`operationId` 是明确的**本地请求扩展**，并非原协议字段：当前客户端每次点击构造收藏 RPC 闭包时生成 GUID，网络重试复用；服务端在同一事务记录编号、扣件、发奖和领取次数。旧客户端缺编号拒绝，避免把延迟重试当下一套。相同编号回放原结果；撤回后的编号保留作废墓碑。2026-11-25 起明确的库存容量不足将整批奖励转入收件箱，与扣件／次数同笔保存；无效规则仍拒绝整笔，`toInbox` 为全部转投数量。内部领取账本、回退差分及退休编号不进入响应。原客户端证据见[收藏领奖闭环](analysis/local-collection-rewards-20261124.md)，转投范围见[本批记录](analysis/inbox-delivery-20261125.md)。

2026-11-24，连续调试验收补入 `player_level` 任务前置：原 PC `checkPlayerLevel` 要求阈值 ≤ 玩家等级且阈值 < 原表全局等级上限；`getKokudaka` 条件读取服务端石高（`bundle`）。`deck/setDecks` 对升级后旧客户端提交的连续攻击页前缀，仅保留缺失的空后缀页，属于本服兼容策略；非空页和越界仍拒绝。没有新增响应字段，见[等级调试修复](analysis/local-debug-level-fix-20261124.md)。

同日批量验收确认：原 PC 首领出阵立即保存正常战斗与重试记录（`bundle`，实际客户端请求／存档）。`local_state_debug_v1.encounterArea` 是本服内部完整区域快照，回退时用于拒绝覆盖后续进度，不属于任何 HTTP 响应；无完整旧快照时保留存档与回退记录。其余调试确认信封的原服字段仍保持“待验证”，成功回包不扩展为原服规则证明。全部 33 条的实际范围见[验收矩阵](analysis/local-debug-sweep-20261124.tsv)。

2026-11-18 石高：主城完工建筑按原 `grade/kokudakaMin/kokudakaMax` 的 float32 插值汇总，
在登录读取、完工、升级、进化、收纳及再部署后刷新 `kokudaka`。
`UserStatus.updateKokudaka` 及建筑 FSM 读取已有根字段；道路批量根仍只包含建筑索引。
主城汇总是本服兼容策略，技能、支城加成尚未核实，见[石高与编成修复](analysis/city-deck-20261118/README.md)。

2026-11-17：`GET /client/status` 的 `environment`、`instance_id`、`build_id`
以及 HTTP `X-OniSoul-Environment` / `X-OniSoul-Instance` 是**本服运维自定义**，
用于本机启动器核对目标，非原版游戏协议。只在显式配置环境身份时启用；
不加入 auth、politic 等业务响应。原画布尺寸和资源包保持原有格式。

2026-11-18 生产与商店：配方查询、单体与批量开工共用资格。一次性任务 5 收获标记只保存在服务端。
普通商店 `buyShopItem` 的整套 `index=-1` 来自客户端 `ShopItemBuild.cs:146`、
`ShopItemSupport.cs:329`，保持已有购买与建设回包。范围见 [本机生产与商店](analysis/production-completion-20261118/README.md)。

2026-11-19 鬼物语隔离验收使用以下契约。常规注册器沿用原有行为。

| 接口与字段 | 来源与隔离服行为 |
| --- | --- |
| `quest/openQuest` 的 `questType/questIds/addWork` | **bundle**，原 PC 选择器读取物语类型和开放记录。主线对已登录的 event/event2/event3/random/random2 菜单探测沿用关闭态兼容策略：`questIds={}`、`addWork=false`，不读写玩家状态；原服排期／随机开放规则待验证。 |
| `quest/getQuestProgress`、`quest/getQuestCompleteFlags`、`quest/getQuestRewardOpenFlags` | **bundle**，沿用原 PC `QuestDataCache` 的进度和 `chapter1` 至 `chapter5` 的格式。预览用关卡表的 `enable/clientEnable` 决定可见范围，收藏和完成状态按实际存档或未播放状态返回。 |
| `quest/getChapterData` 的 `complete/clearCount/areaN`，区域的 `step/maxStep/itemN.open` | **bundle**，原 PC 区域选择器使用 `quest_1_index` 的步数和首个小节的奖励槽。补测其余章时回传未开始进度。 |
| `quest/executeQuestEx` 的 `expectedStep/operationId` | **验收工具字段**，由隔离客户端追加，复用一次点击的身份以防重试重复扣点。 |
| `battle/executeBattle` 的首回合及奖励 | **隔离兼容结算，原版数值待验证**，按可追溯队伍、怪物 HP 和原奖励表结算单一遭遇。服务端结算账本保存在 `adventureV1`。 |

[场景、存档与客户端验收记录](analysis/local-story-expedition-20261118.md)

2026-11-18 任务 5 初版（历史）：**bundle / 本服兼容结算**。单体开工根 dueTime/now/remainedClickCount
及 producings.<id>.productId/createdTime/dueTime 来自 StateManualProduce、PoliticBuildingParameter；
收获 producings.<id>.reward/building/collaborator 来自 StateAutoProduce，建筑 exp 是绝对值。
内部 tutorialFieldProductionV1 不下发。免费 10 秒田地采用菜单插值产量、原表 buildingExp 增量是
明确兼容策略，不声称已还原原服奖励/道路公式；限定无道路、无内政编队。粮食写 resources.food，
经验写 entity.exp；resourceCount 检查实际余额。来源与本机边界见[任务 5 记录](analysis/mission5-production-20261118/README.md)。

2026-11-18 追加（**bundle / 本服兼容判定**）：原 `beginning_equipment` 的起始图纸为空，
主城图纸由任务 1 `clearReward → country_00041_self → reward99_country → item04` 发放。
移除本服额外初始 `draft2000002`，保留现有物品。任务 4 使用 `totalBuildingCount`，
原 `StateBuilding.complete` 在排队 `completeTask` 前增加总计数；服务器对显式剩余点击
为 0 的待确认建筑允许该条件计数，`categoryGradeCount` 仍须完工。这不新增回包字段，
不提前修改施工状态。来源与本机验收见[图纸与任务 4 排查](analysis/tutorial-build-contract-20261118/README.md)。

2026-11-15 追加：**bundle**，auth/registerName 重名结果必须是布尔 succeeded=false，
不带 errorReason。原 PC LoginEnvironment.<registerName>.<>m__7EE（RVA 0x2300F8）读取该布尔，
LoginTransNameEntry.<onResult>.MoveNext（0x20ED88）显示姓名提示并允许重试；
GameRestarter.isError（0x70C60）把 errorReason 判为全局错误，导致联机中断。
不改变 createPlayer 二次校验和数据库唯一索引。详见
[本轮证据](analysis/name-media-20261115/README.md)。

2026-11-15，基于原始安装包重新提取的 `Assembly-CSharp.dll`：
SHA-256 `b27be6995d07248f860e2c0700b50d52e936b17922b5568fa24f5d6659e6334e`。
来源标记 **bundle** 表示该安装包中的 DLL/表有直接证据；反编译行号来自
ILSpy 8.2.0.7535 的本次输出。指纹链见 `analysis/static-review-20261115/README.md`。
未采用旧工程中九项争议功能的实现。

| 接口 / 字段 | 来源 | 客户端证据与服务端行为 |
| --- | --- | --- |
| `common/getEventStatuses` 的四种活动根键 | bundle | `StatusView.cs:480,555` 通过键是否存在判断活动开放。各活动按启用环境和排期投影根键。攻城见[本地测试字段](#攻城战-s10本地测试)，接入和验收范围见[战争台账](project-status/README.md#s10-战争与领地)。 |
| `common/getShopsale` 的 `openTime/storetable/endTime` | bundle | `PoliticShopSaleManager.onGetShopSaleData`：存在前两键才进入特卖分支。当前无特卖，省略全部特卖字段，使用普通商店分支。 |
| `common/getCharacters`、`common/getSelectCharacters` 的 `<instanceId> -> character` | bundle | `WebApiClient.cs:1098,1106`、`DeckConflateCards.createStatus`、`QuestDataCache.calcDeckParameter`；裸映射，仅返回当前玩家存档中的武将。选取接口参数是 `ids` 数组。沿用已有武将记录字段，没有发明新武将属性。 |
| `deck/getDecks` 的 `avatar.id/grade` | bundle | `DeckScene.cs:309` 读取 avatar.id；`WebApiClient.cs:1131` 写入 id/grade；`DeckMake.cs:896` 明确发送显示 grade=1。只允许选择已拥有武将。 |
| `deck/getDecks.isEntrySiege` | bundle / 本服未参战状态 | `DeckMake.setDeckCard` RVA 0x2F7010，0x2F7320 无条件 unbox bool；缺省或数值 0 会在卡图请求前中断编成初始化。当前未接入城战报名，明确返回 JSON `false`，不写入/覆盖六类编队；客户端参数不能伪造参战状态。未来接入城战时须改用权威报名状态。 |
| `attack/defense/politic/quest/strategy/siege.<deck>.ids/tactics/equip` | bundle | `DeckMake.cs:80-104,847-892`、`DeckPostPanel.cs:452-540`。数字字符串键，ids 的值为数值实例 ID 或字符串 `empty`；战术/装备 ID 为字符串。保存全部六组，拒绝未拥有的卡和同组重复武将。国战/城战这里只储存编队结构，不实现争议玩法。 |
| 编队数量及位置 | bundle / 待验证 | attack 数量来自 `playerLevel.attackDeckCount`；politic 数量由 `DeckMake.cs:214-222` 的地图解锁控制；strategy/siege 各两组，defense/quest 各一组。武将位置 0..4 见 `DeckPostPanel.cs:9-21`；attack/defense/quest 末位是主将（相应子类 settingPostObject）。装备/战术仅有空库存，非空槽位会拒绝；它们的完整槽数和玩法仍待验收。 |
| `inheritPoint/skillCoins/possessionLimits` | bundle / 待验证 | `DeckScene.OnEnable` 直接读取这些字段。容量沿用 `playerLevel.maxCharacter/maxEquip/maxBuilding`；点数从玩家存档读，缺失返回 0，是当前模拟服默认策略，原版初始赠送值待验证。 |
| `deck/setDecks` 成功 `{}` 或 `equipDeckWarning.0` | bundle | `DeckMake.cs:908-967` 读取裸映射。正常保存回空表，武将未达 `equip.equipGrade` 时保存并返回 `equipDeckWarning.0 = failedCharacterGrade`，原生窗口显示装着品阶提示。失败沿用裸映射错误策略，存档保持原状态。 |
| `deck/getAvatarCharacters` | bundle | `Politic.cs:301-307` 遍历全部返回值并逐一覆盖头像；`QuestDataCache.cs:606-624` 同样覆盖主角。因此自身请求只返回选中的一位，避免把全武将表的最后一位当主角。其他玩家的查询未实现，会明确失败。 |

`WebApiClient.cs:300-318` 按响应 Content-Type 选择解码，缺省是 JSON；即使
getCharacters 请求偏好 IgBinary，服务端返回 application/json 仍使用 MiniJSON。

## 初始编队与旧存档修复

- **bundle**：`beginning_equipment.<country>.questCharacters/attackCharacters/defenseCharacters`
  给出初始物品 ID；`item01.parameterId` 关联 `character`。服务端使用这些表和已拥有的
  武将实例建立编队，空的 politic/strategy/siege 不生成武将或装备。
- **待验证**：初始槽位顺序、初始头像选择是本模拟服引导策略：表中第一位放主将位 4，
  其余按 0..3；首个 quest 武将作头像。原服初始化响应尚未取得，不能称为完全复原。
- `tools/repair_starter_rosters.py` 默认只读；应用必须指定备份目录。只修复 created=true、
  武将/编队/建筑/任务进度/领奖记录均空、任务仅 0:C 或 0:C+1:O 的旧角色。
  补齐本国表中初始武将、初始编队及武将计数，不重置姓名、资源或任务，不改有武将/已有进度的账号。
  写入前保存原始 JSON，数据库按 revision 检查并发，重复运行不会重复发放。

## 任务校验

**bundle**：`PoliticMissionProgressList.cs:810-825` 的 clear_mission 要求全部前置任务完成；
`PoliticMissionConditionOne.cs:174-182,211-255` 分别读取总建筑计数、当前地图分类计数、
精确任务状态；`checkCondition` 按 conditionCountN 汇总子条件、锁存已完成组；
`PoliticMissionProgressStatus.cs:133-149` 的 IsClearedMission 按 needClearCount 汇总组。

本批服务器实现 none/clear_mission 前置检查，以及 missionStatus、totalBuildingCount、
categoryGradeCount（建筑 grade/level=any）、eq_greater_than 条件。
真实表的新手 1—4 任务已覆盖；第 4 任务的三种田地是任选一种，不能误写成全部完成。
建筑完成时序按[任务 4 记录](analysis/tutorial-build-contract-20261118/README.md)区分：
totalBuildingCount 接受服务端明确剩余点击数为 0 的待确认建筑；categoryGradeCount 仍要求完工。
未知条件返回失败，不发奖。批量请求中任何一项不合法都不保存。
客户端可合并状态更新，所以接受 accepted→closed，但仍检查真实条件。
**bundle**：`PoliticMissionProgressStatus.cs:305-343` 的 phaseOpened 对提前达标的非手动任务
直接请求 opened→finished，不发送 accepted。服务端统一兼容该分支，仍检查前置与完成条件，
不允许 locked→finished 或 opened→closed；自接受条件不生成虚构的 accepted。
来源、精炼炉复现及其他任务回归见[任务状态转换](analysis/mission-state-transitions-20261118/README.md)。

`missionChecks` 是仅服务端使用的完成组记录，不回传为协议字段。旧存档中已 finished
但没有此记录的自接受教学任务允许继续领取；建筑条件仍必须重新验证。
已 closed 不可回退重领奖；重复 closed 不发奖；奖励表缺行时不关闭任务或消耗领奖记录。
奖励数量沿用已有实现读取 countMin；原版随机奖励、后续任务条件和九项争议玩法未复原。

本批新增 6 个专用处理器：两项活动/商店状态、两个武将查询、编队读/写。
登记端点仍为 402；专用处理器从 23 增至 29，通用占位从 379 降至 373。
这个计数只表示派发覆盖，并不表示 29 项玩法已全部完成或通过 Unity 真机验收。

## 第二批：编队依赖、资料与普通商店

本批再接管 16 个端点，通用占位从 373 降至 357。完整清单由
`python tools/endpoint_progress.py` 生成到 `analysis/player-loop-20261115/`；
该清单的 next_work 是工作安排，不表示每条都已完成新的手工复核。
以下源码沿用本文开头指纹对应的重新反编译目录。

| 接口 / 字段 | 来源 | 实现及限制 |
| --- | --- | --- |
| `common/getEquips`、`common/getTactics` | bundle | `DeckConflateCards.createStatus`，返回当前玩家保存的裸映射；不生成不存在的装备/战术。 |
| `deck/getProtectedCharacterIds/getProtectedEquipIds`、`setCharacterProtect/setEquipProtect` | bundle | `WebApiClient.cs:1249-1288`、`DeckScene.cs:179-202` 和对应 CharacterConflatePreview 的 protectOrRelease。参数 characterIds/equipIds 与布尔 enable；读取是索引到 ID 的裸映射，设置成功为空表。只修改已拥有卡（含已入仓武将）的保护状态；整批验证后保存。 |
| `deck/getCharactersInStore` | bundle | `DeckConflateCards_StrageCharacter.cs:21-26` 把根表传给 createStatus，故纠正为裸映射。旧契约把另一个响应 StorageInfoHash.extendSlot 误挂到本端点。 |
| `deck/getCharacterStoreInfo`、`deck/transferStoreCharacters` 的 `characterCount/extendSlot/extendLimit/lastOpenDate/nextOpenLimit/now` | bundle / 待验证 | `DeckScene.cs:66–72,141–146`、`DeckStorage.cs:118,147–182`。计数取仓库武将数量，时间戳取 epoch 秒。无扩仓／开仓记录时回 0。缺省冷却取原表 `character_storage_open_interval`，成功后以结算秒记录 `lastOpenDate`，两项属本服策略，原服写入规则待验证。 |
| `deck/enlargeCharacterLimit` 的 `possessionLimits.character.base/credit/creditExpireAt/result` | bundle | `DeckAddMaxCharacter.cs:143–154` 与 `UserStatus.cs:366–414`。依次为基础位、加成位、到期 epoch 秒、总位数。原 PC 按原表自行扣减显示的小判，余额以 `common/getPlayerParams.resources.credit` 为准。 |
| `deck/extendCharacterStore` 的仓库信息与 `possessionLimits` | bundle / 待验证 | `DeckAddMaxCharacter.cs:161–172` 将整个回包交给 `DeckScene.StorageInfoHash`。仓库信息同读取接口。附带的 `possessionLimits` 沿用 [契约索引](analysis/api_contract.tsv) 中的兼容形状，原服务端实际回包待验证。 |
| `deck/enlargeEquipLimit` 的 `possessionLimits/credit`、`deck/useStorageExpansionItem` 的 `possessionLimits/itemId/amount` 及待命室信息 | 待验证 | 本服沿用已有容量、余额、仓库投影。武具购买返回剩余小判资源行。券使用返回券 ID 及剩余数量，待命室券另外返回仓库信息。同一容量数据也由状态／编队接口读回。 |
| 四条扩仓写路由的 `succeeded/now/error/message/errorReason` | bundle / 待验证 | 沿用普通信封。两条原 PC 购买接口在拒绝时带 `errorReason`，由原端阻止扣减显示余额。本服错误文案与请求必传的 `operationId` 待验证。 |
| `deck/sellTactics` 的 `sellPrice/tactics.<baseId>` | bundle | `DeckSale_Tactics.cs:337–361` 对库存扣已售数量、对金币加售价，两项均为数值增量。 |
| `deck/sellTactics`、`deck/transferStoreCharacters` 的请求 `operationId`，拒绝回包 `errorReason/message` | bundle / 待验证 | `errorReason` 由 `GameRestarter.cs:70–95` 过滤。`operationId` 与拒绝提示 `message` 为本服兼容扩展，出售必传，仓库可选。重试失败进入原 PC 的重新加载流程，动态行为待批次回归。 |
| `deck/getDeckBonus.deck.<kind>.<slot>.id/bonus` | bundle | `DeckScene.cs:214-238`、`vsSetting.cs:87-107`。读取实际编队中的 ID；当前未启用排行/限时加成，bonus 为空，不因存在 limitedTimeBonus 表就激活旧活动。不代表完整加成玩法实现。 |
| `politic/mypage/getPlayerProfile` | bundle | `mypageProfileUpdate.cs:239-299`：username/level/country、三种 Point、characterCount/buildingCount/tacticCount/friendCount/raidBossPoint/rank、souls 七色、selfIntroduction.message/三项 habits。纠正旧契约把嵌套的 message、habits、颜色错误平铺到根。取玩家存档，无记录的统计为 0；无排行不伪造 rank。eachKokudaka 仅当前主城。 |
| `politic/mypage/setSelfIntroduction` | bundle | `mypageSelfIntroduction.confirmCallback` 传 message 与 habits.0/1/2；长度按 defines.self_introduction_message_min/max_length，偏好 ID 按 habit 表，保存后 profile 返回。 |
| `politic/map/setMapName2`，`getMapData.map.name` | bundle | `WebApiClient.cs:704-711` 的 mapId/mapName；`UserStatus.cs:1301-1332,1371-1404` 从 map.name 读取，none 容器以空表判改名成功。只支持主城 mapId=0，长度按 defines；不将支城旧实现引入。 |
| `politic/mypage/getLessonStates.states` | bundle | `LessonMissionSimpleStatusManager.cs:66-127`、`LessonMissionSimpleStatus.cs:20-33`，索引数字字符串对应 L/C。枚举 lesson 表，按 lessonsDone 返回；未读不标完成。2026-11-15 从原表包找到 reward14_lesson（24 行）；takeLesson 已实现的限定范围见下文成长流程复核。 |
| `politic/support_item/getPotions.potions.<id>.amount` | bundle | `PoliticItemInventory.setup/putInItemList`、`PotionTableAccessor.getItemId`，potion.itemID 映射已有 items。全自动用药条目在无库存时明确回零，其余按实际库存返回。 |
| `politic/support_item/usePotions.result.<pointKind>.point` | bundle / 本服兼容规则 | `WebApiClient.cs:2129–2137` 发送 potionId、quantity、token。`PoliticItemInventory.cs:107–138` 和 `SimpleInventoryDialog.cs:250–267` 消费 `politicPoint`、`missionPoint` 或 `battlePoint` 下的 double 绝对余额。`potion`、`item07Message` 证实 `potion0000101` 至 `potion0000108` 的效果；PC 背包一次用一瓶。半回复取上限的一半并向下取整，全回复补到上限。只在至少一项增加时扣药，保留已有超上限余额。奇数取整、满点用药和溢出采用本服规则，原服行为待验证。点数及库存同一次 revision 写入。 |
| `politic/shop/getShopItems.shopItems/recommendedItems` | bundle / 本机规则 | `ShopUpdate.cs:57-110,204-210` 读取 state/isNewBuyable/discount，`ShopItemBuild.cs:43` 对 state=lock 禁用购买。任务 8 开店后，按 isInitialSale 或已记录的上架里程碑返回 open/lock。加工设施和部分装饰另有[本服门槛](analysis/shop-blueprints-unlock-20261202.md#逐项表证与上架决定)，原服对应条件待验证。 |
| `politic/shop/buyShopItem.resources/result` | bundle | `WebApiClient.cs:1036-1046` 请求 shopItemId/index/quantity/storetable；`ShopItemBuild/Support.saleWindowResult` 读取 resources，`DailyMissionScene.cs:440-450` 读取 result 中购买后物品余额。普通 shop_item 表按 isSet/itemIds/quantities 交付。整套接受客户端的 -1 及旧本地调用的 0；逐件使用非负下标。countryshop 通过 shop_item_country 映射本国物品。 |
| 商店费用 | bundle | `ShopUpdate.cs:114-146`、`ShopItem.sortResource`：credit 类型使用行内 credit 替换 costAmounts，不能相加；其他资源按表值。缺余额/未知商品/非整数或非正数量/错误下标/未知促销表均失败，整笔不扣款、不发物品。写入沿用玩家锁与数据库 revision 校验。 |

新逻辑对应 `app/business/player_services.py`。商店发放进入现有 items，图纸通过
getDrafts 可见，消耗品通过 getPotions 可见；保护、介绍、改名跨重登保留。
战斗、关卡随机事件、领奖概率、付费扩仓和九项争议玩法不在本批范围。

## 2026-11-15 动态关卡表复核

来源：bundle。关卡索引/区域/奖励动态表及响应层级的新增证据见
[关卡与战斗分析](analysis/quest-contract-20261115/README.md)。
本批仅修复服务端表加载与 UTF-8 数据，不新增接口处理器；旧 api_contract.tsv 中的
quest 扁平字段并非完整协议，后续实现以该复核记录为依据。事件概率、初始进度、
战斗运算及领取条件仍待验证，不使用占位值替代这些规则。

## 2026-11-15 成长流程复核

原安装包来源、逐接口证据与限制见 [357 接口复核](analysis/remaining-services-20261115/README.md)。

| 字段 / 行为 | 来源 | 证据与范围 |
| --- | --- | --- |
| `politic/mypage/takeLesson.reward/toInbox` | bundle | `LessonScriptCommand.cs:148-167` 读取两张表；按 lesson.triggerMissions 要求 C，按 reward14_lesson 确定数量发资源/经验。24 项中支持 19 项；其余 5 项或资源溢出明确失败、不记完成。成功的 toInbox 为空，因为本批只支持可直接交付的奖励。 |
| `common/solvePlayerLevelCap.cap` | bundle | `PoliticMissionManager.cs:461-496` 读取 double；playerLevel.requirementForNext 和 defines.level_limit=15，依任务 C 状态依次开放 5/10/15。 |
| `common/increasePlayerLevel.kokudaka/possessionLimits` | bundle | `StatusView.cs:331-338` 调用 updateKokudaka/updateActionPointTotal/updateLimits，后续 resetStatus 重取状态。前两字段取存档与原级别容量；未证实的升级点数奖励不发放，保留点数。累计 exp 的门槛由 `UserStatus.cs:262-334,1247-1286` 和 PlayerLevelTableAccessor 支持。 |
| `common/getPlayerEntity.playerId` | bundle | `WebApiClient.cs:1562-1576` 的 debugCreateQuestEncount 读取根 playerId.ToString；返回当前认证账号，不接受参数替换成其他玩家。额外字段未证实。 |
| `common/getServerTime.now` | bundle | `SceneResources.cs:114-117`、`Configs.cs:1336-1339` 按 double 读 now；返回当前 Unix 秒数，沿用已有信封。 |
| `auth/keepAliveContainer` | bundle | `SessionKeeper.cs:207-218` 回调不读负载；返回已有确认信封，HTTP token 解析层触碰会话。删除旧契约误抄 guestLogin 的 isCreatedPlayer/loginHash。 |
| 点数超过 maxPoint 的存档读取 | bundle | `UserStatus.cs:861-890` 的 setActionPoint 允许 0..999，不以 maxPoint 截断；读取时保留超额值。药水公式及实际溢出上限仍待验证。 |

4 个 dailymission 入口仍是待办。恢复药的当前接入范围见上表。

## 2026-11-15 城市与道路复核

完整范围、原版文本证据与待办见 [城市接口报告](analysis/city-contract-20261115/README.md)。

| 字段 / 行为 | 来源 | 证据与限制 |
| --- | --- | --- |
| 新角色 `resources`、`actionPoints` | bundle + 用户首次进游戏截图 | beginning_equipment.common：gold=5000，food/wood/iron/credit=0；所有国家行这五项为 0。playerLevel.1：MP=25、PP=25、BP=100。截图逐项相符，来源散列见本批 source-proof.json。资源仅在创建角色时发放，读档/重登不补发，任务及教程奖励独立按原表结算。修正旧代码把初始 5000 金钱归到任务奖励的错误。 |
| 道路邻接提高生产量、修路不扣金钱/PP | bundle | 原教程 POM_MES_000006_03_001；三种道路的原 draft/building 行；PoliticBuilding.cs:1239-1275,2350-2387 的即时建造分支。已修正 PP，未猜收益加成系数。 |
| `submitBulkBuildAndComplete.buildings/autoProducings/originCoords.<id>.0/1` | bundle | PoliticFSMConstruction.cs:472-532。坐标是按实例 ID 索引的数字键映射，删除旧契约根 0/1。仅免费道路批量建造。 |
| `submitSerialBuildAndComplete.<index>.x/y/buildingId/building` | bundle | PoliticBuilding.cs:2402-2478 按数字根键读取，Count-2 个记录，另需 autoProducings。 |
| 连续建造元数据 `now` | 待验证 | 消费者只证明两个非数字根键，其中一个 autoProducings。沿用已存在的 now，成功时省去 succeeded 来满足循环长度；这一组合是兼容实现，非原服抓包。 |
| `relocateEnded` 请求 relocatedGrids | bundle | PoliticBuilding.cs:1750-1758 生成 xNyN→数值实例ID，PoliticBuildingList.cs:268-274 枚举完整布局。回调不读字段，返回原有确认信封。 |
| 库存 deployedMapKey="none"；`deployBuilding.buildingId/building/autoProducings` | bundle | PoliticBuildingParameter.cs:284-291、PoliticMap.cs:278-287、PoliticBuilding.cs:842-895。只接入空闲普通建筑，不接自动生产/道路移除。 |
| `levelUpBuilding.building` / `levelUpBuildings.output_buildings` | bundle | PoliticBuilding.cs:931-951、PoliticFSMBatchUpgrade.cs:77-111、PluginRunner_LevelUp.cs:46-69。建筑字段沿用原持久记录；缺经验/成本/PP 或非空闲失败。 |
| `levelUpBuildingCollectively.resultBuildings/totalUsedPoint/restResources.<resource>.amount` | bundle | PoliticFSMProduct.cs:1086-1124；PoliticBuilding.cs:2258-2332。原 amount 在 restResources 内，非根字段。逐级扣经验与费用，未发放经验。 |
| 城市回包 kokudaka | bundle / 本服兼容汇总 | 单体插值来自 BuildingsTableAccessor.cs:617-642；主城已完工建筑基础值汇总，更新旧缓存。建设/完工、收纳/再部署、升级/进化回包沿用原消费者读取的可选根字段。道路批量保留数字索引形状。技能和支城加成尚未核实；见 2026-11-18 石高记录。 |
| `submitProduceTask.dueTime/now` | bundle | StateManualProduce.cs:51-66 → PoliticBuildingParameter.cs:172-182；2026-11-15 当时仅修契约。现已接入顶部 2026-11-18 所述受限任务 5 田地模式。 |
| `submitBulkProduceTasks.producings.<id>.productId/createdTime/dueTime` | bundle | PoliticFSMCollectiveProduce.cs:98-125 → PoliticBuildingParameter.cs:191-199；仅修契约。收获时同名 producings 另有 reward/building/collaborator。 |

## 2026-11-15 生产链追加证据（历史基线）

字段证据继续保留。当前支持范围见顶部生产与商店说明和系统台账 S05。

| 字段 / 行为 | 来源 | 证据与限制 |
| --- | --- | --- |
| getProductsByBuilding 请求 buildingId、响应 products 的键 | bundle | WebApiClient.cs:973-979、PoliticFSMProduct.cs:608-616,652-659、ProductUpdate.cs:121-144。按账号主城建筑原 products 与玩家等级过滤；level/buildingTypeId 由客户端 Add，不能预填。 |
| products.<productId> 的空对象值 | 待验证 | 消费者只读键。空对象是模拟服兼容选择，原服值尚未抓包证实。 |
| product.openLevel / openMission | bundle | PluginManualProduce.cs:105-113 → UserStatus.cs:1212-1215 使用玩家等级；该类为原包自动操作插件。原 1288 行 openMission 均为字符串 null；非空门槛不猜实现。 |
| 菜单产量 countMin/countMax | bundle | ProductItem.cs:98-102 → UserStatus.cs:1735-1740 按建筑 grade/level 做 float32 线性插值后向下取整；item15 改用伤害值。只证明预览，不证明含道路/技能的最终结算。 |
| 生产未实现错误 errorReason | bundle + 待验证 | 字段来自 GameRestarter.cs:61-94 的过滤器，WebApiClient.cs:324-333 据此跳过回调；no stub response 是本服务诊断。2026-11-15 当时四个写入口及收获分支未实现；现单体开工/completeTasks 已支持受限任务 5，资格不满足是业务拒绝，批量/取消/加速仍明确拒绝且不写档。 |

范围与未决规则见 [生产链报告](analysis/production-contract-20261115/README.md)。

## 2026-11-15 A–H 汇总接入

完整逐组范围、暂缓项及证据见 [汇总审核](analysis/parallel-342/review/README.md)。
本批 8 项限定端点接入，其他 21 个候选组件仍未挂载。

| 字段 / 行为 | 来源 | 证据与限制 |
| --- | --- | --- |
| `politic/shop/sellBuildings.buildings/gainGold/buildingCount` | bundle / 待验证 | A 组 evidence.json；InventoryUpdateSaleBuild.createItemObject 按 ItemIdToShopIdTableAccessor.getPrice 得到售价，消费方只读被售建筑键、gainGold 和总数。buildings 值保留原记录为兼容选择，非原服抓包。仅库存空闲建筑、无引用、无溢出整笔出售。 |
| `deck/sellCharacters.sellPrice/characterIds`、`deck/sellEquips.sellPrice/equipIds` | bundle | C 组 evidence.json；原出售消费者读 sellPrice 和数字键映射的数值实例 ID，价格来自 character/equip.sellPrice。保护/六种编队/头像引用不可出售，重复请求不再次付款。禁止溢出是本服保守边界，原溢出处理待证。 |
| `politic/lottery/getSouls.<red/blue/purple/yellow/green/black/white>` | bundle / 待验证 | onikujiWork.cs:199-206 遍历所有根值并强转 double，使用裸数值映射。读取现有 souls；未存余额返回零为兼容策略，不证明原服赠送规则、不发魂。 |
| `debug/addItems.succeeded/now` | 待验证 | 原包装请求 `ids` 是物品 ID 到数量的映射，`DebugMakeEquipMenu.debug_ItemsAdd` 的成功回调不读取字段。本地用 Stub 信封，物品变更从正常库存读取。 |
| `debug/debugGetQuestCompleteFlags.<物语 ID>.<chapter1…chapter5>` | bundle | `QuestDataCache.cacheCompleteFlags` 的正常、调试回包进入同一个缓存，两者共享现有主线完成标记裸映射。 |
| `debug/debugOpenQuest.addWork` | bundle | `QuestDataCache.openQuest` 的正常、调试分支均读取该布尔值。本地复用 `quest/openQuest` 的回包。 |
| `debug/debugAccelerateProduceTask.succeeded` | 待验证 | `PoliticDebugMenu.OnGUI` 的 `AccelerateProduce` 按钮只发送 `token`，回调 `m__25F` 没有字段读取。本地沿用通用响应信封。 |
| `debug/debugCreateRaidBossWork.succeeded/now` | 待验证 | `WebApiClient.debugCreateRaidBoss` 证实请求参数 `monsterId` 和 `options.rescue=false`，原服回包待验证。本地沿用通用响应信封，恶鬼状态和结果由正常战斗接口提供。 |
| `debug/forceProgressQuest.succeeded/now` | 待验证 | `QuestStoryAreaSelector.OnGUI` 与 `QuestStorySelector.OnGUI` 证实请求为 `questType,questId,chapter,area,token`。回调重读章节与完成标记。本地沿用通用响应信封。 |
| `debug/debugCreateEquip.succeeded/now` | 待验证 | `DebugMakeEquipMenu.OnGUI` 使用 `baseId`、`status`、`skills`，回调只恢复按钮。本地沿用通用响应信封。 |
| `common/getEquips.<实例 ID>.baseId/grade/level/atk/def/int/atkAdd/defAdd/intAdd/exp/combinedPoint/skills` | bundle / 待验证 | `EquipStatus` 读取数字属性和技能槽映射，技能内含 `id/learning/level/exp/visible`。新发武具的槽位、候选权重和开眼门槛来自 `equipSkillLot`，查询返回已存技能。发放时预抽、初始技能 Lv.1 和三围区间均匀取值是本服策略，原服抽取时点待验证。 |
| `deck/gradeUpEquip.result/usedId/usedResources/grade/learningSkills/equipData` | bundle / 待验证 | `DeckEquip_Evo.cs:233–305` 消费这些原字段。升阶成功返回本次开眼的原槽号与技能，结算后的完整实例仍使用 `EquipStatus` 结构。旧空槽补位及保留原三围为本服兼容规则。见[武具核验](analysis/equip-skill-lot-wireup-20261202.md)。 |
| `debug/debugCreateCharacter.succeeded/now` | 待验证 | `DebugMakeCharacterMenu.addCharacter` 回调恢复操作状态。本地沿用通用响应信封。菜单传 `baseId`、`status` 与 1/2/3 槽的 `id/learning`，写档前转换到 0/1/2。 |
| `debug/debugCreateCharacter.preview.character/count/limit/versions` | 待验证／本地工具扩展 | 桌面请求加 `preview: true` 返回正常武将投影、武将栏当前数量、容量上限，以及按玩家和调试收据排列的两个版本号。预览只读，确认请求带 `versions` 并重新鉴权，在原子事务内检查版本和容量。原菜单继续直接提交。 |
| `common/getCharacters.<实例 ID>.baseId/grade/level/atk/def/int/atkAdd/defAdd/intAdd/exp/combinedPoint/voice/purchasedVoiceId/skills` | bundle / 待验证 | `CharacterStatus` 读取武将档案和各技能的 `id/learning/level/exp/visible`。本地生成沿用正常武将初始化，品阶和经验使用原等级表。默认 G1 Lv.1、额外属性为零，手选技能从 Lv.1 开始，属于本地生成策略。 |
| `politic/lottery/lot.prizes.<抽签序号>.<物品 ID>` | bundle | `onikujiWork.setLot` 遍历奖品映射，将每项的键作为物品 ID、值解为整数数量。 |
| `politic/lottery/lot.characters.<抽签序号>.baseId/atk/def/int/skills` | bundle | `onikujiWork.setLot` 读取上述字段用于演出。抽卡与原武将栏共用已有武将初始化结构，武将其他字段沿用该结构。本地用相同的序号键集让两个 Hashtable 的枚举顺序一致，原服映射键策略待验证。 |
| `politic/lottery/lot.id` | bundle / 待验证 | 契约确认字符串，本地用每笔结算生成的唯一字符串作结果标识，原服生成策略待验证。 `succeeded`、`now` 复用 Stub 信封。正式奖池内容、概率、保底和溢出邮送待验证。 |
| `common/getPlayerCogid.playerId` | bundle / 待验证 | H 组 Configs.GetUserInfo 消费 playerId.ToString。会话 playerId 作为本服身份映射，不声称恢复 COG 平台绑定。 |
| `plugin/getPluginData.pluginData/pluginTime.pluginTime` | bundle / 待验证 | PluginTaskManager.OnGetServerData；PluginPoliticSetting/PluginBattleSetting/HashAccessor 强类型读取三类设置，DreamSpaceType 必须有可用的 0/1 索引。返回内部 accountProgress 的已保存设置/到期秒数；无记录为空设置和零时长为兼容策略。plugin/setPluginData 仍未接入，不发时长。 |
| `plugin/getPluginLog.logdatas`、`plugin/addPluginLog` 的 logdata.action/reward/time | bundle / 待验证 | H 组 PluginTaskManager/PluginLog 消费者。仅诊断存储，reward 不作奖励；服务端覆盖 time、按追加序号保存并限制 200 条为本服策略。无 nonce，重试允许重复日志。 |

历史审核时背景 `setBackground` 的 mapId 尚待确认；后续结论见下方「首档成就与原表发布」。
`trophy/getTrophyProgress` 旧 SCALAR_ROOT 记录不足以指导全部 access；至少 mypage 消费者要求根记录映射，
本批不接入该业务、不将其算完成。其余商业规则和状态生产者仍按汇总逐项标记为待验证。

## 2026-11-15 A–H 第二轮候选协议（未挂载）

以下为候选组件的原消费者字段，来源索引及阻塞见 [第二轮汇总](analysis/parallel-342/review-round2/README.md)。
本轮不减少占位数，新增内部存档键不作为原协议字段。

| 字段 / 行为 | 来源 | 证据与限制 |
| --- | --- | --- |
| `getQuestEncountWorks.obstacle.<questType>.questId/chapter/area/step/category/type/needAmount/amount`；`clearObstacle.isSuccess/uses.category/uses.<resource>` | bundle / 待验证 | B lifecycle-evidence.json，QuestScriptCommand.cs:724-732,2189-2232,2287-2289。仅已生成且获授权的四资源障碍；已解除重试明确失败不重放扣费量是本服策略；未恢复原遭遇生成或活动授权。 |
| `getBackgroundItems.shopItems`、`buyBackgroundItem.resources`；国家商城 `shopItems.<id>.state/remain`、根 `recommendedItems`、购买 `resources` | bundle / 待验证 | D shop-evidence.json / 原 ShopUpdateBg、ShopItemBackground、ShopItemNationalPower。shopItems 的背景空值是仅消费键的兼容选择。静态上架、全局 period、items 归属为待接内部策略，不证明原运营排期。 |
| `inbox/getParcels` 的 `parcels.<id>.createdTime/rewards`、根 `totalCount`；`resolveParcels` 的 `successful.<id>.rewards`、根 `failed` | bundle / 待验证 | InboxReader.cs:92-177、InboxResolveWorker、PluginRunner_DoReceiveMail、RewardProcessor。2026-11-25扩为通用实例／物品；包含 end 的分页、排序、500请求上限、永久已领取ID、重试空rewards均为兼容选择。可信发行已接内部能力，旧档迁移与原服通知仍未恢复；原PC每30封拆批。 |
| `siege/getPairings.pairings.<index>.defender/attacker.<slot>` | bundle | HTMLSiegeMediator.request 的数字槽及国家 ID；名称、排名、isMe 为客户端产生，不当作服务端字段。真实配对生产端未提供。 |
| `strategy/getStrategyWinLossRecords` 根 `totalCount`；`records.<index>.openTime`、该记录内 `decisions.<match>.winner` 及 `a/b.<slot>.countryId/rate` | bundle / 待验证 | HTMLStrategyMatchMediator_History.analize；a/b 在 match 内。rate 经 HashAccessFuncs.getInt，投影拒绝 float32/Int32 无法精确表示的整数。按已存完整记录计总数和排序为限定兼容行为，无真实历史来源。 |
| `trophy/getTrophyProgress.<category>.level/status/window`；`completeTrophy.progress/rewards/characters/equips/toInBox` | bundle / 待验证 | TrophyWindow、mypageTrophyUpdate、mypageTrophyReward；mypage查询裸根、toInBox大小写已核实。2026-11-25扩为等级／合战胜场／恶鬼击破／旅交易／鬼签五类42档，门槛和确定奖励来自原表，资格直接读取正常结算计数。其他71档缺前置正常玩法，逐类见[整体范围](analysis/achievement-systems-20261125.md)。 |

A 的生产费用/预览/耐久 helper 和 G 的数值精度检查没有新增公开响应字段，不据此开启生产或排行榜。

## 玩家情报资料馆

| 字段 / 行为 | 来源 | 证据与限制 |
| --- | --- | --- |
| `politic/mypage/getCharacterCollection` 裸根 `<压缩武将编号> → 最高整数品级` | bundle | `mypageLibrary.cs:449–495` 将键补至七位再拼武将 ID，将值解析为整数并开放该阶及以下。本服投影同角色持久历史、武将栏及仓库的最高品阶，无记录回 `{}`。 |

## 2026-11-15 首档成就与原表发布

当时注册3个trophy入口并仅开放首档；2026-11-25扩为 `access=mypage/category=playerLevel` 全17档，字段扩展和证据见本文末段及[等级成就](analysis/ordinary-trophies-20261125.md)。
详细限制和复现命令见 [实施记录](analysis/verified-trophies-20261115/README.md)。

| 字段 / 行为 | 来源 | 证据与限制 |
| --- | --- | --- |
| `getTrophyProgress` 裸根 `<category>.level/status/window` | bundle | TrophyWindow.cs:80-94 遍历每个根值为 Hashtable；mypageTrophyUpdate 同样消费根记录。全局形状从 SCALAR_ROOT 修正为 BARE_MAP，错误仅含 errorReason。其他 access 明确失败。 |
| `completeTrophy.progress/rewards/characters/equips/toInBox` | bundle | mypageTrophyReward.cs:50-61；奖励逐项累加到客户端，重复领取必须失败，不能重放成功奖励增量。无角色、装备、溢出转信箱时对应 map 为空。 |
| 首档阈值与奖励 | bundle | mypage_trophy.playerLevel_001.clearAmount=4；reward06_trophy.reward06_playerLevel_001 的 A/B 两组固定 100%：item11_0000101=100000、item08_0102701=6。item08 定义后者为启用的 jewel。原字节哈希见 recovered-tables-source-proof.json。 |
| 领取后 `level=1,status=lock,window=0` | bundle + 待验证 | mypageTrophyItem.cs:70-94 证明该组合显示「首档已领取」、后续不显示领取按钮。只投影已支持首档是本服限制，不声称原服永远停在首档；不存在自动授予下一档。 |
| 通知确认与首次旧档初始化 | 待验证 | `accountProgress.trophyClaims` / `levelTrophyNoticeSeen` 是本服内部状态。原 stub 尚未发放成就，缺失 ledger 视为未领取；已有合法 ledger 保留，损坏 ledger 拒绝。禁止未经迁移导入原服领取历史。通知确认不发奖励；2026-11-25起明确的容量溢出整包转入收件箱，与领取账本／收据同笔保存。 |
| 背景 mapId / 解锁边界 | bundle | mypageCastleTownItem.cs:101-147 仅 no=1 显示背景切换和商店按钮，并要求 mapEntry.isEnable、PoliticMissionManager.IsOpenSubMap。mypageBgSelectWindow.cs:135-150 明确发送 mapId=1 并更新同一 mapEntry。主城 no=0 隐藏按钮，不存在 0→1 偏移映射。 |
| 背景内部归属与选择 | 待验证 | 候选购买/选择统一读取 items，选择保存于 mapBackgrounds["1"]。内部 subcity_enabled 提供者尚无正式实现，因此四个背景入口仍不挂载，不把旧 backgroundOwnership 或 mapBackgrounds["0"] 自动认定为原服权益。 |

## 2026-11-15 research331 汇总：社交、通知与权限

本批正常注册新增 7 个 friend 和 2 个 inbox 入口，详见 [汇总审核](analysis/research-331/review/README.md)。协议来源均为原安装包反编译，不采用旧 AI 的收件箱页面作为证据。

| 字段 / 行为 | 来源 | 证据与限制 |
| --- | --- | --- |
| 好友写入 `result`、失败 `detail.0` | bundle / 本服重试策略 | FriendConfirmationWindow.cs:127-154,195-299。成功回调增减客户端计数；无实际状态转换的重复操作返回 false，避免重放增量。已提交丢回包需重新查询，不能证明跨全新申请周期的幂等性。 |
| `getFriends` 裸 playerId 映射，name/country/level/baseId/grade/status | bundle | FriendData.cs:40-59。原 option 为 ""/ok/send/receive；基于双边关系投影，不返回伪造 isFirst/访城许可。 |
| `friend/findFriendsAndSend` 的 `friendMax=8` 及成功回包裸玩家映射 | bundle / 本服兼容策略 | `WebApiClient.cs:2734–2740`、`FriendListMissionWindow.cs:40–55`。回调把根节点的每项值转成玩家表，并在枚举前设置 `IsClearFriendTutorial`。当前候选为空，回 `{}`。任务 16 已接受后记录本服内部 `friendTutorialOpened`，由正常任务状态接口完成及领奖。自动筛选和批量发申请的原服规则待证。 |
| `getFriendProfile`、selfIntroduction.habits | bundle / 本服兼容策略 | FriendData.cs:61-94。仅 forHTML=false；现有缺历史统计的 0/空字符串保持明确兼容范围，不代表恢复战果。 |
| `updateFriendData.count.ok/send/receive`、`remove.<peer>` | bundle / 本服通知策略 | FriendWindowControll.cs:118-127、FriendConfirmationWindow.cs:168-187；remove 消费键，具体原因文案与保留/刷新策略为内部实现。 |
| `periodicInquiry.friendOffer/inboxParcel/unreadMail` | bundle | UserStatus.cs:148-164 按绝对数字赋值，不累加。`unreadMail` 来自未隐藏的未读私信。SessionKeeper.cs:176-199 登录即开轮询，未创建角色时省略社交计数并保留 gmMessage/show_off。 |
| `getParcels.parcels.<id>.createdTime/rewards,totalCount` | bundle / 本服分页策略 | InboxReader.cs:92-177；真实发行记录，时间倒序再按 ID 排序、包含 end 为本服策略；没有普通玩家指定奖励的发行入口。 |
| `inbox/getParcels.parcels.<id>.name` | bundle 展示字段 / 本服来源标签 | InboxReader.cs 的测试参数使用字符串 `name`，转换保留该字段。根据同一包裹的可信发行记录给出固定公开标签。缺少匹配发行记录的旧包裹省略该字段。 |
| `resolveParcels.successful.<id>.rewards,failed` | bundle / 本服重试策略 | InboxResolveWorker.cs:11-105、PluginRunner_DoReceiveMail.cs:12-66；失败只消费 Count。已领取重试不重放奖励增量，仅返回空 rewards。奖励与领取墓碑同一 CAS 保存。 |
| item11_0000101/201/301/401 → gold/wood/food/iron | bundle | RewardProcessor.cs:51-73。仅四资源，不扩展付费货币、卡牌或随机奖；容量不足该包裹失败。无已证期限，此发行子集明确无自动过期。 |
| 管理/调试拒绝的根 `errorReason` | bundle 字段 / 本服关闭策略 | GameRestarter.cs:79-99 在成功消费者之前检查。32 项在 HTTP 认证及 Registry 直调均拒绝；原包装器存在不构成管理员授权。 |
| socialOffers/socialRemovals/socialInboxIssuances/shared_records | 本服内部持久化设计 | 不加入原请求/响应。无对应字段的本服旧档按各模块缺省读取，损坏数据拒绝；不自动导入原服历史、重置资源或授予奖励。 |

### 秘书箱私信

| 字段 / 行为 | 来源 | 证据与限制 |
| --- | --- | --- |
| `getMailHeaders.mailHeaders.<id>.createdTime`、`totalCount` | bundle | `HTMLMailCore.cs` 把每条 `createdTime` 转为 `time` 后转给网页。`HTMLMailBoxMediator.closeFrame` 发 `unread,0,-1` 并读取 `totalCount`。 |
| `getMailHeaders` 的 `from,to,subject,read` 与 `inbox/sent/read` | 待验证／本服网页合同 | 摘要字段由私信索引提供。`end` 为包含末项，`-1` 返回尾部。排序为服务端时间、稳定信件 ID 双倒序。 |
| `getMailBody.body` | bundle | `HTMLMailCore.getMailBody` 读正文并转给页面。`mailId,from,to,subject,read,createdTime` 同摘要，属于本服网页合同。 |
| `sendMails.failed` | bundle 根映射／本服失败文案 | `HTMLMailCore.sendMails` 把 `failed` 转为 `fails`，附 `sendFailedUserCount`、`toMailer` 和由请求带入的 callback。`to` 兼容新版网页的保留操作编号标记，Unity 原样转发数组。 |
| `deleteMails` 普通信封 | bundle | 原 `HTMLMailCore.deleteMails` 返回网页回调名，之后重查列表。批量仅隐藏当前角色的一侧，归属校验与更新同笔提交。 |

实现及验收见[第三批第三波 A](analysis/playtest-batch3-wave3a-mailbox-20261129.md)。

## 2026-12-02 S09.3 玩家搜索与公开访城

| 字段 / 行为 | 来源 | 证据与限制 |
| --- | --- | --- |
| `friend/findFriends` 裸 `playerId → {name,country,level,baseId,grade,status}` | bundle | `FriendListWindow.cs:60–105` 枚举根表，`FriendData.cs:43–55` 读取行内字段。`FriendSearchWindow.cs:126–154` 给出名字、条件和推荐模式。非法请求沿用裸映射 RPC 的 `errorReason`。 |
| `conditions.match/page/pageSize`、全服目录顺序及等级范围 | 待验证 | 本服策略。默认区分大小写的名字前缀、每页 64 项、最多 100 页。精确模式比对完整名字。原 PC 的每屏 8 项在客户端消费首批结果。 |
| `getFriendMapData2` 的 `map/buildings/tasks/completecount/acceleratecount`，`visitFriendMap` 的 `navigator.id/colorIndex/isFirst/reward/toInbox` | bundle | `Politic.cs:312–351`、`PoliticMap.cs:216–260`、`UserStatus.cs:358–362`、`PoliticFriendMapRewardMenu.cs:32–54`。陌生人仅投影主城布局及既有建筑渲染字段，任务为空、助产次数为零，首次奖励字段沿用空值。 |
| 公开资格、`publicVisit`、陌生人与好友的服务端权限 | 待验证 | 本服存档策略。参观资格每次读取时按目标存档判定。助产仅授予双向已接受好友，按现有事务结算。具体证据及验收见 [S09.3 实施记录](analysis/player-search-public-visit-20261202.md)。 |

## 2026-11-15 新手初始化与开放位一致性

来源：**bundle**。详见 [运行修复与验证](analysis/research-331/review/new-player-fix-20261115.md)。

- `getStatesFromAllMissions.states` 不再为尚未唤醒的任务预先写 O；初始仅系统任务 0:C。
  O/A/F 摘要与 `getMissionsInProgress.missions` 明细必须一致，否则明确报错，不生成虚构进度。
- 系统任务 `work0` 由原客户端默认映射位、任务接受/完成开放位及 10 级截图条件派生。
  `unlockBits` 是内部缓存，不是独立授权来源；不持久化未经验证的客户端上报。
- `setWorkingValue` 只实现原客户端当前可追溯的系统任务 index=0。允许确认已符合前置的接受开放位，
  以兼容原客户端先上报位、后提交状态的顺序；实际权限在任务状态提交后保存。
- 不新增协议字段，不把 0x1fffffff 传输范围当作玩家权限，也不绕过剧情临时操作锁。
  本轮静态/HTTP/MySQL 回归完成，真机新手对话与逐步解锁尚未验收。

## 2026-11-15 任务经验奖励修复

来源：**bundle**。`RewardProcessor.cs:29,260–264` 将 `item11_0000501` 作为角色经验累加；
原表前三项新手任务对应奖励分别为 25、50、25。任务领奖现在写入 `entity.exp`，不写入 items 或 credit。
原有领奖记录保证重试不重复累加；失败批次不保存奖励，正常重登通过 getPlayerParams 读取累计经验。
不新增协议字段、不自动升等级，也不自动修复未经核对的旧奖励记录。
真机发现与 #65 上线边界见 [部署验收](analysis/research-331/review/deployment65-20261115.md)。

## 2026-11-20 入门 14 和 17 武将奖励

**bundle**：`politicMission` 的 `po_mission_00024` → `reward01_04_00024_01` → 五条固定 `item01` → `item01.parameterId` → `character`。`RewardProcessor.cs:154–167` 将 `character` 奖励映射到客户端库存计数，`common/getCharacters` 从武将实例重新加载具体卡片。

同一规则用于入门 17 的 `po_mission_00013`。`reward01_04_00013_01` 中 `item01_0209401` 通过原表映射到 `chara1_02094_01`。其余六个奖励槽为金币、经验和四种药品，沿用已有发奖逻辑。

**本服存档策略**：任务状态、新武将和奖励收据同一次 CAS 保存。`missionRewards.<id>.charactersDelivered` 是本服内部标记。限定这两项固定奖励，匹配完整旧收据及卡牌余额时一次性恢复卡牌实例。`politic/mission/changeState` 与 `common/getCharacters` 的回包结构沿用现有契约。

## 2026-11-15 昵称唯一性

来源：**bundle**，`LoginEnvironment.registerName` 按 succeeded 判断命名能否继续；
`LoginTransNameEntry.onResult` 已有名字不可用的提示。本轮保持这两条接口的响应结构，
为 auth/registerName 和 auth/createPlayer 增加数据库冲突到 succeeded=false 的处理。
内部 player_id 保持稳定主键；username_key 仅为内部唯一索引，不是新增协议字段。
上线前必须解决现有两组精确重名，迁移不会擅自改名。
国家图片/随机语音、最终决定等待及白屏内存证据见 [本轮审核](analysis/login-country-20261115/README.md)。

## 2026-11-17 建造成功响应的错误标记

来源：**bundle**，`GameRestarter::isError`（`0x0600158D`）按根 `errorReason` 的存在判错，
空串也会触发中断；`WebApiClient` 在成功回调之前执行它。契约的读取键同时包含成功、失败
分支，不能把 `errorReason:string` 的空默认值放入真实成功响应。
`GameplayService._success` 移除该占位默认键，失败仍走 `_failure` 并保留错误原因；
不新增字段或改变建筑存档。任务 2 的抓包与本机验收见
[摆放主城中断排查](analysis/mission2-build-disconnect-20261117/README.md)。

同类模板审计还涉及两个建筑升级入口；四个真实处理器共用本次修复。
尚未实现的 conflateBuilding 改为明确 no stub response，保留真正失败的 errorReason。
普通重登缺失 scr2_000001 的临时锁另由客户端兼容补丁处理，不是协议字段或任务解锁修改。

## 2026-11-25 普通主城旅交易与操作身份

| 字段 | 来源 | 客户端证据与本服解释 |
| --- | --- | --- |
| `send3.mapId/buildingId/errantryId` 请求 | bundle | WebApiClient.cs:3480-3490；仅普通主城mapId=0开放。 |
| `send3.isActive/dueTime/errantryId/buildingId` 响应 | bundle | UserStatus.TravelCommerce.updateTravel:603-624；bool／Unix秒number／string／number。费用与时长来自原errantry表。 |
| `getStatus3.<mapId>.errantry` | bundle | UserStatus.updateErrantry:1765-1786；未出发只给isActive=false是兼容策略。 |
| `getStatus3.0.politicDeck.<slot>.int/intAdd/baseId/grade/voice`、`totalIntelligence` | bundle／待验证 | PoliticDeckTableAccessor:28-52,87-113；字段类型有证据。数值按本人持久卡牌及满足品阶的已装备武具计算，总数求和为本服规则，未恢复国技／国力／临时效果叠加公式。 |
| `receive3.catalog/errantryId/results.<slot>.resultId/reward.<itemId>` | bundle | PoliticFSMErrantryReward:26-82、PoliticScriptCommand:1129-1186；原奖励ID、组和数量来自原表，原生RewardMenu仅更新显示，入库在服务端领取事务中完成。 |
| `call3` 请求mapId、成功回调 | bundle／待验证 | WebApiClient:3503-3512、PoliticErrantryEntryWindow.callErrantry；原回调只清旅次。本服未到期中止、不退款、不发奖、不加errantryTimes，原服中止规则待验证。 |
| 旅交易写请求`operationId`，领取／中止请求`journeyId`；响应`journeyId` | 待验证（本服协议扩展） | 原包无这些字段。兼容补丁在WebApiClient.httpCall重试循环之前生成32位十六进制操作ID；TravelCommerce.updateTravel读取服务端旅次ID。旧无标识写请求扣费前拒绝；每趟独立，收据与余额同次CAS保存。 |
| `getStatus3.0.options/availableBuildingId` | 待验证（本服兼容入口字段） | F6键盘入口读取六路线原nameId／门槛／费用／时长及本人可用城堡；原面板忽略扩展字段。不是原服字段声明。 |
| `politic/lottery/lot.operationId` 请求 | 待验证（本服协议扩展） | 同一httpCall参数在内部10次重试间不变；相同ID／意图返回原结果，相同ID改池或次数拒绝，新ID可再次正常抽签。无ID请求不再重复扣魂。 |

内部`travelTradeV1/travelTradeReceiptsV1/ordinaryLotteryReceiptsV1`不作为原协议字段。旅交易结果出发时冻结；本服抽样、中止、容量和收据上限的完整边界见[本轮记录](analysis/travel-trade-20261125.md)。

任务`errantryTimes`条件来源为**bundle**：`PoliticMissionConditionOne.gafErrantryTimes:348-358`读取UserStatus完成次数；原任务144／147／148用`grade=any, level=none, target=none`与1／3／5次门槛。服务端只读取持久`counters.errantryTimes`，成功领取增加一次，中止和请求重发不增加；不接受客户端work值作完成证明。


## 2026-11-25 通用收件箱与整包转投

| 字段 | 来源 | 证据与边界 |
| --- | --- | --- |
| `parcels.<id>.rewards.<itemId>`、`successful.<id>.rewards.<itemId>` | bundle | InboxReader把数量转为caption；InboxResolveWorker交给RewardProcessor。实例、战术、图纸、票券、消耗品、宝玉、名物消费分支已有；资源／经验／魂使用原item ID。数量为number，真实实例ID通过正常库存接口读回，不在此字段混入实例记录。原展示键为名称x数量，兼容补丁只给碰撞展示名加序号，原物品ID／数量不变。 |
| `resolveParcels.inventoryStatus` 与其中 `resources/actionPoints/entity/inboxParcelCount/characterCount/equipCount` | 待验证（本服协议扩展） | 原resolve回调无此快照。兼容补丁在原奖励增量之后调用UserStatus.updateResources/updateActionPoint/updateExpEntry/updateCharacterCount/updateEquipCount及SocialInfo.InboxParcelCount setter；子结构沿用这些原消费者字段。此容器与同步时机为本服设计，不能标成原resolve字段。 |
| 收藏 `reward/toInbox` | bundle／待验证 | 原回调把两表交RewardMenu；整包转投与数量为本服容量策略，原服拆分／过期细则待验证。操作收据与投递同笔保存；当前仍限local-test。 |
| 旅交易 `receive3.toInbox` | 待验证（本服协议扩展） | 原PoliticErrantryRewardMenu.calcReward硬编码null；本批传给既有RewardMenu双表接口。结果奖励字段仍来自原表，toInbox为整批延后数量；没有发第二份。 |

`socialInbox/socialInboxIssuances` 继续使用既有私有账本；容量不够保持原包可领，可信来源与永久墓碑防止来源重试再发。其他玩法尚未接入转投，不外推。字段、原PC连续操作、测试与回退见[通用收件箱](analysis/inbox-delivery-20261125.md)。


## 2026-11-25 普通等级成就多档领取

| 字段 | 来源 | 证据与本服解释 |
| --- | --- | --- |
| `getTrophyProgress.playerLevel.level/status/window` 和领取的 `progress.playerLevel` | bundle／待验证 | mypageTrophyUpdate展开原maxLevel并以level为当前档；mypageTrophyItem按前档／当前complete／accept／末档lock显示。17档门槛4..20及奖励引用来自原表；服务端顺序推进、首档提醒策略为本服实现，后续弹窗规则待验证。 |
| `completeTrophy.rewards/characters/equips/toInBox` | bundle | 原mypageTrophyReward.load/update读取四表，rewards为itemId→number；characters/equips消费Count，本服只返回本次直接入库的真实实例ID。toInBox保留原大小写，整包转投为本服容量策略；非容量规则错误仍整笔拒绝。 |
| `completeTrophy.tierId/operationId` 请求 | 待验证（本服兼容协议扩展） | 原WebApiClient只有token/access/category；新客户端从原窗口id_带出tierId，每次load生成一次32位GUID，RPC／HTTP重试复用。服务端绑定自身首个未领档及会话角色，相同编号变更档位拒绝，旧无身份请求不猜下一档。 |
| `completeTrophy.inventoryStatus` 及 `resources/actionPoints/entity/characterCount/equipCount/inboxParcelCount` | 待验证（本服协议扩展） | 复用收件箱已接的绝对库存消费者，在原奖励窗更新后覆盖显示；不把原窗口直接累加的满仓奖励或重试再加一次。同操作重放返回原奖品、当前进度和当前快照。 |

内部仍以accountProgress.trophyClaims存领取事实，trophyOperationsV1保存本服操作收据；旧首档账本连续校验后保留，不重新发奖。原服导入历史迁移不在本批范围。完整来源／样本、客户端证据及回退见[普通等级成就](analysis/ordinary-trophies-20261125.md)。

## 2026-11-25 成就累计类别与专属目标统一发奖

| 字段／行为 | 来源 | 证据及边界 |
| --- | --- | --- |
| `getTrophyProgress` 根 `totalWin/raidBossKill/errantryTimes/onikujiTimes` 的 `level/status/window`；领取 `progress` 同形 | bundle／待验证 | trophy_setting、mypage_trophy、原mypageTrophyUpdate／Item；四类25档。实际资格分别读normalVs.won、raid个人击破记录、返程领取次数、正常抽签数量，计数归属／保留及首档之外不弹窗为本服策略。原PC文案核对totalWin包括进攻与防御胜利。 |
| 普通 `tierId/operationId/toInBox/inventoryStatus.*` | 待验证（请求／库存快照为本服扩展）；toInBox为bundle | 延用前批明确档位和点击身份，跨类别不可重用同编号；各类连续领取。没有新增客户端传入计数或资格字段。 |
| `access=raidBoss/vsBattle` 的 `rewards/toInbox/progress` | bundle／待验证 | 原RaidBossNorm.receiveNorm与NormRewardWindow.recieve调用RewardProcessor双表后读取进度。scope／周／档发行ID、容量整包入箱、当前进度重放是本服实现；原奖励／所属国引用沿用原表。旧操作跨周不重发。 |
| 专属领取 `inventoryStatus` 及 `resources/actionPoints/entity/characterCount/equipCount/inboxParcelCount` | 待验证（本服扩展） | 与普通成就／收件箱使用同一绝对库存形状；补丁在两个原RewardProcessor回调之后应用，包含重试。 |
| 专属领取 `characters/equips` 的真实新增实例ID→空map | 待验证（本服投影） | 服务器真实入库，不声明原专属窗口逐项消费该表；原RewardProcessor按奖品类别更新，后接绝对数量同步。 |
| 未开放类别 | bundle／待验证 | 原启用配置共158档，87档有现存正常计数；另71档缺正常战争／完整物语／活动结算，查询不编造可领进度，写请求说明缺少业务生产端；0档随机物语及无启用配置的城堡3行不强行开启。 |

全类别剩余原因、字段来源、PC实际范围与问题分类见[成就整体](analysis/achievement-systems-20261125.md)。

## 2026-11-25 正常资源市场

| 字段／行为 | 来源 | 证据及边界 |
| --- | --- | --- |
| `auctionStatus.status` 字符串 | bundle | AuctionDataManager.OnAuctionStatus:80-93，`1`允许进入。原客户端onoff关闭、原场景缺包，本地F5 COMPAT面板走正常接口，不声明原场景已恢复。 |
| `auctionResourceBrowse/Search` 根数字槽→`item_sn/resource_type/price/num/period/remain_time` | bundle | AuctionDataManager.OnSearchResourceFromAuction:775-807、ParseSingleResourceData:1070-1121；根枚举必须裸map，无succeeded/now；挂牌标识不能用显示槽号代替。字符串数值、分页筛选来自WebApiClient:4423-4456；到期过滤、稳定排序并列和整数边界为本服实现。 |
| `auctionResourceSale.<slot>` 同上；`params.base/amount_mul` | bundle | AuctionDataManager.OnGetMySellingResources:844-878、ParseTaxResourceData:1019-1035。参数默认1000／0.001来自AuctionTaxResource；不是原运营服费率证据。空市场只返回params，不创建假挂牌。 |
| `auctionResourceOnShelf` 请求`price/period/num/resource_type/slot_id`；Buy／OffShelf请求`item_sn` | bundle | WebApiClient:4412-4420,4468-4489；原窗口保存各自槽位和挂牌身份。服务端角色只取鉴权会话，客户端身份字段不提供授权。 |
| 三类写回包`result/item_sn/resources` | bundle／待验证 | 原AuctionSellResourcePage、SingleAuctionResource、AuctionResourceSellSlot的ResultHandler读取；1成功，6不可交易，9本人挂牌，11容量，12等级。资源是绝对快照。20级卖出／最低2小判／5槽和4时长来自客户端默认；买入同门槛、即时双边交付、全部成交小判给卖家、满仓保留托管和撤单不退费为本服策略／待验证。 |
| 三类写请求`operationId` | 待验证（本服扩展） | 原协议无nonce；兼容客户端在原HTTP重试之前生成32位GUID，每次新买卖独立。服务端绑定角色＋编号＋完整意图；旧无编号请求扣费前拒绝，持久收据保证跨重建／丢响应不重复成交。 |
| 挂牌／撤单成功及重试回包`selling` | 待验证（本服扩展） | 当前本人Sale同形快照，供原回调兼容消费者在本地增量后重新建立当前槽位，防止旧挂牌响应复活已撤单商品。最终PC使用COMPAT面板正常重查Browse／Sale／getPlayerParams；缺原场景，原回调仅构建校验，不称原生页面PC通过。 |

市场共享记录、托管、关闭历史和已撤销收据属于内部存储，不作为原服务端协议。资源缺口、本服规则、真实PC／双角色SQL／并发及回退范围见[资源交易闭环](analysis/resource-auction-20261125.md)。

## 2026-11-26 定时大合战普通出击

| 字段／行为 | 来源 | 证据及边界 |
| --- | --- | --- |
| `common/getEventStatuses.giganticRaidBoss.status/isEntry/endTime/closeTime/resultCloseTime` | bundle | 原生GiganticRaidBossDataCache和PoliticEventGiganticRaidBossButton；PC已验图标出现、结果期、到期隐藏和下场自动出现。 |
| 战况`monsterId/phase/chain/chainTimeLeft/hp/damage/needPoint/attackList`及`punishPoint/contributePoint/contributeRank/nextLuckyCount/newestLuckyPlayer/giganticRaidBossPoint` | 待验证（原活动场景实测） | 已读原bundle消费代码giganticRaidBossStatus／Info／Logs：hp是满血，damage是阶段累计受伤；日志行playerName/damage/chain/time/punish。本批兼容面板及正常RPC读回已验，原完整场景尚未恢复，包／映射待验证。 |
| 出击`battleInformation.battleType/requestPhase/buildingId/difficulty`；战斗`giganticResult.chain/damage/phase/winner` | bundle | WebApiClient.executeBattleGiganticRaidBoss、BattleLogManager.GiganticResult；两次PC原生战斗／战果已验。 |
| 附加战果`chain/contributePoint/punishPoint/chainBonus/chainId/bonusContributePoint/reward/toInbox` | bundle／待验证 | BattleLogManager.Result.Addition；#145已接原幸运／参与池和独立额外物品，参与时点为本服策略。普通奖励仍只放result.payment，不重复填reward；缺池pending与基础池未接边界见页首现行契约。 |
| 期末`schedule.open/end`、`country/punishPoint/countryRank/gainRatio/damage.top/self/contribute.top/self/luckyCountList`；榜条目`rank/name/value` | 待验证（原HTML页实测） | GiganticRaidBossResultRenderer静态证据；幸运列表为次数字符串→姓名。本批正常接口及兼容摘要通过，未声称原HTML页完整展示已验。 |
| 排行`brief.rank/score/lastRank`、`entries/myRecord/rankers`及条目`playerId/username/country/score/rank` | 待验证（原HTML页实测） | 沿用专属排行外形；PC兼容贡献榜及当前／历史正常读回已验。只有正贡献／伤害入榜，活动间歇仍能读取最近场次。 |
| 九档`giganticRaidBossPoint.level/status`、领取`rewards/toInbox/progress/characters/equips` | bundle／待验证 | 原trophy表及reward06；九档实际发奖用例、PC首档6武将／魂／药品入库及读回通过。操作身份、当前进度重放及实例ID投影为本服实现。 |
| 扩展`eventId/startTime/personalDamage/operationId/inventoryStatus.*` | 待验证（本服扩展） | 排期由用户允许本服自定；请求在HTTP重试前绑定场次／操作。绝对库存复用前批形状；结果读取绑定该角色已提交的战斗收据。 |

场次、按国共享、阶段线性插值、原表奖励池按实际伤害比例发讨伐点／紫魂均为本服规则。新增9档有真实来源后，原158档中96档接有正常生产端，其余62档仍缺依赖；不把档数当PC逐档验收数。完整证据、资源／代码问题分计及回退见[本批记录](analysis/gigantic-gameplay-20261126.md)。

## 物语第一章MVP（2026-11-26）

仅story/1/1/1，客户端待合并归位后批次回归，完整范围及本服规则见[本批记录](analysis/story-quest-mvp-stage1-20261126.md)。

| 字段 | 来源 | 说明 |
| --- | --- | --- |
| openQuest的questType/questIds/addWork；progress的story.last/current（quest/chapter/area/step） | bundle | QuestDataCache消费形状；只读、不新建参与记录；仅正常unlockQuest资格可进入 |
| chapter的complete/clearCount/areaN.complete/step/maxStep/itemN.open；chapterN完成与奖励开放旗标 | bundle | 第1阶段历史行为仅置area1；第2.1步当前覆盖20章，旧巡检投影已隔离，见下表 |
| executeInfo.step/missionPoint/now，eventInfo.eventType/eventScript/encountInfo.monsterId/encountId，rewardInfo/bonusInfo | bundle | 末格Boss对齐原表type7；15格节奏与巡检脚本为待验证兼容策略；terminal pending新恢复收据同步自然回点，保持同遭遇、同step，不扣点／再发现；同操作回放原收据 |
| executeInfo.runId；可选请求runId，operationId/expectedStep | 待验证，本服扩展 | 稳定点击身份与过期run保护，不宣称原服协议；重放不重复扣点／演出 |
| getQuestEncount的story.questId/chapter/area/step；getQuestBossPunish.script | bundle | 第1阶段历史行为见原批记录；当前20章五态投影及兼容脚本接点以下表为准，旧巡检待战不再回落 |
| battle.log/information.attacker/defender/battle、process的beginBattle/beginTurn/beginRound/playerAttack/monsterAction/endBattle、result.payment/bonus/record/skill | bundle | 沿RaidBattles消费形状，STORY_MONSTER；独立物语求解，双方HP与真实winner持久化 |
| 战斗技能块内 `updateHp.value.type/param` | bundle | PC `BattleLogManager.RoundSkillBlock` 和 `updateHpForRepair` 读取阵营和恢复后的绝对血量。 |
| 怪物name/maxHp/voice/images | bundle | 原Boss血量2700不改；images同时保留在战报怪物对象 |
| 敌atk/def/int/attribute/category、回合上限、败局归零 | 待验证，本服规则 | 版本化配置逐项标来源，不拿推荐编队preAtk等当敌人值 |
| reward.area/chapter/quest、toInbox.area | bundle | 第1阶段area仅A奥村安1/B平手政秀1/C金钱5000；满仓整包转投时toInbox.area为itemId→double数量；重复领奖为空 |
| storyQuestMvpV1及run/付费/战报/组件/issuedId/完成事件 | 待验证，本服内部存档 | 不作为原版网络响应；D/none未发，原版全奖未发，不开放物语成就 |

## 物语第2.1步：领内巡检前两话20章（2026-11-26）

完整证据、原表与本服规则分歧、部署边界见[本批记录](analysis/story-stage21-20261126.md)。响应沿用原有字段形状，不新增伪造奖励项。

| 字段／行为 | 来源 | 说明 |
| --- | --- | --- |
| openQuest.questIds/addWork；progress.story.last/current.quest/chapter/area/step | bundle | WebApiClient、QuestDataCache.setQuestParameter；quest/0教学账本保持独立，quest/1当前位置仅用真实run |
| chapter.areaN.step/maxStep/complete/itemN.open；completeFlags.chapter1..5；rewardOpenFlags.chapter1..5 | bundle | QuestStoryAreaSelector按double消费step/maxStep/complete，QuestStorySelector按double消费完成旗标；奖励开放为bool。20章不再读patrolStoryV1或debug前沿。maxStep来自原索引，整话完成由10章真实结算构成 |
| chapter.complete/clearCount | 待验证（既有兼容字段） | 本批反编译选择器直接消费的是areaN.complete；保留既有double字段，按真实十章全通投影0或1，不宣称已核实原服重通次数语义 |
| executeInfo.step/missionPoint/now；eventInfo.eventType/eventScript/encountInfo.monsterId/encountId；rewardInfo/bonusInfo/toInbox.reward | bundle | QuestScriptCommand.processStepEvent/updateStep/onEventEnemy/onEventCharactor；2为获得物／资源、3为获得武将、6为杂兵、7为Boss。原表事件及奖励引用原样留档，ratio按本服相对整数权重解释，非百分比或原服公式 |
| getQuestEncount.story.questId/chapter/area/step；getQuestBossPunish.script | bundle（字段），待验证（本服入口） | pending返回真实待战；Boss走原isBossRecover，途中怪走_pending脚本入口；途中胜利／探索为_explore；Boss已胜待领为主脚本；已领为_completed。恢复execute保持同encountId与step、只同步自然回点 |
| battle.log/information/process/result；怪物maxHp/name/voice/images | bundle | 独立STORY_MONSTER；原表怪物表现／HP保留。缺失atk/def/int/attribute/category及maxTurns为带来源的待验证版本配置，战败归零为本服规则 |
| reward.area/chapter/quest及toInbox.area | bundle | 首章A/B/C及组件收据保留；第2～20章可信胜利结算返回三层空奖励map，不制造图标字段；首通／国家／重通／整话组件明确未发，待2.2 |
| runId/operationId/expectedStep，storyQuestMvpV1.completions/areaRunIds/encounterRecords/episodeRewards | 待验证（本服内部契约） | 逐章真实完成与逐遭遇不可变战报；与旧patrolStoryV1完全隔离；debug重置保留永久收据。不宣称原服务端存储结构 |

第2.1步评审补充：账本级版本在写入时升级到schema2，run保留自身旧版本；新战报仅存encounterRecords，run通过encounterId取回，旧v1的run.battle继续兼容。getQuestEncount增加待验证的本服可选请求范围questId=0／1，分别查询教学／巡检待战；原版无范围查询优先未完教学，已有run不会遮蔽它，当前客户端可通过_pending脚本接点恢复同时存在的巡检待战。获得物4/4与原itemComplete奖励留第2.2步，不以收集图标作为下一章真实通关资格。

## 物语第2.2步候选：四层奖励与自动探索（尚未部署）

677项图标门禁已通过，其中537项按主人授权提供带COMPAT标记的同类原版真图兜底；原PC界面仍未验收。分类、来源与撤回规则见[候选记录](analysis/story-stage22-20261126.md)。

| 字段／行为 | 来源 | 说明 |
| --- | --- | --- |
| rewardInfo、bonusInfo、toInbox.reward/bonus | bundle | QuestScriptCommand.processStepEvent读取；前者触发quest_playItemGainDemo及onEventCharactor，后者为itemComplete一次性奖励；原QuestItemGainPopup通过QuestShowItemBinder.open当场点亮获得物 |
| result.payment/bonus、paymentToInbox/bonusToInbox | bundle | BattleLogManager.Result.Payment及Result.setup；按事件胜／败／过量伤害奖励列返回itemId→double，不把转投字段误写成result.toInbox |
| result.skill.order.slot.prevRatio/afterRatio/levelUpCount/changeId | bundle（形状），待验证（本服成长策略） | BattleLogManager.Result.Skill按战位及1起技能槽消费；经验进入已习得技能，按skillLevel阈值与skill.changeLevel/changeId成长，不进入items或包裹 |
| reward.area/chapter/quest、toInbox.area/chapter | bundle | 首通补欠与当前run重通独立记账；整话10章真实完成后chapter一次发放。范围仅前两话，quest始终为空；历史A/B/C组件逐组保护 |
| itemN.open、rewardOpenFlags.chapterN | bundle（类型及UI标记），待验证（本服资格投影） | 永久收集与当前run分离；QuestStorySelector中false且已通关显示finish，true覆盖为complite（QuestSelect节点同名），并非待领宝箱开关。本服整话旗标取已发永久账本；反编译不能证明原服务端领取规则。已完成run下次进入以step=0投影重刷，complete仍为1；不以4/4作为下一章解锁条件 |
| quest/getAutoStep.autoEnabled/modes/step/mutationApi | 待验证，本服能力查询 | 原WebApiClient只有token包装器，本反编译树没有调用点；这是只读本服扩展，绝不扣点或推进 |
| executeQuestEx.autoMode、quest_localCanStep/quest_localStopAuto | 待验证，本服兼容接点 | 原按钮通过Layouter.IsSkip结束QuestButtonWait，然后调用原付费单步RPC；客户端标simple/full供服务端开关约束。遇怪、恶鬼、末格或点数不足清除两种自动状态；不自动使用回复药 |
| storyRewardIssuancesV1、collections、harvest、seed/sourceDigest/components/skillGrowth/skillOverflow | 待验证，本服内部存档 | 同一玩家事务冻结选择、入账与防重记录；每次首通／补欠、每run重通、每章收集、每话大奖及每encounter分开命名，重建角色也保留永久账本。无可成长的已习得技能时skillOverflow记录本次技能经验，不伪装库存或待补发债权；首通组件合并后同步保存到first、completions及1-1的firstClear |

奖励权重、none独立百分比、数量闭区间、按国家列等概率抽样及两倍HP过量伤害阈值均是明确版本化的本服策略，不能标为原服实测规则；原表值不改动。

## 物语第3.1步：领内巡检五话50章（2026-11-27，服务端候选）

本节将第2.1/2.2步的普通巡检范围扩大至 `questId=1, chapterId=1..5, areaId=1..10`。
沿用既有响应形状，没有新增顶层字段；部署及原PC验收仍待后续独立批次。

| 字段／行为 | 来源 | 本轮接线 |
| --- | --- | --- |
| getChapterData.areaN、getQuestCompleteFlags.quest_1_0001.chapterN、getQuestRewardOpenFlags.chapterN | bundle（字段／类型）；待验证（本服资格策略） | 第3–5话返回原表15格及四收集槽；按全部前置章的可信通关记录解锁，永久整话收据投影领奖标记 |
| rewardInfo/bonusInfo、result.payment/bonus、reward.area/chapter | bundle（原表引用与字段）；待验证（沿用本服抽样／战斗策略） | 后30章复用付费探索、胜败/过量伤害奖励列、永久四格收集、首通/重通与每话10章大奖；不修改原表，不虚构宝箱/障碍事件 |
| reward.quest、toInbox.quest | bundle（QuestRewardMenu既有quest奖励层及原表池）；待验证（本服一次性资格与转投策略） | 全部五话50章可信完成后按 `quest_1_index[1_1].questReward=reward03_01_0001` 发一次；`1_5.questReward` 原值为空，不改表补值；同组B仍沿用既有抽选一项策略，不擅自全发 |
| storyRewardIssuancesV1[quest:1]、storyQuestMvpV1.questReward | 待验证（本服内部存档） | 与首通、每run重通、整话各自防重；事务失败全回滚，重试／重通保留收据；episodeRewards/questReward不保存瞬时replay标记 |
| storyQuestClearTimes | 待验证（owner确认的本服累计规则） | 沿用已合入的真实结算run去重投影，后30章与复刷都累计，六档原表阈值1/5/10/15/20/30不变 |

缺少独立敌攻防仍沿用版本化 `enemy` 待验证配置，不以推荐值冒充原怪物数值。
原表HP、名称、事件、概率和奖励数量均保留；对白为 `author_completed`。
客户端 `chapterId<=2` 门禁、30章剧本分派及媒体编包另行处理，未开放京都篇。
验证与待编包清单见[本轮记录](analysis/story-stage31-patrol35-20261127.md)。

## 物语第2.4-A步：鬼物语教学十格（2026-11-26）

范围与验证边界见[教学后端记录](analysis/story-stage24a-20261126.md)。仅明确
`questType="story", questId=0` 的请求进入教学适配器；缺省／null／空questId按未完成
v2或已识别legacy教学存档分流，token型progress/encount/auto查询允许缺省questType。
新账号默认请求仅在任务12正常接受明细存在、已解锁物语且无普通物语历史时判定教学桥接；读操作不初始化存档。显式questId>=1、其他模式
及教学已完成后的默认请求继续委派。战斗仅按本玩家持有的教学encountId分派；既有前五格严格校验不改。

| 字段／行为 | 来源 | 说明 |
| --- | --- | --- |
| openQuest.addWork/questType/questIds，progress.story.last/current，chapter.area1.step/maxStep/item1..4.open | bundle | 原索引最大十格；四槽依次为阵笠、前田豪姬、毛利隆元、京极高次；读请求不迁移存档 |
| executeInfo.step/missionPoint/now，eventInfo.eventType/eventScript/encountInfo，rewardInfo/bonusInfo、toInbox.reward/bonus | bundle | 固定事件1,1,3,2,6,3,1,3,1,7，每格1MP；第八格即时bonusInfo、途中奖永久一次是待验证兼容策略；满仓回包标明转投层 |
| operationId/expectedStep/runId，executeInfo.runId | 待验证，本服扩展 | 两个操作字段一同传入时保持严格CAS／防重；原版均不传时由当前权威run/step形成内部身份，并在1秒兼容窗口内重放同请求。不将每次HTTP到达当新GUID；无nonce无法跨窗口区分延迟重试与下一点击，不声称无限期exactly-once |
| battle.log/information/process/result.payment/skill/paymentToInbox，原怪物name/maxHp/voice/images | bundle | QUEST_BATTLE与STORY_MONSTER单怪链；第五格1000HP、第十格1200HP；敌攻防智等见带待验证来源的独立配置 |
| checkCompleteQuestEx.reward.area/chapter/quest、toInbox.area | bundle | 明确从quest_1_0000_reward解析首通；chapter/quest显式空map；满仓整包转投、重复结算空奖 |
| getQuestCompleteFlags.quest_1_0000.chapter1..5，getQuestRewardOpenFlags.chapter1..5 | bundle（字段），待验证（资格投影） | 仅第一话在真实结算后为1／true，其他四项保持0／false |
| getQuestEncount.story，getQuestBossPunish.script | bundle（既有字段）；story.encountId为待验证本服兼容扩展 | 待战查询额外回权威double encountId；execute在当前step或无expectedStep时恢复完整战前eventInfo.encountInfo，不扣点、不重随机、不重放途中奖。已胜待领／已通关返回原表endScriptId；探索中script为none，非待战encount仍无story |
| adventureV1.storyLifecycle.schemaVersion=2，storyCompletionFactsV1，sourceTable，nativeReplay | 待验证，本服内部存档 | 旧前五格先原严格校验再承接，不补发途中奖／旧战斗奖；十笔支付、两笔owned胜利与真实奖励收据形成tutorial_q0完成事实；reset保留v2及已识别legacy 0..5前缀，不计普通成就；配置policyVersion必须与生产者常量一致 |
| 主城storyQuestClear谓词 | bundle（语义），待验证（可信事实存储） | any映射quest0，level为话号，target仅校验数字；与普通completeFlags共用整话判定：已有可信episode事实，或同quest／chapter的1..10不同area均有可信结算凭证；正常整话结算及合法任务finished／closed事务内幂等记ordinary_story／unit=episode，旧档无需重刷；含该谓词的旧缓存组重新测量，教学事实不冒充普通物语，任务奖励仍走missionRewards。内部areaRunIds仅记十章结算身份，不新增响应字段、不计入六档复刷累计 |

## Tier 1 连接池过载响应（PR #177 评审补充）

| 字段／行为 | 来源 | 说明 |
| --- | --- | --- |
| HTTP 503 的 error=SERVICE_UNAVAILABLE、recoverable=true、retryable=true、retryAfter=1 | 待验证：本服兼容扩展 | 仅明确的 ConnectionPoolTimeout（事务尚未取得连接）映射到此响应；不含 errorReason，不把服务过载当作 token 失效。正常业务响应形状不变；普通 TimeoutError/未知事务结果不声明可重试，也不自动重放任何写操作 |
| Retry-After: 1 | 待验证：本服 HTTP 过载策略 | 与上述可重试 503 一起返回；业务查询、会话解析及直接登录/续票解析的池耗尽采用同一策略，实际客户端体验仍待合并后批次回归 |

## 本地玩家调试工具（Item 77）

| 字段 | 来源 | 用途 |
| --- | --- | --- |
| `debug/localPlayerTools` 的 `succeeded`、`now`、`message` | 待验证，本地工具自定义接口 | 在 `local-test` 注册。按当前真实会话执行；中文 `message` 说明结果和刷新步骤。重开或清除要求 `confirmed=true` |
| `requestId` | 待验证，本地工具自定义字段 | 原样回传合规的请求编号，用来辨认 F8 当前操作的回复 |
| `packName`、`price` | 待验证，本地工具自定义字段 | F9 显示已开启的奖池名和当前单抽价；价格取既有卡包表和角色购买档位 |

## 攻城战 S10（本地测试）

- **bundle**，`common/getEventStatuses.siege` 的 `status/isEntry/advantage/closeTime/endTime/resultCloseTime` 来自 `SiegeBriefDataCache.setup/getTime`。 `deck/getDecks.isEntrySiege` 来自 `DeckMake.setDeckCard`。第一处枚举见 `siegeBriefMenuDesc.setup`，`siege/getBrief` 的 `day/stage/isEntry/role/winner.day0..2/attacker/defender`，国家容器是数字键。 `siege/enter` 只依赖成功回调。
- **bundle**，`siege/getPairings.pairings.<n>.attacker/defender` 来自 `HTMLSiegeMediator.request`。 `siege/getSiegeStatus` 的 `selfDeck/costs/rival/situation/charge/record/dischargeLogs/siegeBattlePoint` 和 `siege/discharge.gainBlackSoul` 来自 `vsSetting_Siege`，`siege/openingBet` 也读 `charge`。场景读 `selfDeck` 数字槽及 `equip/tactics`、`costs.0`、`rival.playerId/username/baseId/grade/level/rank/atk/def/int`。 `situation` 读 `day/stage/now/todayEndTime/lastDayEndTime/spots`，每城包含 `attackerScore/defenderScore/attacker/defender/advantage`。 `charge` 读 `spot/power/nextPower/level/consecutiveWinCount`；`record` 读 `won/lost/dailyScores/globalTotalScore`。放出日志读取 `role/stage/spot/score/username`。
- **bundle**，`battle/executeBattle` 的 `battleInformation.battleType=SIEGE_BATTLE` 和 `rivalId` 来自 `WebApiClient.executeBattleSiege`。普通战报结构复用共享客户端解析，`result.siege.consecutiveWin/prevPower/afterPower/bonus` 来自 `BattleLogManager.Result.Siege.setup`。 `getSiegeResultLog/lookSiegeResult` 复用 `SiegeResultRenderer` 的 `schedule.open/close/record.rank/globalTotalScore/role/winner/attacker/defender`。排行请求的 `term=current/last` 和 `role` 来自 `HTMLRankingMediator_Siege`，名次与成绩使用现有排行投影。
- **bundle**，`trophy/getTrophyProgress` 和 `trophy/completeTrophy` 以 `access=siegeBattle` 路由，`category=siegeBattlePoint` 领取。原窗口读 `level/status/rewards/toInbox/progress.siegeBattlePoint`。 `siegeTicket` 和领取 `operationId` 为本地兼容字段，保存分组、次数、场次和重试规则见攻城接入记录。原版取值与规则无直接证据处标为**待验证**。
