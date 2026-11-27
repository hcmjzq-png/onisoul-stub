# 物语第3.1步：领内巡检第3–5话服务端接线

基线 `origin/main 4a9ce6c`，含 #132 与 #148；本PR为未部署、未合并候选。
服务端范围扩大为五话50章，客户端待批次回归。协调端确认客户端门禁、30章剧本分派与资源编包留后续独立步骤，与 #25 统一处理；本轮不修改客户端补丁工具。

## 接线与原表依据

- `StoryQuest` 统一按显式scope校验读写话数，当前开放1–5；历史Stage1配置继续只支持原有1–2范围。`getChapterData`、通关旗标、战后恢复入口都覆盖后30章。
- 仍以 `storyQuestMvpV1` 的可信完成记录检查**全部**前置章；2-10结算后才能3-1，随后逐章至5-10。旧预览/debug旗标与客户端传入计数不能放行，四格收集也不替代前置通关。
- 原表后30章450行全部保留：15格、每格1点、空cost继承、终格 `stepCount=-1` 按1格解释；原表正权重事件、48敌名称/HP/立绘引用及150奖励池/812槽不改动。宝箱/障碍候选原值为0，未制造新玩法。
- 每章复用原事件奖励、真实 `STORY_MONSTER` 战报、胜败/过量伤害列、紫魂/经验/技能成长、永久四格收集与一次性 `itemComplete`、首通和按run重通账本；满仓沿用持久包裹。
- 3/4/5话全10章分别按 `1_3/1_4/1_5.chapterReward` 发 `reward03_02_0001_03/04/05`，永久发行键 `chapter:1:3/4/5`。
- **整篇池在原索引首行**：`quest_1_index[1_1].questReward=reward03_01_0001`；`1_2..1_5.questReward` 均为空。先核对五话全部50章，再按 `quest:1` 一次发放；不修改末行补值、不凭后30章或末Boss胜利提前发奖。普通重试或复刷保留整话/整篇收据，只返回本次新增奖励。
- 修复既有整话结算重试将瞬时 `replay=True` 写入 `episodeRewards` 的问题；整篇收据同样剔除该临时标记，重试不制造状态差异。
- 简单/完全自动探索复用每步付费API；道路待战、道路胜利、末Boss胜利未结算和完成态重登继续原run；败局归零后新run重走，旧战报只读。既有完成事实投影按每个结算run去重，复刷也累计，六档1/5/10/15/20/30成就不改表。

没有新增响应形状；字段来源见 [api_schema](../api_schema.md)。
敌攻防智、权重/抽样/过量伤害公式继续明确标本服策略/待验证，不拿推荐值充当敌数值；同组B大奖仍沿用既有组内抽选一项，不声称四种石全给。
补写稿保留 `author_completed`，不伪装原稿翻译；京都篇、扫尾/突袭本轮未开放。

## 验证

新增 `tests/test_story_stage31_patrol35.py` 的原表路径只读，玩家、会话、原子事务全部在 `MemoryState`，通过正式 `build_registry` RPC，不连MySQL、不启动stub/proxy/客户端、不修改运行资源。

```powershell
$env:ONI_STORY_STAGE31_TABLES = '<existing-pc-assets>/tables'
python -m unittest tests.test_story_stage31_patrol35 -v
```

**专项10项全通过，0跳过/失败/错误，201.415秒。** 连续50章共750格/750点、130场真实战斗；其中后30章450格、81场战斗、30章四格全收集，五话大奖5次、整篇大奖1次、六档成就6次。末章正常复刷后计数51，首通/整话/整篇收据保持原样。另一定向用例逐章回放30场道路战，按原事件奖励列冻结种子，核紫魂与经验实际余额差及旧战报重放不重复入账。补充“仅保留后30章可信老档完成记录仍不发整篇奖”断言，单独回放通过（0.168秒）。

专项覆盖全部50章、后30章4/4收集与一次性收集奖、三话新增大奖/全部五话大奖、整篇首领资格、重通防重、真实紫魂与经验入账、败局重走、跨话待战/胜利/完成恢复，以及最终奖励CAS失败全回滚、满仓转投、8次并发重试仅一次发奖。收集验证只在本格原表候选中选择事件和合法随机种子，保留各章不同位置的纯对白格；未替换原事件、掉落或奖励数量。

既有全部 `test_story*.py`（不重复执行新增专项）：**289项，275通过、8跳过、5失败、1错误，154.713秒**。失败/错误均为任务已说明的 `test_story_s24b_trophies.py` 6处旧 `errorReason` 断言，未修改该文件；准确口径为“除已知 #25 待修的 6 处外其余全部 100% 通过”，8个跳过不计已执行成功。开启现有实表门禁 `ONI_STORY_S24B_TABLE_DIR`、`ONISOUL_REAL_TABLE_DIR`、`ONI_PLAYTEST_A_TABLES`；8项跳过属于未配置的S32实表、旧媒体审阅包/IL及归档源证据，不为解除门禁另建环境。

