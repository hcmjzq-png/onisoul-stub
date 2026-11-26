# 物语第2.4-A步：教学后端闭环

候选基线：main `5946f79`。本批独立新增教学与中立事实模块，保留普通物语、战斗求解器和巡检构建器；只接main、mission_validation及reset永久数据保留清单。未部署、未修改本地运行目录、未操作GUI或云端。

## 已实现

- 教学只处理明确story/0，固定十格事件`1,1,3,2,6,3,1,3,1,7`，每格扣1MP；第十格`stepCount=-1`不改变最大十格。普通story/1与其他questType委派原handler；没有questId的请求也保持既有路由，不扩张默认拦截范围。
- 3/4/6/8格按原表发前田豪姬、阵笠、京极高次、毛利隆元；四槽收齐以bonusInfo发一次独立收齐奖。三个与普通物语同名的奖励严格限定`quest_1_0000_reward`，沿用StoryRewards国家展开、技能成长与满仓转投能力。
- 5/10格走现有StoryCombat的QUEST_BATTLE/STORY_MONSTER，原怪HP为1000/1200；保存战报、实际战术消耗与战斗奖。任一败局归零，新run重走，旧途中奖与收齐奖防重。第五格胜利继续探索，第十格胜利待结算。
- checkComplete原子校验十笔付款、操作身份、途中奖、收齐奖与两笔owned胜利，发教学首通大礼包并写`storyCompletionFactsV1`的`source=tutorial_q0`、`unit=episode`事实。普通成就计数不接教学；未开放成就或人工历史补档。
- 主城任务12通过原`changeState(finished/closed)`与missionRewards领奖，未在教学函数内代发任务奖；storyQuestClear组旧缓存重新核对事实，其他谓词缓存保留。
- 原AdventureEvents前五格校验代码不改，旧0..5格经严格校验后仅在正常写事务承接；旧已领3/4格与旧已胜5格不补发。探索中、两处待战、已胜待领、已通关均支持读回；读请求不迁移存档。reset保留教学进度／收据和中立事实。

## 证据与验证边界

直接使用生产TableCatalog读取本机原表，未绕过清单：教学10行、教学奖励16行、quest索引315行、国家奖励284行、内政奖励2476行。9个教学奖励来源、22种可能物品引用验证通过；三个同名奖励均与普通物语表内容不同。

普通物语二十章重放首次在整话奖励处发现运行表目录缺`reward03_questIndex.json`，与2.2记录相符。使用现有精确提取器从已知原bundle提取136行到忽略的审阅目录，以TableCatalog原生overlay补足；未安装或覆盖运行表。

真实表+真实build_registry+事务内存存储完成8项协议测试全绿，随后验证原始新号编队（取消强化夹具）、旧0..4前缀承接，并增加途中奖／收齐奖满仓标记与重放用例，共10项不同用例全绿；事实校验补强后的新号首通与旧第五格承接亦定向重放通过。覆盖十格／两战／四槽／第八格收齐、首通国家展开、满仓整包、重复结算、CAS回滚、并发防重、重建保留、旧第五格待战／已胜承接、五态重登和普通前两话20章300次付费探索。测试重建registry并重新登录，未启动另一个stub／数据库／客户端实例，数据库写入0。

任务12验证使用明确的“此前主城任务11已完成”前置夹具，任务12正常打开、接受，教学真实通关后正常finished→closed及重试防重；未声称已从任务1自然走完整套主城新手链。原PC客户端尚未验收；事件原表script引用与后端恢复态已返回，但本批不构建／安装教学兼容脚本或图片，演出和默认无questId调用与新教学入口的整合仍待客户端批次验证。

最终全量`python -m unittest discover -s tests`：1549项，1479通过，70条件跳过，0 failures／0 errors，196.403秒。跳过项为36项显式隔离／临时MySQL opt-in、11项可选portal依赖、7项未安装原战斗表、1项未配置普通后续篇章真实表预检、15项本机未构建／安装的兼容客户端或转换素材；未将跳过项计作实库或原PC验收。既有AdventureEvents前五格、恶鬼、普通VS、大合战及任务状态测试均在本轮全量内通过。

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
