# 普通物语整话委托缺失事实修复

基线 `origin/main e73d7abed362815c24e29308603f8a59a7cb6d6e`。
服务端候选修复，未安装／未部署，客户端待批次回归；本轮不操作运行实例、MySQL、云端或客户端。

## 现象与根因

协调端已确认玩家完成领内巡检第1话全部十章，首通结算和 `chapter:1:1` 大奖收据齐全，原PC根据 `completeFlags.chapter1=1` 自动将任务304推进到finished。
服务端原先只消费 `storyCompletionFactsV1` 的ordinary episode事实，整话结算却没有生产它，导致 `politic/mission/changeState` 返回 `mission completion conditions are not satisfied`，客户端自动重试并重复弹错。
上述实机证据来自协调端已确认现场，本工作树没有再次抓包或读取玩家数据库。

## 修复与可信边界

- `story_completion_facts.episode_complete` 为普通完成旗标、整话／整篇结算和 `storyQuestClear` 共用只读判定：同一quest／chapter下的area1..10必须分别有可信结算凭证；按area去重，不把累计run数当整话数。
- 复用既有 `area_clear_facts` 对Stage1／2.1永久收据、Stage2.2结算事件和显式ordinary area事实的校验与run身份冲突排除。原始胜利状态、客户端completeFlags、工作值、旧任务缓存、奖励金额本身不构成凭证。
- 已提交episode事实为永久聚合凭证，保留原身份／时间／来源，也可在原run历史压缩后读取；首次生产仅在十章可信凭证齐备时进行。教学quest0继续只认可tutorial_q0的原严格结算事实，不晋升为普通物语。
- 正常结算先在同一原子事务中写入完成章及其结算事件，再计算整话资格、发原整话奖并幂等写 `ordinary_story:episode:<quest>:<chapter>`；旧Stage2.1无完整奖励模式也记录完成事实。
- 合法任务finished／closed转移也能根据十章已有凭证补记缺失episode事实，无需玩家重刷、不重发物语奖；任务奖仍由原missionRewards防重。前置不满足、非法转移、批内失败、奖励失败或CAS冲突均不提交补记。
- 内部事件沿用 `proofVersion=story-completion-v1`，`source=ordinary_story`、`unit=episode`、quest／chapter、createdAt，并以areaRunIds记录十个章的结算身份；这是**待验证的本服内部存档设计**，不声称原服存储格式。无新增响应字段。
- `area_clear_facts` 和六档成就公式未修改；episode事件不计入area统计，复刷仍每个可信结算run计一次。

## 全表核查

只读原PC `politicMission.json`，全部43条storyQuestClear谓词的原参数及两张来源表SHA256保存在 `tests/fixtures/story_episode_missions/source-proof.json`；任务304／305及原奖励行原样摘录在同目录 `original-rows.json`。
来源标记为 **bundle**；已有 `PoliticMissionConditionOne.cs:268–280` 证据表明grade为quest、level为话号、target虽解析却不作为area筛选。

原表领内巡检仅两条：`po_mission_00304` 是quest1／第1话，`po_mission_00305` 是quest1／第5话；没有第2～4话独立委托，不能编造对应ID。
其余条目涵盖教学、其他quest及原禁用委托；共享判定按quest／chapter参数工作，不写死任务304，不改原禁用／前置条件，也不开放尚无普通结算生产者的其他篇章。
独立纯逻辑用例覆盖五话及全表所有普通谓词位置，原表只读用例核对全部43条提取结果。

## 验证

`tests/test_story_episode_missions.py` 通过正式build_registry RPC与MemoryState覆盖：第1话真实十章后任务304领奖；第5话真实十章后任务305领奖（前四话为明确的历史可信凭证夹具）；删除episode事实但保留十章和已发整话奖的现场同形老档首次自动推进；教学／9章／同章10轮／伪造flags与伪造收据拒绝；合法opened自动finish；批次／奖励／CAS回滚及并发关闭只发一次奖。
便携测试还覆盖五话历史schema1／2凭证、跨quest／话混用、同run地点冲突、未结算胜利、压缩历史后的永久事实、防覆盖和只读无损。

相关范围为全部文件名包含story、mission、audit_batch1的29个测试模块，共433项；现有原表只读启用 `ONISOUL_REAL_TABLE_DIR`、`ONI_STORY_STAGE31_TABLES`、`ONI_STORY_S24B_TABLE_DIR`、`ONI_PLAYTEST_A_TABLES`，不连接数据库。

- 首轮完整433项：417通过、2失败、0错误、14跳过，419.231秒。两处失败均为本次行为变化影响的旧夹具：第3.1步整篇领奖夹具仅有无效占位收据；教学隔离断言误把新增普通episode事件当污染。
- 第3.1步前置夹具改用带runId的真实历史 `story-complete:<runId>` 收据；49笔前置加本轮一次的成就投影应为50。教学断言继续逐字段保护原tutorial_q0事实，并明确要求新增两条普通episode事实；未修改 `test_story_s24b_trophies.py` 或 `test_audit_batch1_errors_missions.py`。
- 修正后仅重跑受影响的5项第3.1步边界／领奖用例和1项教学隔离用例：6通过、0失败／错误／跳过，25.500秒。已通过的50章长链不重复执行。
- 以现有原表补跑 `ONI_AUDIT_TABLE_DIR` 对应4项鬼签生产表审计及 `ONI_CAMPAIGN_S32_TABLES` 对应1项清单复现：5通过、0失败／错误／跳过；任务补记循环最后整理后另跑3项事务／伪造／并发用例，全部通过。
- 按每个测试ID的最后执行结果汇总：**433项中424通过、9跳过，0个未解决失败、0错误**。9项门禁是2项原PC C#源码、1项原贴图重封、3项演出IL、1项BGM原资源／可选库、1项演出审阅包、1项媒体原始证据；不把跳过计入通过。
- 本次新增专项15项全部执行成功，包含原表第5话及全部43条原委托条件核对。50章长链实跑750格／132战、后30章81战、30次收齐、5次整话奖、1次整篇奖、6档成就；复刷后累计51，原一次性奖励保持不变。
- `python tools/contract_check.py`：402端点、392调用边、111批次、1167响应键，0问题。提交前另执行暂存公开配置检查及差异检查。

## 改动位置

- `app/business/story_completion_facts.py:180`：按area聚合、共享只读判定和事务内幂等生产。
- `app/business/mission_validation.py:64`、`:98`、`:251`：原表位置解析、旧档可信判定及合法转移补记。
- `app/business/story_quest.py:258`、`:571`、`:605`：完成旗标、历史模式结算、普通整话／整篇奖励与事实同次提交。
- `tests/test_story_episode_missions.py:57`、`:177`：专项纯逻辑与正式RPC回归；`tests/fixtures/story_episode_missions/original-rows.json:1`、`source-proof.json:1`：原表摘录和全表核查。
- `tests/test_story_stage22.py:197`、`tests/test_story_stage31_patrol35.py:79`、`tests/test_story_tutorial.py:491`：更新受影响的历史收据夹具及教学隔离断言。
- `docs/api_schema.md:631`、`docs/project-status/README.md:85`、`:150`：字段来源和S03.1／S08.4验收范围；本文件记录证据、验证和未部署边界。
