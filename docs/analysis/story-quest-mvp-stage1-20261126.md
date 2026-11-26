# story/1/1/1 第1阶段 MVP

基线 `323b42c8da470f3221e07c29691099625992cc79`。本批仅源码、内存事务集成与离线门禁；未部署本地或云端，未连接运行库，未启动客户端或后台服务。**客户端待合并归位后批次回归**。

## 范围与来源

仅领内巡检第一话第一章接正常菜单、15步付费探索、末格Boss、可输赢物语战斗与确定首通组件。其余19章仍委派原巡检；query、debug与旧巡检完成标志均不构成真实通关证据。第一章不等于第一话／整篇，物语成就仍不可领奖。

| 项目 | 来源 | 本批行为 |
| --- | --- | --- |
| 第一章15个section、cost向前继承、末节stepCount=-1 | bundle | 每步1 MP；非完整随机事件表执行器 |
| Boss name/maxHp/voice/images | bundle | 原HP 2700；名称、语音、图像保留 |
| 攻240／防180／智120、evil/class1、最多100轮 | 待验证，本服配置 | `config/story-quest-mvp.json`逐项标来源；不拿preAtk/preDef/preInt当敌人数值 |
| 15格、巡检脚本、失败归零 | 待验证，兼容策略 | 末格已对齐原表Boss type7；继续现有生成脚本，见末格闭环修复记录 |
| 对白／缺图 | 现有兼容资产 | 仍为「剧情生成中」／透明占位；未称恢复原稿 |

夹具只读选取原导出表，`tests/fixtures/story_mvp/source-proof.json`记录源文件摘要及选行键；未改运行表、原奖励行或任何资源文件。

## 接线和存档

StoryQuest在原PatrolStory后、调试路由前注册，前面的恶鬼、普通VS、大合战、市场、收件箱顺序未动。battle同时要求QUEST_BATTLE、story和当前玩家存档中owned encounter；其他battle原样委派，不按数字范围抢路由。

五条菜单read只读副本，不初始化adventure、run、奖励或恶鬼。unlockQuest沿现有MissionChain资格，不信任缓存unlockBits；不强开新号。quest/0显式请求及其他玩法委派；已有教学进度保留，story/1从不写入adventureV1.storyLifecycle。第一章与其他巡检章切换后，用legacyCurrent快照比较恢复最后操作位置。

executeQuestEx在一次state.atomic中同步自然回点、检查MP、继承费用、扣点、保存步骤、调用RaidEncounters.advance、生成Boss及操作收据。配置steps与原section步数校验一致，末节stepCount=-1按兼容策略计1步；默认第15步也调用恶鬼发现，同时发现时故事Boss占本次演出，恶鬼仍留原列表。operationId跨run防重，可靠重试深拷贝回放已存业务收据，不重复扣点、推进或调用发现；全新operationId搭配过期expectedStep仍拒绝。可选runId显式拒绝过期新请求；既有客户端未传此扩展时依赖稳定operationId/expectedStep与owned encounter。

本服内部存档`storyQuestMvpV1`：schemaVersion/policyVersion、runs/currentRunId、encounters、operations、firstClear、events。run包括type/quest/chapter/area/runId、step/paidSteps（section/sourceDigest/cost/balanceAfter/eventEnded/raidEvent）、encounterId、战斗／奖励seed、配置快照／摘要、原怪物行、阵容、winner、完整process/feed／battle收据、legacy来源。所有写入用state.atomic与已有版本保护，冲突整体回滚。

StoryCombat独立复用Combat/Fighter/QuestBattleFormation、STORY_MONSTER技能模式，循环双方行动，保存双方HP与monsterAction；100轮未击败Boss判败。固定seed与快照，同encounter重试只读旧战报，不再扣战术书；按战术书ID汇总所有编成格消耗，库存不足则整笔事务拒绝，不扣库存或保存战果。败局step归0，不发奖／置完成；下次创建新runId/encounterId，旧战报不能改新run。恶鬼、VS、大合战原求解器未改。

## 确定首通组件

