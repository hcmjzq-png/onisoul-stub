# 物语第2.4-A步：教学后端闭环

候选基线：main `5946f79`。本批独立新增教学与中立事实模块，保留普通物语、战斗求解器和巡检构建器；只接main、mission_validation及reset永久数据保留清单。未部署、未修改本地运行目录、未操作GUI或云端。

## 已实现

- 教学处理明确story/0，以及按未完成v2／已识别legacy教学存档自动分流的缺省、null或空questId请求；token型读接口可省questType。固定十格事件`1,1,3,2,6,3,1,3,1,7`，每格扣1MP；第十格`stepCount=-1`不改变最大十格。显式普通questId>=1与其他模式始终委派；教学已完成后的默认请求委派。新账号默认请求仅在任务12正常接受明细存在、物语已解锁且无普通物语历史时判定教学桥接，不凭解锁位或任务概要单字段抢占普通账号入口；读操作仍不初始化存档。
- 3/4/6/8格按原表发前田豪姬、阵笠、京极高次、毛利隆元；四槽收齐以bonusInfo发一次独立收齐奖。三个与普通物语同名的奖励严格限定`quest_1_0000_reward`，沿用StoryRewards国家展开、技能成长与满仓转投能力。
- 5/10格走现有StoryCombat的QUEST_BATTLE/STORY_MONSTER，原怪HP为1000/1200；保存战报、实际战术消耗与战斗奖。任一败局归零，新run重走，旧途中奖与收齐奖防重。第五格胜利继续探索，第十格胜利待结算。
- checkComplete原子校验十笔付款、操作身份、途中奖、收齐奖与两笔owned胜利，发教学首通大礼包并写`storyCompletionFactsV1`的`source=tutorial_q0`、`unit=episode`事实。普通成就计数不接教学；未开放成就或人工历史补档。
- 主城任务12通过原`changeState(finished/closed)`与missionRewards领奖，未在教学函数内代发任务奖；storyQuestClear组旧缓存重新核对事实，其他谓词缓存保留。
- 原AdventureEvents前五格校验代码不改，旧0..5格经严格校验后仅在正常写事务承接；旧已领3/4格与旧已胜5格不补发。探索中、两处待战、已胜待领、已通关均支持读回；读请求不迁移存档。reset保留v2教学进度／收据、中立事实及已识别legacy 0..5教学前缀；不保留任意导入的未知adventure生产者。

## PR #134只读评审修复

- 原PC默认openQuest(questType)、getQuestProgress(token)、getQuestCompleteFlags(questType)、getQuestEncount(token)已按上述权威存档分流；显式普通物语仍原样委派。原版不带operationId/expectedStep时，当前权威run/step形成内部操作身份，事务内保存1秒短窗口重放收据；并发／窗口内重复不多扣MP。两个扩展字段显式提供时仍严格验证格式、expectedStep、run和历史操作。
- 无nonce的延迟重试与下一次点击在协议上不可区分：1秒窗口之外按下一次合法付费探索处理，不声称无限期exactly-once；稳定操作字段仍是跨窗口严格防重的途径。此为待验证本服兼容策略。待战不限该窗口，始终恢复同owned遭遇；胜利／失败结算清除短窗口收据，途中奖／收齐奖／首通奖永久防重不变。
- pending_battle的execute返回已存source及完整encountInfo；getQuestEncount.story增加权威encountId。两场断线重登测试完全从API响应取ID后调battle，不读取active_run内的ID；重复恢复不扣点／不重随机。
- 配置policyVersion与教学常量交叉校验；畸形section/event1/概率字段统一ValueError；补0MP与完成旗标、奖励旗标、auto查询类型断言。storyQuestClear注释明确未来2.4-B的ordinary episode事实必须以前述整话全部章正常结算为前提，不能拿单章／run累计数代替。
- 本轮新增7项测试，含不传questId／操作扩展的十格及任务12、纯API待战恢复、无nonce并发／重放、legacy默认请求承接、0MP／读形状、配置／表防御、legacy 0..5 reset保留。原测试的待战拒绝断言改为恢复回包断言，显式CAS测试继续保留。

## 证据与验证边界

直接使用生产TableCatalog读取本机原表，未绕过清单：教学10行、教学奖励16行、quest索引315行、国家奖励284行、内政奖励2476行。9个教学奖励来源、22种可能物品引用验证通过；三个同名奖励均与普通物语表内容不同。

普通物语二十章重放首次在整话奖励处发现运行表目录缺`reward03_questIndex.json`，与2.2记录相符。使用现有精确提取器从已知原bundle提取136行到忽略的审阅目录，以TableCatalog原生overlay补足；未安装或覆盖运行表。

真实表+真实build_registry+事务内存存储完成8项协议测试全绿，随后验证原始新号编队（取消强化夹具）、旧0..4前缀承接，并增加途中奖／收齐奖满仓标记与重放用例，共10项不同用例全绿；事实校验补强后的新号首通与旧第五格承接亦定向重放通过。覆盖十格／两战／四槽／第八格收齐、首通国家展开、满仓整包、重复结算、CAS回滚、并发防重、重建保留、旧第五格待战／已胜承接、五态重登和普通前两话20章300次付费探索。测试重建registry并重新登录，未启动另一个stub／数据库／客户端实例，数据库写入0。

任务12验证使用明确的“此前主城任务11已完成”前置夹具，任务12正常打开、接受，教学真实通关后正常finished→closed及重试防重；未声称已从任务1自然走完整套主城新手链。原PC客户端尚未验收；原版默认请求形状已由build_registry协议回归覆盖，但本批不构建／安装教学兼容脚本或图片，实际演出与客户端批次回归仍待后续验收。

初版全量`python -m unittest discover -s tests`：1549项，1479通过，70条件跳过，0 failures／0 errors，196.403秒。评审修复后原分支最终全量为1556项，1486通过、70条件跳过、0 failures／0 errors，176.416秒；生产TableCatalog预检及17项build_registry协议测试全绿，收紧初始教学桥接条件后受影响4项真实表用例另行定向通过。跳过项为36项显式隔离／临时MySQL opt-in、11项可选portal依赖、7项未安装原战斗表、1项未配置普通后续篇章真实表预检、15项本机未构建／安装的兼容客户端或转换素材；未将跳过项计作实库或原PC验收。既有AdventureEvents前五格、恶鬼、普通VS、大合战及任务状态测试均在最终全量内通过。

契约门禁：402端点、392调用边、111批次，0 issues；公开配置普通与暂存检查均0 findings；暂存差异人工检查及`git diff --cached --check`通过。未运行隔离MySQL脚本。复现命令：

```text
python tools/story_tutorial_preflight.py --tables <asset-root>/tables --review-tables <review>/review-tables
python -m unittest discover -s tests
python tools/contract_check.py
python tools/check_public_config.py
python tools/check_public_config.py --staged
```

## 本服策略与尚未恢复

敌atk/def/int/attribute/category与回合上限沿用既有物语模式配置数值，独立版本化并标待验证，不拿原表preAtk=800当敌方值。失败重走、途中奖／收齐奖永久一次、收齐即时bonusInfo属于待验证兼容策略；原表HP、事件、脚本、物品和费用保留。普通episode事实的生产与物语成就留给2.4-B，本批不开放计数或手工迁移。