六处分别为 `test_actual_thirty_settled_runs_unlock_all_six_awards_without_episode_mission`、`test_cas_failure_rolls_back_and_two_services_have_only_one_commit`、`test_concurrent_intents_reward_one_tier_once_and_bind_receipt_identity`、`test_polluted_old_save_has_no_award_and_read_projection_is_lossless`、`test_production_catalog_exact_six_tiers_and_disabled_dream`、`test_real_episode_mission_rpc_rechecks_cached_flags_after_thirty_area_clears`；最后一项为KeyError，其余为AssertionError。新专项独立使用当前失败信封并正常领取六档，未修改受保护断言。

`python tools/verify_story_s31_content.py`：30章/300页、450格、48敌/918事件引用、150奖励池/812槽、697物品/689图标，0 issues。加 `--assets` 的旧命中分类检查发现 `item01_0000007` 等后来出现的文件与内容包当时“原包缺失”分类不一致；未覆盖旧来源证据，改用下面的当前真实URL/对象审计记录变化。

`python tools/contract_check.py`：402端点、392调用边、111批次、1167响应键（824带类型），0 issues。
`python tools/check_public_config.py` 与 `--staged` 均在提交前执行，结果记于PR；不扫描Git历史。人工检查暂存文件与差异，未纳入运行文件、凭据或个人连接记录。

## 当前资源缺口与后续编包

完整请求名、UTF-16LE MD5包名、缺失对象名及来源在 [待编包JSON清单](story-stage31-patrol35-pending-assets-20261127.json)。
可复现的只读命令（输出须为运行目录之外的新文件）：

```powershell
python tools/story_stage31_asset_audit.py --assets '<existing-pc-assets>' --output '<new-review-dir>/stage31-assets.json'
```

审计 **1,213个去重包、7,572个声明对象**，两个原生资源命名空间均解析；随后读取容器对象，区分缺包和空/缺对象。交付清单合并为726个待处理包。`loadable` 只表示可解析且对象非空，不证明原图身份或实际试听/游戏运行成功。

| 类别 | 当前结果 | 后续动作 |
| --- | --- | --- |
| stq | 30包/60个脚本与stringtable对象全缺 | 以#148的S23结构编译300页，打包30章原生脚本；接主脚本分派及恢复后缀，不同时加载旧S31稿产生双演出 |
| qbg | 67请求，9可加载、58缺包 | 按#132真图映射重封并重绑原请求名，保留原图/视觉替补区别 |
| cch | 137去重请求（怪物、蓑吉、全部途中获将），97可加载、40缺包 | 按清单补目标；不能只核四格而漏掉随机获将候选 |
| bgm | 12请求，9可加载、3缺包 | 缺 `mm_06_rhythm`、`mm_08_pad_bell_mute`、`mm_10`；恢复原曲或独立标audio_fallback，不写空音频 |
| item | 689图标首帧684可加载、5缺包；全变体7,018对象中1,063可加载、55随包缺失、5,900空/缺对象 | 全变体是S31清单声明的候选别名，未宣称PC会请求每种品级；按真实对象名重绑，URL重定向不足以修复LoadAsset |
| vse | 278请求均可加载 | 包/音频对象存在，不替代实际试听；逐句剧情语音仍无原稿绑定证据 |

客户端源码 `tools/patch_patrol_client.cs` 的 `PreviewDialogueChapter` 与 `DisablePreviewActions` 均含 `chapterId<=2` 分支。它是独立客户端步骤的前置缺口，本PR未改该文件，也未写入/重启本地运行server、未操作GUI、未访问云端。

## 合并后本地实机验收路径（本轮未执行）

1. 由后续客户端步骤解除上述门禁，统一生成主分派、30章剧本/背景/敌人/获将/图标变体/BGM包；先按清单逐目标容器读回，再用现有本地测试服的正常发布入口安装本PR合并提交及该资源包。本轮没有执行部署或重启。
2. 从桌面既有本地测试入口进入主城→物语→领内巡检；保留现有账号前20章存档，先核2-10未结算时3话置灰，正常结算后3-1解锁，3-10后4-1、4-10后5-1依次开放。尝试越级请求应拒绝且不扣点。
3. 每话选代表章验手动/简单自动/完全自动；每步扣1点、15格终Boss、道路真实战斗、紫魂/经验入账、四格跨重登点亮与4/4只奖一次。核一次道路待战重登、道路胜利重登、Boss胜利未结算重登和败局归零重走。
4. 依次完成30章，核3/4/5话各10章大奖和5-10后的整篇奖励；重发结算、重进末章复刷只能再拿重通奖，六档成就累计按每个结算run一次；满仓时包裹内容与到账总额一致。
5. 检查客户端/代理/stub三条日志和资源请求，按清单确认assets/assets2无404且LoadAsset对象存在；记录动画、听感与三类UI奖励弹窗。本服源码接线、资源编包、部署和实机验收分别记录，不能互相替代。

## 回滚与边界

代码回滚本PR提交即可恢复原范围；永久奖励收据及后30章完成记录保留，不删除/重置玩家存档。资源由独立编包步骤记录安装前哈希与撤回清单，本PR未安装任何资源。
没有改动受保护成就测试、`raid_battles.py`、`raid_encounters.py`、`gigantic_raids.py` 或客户端补丁工具；没有修改/重启本地运行server，没有云端操作，也未合并PR。