奖励行ID读取`quest_1_0001/1_1_1.firstClearReward`（当前为`quest_1_0001_09_001`），sourceDigest包含section引用行与实际奖励行；A/B/C组及各自itemId/min/max严格校验，原行保持不变，只发三个固定单候选组：

| 组件 | 原itemId | MVP数量 | 账本 |
| --- | --- | --- | --- |
| A 奥村安 | item01_0033001 | 1 | issued=true、issuedId |
| B 平手政秀 | item01_0054001 | 1 | issued=true、issuedId |
| C 金钱 | item11_0000101 | 5000 | issued=true、issuedId |
| D 国家随机 | country_00101_random | 未发 | issued=false、deferred原因 |
| none 特殊组 | country_00090_self | 未发 | issued=false、deferred原因 |

checkCompleteQuestEx核验配置步数（默认15）对应的付费历史、每步操作收据属于同run、事件结束、保存的真实胜利及Boss HP=0。同事务grant_or_parcel、组件、防重和完成事件；满仓整个奖单转入一个持久包裹，响应toInbox.area是真实double数量，内部收据仍保存平表。直接发放保存武将实例ID与goldDelta，转投保存issuedId/奖单。首次reward.area是真实奖单，chapter/quest为空因为对应层级未完成；originalFullRewardIssued=false。重复／并发只有一个请求返回非空增量，其他reward三层和toInbox均空。已通关重入不扣点，getQuestEncount仅pending返回待战；getQuestBossPunish仅won返回脚本走post领奖，pending/claimed返回none；仅记录areaFirstClear，不接物语成就领奖。

debug/setQuestStep、forceCompleteQuest、resetQuest只影响旧巡检，不创建付费／胜利证据，reset不能删永久firstClear账本。原随机事件、每战奖、重通、D/none、整话／整篇奖励、对白／美术继续后续阶段。

## 差分撤回

代码回滚不等于撤回到账资产。先冻结目标run结算，按runId读取paidSteps、battle使用战术书、firstClear的issuedId/characterIds/goldDelta/toInbox与包裹领取收据，对照当前版本及后续交易。仅逐项生成差分：MP费用（处理自然回点／上限）、实际消耗战术书、仍原样存在的奖励武将和未消费金币、未领取包裹；已领取包裹按其领取生成ID继续追踪。发生武将成长／出售／市场托管、金币消费、包裹变动或版本冲突时停止自动撤回，人工核对，禁止整档覆盖。保留防重tombstone和A/B/C历史，撤回不自动允许再次首通。本批记录所需关联与原则，未新增自动撤回命令，未执行撤回。

## 验证

定向测试覆盖正常菜单、只读、解锁、15步、自然回点、余额不足、重放／过期／并发探索、恶鬼发现、胜败／HP、固定回放、失败新run、他人遭遇／过期run、真实入库、满仓、重登、并发领奖、事务回滚、调试隔离、跨模式委派。最终门禁统计见PR交付说明。MySQL条件跳过项未连接／执行数据库；cloud挂载防护继续由require_local及既有测试约束。未生成／安装资源包，修订号、允许列表和最终资源来源须随合并后的本机归位验收记录，不能仅据源码称原PC已验。

2026-11-26首次提交门禁：全量unittest 1400项，1342通过、58项条件跳过，0 failures／0 errors（44.885秒）；新增33项MVP测试。契约检查402端点／392边／111批次／0问题；公开配置全仓1197文件与暂存30文件均0发现，差异隐私／凭据扫描0发现。此前旧注册快照与空参数鉴权断言已按窄范围请求更新，相关6项集成测试通过后取得本次全绿结果；未使用跳过的MySQL项冒充实库验收。

PR #124 P2修复门禁：全量unittest 1406项，1348通过、58项条件跳过，0 failures／0 errors（46.568秒）；MVP共39项，新增双格战术书不足整档回滚／足量正常扣减、配置步数生效／不一致拒绝、奖励引用与摘要／缺行回滚、并发同operationId回放覆盖，并更新已领取Boss脚本及旧重试断言。契约检查仍402端点／392边／111批次／0问题，路由集合未变，不重导metadata快照；客户端仍待批次回归，未触碰本地运行端或云端。
